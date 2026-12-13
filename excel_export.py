"""Styled multi-sheet Excel (.xlsx) report generators for market and user portfolio data."""

from datetime import timedelta
import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from analytics import (
    all_time_extremes,
    get_cases_snapshot,
    latest_database_timestamp,
    market_index,
    monthly_seasonality,
    portfolio_analytics,
    risk_vs_return,
)
from models import Case, PriceEntry, db

HEADER_FILL = PatternFill(start_color="2A2818", end_color="2A2818", fill_type="solid")
HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="F4EFE0")
BODY_FONT = Font(name="Calibri", size=10)


def _style_sheet(ws, column_widths: list[int] | None = None) -> None:
    ws.freeze_panes = "A2"
    if ws.max_row >= 1 and ws.max_column >= 1:
        ws.auto_filter.ref = f"A1:{get_column_letter(ws.max_column)}{ws.max_row}"

    for cell in ws[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")

    if column_widths:
        for idx, width in enumerate(column_widths, start=1):
            ws.column_dimensions[get_column_letter(idx)].width = width


def build_market_excel(days: int = 365) -> bytes:
    """Build a 4-sheet Excel workbook with CS2 case KPIs, market index, seasonality, and price history."""
    wb = Workbook()

    # Sheet 1: Summary KPIs per case
    ws_summary = wb.active
    ws_summary.title = "Podsumowanie"
    ws_summary.append([
        "Skrzynka",
        "Kod Steam",
        "Ostatnia cena (PLN)",
        "Zmiana dzienna (%)",
        f"Zwrot {days}d (%)",
        "Zmienność roczna (%)",
        "Sharpe Ratio",
        "Max Drawdown (%)",
        "ATH (PLN)",
        "ATL (PLN)",
        "Ostatnia aktualizacja",
    ])

    snapshot = {item["name"]: item for item in get_cases_snapshot()}
    rr_map = {item["case_name"]: item for item in risk_vs_return(days=days)}
    ext_map = {item["case_name"]: item for item in all_time_extremes()}

    for name in sorted(snapshot.keys()):
        snap = snapshot[name]
        rr = rr_map.get(name, {})
        ext = ext_map.get(name, {})
        ws_summary.append([
            name,
            snap["code"],
            snap["latest_price"],
            snap["percent_change"],
            rr.get("return_pct"),
            rr.get("volatility_pct"),
            rr.get("sharpe_ratio"),
            rr.get("max_drawdown_pct"),
            ext.get("ath"),
            ext.get("atl"),
            snap["last_updated"],
        ])
    _style_sheet(ws_summary, [30, 32, 18, 18, 16, 20, 14, 18, 14, 14, 20])

    # Sheet 2: Market Index + MA7 / MA30
    ws_index = wb.create_sheet("Indeks_Rynku")
    ws_index.append(["Data", "Indeks rynku (baza=100)", "MA7", "MA30"])
    for row in market_index(days=days):
        ws_index.append([row["date"], row["index"], row["ma7"], row["ma30"]])
    _style_sheet(ws_index, [14, 24, 14, 14])

    # Sheet 3: Monthly Seasonality
    ws_seas = wb.create_sheet("Sezonowosc")
    ws_seas.append(["Nr miesiąca", "Miesiąc", "Średni zwrot (%)", "Mediana (%)", "Win-rate (%)", "Liczba lat"])
    for row in monthly_seasonality():
        ws_seas.append([
            row["month_num"],
            row["month"],
            row["avg_return_pct"],
            row["median_return_pct"],
            row["win_rate_pct"],
            row["observations"],
        ])
    _style_sheet(ws_seas, [14, 12, 18, 14, 14, 14])

    # Sheet 4: Daily Price History for selected window (fast to open in Excel & ready for Pivot Tables)
    ws_hist = wb.create_sheet("Historia_Cen")
    ws_hist.append(["Skrzynka", "Kod Steam", "Data", "Cena (PLN)"])

    anchor = latest_database_timestamp()
    query = (
        db.session.query(Case.name, Case.market_code, PriceEntry.recorded_at, PriceEntry.price)
        .join(PriceEntry, PriceEntry.case_id == Case.id)
        .order_by(Case.name, PriceEntry.recorded_at)
    )
    if anchor is not None and days is not None:
        cutoff = anchor - timedelta(days=days)
        query = query.filter(PriceEntry.recorded_at >= cutoff)

    for name, code, dt, price in query.all():
        ws_hist.append([name, code, dt.strftime("%Y-%m-%d"), float(price)])
    _style_sheet(ws_hist, [30, 32, 14, 14])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_portfolio_excel(user_cases: list, days: int = 180) -> bytes:
    """Build a 2-sheet Excel workbook for a user's personal CS2 case portfolio."""
    stats = portfolio_analytics(user_cases, days=days)
    wb = Workbook()

    ws_pos = wb.active
    ws_pos.title = "Pozycje_Portfela"
    ws_pos.append([
        "Skrzynka",
        "Ilość",
        "Cena jedn. (PLN)",
        "Wartość brutto (PLN)",
        "Wartość netto Steam (PLN)",
        "Udział (%)",
        f"Zwrot {days}d (%)",
        f"Zysk/Strata {days}d (PLN)",
        "Wkład w portfel (pp)",
        "Zmienność roczna (%)",
        "Max Drawdown (%)",
        "ATH (PLN)",
        "Od ATH (%)",
    ])
    for pos in stats["positions"]:
        ws_pos.append([
            pos["name"],
            pos["quantity"],
            pos["latest_price"],
            pos["current_value"],
            pos["net_value"],
            pos["share_pct"],
            pos["period_return_pct"],
            pos["pnl_pln"],
            pos["contribution_pct"],
            pos["volatility_pct"],
            pos["max_drawdown_pct"],
            pos["ath"],
            pos["pct_from_ath"],
        ])
    _style_sheet(ws_pos, [28, 10, 16, 20, 24, 12, 16, 22, 20, 20, 18, 14, 14])

    ws_hist = wb.create_sheet("Historia_Wyceny")
    ws_hist.append(["Data", "Wartość brutto (PLN)", "Wartość netto (PLN)", "Indeks portfela (100)", "Indeks rynku CS2 (100)"])
    for row in stats["history"]:
        ws_hist.append([row["date"], row["gross"], row["net"], row["portfolio_index"], row["market_index"]])
    _style_sheet(ws_hist, [14, 22, 22, 22, 24])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
