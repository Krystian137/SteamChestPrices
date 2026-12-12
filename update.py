import argparse
import sys

from __init__ import create_app, db
from prices_data import update_prices_in_db


def main() -> int:
    parser = argparse.ArgumentParser(description="Daily Steam Market CS2 case price updater.")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-fetch and overwrite prices even if already recorded today (UTC).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=5.0,
        help="Base delay in seconds between Steam API requests (default: 5.0).",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=3,
        help="Maximum retries on HTTP 429 / 5xx responses (default: 3).",
    )
    args = parser.parse_args()

    app = create_app()
    with app.app_context():
        db.create_all()
        stats = update_prices_in_db(
            delay_seconds=args.delay,
            skip_updated_today=not args.force,
            max_retries=args.max_retries,
        )

    if stats["updated"] == 0 and stats["skipped"] == 0 and stats["failed"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
