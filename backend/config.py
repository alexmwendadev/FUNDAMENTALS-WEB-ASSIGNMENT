"""Central settings. Everything that differs between my laptop and the
live server comes from environment variables (see .env.example)."""
# logging = warnings, os = environment variables, secrets = random keys, Path = file paths
import logging
import os
import secrets
from pathlib import Path

# reads the .env file so secrets stay out of the code
from dotenv import load_dotenv

# load everything from .env into environment variables
load_dotenv()
# shared logger named 'shamba'
log = logging.getLogger("shamba")

# 'a, b, c' becomes ['a', 'b', 'c'] with spaces and trailing slashes removed (used for the allowed-origins list)
def _csv(value):
    return [v.strip().rstrip("/") for v in value.split(",") if v.strip()]

# finds the key that signs login tokens: the environment first, then the .secret_key file, otherwise it makes a new one
def _load_secret_key():
    # 1. an environment variable (best, used in production)
    key = os.getenv("SECRET_KEY", "").strip()
    if key:
        return key
    # 2. a file saved by an earlier run
    path = Path(".secret_key")
    if path.exists():
        return path.read_text().strip()
    # 3. neither exists: make a new random key and save it so logins survive a restart
    key = secrets.token_urlsafe(48)
    path.write_text(key)
    log.warning("SECRET_KEY is not set. Generated one and saved it to .secret_key. "
                "Set SECRET_KEY in your hosting environment for production.")
    return key

# the signing key used by auth.py
SECRET_KEY = _load_secret_key()
# how long a login lasts (default 60 minutes)
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))

# where the database lives; falls back to a local SQLite file for development
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./shamba.db").strip()
# some hosts give 'postgres://' but SQLAlchemy needs 'postgresql://', so I fix the start
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = "postgresql://" + DATABASE_URL[len("postgres://"):]

# the address of my website; used in email links and for CORS
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:8000").strip().rstrip("/")
# the public address of this API (IntaSend webhook needs it)
PUBLIC_BASE_URL = os.getenv("PESAPAL_PUBLIC_BASE_URL", "").strip().rstrip("/") 

# websites allowed to call this API from a browser
CORS_ORIGINS = _csv(os.getenv("CORS_ORIGINS", "")) or ["http://localhost:8000", "http://127.0.0.1:8000"]
# the frontend must always be allowed
if FRONTEND_URL not in CORS_ORIGINS:
    CORS_ORIGINS.append(FRONTEND_URL)

# --- IntaSend Payment Gateway ---
# Read strictly from environment variables to keep them secure
INTASEND_PUBLISHABLE_KEY = os.getenv("INTASEND_PUBLISHABLE_KEY", "").strip()
INTASEND_SECRET_KEY = os.getenv("INTASEND_SECRET_KEY", "").strip()
# True sends test money, False sends real money
INTASEND_TEST_MODE = os.getenv("INTASEND_TEST_MODE", "true").strip().lower() == "true"
# The challenge string you set in the IntaSend webhook settings
INTASEND_WEBHOOK_CHALLENGE = os.getenv("INTASEND_WEBHOOK_CHALLENGE", "").strip()

# --- Brevo Email Configuration ---
# API key from your Brevo dashboard
BREVO_API_KEY = os.getenv("BREVO_API_KEY", "").strip()
# The verified sender email address you set up in Brevo
BREVO_SENDER_EMAIL = os.getenv("BREVO_SENDER_EMAIL", "noreply@shambafresh.com").strip()

# folder for images saved locally
UPLOAD_DIR = os.getenv("UPLOAD_DIR", "uploads")
# if this is set, images go to Cloudinary instead of the local folder
CLOUDINARY_URL = os.getenv("CLOUDINARY_URL", "").strip()
# upload limits: 5 MB for product photos and 2 MB for profile pictures
MAX_PRODUCT_IMAGE_BYTES = 5 * 1024 * 1024
MAX_AVATAR_BYTES = 2 * 1024 * 1024