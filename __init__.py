import logging
from flask import Flask, render_template, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect
from werkzeug.middleware.proxy_fix import ProxyFix

db = SQLAlchemy()
login_manager = LoginManager()
login_manager.login_view = "main.login"
csrf = CSRFProtect()
limiter = Limiter(key_func=get_remote_address, default_limits=[])

logger = logging.getLogger(__name__)


def _build_csp_header(app: Flask) -> str:
    """Build a pragmatic Content-Security-Policy compatible with Bootstrap, Chart.js, Steam CDN,
    and optional Google AdSense / Analytics when configured."""
    script_src = [
        "'self'",
        "'unsafe-inline'",
        "https://cdn.jsdelivr.net",
    ]
    style_src = [
        "'self'",
        "'unsafe-inline'",
        "https://cdn.jsdelivr.net",
        "https://fonts.googleapis.com",
    ]
    img_src = [
        "'self'",
        "data:",
        "https://community.cloudflare.steamstatic.com",
        "https://community.fastly.steamstatic.com",
        "https://community.akamai.steamstatic.com",
        "https://community.steamstatic.com",
    ]
    connect_src = ["'self'"]
    frame_src = ["'self'"]

    if app.config.get("ADSENSE_CLIENT_ID"):
        script_src.extend([
            "https://pagead2.googlesyndication.com",
            "https://googleads.g.doubleclick.net",
            "https://adservice.google.com",
            "https://ep1.adtrafficquality.google",
            "https://ep2.adtrafficquality.google",
        ])
        img_src.extend([
            "https://pagead2.googlesyndication.com",
            "https://googleads.g.doubleclick.net",
            "https://tpc.googlesyndication.com",
        ])
        connect_src.extend([
            "https://pagead2.googlesyndication.com",
            "https://googleads.g.doubleclick.net",
            "https://ep1.adtrafficquality.google",
        ])
        frame_src.extend([
            "https://googleads.g.doubleclick.net",
            "https://tpc.googlesyndication.com",
            "https://ep2.adtrafficquality.google",
        ])

    if app.config.get("GA_MEASUREMENT_ID"):
        script_src.append("https://www.googletagmanager.com")
        connect_src.extend([
            "https://www.google-analytics.com",
            "https://region1.google-analytics.com",
        ])

    directives = [
        "default-src 'self'",
        f"script-src {' '.join(script_src)}",
        f"style-src {' '.join(style_src)}",
        "font-src 'self' https://fonts.gstatic.com data:",
        f"img-src {' '.join(img_src)}",
        f"connect-src {' '.join(connect_src)}",
        f"frame-src {' '.join(frame_src)}",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
    ]
    return "; ".join(directives)


def create_app(test_config: dict | None = None):
    app = Flask(__name__)

    app.config.from_object("config.Config")
    if test_config:
        app.config.update(test_config)

    if app.config.get("IS_PRODUCTION") and app.config.get("SECRET_KEY") == "dev-secret-key-change-in-production":
        logger.warning("SECURITY WARNING: Default SECRET_KEY detected with IS_PRODUCTION=true!")

    # Respect X-Forwarded-* headers when deployed behind Nginx / Cloudflare / Render
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)

    from models import User

    @login_manager.user_loader
    def load_user(user_id):
        try:
            return db.session.get(User, int(user_id))
        except (TypeError, ValueError):
            return None

    @app.context_processor
    def inject_site_globals():
        site_url = app.config.get("SITE_URL") or request.url_root.rstrip("/")
        canonical_url = f"{site_url}{request.path}"
        return {
            "site_url": site_url,
            "site_name": app.config.get("SITE_NAME", "CS2 Case Tracker"),
            "contact_email": app.config.get("CONTACT_EMAIL", "krystian.puch01@gmail.com"),
            "canonical_url": canonical_url,
            "adsense_client_id": app.config.get("ADSENSE_CLIENT_ID", ""),
            "adsense_slot_top": app.config.get("ADSENSE_SLOT_TOP", ""),
            "adsense_slot_mid": app.config.get("ADSENSE_SLOT_MID", ""),
            "ga_measurement_id": app.config.get("GA_MEASUREMENT_ID", ""),
        }

    csp_policy = _build_csp_header(app)

    @app.after_request
    def set_security_and_cache_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy",
            "camera=(), microphone=(), geolocation=(), payment=()",
        )
        response.headers.setdefault("Content-Security-Policy", csp_policy)

        if request.is_secure or app.config.get("IS_PRODUCTION"):
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )

        if request.path.startswith("/static/"):
            response.headers.setdefault("Cache-Control", "public, max-age=604800")

        if request.path.startswith("/api/"):
            response.headers.setdefault("Access-Control-Allow-Origin", "*")
            response.headers.setdefault("Access-Control-Allow-Methods", "GET, OPTIONS")

        return response

    @app.errorhandler(404)
    def not_found_error(_error):
        return render_template("errors/404.html"), 404

    @app.errorhandler(429)
    def rate_limit_error(_error):
        return render_template("errors/429.html"), 429

    @app.errorhandler(500)
    def internal_error(_error):
        db.session.rollback()
        return render_template("errors/500.html"), 500

    from routes import main
    app.register_blueprint(main)

    return app
