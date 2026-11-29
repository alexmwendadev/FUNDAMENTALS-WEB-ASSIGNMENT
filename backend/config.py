Here are the complete files with the phone number input added to the checkout flow. I have preserved your comments and logic.

### 1. `backend/schemas.py`
*(Added the `phone` field to `CheckoutRequest`)*

```python
# Optional means 'can be missing / None'
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator

def _num(value):
    return float(value) if value is not None else None

class UserCreate(BaseModel):
    username: str = Field(max_length=60)
    password: str = Field(max_length=128)
    email: str = Field(max_length=254)
    role: str = "customer"
    phone: Optional[str] = Field(default=None, max_length=40)
    payment_method: Optional[str] = Field(default=None, max_length=30)
    payment_number: Optional[str] = Field(default=None, max_length=40)

class UserUpdate(BaseModel):
    email: Optional[str] = Field(default=None, max_length=254)
    phone: Optional[str] = Field(default=None, max_length=40)
    payment_method: Optional[str] = Field(default=None, max_length=30)
    payment_number: Optional[str] = Field(default=None, max_length=40)

class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    role: str
    email: Optional[str] = None
    phone: Optional[str] = None
    payment_method: Optional[str] = None
    payment_number: Optional[str] = None
    profile_picture: Optional[str] = None

class ProductResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    item_name: str
    unit_price: float
    unit: str
    stock: int
    image_url: str
    farmer_id: int
    category: str = "vegetables"
    farmer_username: Optional[str] = None

    @field_validator("unit_price", mode="before")
    @classmethod
    def money_to_number(cls, v):
        return _num(v)

    @field_validator("stock", mode="before")
    @classmethod
    def stock_to_int(cls, v):
        return int(v or 0)

class CheckoutRequest(BaseModel):
    product_id: int
    quantity: int = Field(ge=1, le=10000)
    phone: str = Field(min_length=10, max_length=15)  # NEW: The M-Pesa number
    location: str = Field(min_length=3, max_length=200)
    email: Optional[str] = Field(default=None, max_length=254)

class CheckoutResponse(BaseModel):
    order_id: int
    message: str

class OrderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    product_name: str
    unit_price: Optional[float] = None
    unit: Optional[str] = None
    qty: Optional[int] = None
    amount: Optional[float] = None
    currency: Optional[str] = "KES"
    product_id: Optional[int] = None
    farmer_id: Optional[int] = None
    buyer_username: str
    phone: Optional[str] = None 
    location: str
    status: str
    created_at: Optional[str] = None
    paid_at: Optional[str] = None
    payment_status: Optional[str] = None
    farmer_phone: Optional[str] = None

    @field_validator("unit_price", "amount", mode="before")
    @classmethod
    def money_to_number(cls, v):
        return _num(v)

class VerifyRequest(BaseModel):
    order_tracking_id: str = Field(min_length=8, max_length=64)

class VerifyResponse(BaseModel):
    order: OrderResponse
    payment_status: Optional[str] = None

class ContactMessageCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=254)
    message: str = Field(min_length=1, max_length=2000)

class ContactMessageResponse(ContactMessageCreate):
    model_config = ConfigDict(from_attributes=True)
    id: int

class ForgotPasswordRequest(BaseModel):
    email: str

class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str
```

---

### 2. `backend/main.py`
*(Updated the `checkout` endpoint to use the phone number typed by the user)*

```python
# standard library tools
import logging
import os
import re
import uuid
import secrets
from datetime import datetime, timedelta, timezone
import jwt
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from fastapi.staticfiles import StaticFiles
from jwt.exceptions import InvalidTokenError
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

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

@app.get("/")
def read_root():
    return {"message": "Shamba Fresh API is running"}

@app.get("/health")
def health():
    return {"status": "ok"}

@app.post("/api/signup", response_model=schemas.UserResponse)
def signup(user: schemas.UserCreate, db: Session = Depends(get_db)):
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
def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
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
def forgot_password(req: schemas.ForgotPasswordRequest, db: Session = Depends(get_db)):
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
def reset_password(req: schemas.ResetPasswordRequest, db: Session = Depends(get_db)):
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
        log.error(f"Failed to save new password: {e}")
        raise HTTPException(status_code=500, detail="Could not update password in database.")

    return {"message": "Password updated successfully"}

@app.get("/api/me", response_model=schemas.UserResponse)
def read_me(current_user: models.User = Depends(get_current_user)):
    return current_user

@app.put("/api/me", response_model=schemas.UserResponse)
def update_profile(user_update: schemas.UserUpdate, current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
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
def upload_avatar(file: UploadFile = File(...), current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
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
def delete_avatar(current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    old_url = current_user.profile_picture
    current_user.profile_picture = None
    db.commit()
    db.refresh(current_user)
    storage.delete_image(old_url)
    return current_user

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
def upload_product(item_name: str = Form(...), unit_price: str = Form(...), unit: str = Form(...), stock: str = Form(...), category: str = Form("vegetables"), file: UploadFile = File(...), db: Session = Depends(get_db), current_user: models.User = Depends(require_farmer)):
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
def update_product_stock(product_id: int, stock: str = Form(...), db: Session = Depends(get_db), current_user: models.User = Depends(require_farmer)):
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
def delete_product(product_id: int, db: Session = Depends(get_db), current_user: models.User = Depends(require_farmer)):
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

    pesapal_phone = order.phone or user.phone or "254712345678"
    customer_email = user.email or email or config.PESAPAL_FALLBACK_EMAIL

    try:
        # Trigger IntaSend STK Push
        invoice_id = intasend_service.send_stk_push(
            phone_number=pesapal_phone,
            amount=order.amount,
            narrative=f"{order.qty} x {order.product_name}",
            api_ref=payment.merchant_reference,
            email=customer_email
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

def _verify_payment(db, payment):
    if not payment.tracking_id or payment.status in services.SETTLED_STATES:
        return
    status_data = intasend_service.fetch_status(payment.tracking_id)
    services.settle_payment(db, payment, status_data)

def _verify_response(db, order, payment):
    db.refresh(order)
    return schemas.VerifyResponse(
        order=schemas.OrderResponse.model_validate(order),
        payment_status=payment.status if payment else order.payment_status,
    )

@app.post("/api/checkout", response_model=schemas.CheckoutResponse)
def checkout(req: schemas.CheckoutRequest, db: Session = Depends(get_db), current_user: models.User = Depends(require_customer)):
    product = db.query(models.Product).filter(models.Product.id == req.product_id).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")

    unit_price = product.unit_price
    if unit_price is None or float(unit_price) <= 0:
        raise HTTPException(status_code=400, detail="This product has no valid price yet. Please contact the farmer.")
    services.check_stock(req.quantity, product.stock)

    # NEW: Use the phone number typed at checkout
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
def pay_for_order(order_id: int, db: Session = Depends(get_db), current_user: models.User = Depends(require_customer)):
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
def verify_by_tracking_id(req: schemas.VerifyRequest, db: Session = Depends(get_db), current_user: models.User = Depends(get_current_user)):
    if not TRACKING_ID_RE.match(req.order_tracking_id):
        raise HTTPException(status_code=400, detail="Invalid payment reference")
    payment = db.query(models.Payment).filter(models.Payment.tracking_id == req.order_tracking_id).first()
    if not payment or payment.order is None or payment.order.buyer_username != current_user.username:
        raise HTTPException(status_code=404, detail="Payment not found")
    try:
        _verify_payment(db, payment)
    except intasend_service.PaymentGatewayError:
        log.exception("Verify failed for %s", payment.merchant_reference)
        raise HTTPException(status_code=502, detail="We couldn't check the payment just now. Please try again shortly.")
    return _verify_response(db, payment.order, payment)

@app.post("/api/orders/{order_id}/verify", response_model=schemas.VerifyResponse)
def verify_order(order_id: int, db: Session = Depends(get_db), current_user: models.User = Depends(get_current_user)):
    order = _own_order(db, order_id, current_user)
    try:
        for payment in order.payments[-3:]:
            _verify_payment(db, payment)
    except intasend_service.PaymentGatewayError:
        log.exception("Verify failed for order %s", order.id)
        raise HTTPException(status_code=502, detail="We couldn't check the payment just now. Please try again shortly.")
    return _verify_response(db, order, None)

@app.post("/api/intasend/webhook")
async def intasend_webhook(request: Request, db: Session = Depends(get_db)):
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
        services.settle_payment(db, payment, data)
    except Exception as e:
        log.error(f"Failed to settle payment via webhook: {e}")
    
    return {"status": "success"}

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
def update_order_status(order_id: int, new_status: str = Form(...), db: Session = Depends(get_db), current_user: models.User = Depends(require_farmer)):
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

@app.post("/api/contact", response_model=schemas.ContactMessageResponse)
def submit_contact_form(msg: schemas.ContactMessageCreate, db: Session = Depends(get_db)):
    new_msg = models.ContactMessage(
        name=msg.name.strip(), email=services.clean_email(msg.email), message=msg.message.strip(),
    )
    db.add(new_msg)
    db.commit()
    db.refresh(new_msg)
    return new_msg
```

---

### 3. `frontend/order.html`
*(Added the M-Pesa Phone Number input)*

```html
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Checkout | Shamba Fresh</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:wght@600;800&family=Figtree:wght@400;500;600&display=swap" rel="stylesheet">
  <link rel="icon" type="image/jpeg" href="assets/images/shambafreshlogo.jpg">
  <link rel="stylesheet" href="css/style.css">
</head>
<body class="auth-body">
  <a href="products.html" class="back-home">← Back to Products</a>
  <div class="split-layout">
    <div class="auth-left">
      <div class="auth-left-content">
        <h1>Complete<br>Order.</h1>
        <p>Choose how much you need and where to deliver it. You will receive an M-Pesa prompt to pay.</p>
      </div>
    </div>
    <div class="auth-right signup-mode">
      <div class="auth-form-container">
        <h2>Checkout</h2>
        <p class="subtitle" id="product-summary">Loading...</p>

        <form id="checkout-form">
          <div class="input-group">
            <label for="order-qty">Quantity (<span id="qty-unit">kg</span>)</label>
            <input type="number" id="order-qty" min="1" step="1" value="1" required>
            <small id="qty-error" class="feedback"></small>
            <small class="hint" id="qty-hint"></small>
          </div>
          
          <div class="order-total-row" style="background: var(--sage); border: 2px dashed var(--leaf); padding: 16px; border-radius: 8px; margin: 20px 0; display: flex; justify-content: space-between; align-items: center;">
            <span style="font-size: 1.1rem; font-weight: 600; color: var(--leaf);">Total to Pay:</span>
            <strong id="order-total" style="font-size: 1.8rem; color: var(--leaf); font-family: var(--head);">—</strong>
          </div>

          <!-- NEW: M-Pesa Phone Number Input -->
          <div class="input-group">
            <label for="phone">M-Pesa Phone Number</label>
            <input type="tel" id="phone" placeholder="0712 345 678" required>
            <small class="hint">The prompt will be sent to this number.</small>
          </div>

          <div class="input-group">
            <label for="email">Email Address</label>
            <input type="email" id="email" placeholder="you@example.com" required>
            <small class="hint">Your payment receipt is sent here.</small>
          </div>
          
          <div class="input-group">
            <label for="location">Delivery Location</label>
            <input type="text" id="location" placeholder="e.g. Thika Road, Nairobi" required>
          </div>
          
          <button type="submit" class="btn main auth-submit" id="pay-btn">Continue to payment</button>
          <small id="checkout-msg" class="feedback" role="status" style="text-align:center; margin-top:10px;"></small>
        </form>
      </div>
    </div>
  </div>
  <script src="javascript/config.js"></script>
  <script src="javascript/order.js"></script>
</body>
</html>
```

---

### 4. `frontend/javascript/order.js`
*(Updated to grab the phone number and send it to the backend)*

```javascript
// CHECKOUT: pick a quantity, then trigger the M-Pesa prompt.
// the whole page logic is wrapped in one function that runs immediately, so my variables don't leak into other scripts
(async function () {
    // the login token saved by the login page; no token means they aren't logged in
    const token = localStorage.getItem('shamba_token');
    // send them to the login page and stop this script
    if (!token) { window.location.href = 'login.html'; return; }
    // the header that proves who the buyer is on every API call
    const authHeaders = { 'Authorization': `Bearer ${token}` };

    // the product id comes from the address, e.g. order.html?product=5
    const productId = new URLSearchParams(window.location.search).get('product');
    // no product chosen: back to the shop
    if (!productId) { window.location.href = 'products.html'; return; }

    // grab the page elements once: summary text, form, quantity box, error text, total, location, email, pay button and message line
    const summary = document.getElementById('product-summary');
    const form = document.getElementById('checkout-form');
    const qtyInput = document.getElementById('order-qty');
    const qtyError = document.getElementById('qty-error');
    const totalEl = document.getElementById('order-total');
    const phoneInput = document.getElementById('phone'); // NEW
    const locationInput = document.getElementById('location');
    const emailInput = document.getElementById('email');
    const btn = document.getElementById('pay-btn');
    const msg = document.getElementById('checkout-msg');

    // shows a green (ok) or red (error) message under the form
    function say(text, ok) {
        msg.textContent = text;
        msg.className = 'feedback ' + (ok ? 'success' : 'error');
    }

    // product = what is being bought, me = the logged-in user
    let product, me;
    // load the product and the user at the same time (faster than one after the other)
    try {
        const [pRes, meRes] = await Promise.all([
            fetch(`${API_BASE}/api/products/${encodeURIComponent(productId)}`),
            fetch(`${API_BASE}/api/me`, { headers: authHeaders }),
        ]);
        // token expired or invalid: clear it and log in again
        if (meRes.status === 401) { clearSession(); window.location.href = 'login.html'; return; }
        // the product was deleted: tell them and go back to the shop
        if (!pRes.ok) { say('That product is no longer available. Taking you back to the shop...', false); setTimeout(() => { window.location.href = 'products.html'; }, 2000); return; }
        product = await pRes.json();
        me = await meRes.json();
    // network error: the server can't be reached
    } catch {
        summary.textContent = 'Cannot connect to the backend. Is uvicorn running?';
        btn.disabled = true;
        return;
    }

    // farmers sell, they can't buy (the server blocks this too)
    if (me.role === 'farmer') {
        say("Farmers can't place orders. Log in with a customer account to buy.", false);
        btn.disabled = true;
        setTimeout(() => { window.location.href = 'dashboard.html'; }, 2500);
        return;
    }
    
    // sold out: switch ordering off
    if (product.stock <= 0) {
        // e.g. 'Tomatoes · KES 90 / kg · by mary'
        summary.textContent = `${product.item_name} is out of stock.`;
        btn.disabled = true;
        qtyInput.disabled = true;
        return;
    }

    summary.textContent = `${product.item_name} · ${formatKES(product.unit_price)} / ${product.unit} · by ${product.farmer_username || 'the farmer'}`;
    // the quantity box allows 1 up to the stock available, and starts at 1
    qtyInput.min = 1;
    qtyInput.max = product.stock;
    qtyInput.value = 1;
    
    // show the unit and how much is left next to the box
    document.getElementById('qty-unit').textContent = product.unit;
    document.getElementById('qty-hint').textContent = `${product.stock} ${product.unit} available`;
    
    // pre-fill their saved phone number and email if the account has them
    phoneInput.value = me.phone || '';
    emailInput.value = me.email || '';

    // reads the quantity box and returns a valid whole number, or null (and shows an error) when it's invalid
    function currentQty() {
        const n = parseInt(qtyInput.value, 10);
        
        // asking for more than is in stock
        if (n > product.stock) {
            qtyError.textContent = `Only ${product.stock} ${product.unit} available in stock!`;
            qtyError.className = 'feedback error';
            qtyError.style.display = 'block';
            return null;
        }
        
        // valid: clear any error and return the number
        if (Number.isInteger(n) && n >= 1 && n <= product.stock) {
            qtyError.textContent = '';
            qtyError.style.display = 'none';
            return n;
        }
        return null;
    }
    
    // recalculates price x quantity and shows it (a dash when the quantity is invalid)
    function updateTotal() {
        const qty = currentQty();
        totalEl.textContent = qty ? formatKES(product.unit_price * qty) : '—';
    }
    
    // update the total every time the quantity changes
    qtyInput.addEventListener('input', updateTotal);
    // and once now for the starting value
    updateTotal(); 

    // if the buyer presses Back from the payment page the browser may restore this page frozen, so re-enable the button
    window.addEventListener('pageshow', (e) => {
        if (e.persisted) { resetBtn(btn); }
    });

    // runs when the buyer presses the pay button
    form.addEventListener('submit', async (e) => {
        // stop the browser's normal form submit (I send it myself with fetch)
        e.preventDefault();
        msg.className = 'feedback';
        msg.textContent = '';

        // the validated quantity
        const qty = currentQty();
        // invalid quantity: put the cursor back in the box
        if (!qty) { 
            qtyInput.focus();
            return; 
        }

        // disable the button so they can't click twice
        setBtn(btn, 'Preparing payment...');

        try {
            // ask the backend to create the order and trigger the IntaSend STK Push
            const res = await fetch(`${API_BASE}/api/checkout`, {
                method: 'POST',
                headers: { ...authHeaders, 'Content-Type': 'application/json' },
                // only ids and what the buyer typed are sent; the price is looked up on the server so it can't be tampered with
                body: JSON.stringify({
                    product_id: product.id,
                    quantity: qty,
                    phone: phoneInput.value.trim(), // NEW: Send the phone number
                    location: locationInput.value.trim(),
                    email: emailInput.value.trim() || null,
                }),
            });
            const data = await res.json();
            // turn an API error into a readable message (caught below)
            if (!res.ok) throw new Error(errorMessage(data, 'Could not start the payment.'));

            // IntaSend sends the prompt directly. Show a clear message so they know to check their phone.
            say('✅ Prompt sent! Check your phone and enter your M-Pesa PIN.', true);
            setBtn(btn, 'Prompt Sent!');
            
            // Redirect to the dashboard after 3.5 seconds so they can see the order update
            setTimeout(() => {
                window.location.href = 'customer-dashboard.html';
            }, 3500);
            
        // show the problem and let them try again
        } catch (error) {
            say(error.message, false);
            resetBtn(btn);
        }
    });
})();
```