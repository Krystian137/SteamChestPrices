from dataclasses import dataclass
from datetime import datetime, timedelta
import urllib.parse

import numpy as np
import pandas as pd
from sqlalchemy import func

from models import Case, PriceEntry, db

STEAM_NET_MULTIPLIER = 0.95 * 0.90  # 5% Steam fee + 10% CS2 fee

POLISH_MONTHS = {
    1: "Sty",
    2: "Lut",
    3: "Mar",
    4: "Kwi",
    5: "Maj",
    6: "Cze",
    7: "Lip",
    8: "Sie",
    9: "Wrz",
    10: "Paź",
    11: "Lis",
    12: "Gru",
}


@dataclass
class MoverResult:
    case_name: str
    market_code: str
    image_url: str
    start_price: float
    end_price: float
    change_pct: float


def find_case_by_code(case_code: str) -> Case | None:
    """Resolve a Case by exact market_code, percent-encoded market_code, or display name."""
    if not case_code:
        return None

    case = Case.query.filter_by(market_code=case_code).first()
    if case is not None:
        return case

    encoded = urllib.parse.quote(case_code, safe="")
    case = Case.query.filter_by(market_code=encoded).first()
    if case is not None:
        return case

    decoded = urllib.parse.unquote(case_code)
    return Case.query.filter_by(name=decoded).first()


def latest_database_timestamp() -> datetime | None:
    return db.session.query(func.max(PriceEntry.recorded_at)).scalar()


def get_cases_snapshot() -> list[dict]:
    """Return every case with its latest price and daily % change using a SQL window function."""
    ranked = (
        db.session.query(
            PriceEntry.case_id.label("case_id"),
            PriceEntry.price.label("price"),
            PriceEntry.recorded_at.label("recorded_at"),
            func.row_number()
            .over(partition_by=PriceEntry.case_id, order_by=PriceEntry.recorded_at.desc())
            .label("rn"),
        )
        .subquery()
    )

    latest_rows = db.session.query(ranked).filter(ranked.c.rn <= 2).all()
    by_case: dict[int, list] = {}
    for row in latest_rows:
        by_case.setdefault(row.case_id, []).append(row)

    result = []
    for case in Case.query.order_by(Case.name).all():
        entries = sorted(by_case.get(case.id, []), key=lambda r: r.rn)
        latest_price = float(entries[0].price) if entries else None
        prev_price = float(entries[1].price) if len(entries) >= 2 else None
        last_updated = entries[0].recorded_at.strftime("%Y-%m-%d") if entries else None

        if latest_price is not None and prev_price and prev_price > 0:
            percent_change = round(((latest_price - prev_price) / prev_price) * 100, 2)
        else:
            percent_change = 0.0

        result.append(
            {
                "id": case.id,
                "name": case.name,
                "code": case.market_code,
                "image": case.image_url or "",
                "latest_price": round(latest_price, 2) if latest_price is not None else None,
                "latest_price_str": f"{latest_price:.2f} zł" if latest_price is not None else "Brak danych",
                "previous_price": round(prev_price, 2) if prev_price is not None else None,
                "percent_change": percent_change,
                "last_updated": last_updated,
            }
        )

    return result


def _price_dataframe(days: int | None = None, case_id: int | None = None) -> pd.DataFrame:
    query = (
        db.session.query(
            Case.id.label("case_id"),
            Case.name.label("case_name"),
            Case.market_code.label("market_code"),
            Case.image_url.label("image_url"),
            PriceEntry.recorded_at,
            PriceEntry.price,
        )
        .join(PriceEntry, PriceEntry.case_id == Case.id)
    )

    if case_id is not None:
        query = query.filter(Case.id == case_id)

    if days is not None:
        anchor = latest_database_timestamp()
        if anchor is None:
            return pd.DataFrame(columns=["case_id", "case_name", "market_code", "image_url", "recorded_at", "price"])
        cutoff = anchor - timedelta(days=days)
        query = query.filter(PriceEntry.recorded_at >= cutoff)

    df = pd.read_sql(query.statement, db.engine)
    if df.empty:
        return df

    df["recorded_at"] = pd.to_datetime(df["recorded_at"])
    df["price"] = df["price"].astype(float)
    return df


def _daily_pivot(df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate raw price entries into a daily (date x case_name) price matrix."""
    if df.empty:
        return pd.DataFrame()

    daily = df.sort_values("recorded_at").copy()
    daily["date"] = daily["recorded_at"].dt.normalize()
    daily = daily.groupby(["date", "case_name"], as_index=False)["price"].last()
    return daily.pivot(index="date", columns="case_name", values="price").sort_index()


def _max_drawdown_pct(series: pd.Series) -> float:
    clean = series.dropna()
    if len(clean) < 2:
        return 0.0
    running_max = clean.cummax()
    drawdown = (clean - running_max) / running_max
    return round(float(drawdown.min() * 100), 2)


def top_movers(days: int = 365, limit: int = 5, direction: str = "gainers") -> list[MoverResult]:
    df = _price_dataframe(days=days)
    if df.empty:
        return []

    df = df.sort_values("recorded_at")
    results = []
    for case_name, group in df.groupby("case_name"):
        if len(group) < 2:
            continue
        start_price = float(group.iloc[0]["price"])
        end_price = float(group.iloc[-1]["price"])
        if start_price <= 0:
            continue
        change_pct = (end_price - start_price) / start_price * 100

        results.append(
            MoverResult(
                case_name=str(case_name),
                market_code=str(group.iloc[0]["market_code"]),
                image_url=str(group.iloc[0]["image_url"] or ""),
                start_price=round(start_price, 2),
                end_price=round(end_price, 2),
                change_pct=round(change_pct, 2),
            )
        )

    reverse = direction == "gainers"
    results.sort(key=lambda r: r.change_pct, reverse=reverse)
    return results[:limit]


def most_volatile(days: int = 365, limit: int = 5) -> list[dict]:
    df = _price_dataframe(days=days)
    if df.empty:
        return []

    stats = df.groupby("case_name")["price"].agg(["mean", "std"]).dropna()
    stats = stats[stats["mean"] > 0]
    stats["volatility_pct"] = (stats["std"] / stats["mean"] * 100).round(2)
    stats = stats.sort_values("volatility_pct", ascending=False).head(limit)

    return [
        {
            "case_name": str(name),
            "volatility_pct": float(row["volatility_pct"]),
            "avg_price": round(float(row["mean"]), 2),
        }
        for name, row in stats.iterrows()
    ]


def all_time_extremes() -> list[dict]:
    subq = (
        db.session.query(
            Case.name.label("case_name"),
            Case.market_code.label("market_code"),
            func.max(PriceEntry.price).label("ath"),
            func.min(PriceEntry.price).label("atl"),
        )
        .join(PriceEntry, PriceEntry.case_id == Case.id)
        .group_by(Case.id, Case.name, Case.market_code)
        .order_by(Case.name)
        .subquery()
    )
    rows = db.session.query(subq).all()
    return [
        {
            "case_name": r.case_name,
            "market_code": r.market_code,
            "ath": round(float(r.ath), 2),
            "atl": round(float(r.atl), 2),
        }
        for r in rows
    ]


def market_index(days: int = 365) -> list[dict]:
    df = _price_dataframe(days=days)
    if df.empty:
        return []

    pivot = _daily_pivot(df)
    if pivot.empty:
        return []

    # Equal-weighted daily return index avoids bias when new cases enter the dataset mid-period
    daily_returns = pivot.pct_change(fill_method=None)
    mean_daily_ret = daily_returns.mean(axis=1).fillna(0.0)
    index_values = (1.0 + mean_daily_ret).cumprod() * 100.0
    ma7 = index_values.rolling(window=7, min_periods=1).mean()
    ma30 = index_values.rolling(window=30, min_periods=1).mean()

    return [
        {
            "date": date.strftime("%Y-%m-%d"),
            "index": round(float(idx_val), 2),
            "ma7": round(float(m7), 2),
            "ma30": round(float(m30), 2),
        }
        for date, idx_val, m7, m30 in zip(index_values.index, index_values, ma7, ma30)
    ]


def risk_vs_return(days: int = 365) -> list[dict]:
    """Compute Risk (annualized daily return volatility) vs Total Return for each case."""
    df = _price_dataframe(days=days)
    if df.empty:
        return []

    pivot = _daily_pivot(df)
    code_map = df.drop_duplicates("case_name").set_index("case_name")["market_code"].to_dict()

    results = []
    for case_name in pivot.columns:
        series = pivot[case_name].dropna()
        if len(series) < 5:
            continue
        start_price = float(series.iloc[0])
        end_price = float(series.iloc[-1])
        if start_price <= 0:
            continue

        daily_ret = series.pct_change().dropna()
        if len(daily_ret) < 2:
            continue

        total_return_pct = (end_price - start_price) / start_price * 100.0
        vol_daily = float(daily_ret.std())
        ann_vol_pct = vol_daily * np.sqrt(365) * 100.0
        sharpe_like = (
            float(daily_ret.mean()) / vol_daily * np.sqrt(365)
            if vol_daily > 0
            else 0.0
        )

        results.append(
            {
                "case_name": str(case_name),
                "market_code": str(code_map.get(case_name, "")),
                "return_pct": round(float(total_return_pct), 2),
                "volatility_pct": round(float(ann_vol_pct), 2),
                "sharpe_ratio": round(float(sharpe_like), 2),
                "max_drawdown_pct": _max_drawdown_pct(series),
                "latest_price": round(end_price, 2),
            }
        )

    results.sort(key=lambda item: item["return_pct"], reverse=True)
    return results


def correlation_matrix(days: int = 365, top_n: int = 10) -> dict:
    """Compute Pearson correlation matrix of daily returns for top_n cases by latest price."""
    df = _price_dataframe(days=days)
    if df.empty:
        return {"labels": [], "matrix": []}

    pivot = _daily_pivot(df)
    # Keep cases with at least 15 observations in the window
    counts = pivot.notna().sum()
    valid_cols = counts[counts >= 15].index.tolist()
    if len(valid_cols) < 2:
        valid_cols = counts[counts >= 3].index.tolist()
    if len(valid_cols) < 2:
        return {"labels": [], "matrix": []}

    pivot = pivot[valid_cols]
    # Rank by latest available price so flagship + popular cases are featured consistently
    latest_prices = pivot.ffill().iloc[-1].sort_values(ascending=False)
    selected = latest_prices.head(top_n).index.tolist()

    returns = pivot[selected].ffill().pct_change().dropna(how="all")
    corr = returns.corr().fillna(0.0)

    labels = [str(col) for col in corr.columns]
    matrix = [[round(float(val), 2) for val in row] for row in corr.values]
    return {"labels": labels, "matrix": matrix}


def daily_returns_distribution(days: int = 365, bins: int = 20) -> dict:
    """Compute histogram and summary statistics of daily market index returns."""
    df = _price_dataframe(days=days)
    if df.empty:
        return {"bins": [], "counts": [], "stats": {}}

    pivot = _daily_pivot(df)
    daily_returns = pivot.pct_change(fill_method=None).mean(axis=1).dropna() * 100.0
    if len(daily_returns) < 2:
        return {"bins": [], "counts": [], "stats": {}}

    clipped = daily_returns.clip(lower=-15.0, upper=15.0)
    counts, edges = np.histogram(clipped, bins=bins)
    labels = [f"{edges[i]:.1f}%..{edges[i + 1]:.1f}%" for i in range(len(counts))]

    return {
        "bins": labels,
        "counts": [int(c) for c in counts],
        "stats": {
            "mean_pct": round(float(daily_returns.mean()), 3),
            "median_pct": round(float(daily_returns.median()), 3),
            "std_pct": round(float(daily_returns.std()), 3),
            "positive_days_pct": round(float((daily_returns > 0).mean() * 100), 1),
            "sample_days": int(len(daily_returns)),
        },
    }


def monthly_seasonality() -> list[dict]:
    """Compute average monthly return (%) and win rate across all available history."""
    df = _price_dataframe(days=None)
    if df.empty:
        return []

    pivot = _daily_pivot(df)
    daily_ret = pivot.pct_change(fill_method=None).mean(axis=1).dropna()
    if daily_ret.empty:
        return []

    # Compound daily equal-weighted index to monthly returns
    index_series = (1.0 + daily_ret).cumprod()
    monthly_close = index_series.resample("ME").last().dropna()
    monthly_ret = monthly_close.pct_change().dropna() * 100.0
    if monthly_ret.empty:
        return []

    monthly_df = pd.DataFrame({"ret": monthly_ret, "month": monthly_ret.index.month})
    grouped = monthly_df.groupby("month")["ret"]

    results = []
    for month_num in range(1, 13):
        if month_num not in grouped.groups:
            continue
        series = grouped.get_group(month_num)
        results.append(
            {
                "month_num": month_num,
                "month": POLISH_MONTHS[month_num],
                "avg_return_pct": round(float(series.mean()), 2),
                "median_return_pct": round(float(series.median()), 2),
                "win_rate_pct": round(float((series > 0).mean() * 100), 1),
                "observations": int(len(series)),
            }
        )

    return results


def case_technical_analysis(
    market_code: str,
    days: int | None = None,
    z_threshold: float = 2.5,
) -> dict | None:
    """Compute time-series indicators (MA7, MA30, Max Drawdown, Z-score anomalies) for one case."""
    case = find_case_by_code(market_code)
    if case is None:
        return None

    df = _price_dataframe(days=None, case_id=case.id)
    if df.empty:
        return {
            "case_name": case.name,
            "market_code": case.market_code,
            "series": [],
            "anomalies": [],
            "summary": None,
        }

    daily = (
        df.sort_values("recorded_at")
        .assign(date=lambda frame: frame["recorded_at"].dt.normalize())
        .groupby("date", as_index=False)["price"]
        .last()
        .sort_values("date")
        .reset_index(drop=True)
    )

    daily["ma7"] = daily["price"].rolling(window=7, min_periods=1).mean()
    daily["ma30"] = daily["price"].rolling(window=30, min_periods=1).mean()
    daily["pct_change"] = daily["price"].pct_change() * 100.0

    # Rolling 30-day Z-score on daily % returns for anomaly detection
    rolling_mean = daily["pct_change"].rolling(window=30, min_periods=5).mean()
    rolling_std = daily["pct_change"].rolling(window=30, min_periods=5).std()
    daily["z_score"] = (daily["pct_change"] - rolling_mean) / rolling_std.replace(0, np.nan)

    full_ath = round(float(daily["price"].max()), 2)
    full_atl = round(float(daily["price"].min()), 2)

    if days is not None:
        cutoff = daily["date"].max() - timedelta(days=days)
        window = daily[daily["date"] >= cutoff].copy()
        if window.empty:
            window = daily.tail(1).copy()
    else:
        window = daily

    anomalies_df = window[window["z_score"].abs() >= z_threshold].dropna(subset=["z_score"])
    anomalies = [
        {
            "date": row["date"].strftime("%Y-%m-%d"),
            "price": round(float(row["price"]), 2),
            "change_pct": round(float(row["pct_change"]), 2),
            "z_score": round(float(row["z_score"]), 2),
        }
        for _, row in anomalies_df.tail(25).iterrows()
    ]

    start_price = float(window.iloc[0]["price"])
    end_price = float(window.iloc[-1]["price"])
    period_return_pct = (
        round((end_price - start_price) / start_price * 100.0, 2)
        if start_price > 0
        else 0.0
    )

    returns_window = window["pct_change"].dropna() / 100.0
    ann_volatility_pct = (
        round(float(returns_window.std() * np.sqrt(365) * 100.0), 2)
        if len(returns_window) >= 2
        else 0.0
    )

    series = [
        {
            "date": row["date"].strftime("%Y-%m-%d"),
            "price": round(float(row["price"]), 2),
            "ma7": round(float(row["ma7"]), 2),
            "ma30": round(float(row["ma30"]), 2),
            "change_pct": round(float(row["pct_change"]), 2) if pd.notna(row["pct_change"]) else None,
            "is_anomaly": bool(pd.notna(row["z_score"]) and abs(float(row["z_score"])) >= z_threshold),
        }
        for _, row in window.iterrows()
    ]

    return {
        "case_name": case.name,
        "market_code": case.market_code,
        "series": series,
        "anomalies": list(reversed(anomalies)),
        "summary": {
            "latest_price": round(end_price, 2),
            "period_return_pct": period_return_pct,
            "ath": full_ath,
            "atl": full_atl,
            "period_high": round(float(window["price"].max()), 2),
            "period_low": round(float(window["price"].min()), 2),
            "avg_price": round(float(window["price"].mean()), 2),
            "median_price": round(float(window["price"].median()), 2),
            "max_drawdown_pct": _max_drawdown_pct(window["price"]),
            "volatility_pct": ann_volatility_pct,
            "anomaly_count": int(len(anomalies_df)),
        },
    }


def portfolio_analytics(user_cases: list, days: int = 180) -> dict:
    """Compute historical valuation, benchmark comparison, risk metrics, per-position P&L,
    concentration (HHI), and owned-case correlation matrix for a user's portfolio."""
    empty = {
        "history": [],
        "allocation": [],
        "positions": [],
        "correlation": {"labels": [], "matrix": [], "avg_correlation": None},
        "metrics": None,
    }
    if not user_cases:
        return empty

    qty_by_code: dict[str, int] = {}
    for uc in user_cases:
        if uc.quantity and uc.quantity > 0:
            qty_by_code[uc.case_code] = qty_by_code.get(uc.case_code, 0) + int(uc.quantity)

    if not qty_by_code:
        return empty

    case_rows = Case.query.filter(Case.market_code.in_(list(qty_by_code.keys()))).all()
    if not case_rows:
        return empty

    case_ids = [c.id for c in case_rows]
    case_by_name = {c.name: c for c in case_rows}
    qty_by_name = {c.name: qty_by_code[c.market_code] for c in case_rows}

    anchor = latest_database_timestamp()
    if anchor is None:
        return empty

    cutoff = anchor - timedelta(days=days)
    query = (
        db.session.query(
            Case.name.label("case_name"),
            PriceEntry.recorded_at,
            PriceEntry.price,
        )
        .join(PriceEntry, PriceEntry.case_id == Case.id)
        .filter(Case.id.in_(case_ids), PriceEntry.recorded_at >= cutoff)
    )
    df = pd.read_sql(query.statement, db.engine)
    if df.empty:
        return empty

    df["recorded_at"] = pd.to_datetime(df["recorded_at"])
    df["price"] = df["price"].astype(float)
    raw_pivot = _daily_pivot(df)
    pivot = raw_pivot.ffill().bfill()
    if pivot.empty:
        return empty

    # All-time high per owned case for "% from ATH"
    ath_rows = (
        db.session.query(Case.name, func.max(PriceEntry.price))
        .join(PriceEntry, PriceEntry.case_id == Case.id)
        .filter(Case.id.in_(case_ids))
        .group_by(Case.name)
        .all()
    )
    ath_by_name = {name: float(val) for name, val in ath_rows}

    weighted = pd.DataFrame(index=pivot.index)
    for col in pivot.columns:
        weighted[col] = pivot[col] * qty_by_name.get(col, 0)

    total_series = weighted.sum(axis=1)
    net_series = total_series * STEAM_NET_MULTIPLIER

    start_val = float(total_series.iloc[0])
    total_latest = float(total_series.iloc[-1])
    period_pnl_pln = round(total_latest - start_val, 2)
    period_change_pct = (
        round((total_latest - start_val) / start_val * 100.0, 2)
        if start_val > 0
        else 0.0
    )

    # Portfolio daily returns, volatility & Sharpe-like ratio
    port_daily_ret = total_series.pct_change().dropna()
    port_vol_daily = float(port_daily_ret.std()) if len(port_daily_ret) >= 2 else 0.0
    ann_volatility_pct = round(port_vol_daily * np.sqrt(365) * 100.0, 2)
    sharpe_ratio = (
        round(float(port_daily_ret.mean()) / port_vol_daily * np.sqrt(365), 2)
        if port_vol_daily > 0
        else 0.0
    )

    # Benchmark: equal-weighted CS2 market index over the same period
    market_series_list = market_index(days=days)
    market_map = {item["date"]: item["index"] for item in market_series_list}

    portfolio_idx = (total_series / start_val * 100.0) if start_val > 0 else pd.Series(100.0, index=total_series.index)
    aligned_market = pd.Series(
        [market_map.get(d.strftime("%Y-%m-%d"), np.nan) for d in total_series.index],
        index=total_series.index,
    ).ffill().bfill()
    if not aligned_market.isna().all() and float(aligned_market.iloc[0]) > 0:
        aligned_market = aligned_market / float(aligned_market.iloc[0]) * 100.0
        market_change_pct = round(float(aligned_market.iloc[-1]) - 100.0, 2)
        alpha_pct = round(period_change_pct - market_change_pct, 2)

        mkt_ret = aligned_market.pct_change().dropna()
        joined = pd.concat([port_daily_ret.rename("p"), mkt_ret.rename("m")], axis=1).dropna()
        if len(joined) >= 5 and float(joined["m"].var()) > 0:
            beta = round(float(joined["p"].cov(joined["m"]) / joined["m"].var()), 2)
        else:
            beta = None
    else:
        aligned_market = pd.Series(np.nan, index=total_series.index)
        market_change_pct = None
        alpha_pct = None
        beta = None

    # Allocation, HHI concentration index, and per-position analytics
    latest_values = weighted.iloc[-1]
    start_values = weighted.iloc[0]

    allocation = []
    positions = []
    hhi = 0.0

    for col, val in latest_values.sort_values(ascending=False).items():
        val_f = float(val)
        start_col_val = float(start_values[col])
        share = (val_f / total_latest * 100.0) if total_latest > 0 else 0.0
        hhi += share**2

        allocation.append(
            {
                "name": str(col),
                "quantity": int(qty_by_name.get(col, 0)),
                "value": round(val_f, 2),
                "share_pct": round(share, 1),
            }
        )

        price_series = pivot[col].dropna()
        pos_start_price = float(price_series.iloc[0])
        pos_end_price = float(price_series.iloc[-1])
        pos_return_pct = (
            round((pos_end_price - pos_start_price) / pos_start_price * 100.0, 2)
            if pos_start_price > 0
            else 0.0
        )
        pos_pnl_pln = round(val_f - start_col_val, 2)
        contribution_pct = (
            round((pos_pnl_pln / start_val) * 100.0, 2)
            if start_val > 0
            else 0.0
        )

        pos_ret = price_series.pct_change().dropna()
        pos_vol = round(float(pos_ret.std() * np.sqrt(365) * 100.0), 1) if len(pos_ret) >= 2 else 0.0
        pos_dd = _max_drawdown_pct(price_series)
        pos_ath = ath_by_name.get(col, pos_end_price)
        pct_from_ath = round((pos_end_price - pos_ath) / pos_ath * 100.0, 1) if pos_ath > 0 else 0.0

        case_obj = case_by_name[col]
        positions.append(
            {
                "name": str(col),
                "code": case_obj.market_code,
                "quantity": int(qty_by_name.get(col, 0)),
                "latest_price": round(pos_end_price, 2),
                "current_value": round(val_f, 2),
                "net_value": round(val_f * STEAM_NET_MULTIPLIER, 2),
                "share_pct": round(share, 1),
                "period_return_pct": pos_return_pct,
                "pnl_pln": pos_pnl_pln,
                "contribution_pct": contribution_pct,
                "volatility_pct": pos_vol,
                "max_drawdown_pct": pos_dd,
                "ath": round(pos_ath, 2),
                "pct_from_ath": pct_from_ath,
            }
        )

    hhi_int = int(round(hhi))
    if hhi_int < 1500:
        diversification_label = "Wysoka"
    elif hhi_int <= 2500:
        diversification_label = "Średnia"
    else:
        diversification_label = "Niska (wysoka koncentracja)"

    best_performer = max(positions, key=lambda p: p["period_return_pct"]) if positions else None
    worst_performer = min(positions, key=lambda p: p["period_return_pct"]) if positions else None

    # Owned-cases correlation matrix
    corr_data = {"labels": [], "matrix": [], "avg_correlation": None}
    if len(pivot.columns) >= 2:
        owned_returns = pivot.pct_change().dropna(how="all")
        corr = owned_returns.corr().fillna(0.0)
        labels = [str(c) for c in corr.columns]
        matrix = [[round(float(v), 2) for v in row] for row in corr.values]

        off_diag = [
            float(corr.values[i, j])
            for i in range(len(labels))
            for j in range(i + 1, len(labels))
        ]
        avg_corr = round(float(np.mean(off_diag)), 2) if off_diag else None
        corr_data = {"labels": labels, "matrix": matrix, "avg_correlation": avg_corr}

    history = [
        {
            "date": date.strftime("%Y-%m-%d"),
            "gross": round(float(gross), 2),
            "net": round(float(net), 2),
            "portfolio_index": round(float(p_idx), 2),
            "market_index": round(float(m_idx), 2) if pd.notna(m_idx) else None,
        }
        for date, gross, net, p_idx, m_idx in zip(
            total_series.index, total_series, net_series, portfolio_idx, aligned_market
        )
    ]

    return {
        "history": history,
        "allocation": allocation,
        "positions": positions,
        "correlation": corr_data,
        "metrics": {
            "total_gross": round(total_latest, 2),
            "total_net": round(total_latest * STEAM_NET_MULTIPLIER, 2),
            "period_change_pct": period_change_pct,
            "period_pnl_pln": period_pnl_pln,
            "market_change_pct": market_change_pct,
            "alpha_pct": alpha_pct,
            "ann_volatility_pct": ann_volatility_pct,
            "sharpe_ratio": sharpe_ratio,
            "max_drawdown_pct": _max_drawdown_pct(total_series),
            "beta": beta,
            "hhi": hhi_int,
            "diversification_label": diversification_label,
            "best_performer": best_performer,
            "worst_performer": worst_performer,
            "days": days,
        },
    }
