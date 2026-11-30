
"""
Business rules for Shamba Fresh.

This module contains reusable validation, formatting, calculations,
inventory checks, payment verification, and payment settlement logic.

The functions are kept independent of FastAPI and database imports
where possible so that the business rules can be reused by API routes.
"""

# Logging records important application events and payment issues.
import logging

# Regular expressions help validate and clean user input.
import re

# Datetime provides consistent timestamps for database records.
from datetime import datetime, timezone

# Decimal provides accurate financial calculations without floating-point errors.
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation


# Create a logger for application-related messages.
log = logging.getLogger("shamba")


# These are the measurement units accepted when farmers list products.
ALLOWED_UNITS = (
    "kg", "bag", "sack", "crate", "bunch",
    "piece", "dozen", "litre", "tray", "bundle"
)

# Only these payment methods are supported for farmer payout details.
PAYMENT_METHODS = ("mpesa", "airtel money", "till")

# Prevent unrealistically large product prices.
MAX_UNIT_PRICE = Decimal("1000000")

# Set a maximum stock quantity to prevent unreasonable input.
MAX_STOCK = 1_000_000

# All monetary values are rounded to two decimal places.
MONEY_STEP = Decimal("0.01")

# These payment states are already settled and should not be processed again.
SETTLED_STATES = ("reversed",)


class ServiceError(Exception):
    """
    Custom exception for validation and business-rule errors.

    Functions raise this exception when supplied information
    does not meet the application's requirements.
    """
    pass


def now_iso():
    """
    Generate the current UTC timestamp in ISO format.

    UTC provides a consistent time reference for database records,
    regardless of where the user accesses the website.
    """
    return datetime.now(timezone.utc).isoformat()


def normalize_kenyan_phone(raw):
    """
    Convert a valid Kenyan mobile number into international format.

    Accepted examples:
    0712345678
    0112345678
    +254712345678
    254112345678

    The returned format begins with 254.
    Invalid phone numbers return None.
    """

    # Remove common formatting characters before validation.
    cleaned = re.sub(r"[\s\-()]", "", raw or "")

    # Accept Kenyan numbers beginning with 7 or 1.
    match = re.fullmatch(r"(?:\+?254|0)?([71]\d{8})", cleaned)

    # Return the standardized number if it matches.
    return f"254{match.group(1)}" if match else None


def clean_email(raw):
    """
    Validate and normalize an email address.

    The address is converted to lowercase and surrounding spaces
    are removed before it is checked.
    """

    email = (raw or "").strip().lower()

    # Reject excessively long or incorrectly structured addresses.
    if len(email) > 254 or not re.fullmatch(
        r"[^@\s]+@[^@\s]+\.[^@\s]+", email
    ):
        raise ServiceError(
            "Enter a valid email address, e.g. alex@example.com"
        )

    return email


def clean_username(raw):
    """
    Validate a username before account registration.

    Requirements:
    - Must contain between 3 and 30 characters.
    - Must contain at least one alphabetic letter.
    - Must begin with a letter or number.
    - May contain letters, numbers, spaces, dots, hyphens
      and underscores.
    - Must not contain HTML tags or unsupported symbols.

    The letter requirement prevents usernames such as 123
    or 456789 from being accepted.
    """

    # Remove unnecessary spaces around the submitted username.
    name = (raw or "").strip()

    # The lookahead requires at least one letter anywhere in the name.
    # The remaining expression controls the allowed characters and length.
    if not re.fullmatch(
        r"(?=.*[A-Za-z])[A-Za-z0-9][A-Za-z0-9 _.\-]{2,29}",
        name
    ):
        raise ServiceError(
            "Username must be 3 to 30 characters, contain at least "
            "one letter, and use only letters, numbers, spaces, "
            "dots, dashes or underscores."
        )

    return name


def check_password(password):
    """
    Enforce the password security requirements.

    A password must contain:
    - At least 8 characters.
    - At least one uppercase letter.
    - At least one lowercase letter.
    - At least one number.
    - At least one supported special character.

    The maximum length is 128 characters.
    """

    # Check the minimum password length.
    if len(password or "") < 8:
        raise ServiceError("Password must be at least 8 characters")

    # Prevent excessively long passwords.
    if len(password) > 128:
        raise ServiceError("Password is too long")

    # Require an uppercase letter.
    if not re.search(r"[A-Z]", password):
        raise ServiceError(
            "Password must contain at least one uppercase letter"
        )

    # Require a lowercase letter.
    if not re.search(r"[a-z]", password):
        raise ServiceError(
            "Password must contain at least one lowercase letter"
        )

    # Require at least one numerical digit.
    if not re.search(r"\d", password):
        raise ServiceError(
            "Password must contain at least one number"
        )

    # Require at least one special character.
    if not re.search(r"[!@#$%^&*(),.?\":{}|<>]", password):
        raise ServiceError(
            "Password must contain at least one special character"
        )


def clean_payment_method(raw):
    """
    Confirm that the selected farmer payment method is supported.
    """

    method = (raw or "").strip().lower()

    if method not in PAYMENT_METHODS:
        raise ServiceError(
            "Choose M-Pesa, Airtel Money or Till as your payment method"
        )

    return method


def clean_payment_number(method, raw):
    """
    Validate a farmer's payout number according to the selected method.

    Mobile money accounts must contain valid Kenyan phone numbers.
    Till numbers must contain between 5 and 7 digits.
    """

    if method in ("mpesa", "airtel money"):

        # Standardize and validate the mobile money number.
        number = normalize_kenyan_phone(raw)

        if not number:
            raise ServiceError(
                "Enter a valid mobile money number, e.g. 0712345678"
            )

        return number

    # Remove spaces from Till numbers before checking them.
    number = re.sub(r"\s", "", raw or "")

    if not re.fullmatch(r"\d{5,7}", number):
        raise ServiceError("A Till number has 5 to 7 digits")

    return number


def parse_price(raw):
    """
    Convert a submitted product price into a Decimal value.

    Valid prices may contain up to two decimal places.
    Prices must be greater than zero and below the maximum limit.
    """

    # Remove surrounding spaces and thousands separators.
    text = (raw or "").strip().replace(",", "")

    # Reject letters, negative values, malformed decimals and scientific notation.
    if not re.fullmatch(r"\d{1,7}(\.\d{1,2})?", text):
        raise ServiceError(
            "Enter the price as a number, e.g. 90 or 12.50"
        )

    # Decimal preserves financial accuracy.
    price = Decimal(text)

    if price <= 0 or price > MAX_UNIT_PRICE:
        raise ServiceError(
            "Price must be more than 0 and less than 1,000,000"
        )

    # Standardize the result to two decimal places.
    return price.quantize(MONEY_STEP)


def clean_unit(raw):
    """
    Validate the measurement unit selected by a farmer.

    Only units defined in ALLOWED_UNITS can be used.
    """

    unit = (raw or "").strip().lower()

    if unit not in ALLOWED_UNITS:
        raise ServiceError(
            "Choose a unit: " + ", ".join(ALLOWED_UNITS)
        )

    return unit


def clean_stock(raw, allow_zero=False):
    """
    Validate a product's available stock quantity.

    Stock must be a whole number.
    Zero is permitted only when allow_zero is True.
    """

    text = str(raw if raw is not None else "").strip().replace(",", "")

    # Ensure the quantity contains digits only and falls within the limit.
    if not re.fullmatch(r"\d{1,7}", text) or not (
        (0 if allow_zero else 1) <= int(text) <= MAX_STOCK
    ):
        raise ServiceError(
            "Quantity must be a whole number"
            + ("" if allow_zero else " of at least 1")
        )

    return int(text)


def compute_amount(unit_price, qty):
    """
    Calculate the total cost of an order.

    Total amount = Unit price multiplied by requested quantity.

    Decimal arithmetic and rounding are used for financial accuracy.
    """

    return (
        Decimal(str(unit_price)) * int(qty)
    ).quantize(MONEY_STEP, rounding=ROUND_HALF_UP)


def check_stock(qty, stock):
    """
    Confirm that enough stock is available before an order proceeds.

    This prevents customers from purchasing more products
    than the farmer currently has available.
    """

    stock = int(stock or 0)

    # Reject products that have no available stock.
    if stock <= 0:
        raise ServiceError(
            "Sorry, this product is out of stock"
        )

    # Reject orders exceeding the available quantity.
    if qty > stock:
        raise ServiceError(
            f"Only {stock} left in stock. Choose a smaller quantity"
        )


def detect_image_ext(data):
    """
    Identify supported image formats using their file signatures.

    This checks the actual file contents instead of trusting
    the filename or extension supplied by the user.
    """

    # JPEG files begin with this byte signature.
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"

    # PNG files begin with this byte signature.
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"

    # WEBP files use the RIFF container and WEBP identifier.
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"

    # Reject unsupported files and files that are not real images.
    raise ServiceError(
        "That file is not a valid JPG, PNG or WEBP image"
    )


# Older product records may use alternative spellings for units.
_UNIT_WORDS = {
    "liter": "litre",
    "liters": "litre",
    "litres": "litre"
}


def parse_legacy_price(text):
    """
    Extract price and measurement unit from older product records.

    This helps the application read product information saved
    in earlier formats.
    """

    # Remove thousands separators from the old price.
    text = (text or "").replace(",", "")

    # Use kilograms as the default unit when none is specified.
    unit = "kg"

    # Search for a known measurement unit.
    word = re.search(
        r"\b(" + "|".join(ALLOWED_UNITS + tuple(_UNIT_WORDS)) + r")s?\b",
        text.lower()
    )

    if word:
        unit = _UNIT_WORDS.get(
            word.group(1), word.group(1)
        )

    # Extract the numerical price.
    number = re.search(r"\d+(?:\.\d+)?", text)

    if not number:
        return None, unit

    try:
        return (
            Decimal(number.group(0)).quantize(MONEY_STEP),
            unit
        )
    except InvalidOperation:
        return None, unit


def parse_legacy_quantity(text):
    """
    Extract a numerical quantity from older product records.

    Returns None when no numerical quantity can be identified.
    """

    number = re.search(
        r"\d+", (text or "").replace(",", "")
    )

    return int(number.group(0)) if number else None


def evaluate_status(payment, status):
    """
    Interpret the payment provider's response.

    This function determines whether a transaction is completed,
    failed, reversed, pending or requires manual review.

    It also checks the payment reference and amount when provided.
    """

    # Read the payment state returned by IntaSend.
    state = str(status.get("state") or "").strip().upper()

    if state == "COMPLETE":
        outcome = "completed"

    elif state == "FAILED":
        return "failed"

    elif state == "REVERSED":
        return "reversed"

    else:
        return "pending"

    # Confirm that the payment belongs to the expected transaction.
    ref = status.get("api_ref")

    if ref and str(ref) != payment.merchant_reference:
        return "review"

    # Confirm that the received payment is not below the expected amount.
    amount = status.get("value")

    if amount not in (None, ""):
        try:
            paid = Decimal(str(amount))
        except InvalidOperation:
            return "review"

        if paid < Decimal(str(payment.amount)):
            return "review"

    return outcome


def settle_payment(db, payment, status):
    """
    Apply the verified payment result to the database records.

    This function coordinates payment status, order status,
    confirmation information and product stock.

    It also prevents the same successful payment from reducing
    product stock more than once.
    """

    # First determine the result of the payment verification.
    outcome = evaluate_status(payment, status)

    # Do not process an already reversed payment again.
    if payment.status in SETTLED_STATES:
        return payment.status

    # A completed payment must not be settled a second time.
    if payment.status == "completed" and outcome != "reversed":
        return payment.status

    # Record the time at which the payment result was processed.
    now = now_iso()

    # Retrieve the order associated with this payment.
    order = payment.order

    payment.updated_at = now

    # IntaSend STK payments use M-Pesa.
    payment.payment_method = "M-Pesa"

    # Store the payment confirmation code when available.
    payment.confirmation_code = (
        status.get("mpesa_reference")
        or payment.confirmation_code
    )

    if outcome == "completed":

        # Mark the payment as successfully completed.
        payment.status = "completed"

        # Only a pending order should be changed to paid.
        if order is not None and order.status == "pending":

            order.status = "paid"
            order.paid_at = now

            # Save the verified phone number if the order has none.
            if not order.phone:
                p_phone = status.get("phone_number")

                if p_phone:
                    clean_p = normalize_kenyan_phone(p_phone)
                    order.phone = clean_p or p_phone

            # Retrieve the product associated with the order.
            product = order.product

            if product is not None:

                # Deduct the purchased quantity without allowing
                # the available stock to become negative.
                product.stock = max(
                    0,
                    int(product.stock or 0) - int(order.qty or 0)
                )

        elif order is not None:

            # Record unusual order states for administrator review.
            log.warning(
                "Payment %s completed but order %s is already %s",
                payment.merchant_reference,
                order.id,
                order.status
            )

    elif outcome == "reversed":

        # Record the reversed transaction.
        payment.status = "reversed"

        # A previously paid order should be marked as refunded.
        if order is not None and order.status == "paid":
            order.status = "refunded"

    elif outcome in ("failed", "review"):

        # Save the failed or review-required payment state.
        payment.status = outcome

        if outcome == "review":

            # Notify administrators through application logs.
            log.error(
                "Payment %s needs manual review: IntaSend said %s",
                payment.merchant_reference,
                status
            )

    # Save all changes made to the payment and order records.
    db.commit()

    return payment.status
