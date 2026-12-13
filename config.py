import os
from dotenv import load_dotenv

load_dotenv()


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY") or "dev-secret-key-change-in-production"
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL") or "sqlite:///app.db"
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Production / security flags
    IS_PRODUCTION = _as_bool(os.environ.get("IS_PRODUCTION"), default=False)
    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = 3600

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = IS_PRODUCTION
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_SECURE = IS_PRODUCTION

    # Rate limiting (in-memory for single-instance; override RATELIMIT_STORAGE_URI with redis:// if scaled)
    RATELIMIT_STORAGE_URI = os.environ.get("RATELIMIT_STORAGE_URI", "memory://")
    RATELIMIT_HEADERS_ENABLED = True

    # Commercial SEO & branding
    SITE_URL = (os.environ.get("SITE_URL") or "").rstrip("/")
    SITE_NAME = os.environ.get("SITE_NAME") or "CS2 Case Tracker"
    CONTACT_EMAIL = os.environ.get("CONTACT_EMAIL") or "krystian.puch01@gmail.com"

    # Optional monetization & web analytics (inactive when empty)
    ADSENSE_CLIENT_ID = (os.environ.get("ADSENSE_CLIENT_ID") or "").strip()
    ADSENSE_SLOT_TOP = (os.environ.get("ADSENSE_SLOT_TOP") or "").strip()
    ADSENSE_SLOT_MID = (os.environ.get("ADSENSE_SLOT_MID") or "").strip()
    GA_MEASUREMENT_ID = (os.environ.get("GA_MEASUREMENT_ID") or "").strip()

    # Analytics TTL cache (seconds)
    ANALYTICS_CACHE_TTL = int(os.environ.get("ANALYTICS_CACHE_TTL") or 600)
