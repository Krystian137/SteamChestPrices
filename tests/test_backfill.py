from datetime import datetime
from unittest.mock import MagicMock

import backfill_history
from models import Case, PriceEntry, db


class FakeResponse:
    def __init__(self, status_code=200, payload=None, headers=None):
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {}

    def json(self):
        return self._payload


def test_parse_and_aggregate_daily_median():
    raw = [
        ["Jul 14 2026 01: +0", 17.0, "10"],
        ["Jul 14 2026 12: +0", 18.0, "20"],
        ["Jul 14 2026 23: +0", 30.0, "1"],  # outlier smoothed by median -> 18.0
        ["Jul 15 2026 01: +0", 17.5, "15"],
        ["invalid", 5.0, "1"],
    ]
    daily = backfill_history.aggregate_daily_prices(raw)
    assert daily[datetime(2026, 7, 14, 0, 0, 0)] == 18.0
    assert daily[datetime(2026, 7, 15, 0, 0, 0)] == 17.5
    assert len(daily) == 2


def test_backfill_deduplicates_existing_dates_and_protects_currency(app, monkeypatch):
    monkeypatch.setattr(
        backfill_history,
        "cases",
        {"Gamma Case": {"code": "Gamma%20Case", "image": ""}},
    )

    with app.app_context():
        case = Case(name="Gamma Case", market_code="Gamma%20Case")
        db.session.add(case)
        db.session.flush()
        # Existing entry on Jul 13 at 01:00 must NOT be duplicated by Jul 13 at 00:00
        db.session.add(PriceEntry(case_id=case.id, recorded_at=datetime(2026, 7, 13, 1, 0, 0), price=17.4))
        db.session.commit()

        # 1) Non-PLN response without fx_rate aborts safely
        usd_session = MagicMock()
        usd_session.get.return_value = FakeResponse(
            200,
            {
                "success": True,
                "price_prefix": "$",
                "price_suffix": "",
                "prices": [["Jul 14 2026 01: +0", 4.5, "10"]],
            },
        )
        usd_stats = backfill_history.backfill_history_in_db(
            steam_login_secure="fake-cookie",
            delay_seconds=0,
            session=usd_session,
            sleep_fn=lambda _: None,
        )
        assert usd_stats["currency_mismatch"] is True
        assert usd_stats["entries_added"] == 0

        # 2) Valid PLN response adds only missing days (skips Jul 13)
        pln_session = MagicMock()
        pln_session.get.return_value = FakeResponse(
            200,
            {
                "success": True,
                "price_prefix": "",
                "price_suffix": "zł",
                "prices": [
                    ["Jul 13 2026 01: +0", 17.4, "10"],
                    ["Jul 14 2026 01: +0", 17.8, "12"],
                    ["Jul 15 2026 01: +0", 18.1, "15"],
                ],
            },
        )

        # Dry-run leaves DB untouched
        dry_stats = backfill_history.backfill_history_in_db(
            steam_login_secure="fake-cookie",
            delay_seconds=0,
            dry_run=True,
            session=pln_session,
            sleep_fn=lambda _: None,
        )
        assert dry_stats["entries_added"] == 2
        assert dry_stats["entries_skipped"] == 1
        assert PriceEntry.query.count() == 1

        # Real run persists the 2 missing days
        real_stats = backfill_history.backfill_history_in_db(
            steam_login_secure="fake-cookie",
            delay_seconds=0,
            dry_run=False,
            session=pln_session,
            sleep_fn=lambda _: None,
        )
        assert real_stats["entries_added"] == 2
        assert real_stats["entries_skipped"] == 1
        assert PriceEntry.query.count() == 3
