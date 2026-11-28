"""Central settings. Everything that differs between my laptop and the
live server comes from environment variables (see .env.example)."""
import logging
import os
import secrets
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()
log = logging.getLogger("shamba")

# Helper to clean environment variables (removes spaces, newlines and accidental quotes)
def _clean_env(name, default=""):
    val = os.getenv(name, default)
    if not val:
        return ""
    return str(val).strip().strip('"').strip("'")

def _csv(value):
    return [v.strip().rstrip("/") for v in value.split(",") if v.strip()]

def _load_secret_key():
    key = _clean_env("SECRET_KEY")
    if key:
        return key
    path = Path(".secret_key")
    if path.exists():
        return path.read_text().strip()
    key = secrets.token_urlsafe(48)
    path.write_text(key)
    log.warning("SECRET_KEY is not set. Generated one and saved it to .secret_key.")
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
# Default to True to be safe; if it's not explicitly 'false', it stays in test mode
INTASEND_TEST_MODE = _clean_env("INTASEND_TEST_MODE", "true").lower() != "false"
INTASEND_WEBHOOK_CHALLENGE = _clean_env("INTASEND_WEBHOOK_CHALLENGE")

# Safety check: Log a warning if live keys are detected while in test mode
if INTASEND_TEST_MODE and "live" in INTASEND_SECRET_KEY.lower():
    log.warning("⚠️ SECURITY ALERT: You are using LIVE IntaSend keys in TEST mode.")

# --- Brevo Email Configuration ---
BREVO_API_KEY = _clean_env("BREVO_API_KEY")
BREVO_SENDER_EMAIL = _clean_env("BREVO_SENDER_EMAIL", "noreply@shambafresh.com")

# folder for images saved locally
UPLOAD_DIR = _clean_env("UPLOAD_DIR", "uploads")
CLOUDINARY_URL = _clean_env("CLOUDINARY_URL")
MAX_PRODUCT_IMAGE_BYTES = 5 * 1024 * 1024
MAX_AVATAR_BYTES = 2 * 1024 * 1024