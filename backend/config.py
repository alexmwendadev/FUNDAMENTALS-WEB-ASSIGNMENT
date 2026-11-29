# Central application settings are read from environment variables, with safe development defaults where applicable.
"""Central settings."""
import logging
import os
import secrets
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()
log = logging.getLogger("shamba")

# Read a setting from the environment, apply its fallback if needed, and trim extra whitespace or surrounding quote characters.
def _clean_env(name, default=""):
    val = os.getenv(name, default)
    if not val:
        return ""
    return str(val).strip().strip('"').strip("'")

# Turn a comma-separated setting into a list of clean values.
def _csv(value):
    return [v.strip().rstrip("/") for v in value.split(",") if v.strip()]

# Use the configured key, reuse the local key file when present, or generate and save a new random signing key.
def _load_secret_key():
    key = _clean_env("SECRET_KEY")
    if key:
        return key
    path = Path(".secret_key")
    if path.exists():
        return path.read_text().strip()
    key = secrets.token_urlsafe(48)
    path.write_text(key)
    return key

SECRET_KEY = _load_secret_key()
ACCESS_TOKEN_EXPIRE_MINUTES = int(_clean_env("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))

DATABASE_URL = _clean_env("DATABASE_URL", "sqlite:///./shamba.db")
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = "postgresql://" + DATABASE_URL[len("postgres://"):]

FRONTEND_URL = _clean_env("FRONTEND_URL", "http://localhost:8000").rstrip("/")

CORS_ORIGINS = _csv(_clean_env("CORS_ORIGINS", "")) or ["http://localhost:8000", "http://127.0.0.1:8000"]
if FRONTEND_URL not in CORS_ORIGINS:
    CORS_ORIGINS.append(FRONTEND_URL)

# --- IntaSend Payment Gateway ---
INTASEND_PUBLISHABLE_KEY = _clean_env("INTASEND_PUBLISHABLE_KEY")
INTASEND_SECRET_KEY = _clean_env("INTASEND_SECRET_KEY")
INTASEND_TEST_MODE = _clean_env("INTASEND_TEST_MODE", "true").lower() != "false"
INTASEND_WEBHOOK_CHALLENGE = _clean_env("INTASEND_WEBHOOK_CHALLENGE")

# --- Fallback Email ---
PESAPAL_FALLBACK_EMAIL = _clean_env("PESAPAL_FALLBACK_EMAIL", "customer@example.com")

# --- Brevo Email Configuration ---
BREVO_API_KEY = _clean_env("BREVO_API_KEY")
BREVO_SENDER_EMAIL = _clean_env("BREVO_SENDER_EMAIL", "noreply@shambafresh.com")

# Where contact-form messages are emailed (falls back to the sender address)
CONTACT_RECIPIENT_EMAIL = _clean_env("CONTACT_RECIPIENT_EMAIL", BREVO_SENDER_EMAIL)

UPLOAD_DIR = _clean_env("UPLOAD_DIR", "uploads")
CLOUDINARY_URL = _clean_env("CLOUDINARY_URL")
MAX_PRODUCT_IMAGE_BYTES = 5 * 1024 * 1024
MAX_AVATAR_BYTES = 2 * 1024 * 1024