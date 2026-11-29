# FastAPI entry point: defines API routes and coordinates authentication, validation, database operations, payment, email, and storage.
# standard library tools
import logging
import os
import re
import uuid
import secrets
from datetime import datetime, timedelta, timezone
import jwt
from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from fastapi.staticfiles import StaticFiles
from jwt.exceptions import InvalidTokenError
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

# rate limiting (slowapi)
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

# my own files
import auth
import config
import models
import intasend_service
import schemas
import services
import storage
import email_service
from database import SessionLocal, engine
from services import ServiceError

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("shamba")

models.Base.metadata.create_all(bind=engine)

app = FastAPI(title="Shamba Fresh API")
log.info("Shamba API started - IntaSend integration is LIVE")

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------- Rate limiting setup ----------------
# Key on the real client IP: read X-Forwarded-For first (Render/nginx proxy),
# otherwise fall back to request.client.host. Without this, all users behind
# a proxy share the same bucket.
def _real_ip_key(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return get_remote_address(request)


limiter = Limiter(key_func=_real_ip_key)
app.state.limiter = limiter


# 429 responses must match our {detail: ...} error format so the frontend
# errorMessage() helper can show them properly.
@app.exception_handler(RateLimitExceeded)
async def _rate_limit_handler(request: Request, exc: RateLimitExceeded):
    log.warning("Rate limit hit: %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=429,
        content={"detail": "Too many requests. Please wait a minute and try again."},
    )


os.makedirs(config.UPLOAD_DIR, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=config.UPLOAD_DIR), name="uploads")


@app.exception_handler(ServiceError)
async def service_error_handler(request: Request, exc: ServiceError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(storage.StorageError)
async def storage_error_handler(request: Request, exc: storage.StorageError):
    log.error("Storage error: %s", exc)
    return JSONResponse(status_code=502, content={"detail": "We could not save the image. Please try again."})


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


oauth2_scheme = OAuth2PasswordBearer(tokenUrl="api/login")


def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    credentials_exception = HTTPException(status_code=401, detail="Could not validate credentials", headers={"WWW-Authenticate": "Bearer"})
    try:
        payload = jwt.decode(token, auth.SECRET_KEY, algorithms=[auth.ALGORITHM])
        username = payload.get("sub")
        if username is None:
            raise credentials_exception
    except InvalidTokenError:
        raise credentials_exception
    user = db.query(models.User).filter(models.User.username == username).first()
    if user is None:
        raise credentials_exception
    return user


def require_farmer(current_user: models.User = Depends(get_current_user)):
    if current_user.role != "farmer":
        raise HTTPException(status_code=403, detail="Only farmers can perform this action")
    return current_user


def require_customer(current_user: models.User = Depends(get_current_user)):
    if current_user.role == "farmer":
        raise HTTPException(status_code=403, detail="Farmers can't place orders. Log in with a customer account to buy.")
    return current_user


# ============================================================
# Payment email side-effect (background task, fresh DB session)
# ============================================================
# A successful payment should fire off two emails: the customer's receipt
# and the farmer's "new paid order" alert. Both are best-effort — we log
# and move on if Brevo is down, we never fail the payment response.
def _notify_order_paid(order_id: int):
    """Background task: email both customer and farmer for a paid order."""
    db = SessionLocal()
    try:
        order = db.query(models.Order).filter(models.Order.id == order_id).first()
        if not order:
            log.warning("Notify: order %s not found", order_id)
            return

        customer = db.query(models.User).filter(models.User.username == order.buyer_username).first()
        if customer and customer.email:
            try:
                email_service.send_order_confirmed_email(customer.email, order)
            except Exception as e:
                log.error("Order-confirmed email failed for order %s: %s", order_id, e)

        if order.farmer_id:
            farmer = db.query(models.User).filter(models.User.id == order.farmer_id).first()
            if farmer and farmer.email:
                try:
                    email_service.send_farmer_new_order_email(farmer.email, farmer.username, order)
                except Exception as e:
                    log.error("Farmer new-order email failed for order %s: %s", order_id, e)
    finally:
        db.close()


def _settle_and_notify(db, payment, status_data, background_tasks: BackgroundTasks):
    was_completed = payment.status == "completed"
    new_status = services.settle_payment(db, payment, status_data)
    if new_status == "completed" and not was_completed:
        background_tasks.add_task(_notify_order_paid, payment.order_id)
    return new_status


# ============================================================
# Health & root
# ============================================================
@app.get("/")
def read_root():
    return {"message": "Shamba Fresh API is running"}


@app.get("/health")
def health():
    return {"status": "ok"}


# ============================================================
# AUTH — TEST LIMITS (swap back to real values after testing)
# ============================================================
@app.post("/api/signup", response_model=schemas.UserResponse)
@limiter.limit("2/minute")                 # TEST (real: 5/minute)
def signup(request: Request, user: schemas.UserCreate, db: Session = Depends(get_db)):
    username = services.clean_username(user.username).lower()
    email = services.clean_email(user.email)
    services.check_password(user.password)

    if db.query(models.User).filter(models.User.username == username).first():
        raise HTTPException(status_code=400, detail="Username is already taken")

    role = "farmer" if user.role == "farmer" else "customer"
    phone = payment_method = payment_number = None

    if role == "farmer":
        phone = services.normalize_kenyan_phone(user.phone)
        if not phone:
            raise HTTPException(status_code=400, detail="Enter a valid contact mobile number, e.g. 0712345678")
        payment_method = services.clean_payment_method(user.payment_method)
        payment_number = services.clean_payment_number(payment_method, user.payment_number)

    new_user = models.User(
        username=username, email=email, hashed_password=auth.get_password_hash(user.password),
        role=role, phone=phone, payment_method=payment_method, payment_number=payment_number,
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    return new_user


@app.post("/api/login")
@limiter.limit("2/minute")                 # TEST (real: 10/minute)
def login(request: Request, form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.username == form_data.username.strip().lower()).first()
    if not user or not auth.verify_password(form_data.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Incorrect username or password")
    return {
        "access_token": auth.create_access_token(data={"sub": user.username, "role": user.role}),
        "token_type": "bearer",
        "role": user.role,
        "username": user.username,
        "profile_picture": user.profile_picture,
    }


@app.post("/api/forgot-password")
@limiter.limit("1/minute")                 # TEST (real: 5/minute)
def forgot_password(request: Request, req: schemas.ForgotPasswordRequest, db: Session = Depends(get_db)):
    email = req.email.strip().lower()
    users = db.query(models.User).filter(func.lower(models.User.email) == email).all()
    log.info("Reset requested: email matched these accounts: %s", [u.username for u in users])
    if not users:
        return {"message": "If that email exists, a reset link was sent."}

    token = secrets.token_urlsafe(32)
    expires = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    for user in users:
        user.reset_token = token
        user.reset_token_expires = expires
    db.commit()

    reset_link = f"{config.FRONTEND_URL}/reset-password.html?token={token}"
    email_service.send_reset_email(users[0].email, reset_link)

    return {"message": "If that email exists, a reset link was sent."}


@app.post("/api/reset-password")
@limiter.limit("1/minute")                 # TEST (real: 5/minute)
def reset_password(request: Request, req: schemas.ResetPasswordRequest, db: Session = Depends(get_db)):
    users = db.query(models.User).filter(models.User.reset_token == req.token).all()
    if not users:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")

    if users[0].reset_token_expires:
        expires = datetime.fromisoformat(users[0].reset_token_expires)
        if datetime.now(timezone.utc) > expires:
            raise HTTPException(status_code=400, detail="Reset token has expired")

    services.check_password(req.new_password)
    new_hash = auth.get_password_hash(req.new_password)

    for user in users:
        user.hashed_password = new_hash
        user.reset_token = None
        user.reset_token_expires = None
        db.add(user)

    try:
        db.commit()
        log.info("Password reset successfully saved for accounts: %s", [u.username for u in users])
    except Exception as e:
        db.rollback()
        log.error("Failed to save new password: %s", e)
        raise HTTPException(status_code=500, detail="Could not update password in database.")

    return {"message": "Password updated successfully"}


# ============================================================
# ME / PROFILE
# ============================================================
@app.get("/api/me", response_model=schemas.UserResponse)
def read_me(current_user: models.User = Depends(get_current_user)):
    return current_user


@app.put("/api/me", response_model=schemas.UserResponse)
@limiter.limit("3/minute")                 # TEST (real: 20/minute)
def update_profile(request: Request, user_update: schemas.UserUpdate, current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    fields = user_update.model_dump(exclude_unset=True)
    if fields.get("email"):
        current_user.email = services.clean_email(fields["email"])
    if "phone" in fields:
        raw_phone = (fields["phone"] or "").strip()
        if raw_phone:
            phone = services.normalize_kenyan_phone(raw_phone)
            if not phone:
                raise HTTPException(status_code=400, detail="Enter a valid contact mobile number, e.g. 0712345678")
            current_user.phone = phone
        elif current_user.role == "farmer":
            raise HTTPException(status_code=400, detail="Farmers must keep a contact mobile number")
        else:
            current_user.phone = None
    if current_user.role == "farmer" and ("payment_method" in fields or "payment_number" in fields):
        method = services.clean_payment_method(fields.get("payment_method") or current_user.payment_method)
        raw_number = (fields.get("payment_number") or "").strip()
        if raw_number:
            current_user.payment_number = services.clean_payment_number(method, raw_number)
        elif method != current_user.payment_method:
            raise HTTPException(status_code=400, detail="Enter the payment number for your new payment method")
        current_user.payment_method = method
    db.commit()
    db.refresh(current_user)
    return current_user


@app.post("/api/me/avatar", response_model=schemas.UserResponse)
@limiter.limit("3/minute")                 # TEST (real: 10/minute)
def upload_avatar(request: Request, file: UploadFile = File(...), current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    data = file.file.read(config.MAX_AVATAR_BYTES + 1)
    if len(data) > config.MAX_AVATAR_BYTES:
        raise HTTPException(status_code=400, detail="Image is too large. The maximum size is 2 MB.")
    ext = services.detect_image_ext(data)
    new_url = storage.save_image(data, ext, "avatars")
    old_url = current_user.profile_picture
    current_user.profile_picture = new_url
    db.commit()
    db.refresh(current_user)
    storage.delete_image(old_url)
    return current_user


@app.delete("/api/me/avatar", response_model=schemas.UserResponse)
@limiter.limit("3/minute")                 # TEST (real: 10/minute)
def delete_avatar(request: Request, current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    old_url = current_user.profile_picture
    current_user.profile_picture = None
    db.commit()
    db.refresh(current_user)
    storage.delete_image(old_url)
    return current_user


# ============================================================
# PRODUCTS
# ============================================================
@app.get("/api/products", response_model=list[schemas.ProductResponse])
def get_products(db: Session = Depends(get_db)):
    return (db.query(models.Product).options(joinedload(models.Product.owner))
            .order_by(models.Product.id.desc()).all())


@app.get("/api/products/{product_id}", response_model=schemas.ProductResponse)
def get_product(product_id: int, db: Session = Depends(get_db)):
    product = (db.query(models.Product).options(joinedload(models.Product.owner))
               .filter(models.Product.id == product_id).first())
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    return product


@app.get("/api/my-products", response_model=list[schemas.ProductResponse])
def get_my_products(current_user: models.User = Depends(require_farmer), db: Session = Depends(get_db)):
    return (db.query(models.Product).options(joinedload(models.Product.owner))
            .filter(models.Product.farmer_id == current_user.id)
            .order_by(models.Product.id.desc()).all())


@app.post("/api/upload", response_model=schemas.ProductResponse)
@limiter.limit("5/minute")                 # TEST (real: 20/minute)
def upload_product(
    request: Request,
    item_name: str = Form(...),
    unit_price: str = Form(...),
    unit: str = Form(...),
    stock: str = Form(...),
    category: str = Form("vegetables"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_farmer),
):
    name = item_name.strip()
    if not 2 <= len(name) <= 80:
        raise HTTPException(status_code=400, detail="Product name must be 2 to 80 characters")
    price = services.parse_price(unit_price)
    unit_clean = services.clean_unit(unit)
    stock_n = services.clean_stock(stock)

    data = file.file.read(config.MAX_PRODUCT_IMAGE_BYTES + 1)
    if len(data) > config.MAX_PRODUCT_IMAGE_BYTES:
        raise HTTPException(status_code=400, detail="Image is too large. The maximum size is 5 MB.")
    ext = services.detect_image_ext(data)
    image_url = storage.save_image(data, ext, "products")

    product = models.Product(item_name=name, unit_price=price, unit=unit_clean, stock=stock_n,
                             category=category, image_url=image_url, farmer_id=current_user.id)
    try:
        db.add(product)
        db.commit()
    except Exception:
        db.rollback()
        storage.delete_image(image_url)
        raise
    db.refresh(product)
    return product


@app.patch("/api/products/{product_id}", response_model=schemas.ProductResponse)
@limiter.limit("10/minute")                # TEST (real: 30/minute)
def update_product_stock(request: Request, product_id: int, stock: str = Form(...), db: Session = Depends(get_db), current_user: models.User = Depends(require_farmer)):
    product = db.query(models.Product).filter(models.Product.id == product_id).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    if product.farmer_id != current_user.id:
        raise HTTPException(status_code=403, detail="You can only edit your own products")
    product.stock = services.clean_stock(stock, allow_zero=True)
    db.commit()
    db.refresh(product)
    return product


@app.delete("/api/products/{product_id}")
@limiter.limit("5/minute")                 # TEST (real: 20/minute)
def delete_product(request: Request, product_id: int, db: Session = Depends(get_db), current_user: models.User = Depends(require_farmer)):
    product = db.query(models.Product).filter(models.Product.id == product_id).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    if product.farmer_id != current_user.id:
        raise HTTPException(status_code=403, detail="You can only delete your own products")
    image_url = product.image_url
    db.query(models.Order).filter(models.Order.product_id == product_id).update({"product_id": None})
    db.delete(product)
    db.commit()
    storage.delete_image(image_url)
    return {"detail": "Product removed"}


# ============================================================
# PAYMENTS (checkout / pay / verify)
# ============================================================
TRACKING_ID_RE = re.compile(r"^[A-Za-z0-9\-]{8,64}$")


def _own_order(db, order_id, user):
    order = (db.query(models.Order).options(joinedload(models.Order.payments))
             .filter(models.Order.id == order_id).first())
    if not order or order.buyer_username != user.username:
        raise HTTPException(status_code=404, detail="Order not found")
    return order


def _start_payment(db, order, user, email=None):
    now = services.now_iso()
    payment = models.Payment(
        order_id=order.id,
        merchant_reference=f"SHAMBA-{order.id}-{uuid.uuid4().hex[:8]}",
        amount=order.amount, currency="KES",
        status="pending", created_at=now, updated_at=now,
    )
    db.add(payment)
    db.commit()
    db.refresh(payment)

    customer_phone = order.phone or user.phone or "254712345678"
    customer_email = user.email or email or config.PESAPAL_FALLBACK_EMAIL

    try:
        invoice_id = intasend_service.send_stk_push(
            phone_number=customer_phone,
            amount=order.amount,
            narrative=f"{order.qty} x {order.product_name}",
            api_ref=payment.merchant_reference,
            email=customer_email,
        )
    except intasend_service.PaymentGatewayError:
        log.exception("Could not start payment for order %s", order.id)
        payment.status = "failed"
        db.commit()
        raise HTTPException(
            status_code=502,
            detail="We couldn't start the payment. Your order is saved: try again from My Orders.",
        )

    payment.tracking_id = invoice_id
    db.commit()
    return {"order_id": order.id, "message": "Prompt sent successfully. Check your phone."}


def _verify_payment(db, payment, background_tasks: BackgroundTasks):
    if not payment.tracking_id or payment.status in services.SETTLED_STATES:
        return
    status_data = intasend_service.fetch_status(payment.tracking_id)
    _settle_and_notify(db, payment, status_data, background_tasks)


def _verify_response(db, order, payment):
    db.refresh(order)
    return schemas.VerifyResponse(
        order=schemas.OrderResponse.model_validate(order),
        payment_status=payment.status if payment else order.payment_status,
    )


@app.post("/api/checkout", response_model=schemas.CheckoutResponse)
@limiter.limit("2/minute")                 # TEST (real: 10/minute)
def checkout(request: Request, req: schemas.CheckoutRequest, db: Session = Depends(get_db), current_user: models.User = Depends(require_customer)):
    product = db.query(models.Product).filter(models.Product.id == req.product_id).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")

    unit_price = product.unit_price
    if unit_price is None or float(unit_price) <= 0:
        raise HTTPException(status_code=400, detail="This product has no valid price yet. Please contact the farmer.")
    services.check_stock(req.quantity, product.stock)

    phone = services.normalize_kenyan_phone(req.phone)
    if not phone:
        raise HTTPException(status_code=400, detail="Enter a valid M-Pesa phone number, e.g. 0712345678")

    location = req.location.strip()
    if len(location) < 3:
        raise HTTPException(status_code=400, detail="Enter your delivery location")

    email = services.clean_email(req.email) if req.email else None
    if email and not current_user.email:
        current_user.email = email

    order = models.Order(
        product_name=product.item_name, unit_price=unit_price, unit=product.unit, qty=req.quantity,
        amount=services.compute_amount(unit_price, req.quantity), currency="KES",
        product_id=product.id, farmer_id=product.farmer_id, buyer_username=current_user.username,
        phone=phone, location=location, status="pending", created_at=services.now_iso(),
    )
    db.add(order)
    db.commit()
    db.refresh(order)

    return _start_payment(db, order, current_user, email)


@app.post("/api/orders/{order_id}/pay", response_model=schemas.CheckoutResponse)
@limiter.limit("2/minute")                 # TEST (real: 10/minute)
def pay_for_order(request: Request, order_id: int, db: Session = Depends(get_db), current_user: models.User = Depends(require_customer)):
    order = _own_order(db, order_id, current_user)
    if order.status != "pending":
        raise HTTPException(status_code=400, detail="This order has already been paid")
    if order.amount is None or float(order.amount) <= 0:
        raise HTTPException(status_code=400, detail="This order has no valid amount. Please place a new order.")
    if order.product is None:
        raise HTTPException(status_code=400, detail="This product is no longer available")
    services.check_stock(order.qty, order.product.stock)
    return _start_payment(db, order, current_user)


@app.post("/api/payments/verify", response_model=schemas.VerifyResponse)
@limiter.limit("10/minute")                # TEST (real: 30/minute)
def verify_by_tracking_id(request: Request, req: schemas.VerifyRequest, background_tasks: BackgroundTasks, db: Session = Depends(get_db), current_user: models.User = Depends(get_current_user)):
    if not TRACKING_ID_RE.match(req.order_tracking_id):
        raise HTTPException(status_code=400, detail="Invalid payment reference")
    payment = db.query(models.Payment).filter(models.Payment.tracking_id == req.order_tracking_id).first()
    if not payment or payment.order is None or payment.order.buyer_username != current_user.username:
        raise HTTPException(status_code=404, detail="Payment not found")
    try:
        _verify_payment(db, payment, background_tasks)
    except intasend_service.PaymentGatewayError:
        log.exception("Verify failed for %s", payment.merchant_reference)
        raise HTTPException(status_code=502, detail="We couldn't check the payment just now. Please try again shortly.")
    return _verify_response(db, payment.order, payment)


@app.post("/api/orders/{order_id}/verify", response_model=schemas.VerifyResponse)
@limiter.limit("20/minute")                # TEST (real: 60/minute) — 1.5s poll needs headroom even in test
def verify_order(request: Request, order_id: int, background_tasks: BackgroundTasks, db: Session = Depends(get_db), current_user: models.User = Depends(get_current_user)):
    order = _own_order(db, order_id, current_user)
    try:
        for payment in order.payments[-3:]:
            _verify_payment(db, payment, background_tasks)
    except intasend_service.PaymentGatewayError:
        log.exception("Verify failed for order %s", order.id)
        raise HTTPException(status_code=502, detail="We couldn't check the payment just now. Please try again shortly.")
    return _verify_response(db, order, None)


@app.post("/api/intasend/webhook")
async def intasend_webhook(request: Request, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    data = await request.json()

    if data.get("challenge") != config.INTASEND_WEBHOOK_CHALLENGE:
        log.warning("IntaSend webhook received with invalid challenge")
        raise HTTPException(status_code=403, detail="Invalid challenge")

    invoice_id = data.get("invoice_id")
    if not invoice_id:
        return {"status": "ignored"}

    payment = db.query(models.Payment).filter(models.Payment.tracking_id == invoice_id).first()
    if not payment:
        log.warning("Webhook for unknown invoice: %s", invoice_id)
        return {"status": "ignored"}

    try:
        _settle_and_notify(db, payment, data, background_tasks)
    except Exception as e:
        log.error("Failed to settle payment via webhook: %s", e)

    return {"status": "success"}


# ============================================================
# ORDERS (views + status updates)
# ============================================================
@app.get("/api/my-orders", response_model=list[schemas.OrderResponse])
def get_my_orders(current_user: models.User = Depends(require_farmer), db: Session = Depends(get_db)):
    return (db.query(models.Order).options(joinedload(models.Order.payments))
            .filter(models.Order.farmer_id == current_user.id, models.Order.status != "pending")
            .order_by(models.Order.id.desc()).all())


@app.get("/api/my-orders/buying", response_model=list[schemas.OrderResponse])
def get_my_orders_as_buyer(current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    return (db.query(models.Order).options(joinedload(models.Order.payments))
            .filter(models.Order.buyer_username == current_user.username)
            .order_by(models.Order.id.desc()).all())


@app.patch("/api/orders/{order_id}/status", response_model=schemas.OrderResponse)
@limiter.limit("10/minute")                # TEST (real: 30/minute)
def update_order_status(request: Request, order_id: int, new_status: str = Form(...), db: Session = Depends(get_db), current_user: models.User = Depends(require_farmer)):
    if new_status != "delivered":
        raise HTTPException(status_code=400, detail="You can only mark an order as delivered")
    order = db.query(models.Order).filter(models.Order.id == order_id).first()
    if not order or order.farmer_id != current_user.id:
        raise HTTPException(status_code=404, detail="Order not found")
    if order.status != "paid":
        raise HTTPException(status_code=400, detail="Only paid orders can be marked as delivered")
    order.status = "delivered"
    db.commit()
    db.refresh(order)
    return order


# ============================================================
# CONTACT
# ============================================================
@app.post("/api/contact", response_model=schemas.ContactMessageResponse)
@limiter.limit("1/minute")                 # TEST (real: 5/minute)
def submit_contact_form(request: Request, msg: schemas.ContactMessageCreate, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    new_msg = models.ContactMessage(
        name=msg.name.strip(), email=services.clean_email(msg.email), message=msg.message.strip(),
    )
    db.add(new_msg)
    db.commit()
    db.refresh(new_msg)

    background_tasks.add_task(
        email_service.send_contact_notification_email,
        new_msg.name, new_msg.email, new_msg.message,
    )
    return new_msg