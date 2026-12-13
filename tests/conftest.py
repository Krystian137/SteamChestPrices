from datetime import datetime, timedelta
import math

import pytest

from __init__ import create_app, db
from models import Case, PriceEntry
from routes import clear_analytics_cache


@pytest.fixture
def app():
    clear_analytics_cache()
    test_app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "SECRET_KEY": "test-secret-key",
            "WTF_CSRF_ENABLED": False,
            "RATELIMIT_ENABLED": False,
            "SITE_URL": "https://cs2.example.com",
        }
    )
    with test_app.app_context():
        db.create_all()
        yield test_app
        db.session.remove()
        db.drop_all()
        clear_analytics_cache()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def seeded_db(app):
    """Seed 3 cases across 65 days (spanning 3 calendar months) with a clear anomaly spike."""
    with app.app_context():
        c1 = Case(name="Gamma Case", market_code="Gamma%20Case", image_url="https://example.com/gamma.png")
        c2 = Case(name="Recoil Case", market_code="Recoil%20Case", image_url="https://example.com/recoil.png")
        c3 = Case(name="CS:GO Weapon Case", market_code="CS%3AGO%20Weapon%20Case", image_url="https://example.com/csgo.png")
        db.session.add_all([c1, c2, c3])
        db.session.flush()

        start = datetime(2026, 4, 1, 0, 0, 0)
        entries = []
        for day in range(65):
            dt = start + timedelta(days=day)

            # Upward trend with mild oscillation + big spike on day 50 for Z-score anomaly detection
            gamma_price = 10.0 + day * 0.12 + math.sin(day / 4.0) * 0.15
            if day == 50:
                gamma_price *= 1.45

            # Downward trend
            recoil_price = max(1.0, 5.0 - day * 0.03 + math.cos(day / 5.0) * 0.08)

            # High-priced volatile case
            csgo_price = 500.0 + day * 2.5 + math.sin(day / 3.0) * 18.0

            entries.append(PriceEntry(case_id=c1.id, recorded_at=dt, price=round(gamma_price, 3)))
            entries.append(PriceEntry(case_id=c2.id, recorded_at=dt, price=round(recoil_price, 3)))
            entries.append(PriceEntry(case_id=c3.id, recorded_at=dt, price=round(csgo_price, 3)))

        db.session.add_all(entries)
        db.session.commit()
        yield app
