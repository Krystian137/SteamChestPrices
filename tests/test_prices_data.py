from datetime import datetime
from unittest.mock import MagicMock

import pytest
import requests

import prices_data
from models import Case, PriceEntry, db


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text="", headers=None):
        self.status_code = status_code
        self._payload = payload
        self.text = text
        self.headers = headers or {}

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("17,40zł", 17.4),
        ("17,40 zł", 17.4),
        ("1\xa0234,56zł", 1234.56),
        ("1 234,56 zł", 1234.56),
        ("1,234.56", 1234.56),
        ("0,96zł", 0.96),
        ("", None),
        (None, None),
        ("brak", None),
        ("-5,00zł", None),
        ("0,00zł", None),
    ],
)
def test_parse_steam_price(raw, expected):
    assert prices_data.parse_steam_price(raw) == expected


def test_fetch_case_price_success_and_median_fallback():
    session = MagicMock()
    session.get.return_value = FakeResponse(200, {"success": True, "lowest_price": "19,50zł"})
    price, status = prices_data.fetch_case_price("Gamma%20Case", session=session, sleep_fn=lambda _: None)
    assert status == "ok"
    assert price == 19.5

    # Falls back to median_price when lowest_price is absent
    session.get.return_value = FakeResponse(200, {"success": True, "median_price": "21,10 zł"})
    price, status = prices_data.fetch_case_price("Gamma%20Case", session=session, sleep_fn=lambda _: None)
    assert status == "ok"
    assert price == 21.1


def test_fetch_case_price_retries_on_429_and_respects_retry_after():
    slept = []
    session = MagicMock()
    session.get.side_effect = [
        FakeResponse(429, headers={"Retry-After": "12"}),
        FakeResponse(200, {"success": True, "lowest_price": "15,25zł"}),
    ]

    price, status = prices_data.fetch_case_price(
        "Gamma%20Case",
        session=session,
        max_retries=2,
        sleep_fn=slept.append,
    )
    assert status == "ok"
    assert price == 15.25
    assert slept == [12.0]


def test_fetch_case_price_persistent_429_returns_rate_limited():
    session = MagicMock()
    session.get.return_value = FakeResponse(429)
    price, status = prices_data.fetch_case_price(
        "Gamma%20Case",
        session=session,
        max_retries=1,
        base_backoff=1.0,
        sleep_fn=lambda _: None,
    )
    assert price is None
    assert status == "rate_limited"


def test_fetch_case_price_network_error():
    session = MagicMock()
    session.get.side_effect = requests.ConnectionError("offline")
    price, status = prices_data.fetch_case_price(
        "Gamma%20Case",
        session=session,
        max_retries=1,
        base_backoff=0.1,
        sleep_fn=lambda _: None,
    )
    assert price is None
    assert status == "network_error"


def test_update_prices_in_db_idempotent_and_force(app, monkeypatch):
    sample_cases = {
        "Case A": {"code": "Case%20A", "image": "https://example.com/a.png"},
        "Case B": {"code": "Case%20B", "image": "https://example.com/b.png"},
    }
    monkeypatch.setattr(prices_data, "cases", sample_cases)

    session = MagicMock()
    session.get.side_effect = [
        FakeResponse(200, {"success": True, "lowest_price": "10,00zł"}),
        FakeResponse(200, {"success": True, "lowest_price": "20,00zł"}),
    ]

    day = datetime(2026, 8, 1, 14, 30, 0)
    with app.app_context():
        stats1 = prices_data.update_prices_in_db(
            delay_seconds=0,
            jitter_seconds=0,
            target_date=day,
            session=session,
            sleep_fn=lambda _: None,
        )
        assert stats1["updated"] == 2
        assert stats1["skipped"] == 0
        assert Case.query.count() == 2
        assert PriceEntry.query.count() == 2

        # Second run on the same day should skip all cases without making HTTP calls
        session.get.reset_mock()
        stats2 = prices_data.update_prices_in_db(
            delay_seconds=0,
            jitter_seconds=0,
            target_date=day,
            session=session,
            sleep_fn=lambda _: None,
        )
        assert stats2["updated"] == 0
        assert stats2["skipped"] == 2
        assert session.get.call_count == 0

        # Forced run overwrites prices cleanly
        session.get.side_effect = [
            FakeResponse(200, {"success": True, "lowest_price": "11,50zł"}),
            FakeResponse(200, {"success": True, "lowest_price": "22,50zł"}),
        ]
        stats3 = prices_data.update_prices_in_db(
            delay_seconds=0,
            jitter_seconds=0,
            skip_updated_today=False,
            target_date=day,
            session=session,
            sleep_fn=lambda _: None,
        )
        assert stats3["updated"] == 2
        assert PriceEntry.query.count() == 2
        case_a = Case.query.filter_by(market_code="Case%20A").first()
        assert float(case_a.prices[0].price) == 11.5


def test_update_prices_in_db_aborts_early_on_sustained_429_and_keeps_progress(app, monkeypatch):
    sample_cases = {
        "Case 1": {"code": "Case%201", "image": ""},
        "Case 2": {"code": "Case%202", "image": ""},
        "Case 3": {"code": "Case%203", "image": ""},
        "Case 4": {"code": "Case%204", "image": ""},
    }
    monkeypatch.setattr(prices_data, "cases", sample_cases)

    session = MagicMock()
    session.get.side_effect = [
        FakeResponse(200, {"success": True, "lowest_price": "5,00zł"}),
        FakeResponse(429),
        FakeResponse(429),
    ]

    with app.app_context():
        stats = prices_data.update_prices_in_db(
            delay_seconds=0,
            jitter_seconds=0,
            max_consecutive_rate_limits=2,
            max_retries=0,
            target_date=datetime(2026, 8, 2),
            session=session,
            sleep_fn=lambda _: None,
        )
        assert stats["updated"] == 1
        assert stats["rate_limited"] == 2
        assert stats["aborted_early"] is True
        # First case stayed committed in DB despite later rate limits
        assert PriceEntry.query.count() == 1
