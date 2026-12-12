import argparse
from datetime import datetime
import logging
import os
import random
from statistics import median
import sys
import time

import requests
from dotenv import load_dotenv

from __init__ import create_app, db
from models import PriceEntry
from prices_data import HEADERS, PRICE_HISTORY_URL, cases, get_or_create_case

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
logger = logging.getLogger(__name__)


def parse_steam_history_date(raw_date: str) -> datetime | None:
    """Parse Steam pricehistory timestamps like 'Nov 14 2013 01: +0' -> midnight UTC datetime."""
    if not raw_date or not isinstance(raw_date, str):
        return None
    # Format is typically "Mon DD YYYY HH: +0"
    date_part = raw_date.split(":")[0].strip()
    for fmt in ("%b %d %Y %H", "%b %d %Y"):
        try:
            dt = datetime.strptime(date_part, fmt)
            return dt.replace(hour=0, minute=0, second=0, microsecond=0)
        except ValueError:
            continue
    return None


def aggregate_daily_prices(
    raw_prices: list,
    fx_rate: float = 1.0,
    since_date: datetime | None = None,
) -> dict[datetime, float]:
    """Collapse Steam's hourly/daily entries into one median price per calendar day (00:00:00)."""
    buckets: dict[datetime, list[float]] = {}
    for entry in raw_prices:
        if not isinstance(entry, (list, tuple)) or len(entry) < 2:
            continue
        day_dt = parse_steam_history_date(entry[0])
        if day_dt is None:
            continue
        if since_date is not None and day_dt < since_date:
            continue
        try:
            price = float(entry[1]) * fx_rate
        except (TypeError, ValueError):
            continue
        if price <= 0:
            continue
        buckets.setdefault(day_dt, []).append(price)

    return {day: round(median(vals), 3) for day, vals in sorted(buckets.items())}


def is_pln_response(payload: dict) -> bool:
    suffix = str(payload.get("price_suffix") or "").lower()
    prefix = str(payload.get("price_prefix") or "").lower()
    return ("zł" in suffix) or ("zl" in suffix) or ("pln" in suffix) or ("pln" in prefix)


def fetch_case_history(
    market_code: str,
    steam_login_secure: str,
    session: requests.Session | None = None,
    max_retries: int = 3,
    base_backoff: float = 15.0,
    timeout: float = 20.0,
    sleep_fn=time.sleep,
) -> tuple[dict | None, str]:
    """Fetch full historical prices for a single case from Steam's free pricehistory endpoint."""
    client = session or requests.Session()
    url = PRICE_HISTORY_URL + market_code
    cookies = {"steamLoginSecure": steam_login_secure}

    for attempt in range(max_retries + 1):
        try:
            response = client.get(url, headers=HEADERS, cookies=cookies, timeout=timeout)
        except requests.RequestException as exc:
            logger.error("Błąd sieci dla %s (próba %d/%d): %s", market_code, attempt + 1, max_retries + 1, exc)
            if attempt < max_retries:
                sleep_fn(base_backoff * (attempt + 1))
                continue
            return None, "network_error"

        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After")
            try:
                wait_seconds = float(retry_after) if retry_after else base_backoff * (2**attempt)
            except ValueError:
                wait_seconds = base_backoff * (2**attempt)
            logger.warning("Steam 429 dla %s — czekam %.1fs.", market_code, wait_seconds)
            if attempt < max_retries:
                sleep_fn(wait_seconds)
                continue
            return None, "rate_limited"

        if response.status_code in (400, 401, 403):
            logger.error(
                "Steam odrzucił sesję (HTTP %s) dla %s — sprawdź ważność ciasteczka STEAM_LOGIN_SECURE.",
                response.status_code,
                market_code,
            )
            return None, "auth_error"

        if response.status_code >= 500:
            if attempt < max_retries:
                sleep_fn(base_backoff * (attempt + 1))
                continue
            return None, "http_error"

        if response.status_code != 200:
            return None, "http_error"

        try:
            payload = response.json()
        except ValueError:
            return None, "invalid_json"

        if not isinstance(payload, dict) or not payload.get("success") or not payload.get("prices"):
            return None, "empty_history"

        return payload, "ok"

    return None, "rate_limited"


def backfill_history_in_db(
    steam_login_secure: str,
    delay_seconds: float = 5.5,
    jitter_seconds: float = 1.5,
    since_date: datetime | None = None,
    fx_rate: float = 1.0,
    allow_non_pln: bool = False,
    dry_run: bool = False,
    max_consecutive_rate_limits: int = 3,
    max_retries: int = 3,
    base_backoff: float = 15.0,
    session: requests.Session | None = None,
    sleep_fn=time.sleep,
) -> dict:
    """Backfill missing daily price entries (00:00:00) for all configured cases."""
    stats = {
        "cases_processed": 0,
        "cases_failed": 0,
        "entries_added": 0,
        "entries_skipped": 0,
        "aborted_early": False,
        "currency_mismatch": False,
    }

    consecutive_rate_limits = 0
    own_session = session is None
    client = session or requests.Session()

    try:
        items = list(cases.items())
        for idx, (name, info) in enumerate(items):
            case = get_or_create_case(name, info)
            logger.info("(%d/%d) Pobieram historię: %s", idx + 1, len(items), name)

            payload, status = fetch_case_history(
                market_code=info["code"],
                steam_login_secure=steam_login_secure,
                session=client,
                max_retries=max_retries,
                base_backoff=base_backoff,
                sleep_fn=sleep_fn,
            )

            if status == "auth_error":
                stats["cases_failed"] += 1
                stats["aborted_early"] = True
                logger.error("Przerwano — ciasteczko STEAM_LOGIN_SECURE wygasło lub jest nieprawidłowe.")
                break

            if status != "ok" or payload is None:
                stats["cases_failed"] += 1
                if status == "rate_limited":
                    consecutive_rate_limits += 1
                    if consecutive_rate_limits >= max_consecutive_rate_limits:
                        stats["aborted_early"] = True
                        logger.error("Przerwano po %d kolejnych błędach 429.", consecutive_rate_limits)
                        break
                else:
                    consecutive_rate_limits = 0
                continue

            consecutive_rate_limits = 0

            if not is_pln_response(payload) and not allow_non_pln and fx_rate == 1.0:
                prefix = payload.get("price_prefix", "")
                suffix = payload.get("price_suffix", "")
                logger.error(
                    "Waluta konta Steam to '%s%s' (nie PLN!). Przerwano, żeby nie pomieszać walut w bazie. "
                    "Użyj --fx-rate <kurs> (np. --fx-rate 4.0 dla USD) lub --allow-non-pln.",
                    prefix,
                    suffix,
                )
                stats["currency_mismatch"] = True
                stats["aborted_early"] = True
                break

            daily_map = aggregate_daily_prices(
                payload["prices"],
                fx_rate=fx_rate,
                since_date=since_date,
            )

            # Calendar dates already present in DB for this case (regardless of hour, e.g. 00:00 vs 01:00)
            existing_rows = (
                db.session.query(PriceEntry.recorded_at)
                .filter(PriceEntry.case_id == case.id)
                .all()
            )
            existing_dates = {row[0].date() for row in existing_rows}

            new_entries = []
            for day_dt, price in daily_map.items():
                if day_dt.date() in existing_dates:
                    stats["entries_skipped"] += 1
                else:
                    new_entries.append(PriceEntry(case_id=case.id, recorded_at=day_dt, price=price))

            if new_entries and not dry_run:
                db.session.bulk_save_objects(new_entries)
                db.session.commit()
            elif dry_run:
                db.session.rollback()

            stats["cases_processed"] += 1
            stats["entries_added"] += len(new_entries)
            mode_tag = "[DRY-RUN] " if dry_run else ""
            logger.info(
                "%s%s: dopisano %d brakujących dni (pominięto istniejących: %d).",
                mode_tag,
                name,
                len(new_entries),
                len(daily_map) - len(new_entries),
            )

            if idx < len(items) - 1 and delay_seconds > 0:
                pause = delay_seconds + (random.uniform(0, jitter_seconds) if jitter_seconds > 0 else 0.0)
                sleep_fn(pause)
    finally:
        if own_session:
            client.close()

    logger.info(
        "Backfill zakończony. Skrzynki OK: %d, błędy: %d, dopisane dni: %d, pominięte: %d.",
        stats["cases_processed"],
        stats["cases_failed"],
        stats["entries_added"],
        stats["entries_skipped"],
    )
    return stats


def main() -> int:
    load_dotenv()

    parser = argparse.ArgumentParser(
        description="Jednorazowe uzupełnienie brakującej historii cen skrzynek CS2 (darmowy endpoint Steam)."
    )
    parser.add_argument(
        "--since",
        type=str,
        default=None,
        help="Opcjonalna data początkowa YYYY-MM-DD (domyślnie: cała dostępna historia, uzupełnia też nowe skrzynki).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=5.5,
        help="Opóźnienie w sekundach między zapytaniami (domyślnie: 5.5s).",
    )
    parser.add_argument(
        "--fx-rate",
        type=float,
        default=1.0,
        help="Przelicznik waluty na PLN, jeśli konto Steam nie jest w PLN (np. 4.0 dla USD).",
    )
    parser.add_argument(
        "--allow-non-pln",
        action="store_true",
        help="Zezwól na zapis bez przelicznika, nawet jeśli waluta konta Steam to nie PLN.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Tylko symulacja — sprawdza ile wpisów zostanie dodanych bez zapisu do bazy.",
    )
    args = parser.parse_args()

    cookie = os.environ.get("STEAM_LOGIN_SECURE", "").strip()
    if not cookie or cookie == "wklej-tutaj-swoje-ciasteczko":
        logger.error(
            "Brak zmiennej STEAM_LOGIN_SECURE w pliku .env!\n"
            "Dodaj do pliku .env linię:\n"
            "  STEAM_LOGIN_SECURE=wartosc_ciasteczka_z_przegladarki\n"
            "(Ciasteczko pobierzesz z DevTools -> Application -> Cookies -> https://steamcommunity.com)."
        )
        return 1

    since_dt = None
    if args.since:
        try:
            since_dt = datetime.strptime(args.since, "%Y-%m-%d")
        except ValueError:
            logger.error("Niepoprawny format --since (użyj YYYY-MM-DD).")
            return 1

    app = create_app()
    with app.app_context():
        db.create_all()
        stats = backfill_history_in_db(
            steam_login_secure=cookie,
            delay_seconds=args.delay,
            since_date=since_dt,
            fx_rate=args.fx_rate,
            allow_non_pln=args.allow_non_pln,
            dry_run=args.dry_run,
        )

    return 1 if stats["cases_processed"] == 0 and stats["cases_failed"] > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
