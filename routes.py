import csv
from datetime import timedelta
import io
import time
from xml.sax.saxutils import escape as xml_escape

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required, login_user, logout_user
from werkzeug.security import check_password_hash, generate_password_hash

from __init__ import limiter
from analytics import (
    STEAM_NET_MULTIPLIER,
    all_time_extremes,
    case_technical_analysis,
    correlation_matrix,
    daily_returns_distribution,
    find_case_by_code,
    get_cases_snapshot,
    latest_database_timestamp,
    market_index,
    monthly_seasonality,
    most_volatile,
    portfolio_analytics,
    risk_vs_return,
    top_movers,
)
from excel_export import build_market_excel, build_portfolio_excel
from models import Case, PriceEntry, User, UserCase, db

main = Blueprint("main", __name__)

# Lightweight in-memory TTL cache for heavy /data analytics queries.
# Keyed by (period_days, latest_db_timestamp) so fresh price updates invalidate automatically.
_ANALYTICS_CACHE: dict[tuple[int, str], tuple[float, dict]] = {}


def clear_analytics_cache() -> None:
    _ANALYTICS_CACHE.clear()


def _get_site_url() -> str:
    return (current_app.config.get("SITE_URL") or request.url_root).rstrip("/")


def _snapshot_as_dict(snapshot: list[dict]) -> dict[str, dict]:
    return {
        item["name"]: {
            "code": item["code"],
            "image": item["image"],
            "latest_price": item["latest_price_str"],
            "latest_price_num": item["latest_price"],
            "latest_price_str": item["latest_price_str"],
            "percent_change": item["percent_change"],
        }
        for item in snapshot
    }


@main.route("/login", methods=["GET", "POST"])
@limiter.limit("15 per minute")
def login():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        password = request.form.get("password", "")
        user = User.query.filter_by(name=name).first()

        if user and check_password_hash(user.password, password):
            login_user(user)
            return redirect(url_for("main.home"))
        flash("Nieprawidłowy login lub hasło", "danger")

    return render_template("login.html")


@main.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("main.login"))


@main.route("/register", methods=["GET", "POST"])
@limiter.limit("10 per minute")
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        password = request.form.get("password", "")

        if not name or not password:
            flash("Wprowadź nazwę użytkownika i hasło", "danger")
            return redirect(url_for("main.register"))

        if len(name) < 3 or len(name) > 60:
            flash("Nazwa użytkownika musi mieć od 3 do 60 znaków", "danger")
            return redirect(url_for("main.register"))

        if len(password) < 8:
            flash("Hasło musi mieć co najmniej 8 znaków", "danger")
            return redirect(url_for("main.register"))

        if User.query.filter_by(name=name).first():
            flash("Nazwa użytkownika już istnieje", "danger")
            return redirect(url_for("main.register"))

        new_user = User(name=name, password=generate_password_hash(password, method="pbkdf2:sha256"))
        db.session.add(new_user)
        db.session.commit()

        login_user(new_user)
        flash("Konto zostało założone i zalogowane", "success")
        return redirect(url_for("main.home"))

    return render_template("register.html")


@main.route("/search", methods=["POST"])
@limiter.limit("40 per minute")
def search():
    query = request.form.get("query", "").strip()
    snapshot = get_cases_snapshot()

    if query:
        filtered = [item for item in snapshot if query.lower() in item["name"].lower()]
    else:
        filtered = []

    cases_list = [
        (
            item["name"],
            {
                "code": item["code"],
                "image": item["image"],
                "latest_price": item["latest_price"] or 0.0,
                "latest_price_str": item["latest_price_str"],
                "percent_change": item["percent_change"],
            },
        )
        for item in filtered
    ]

    return render_template(
        "home.html",
        cases=cases_list,
        query=query,
        current_sort="name",
        current_order="asc",
        noindex=True,
    )


@main.route("/")
def home():
    sort_key = request.args.get("sort", "name")
    order = request.args.get("order", "asc")
    reverse = order == "desc"

    snapshot = get_cases_snapshot()
    cases_list = [
        (
            item["name"],
            {
                "code": item["code"],
                "image": item["image"],
                "latest_price": item["latest_price"] or 0.0,
                "latest_price_str": item["latest_price_str"],
                "percent_change": item["percent_change"],
            },
        )
        for item in snapshot
    ]

    def sort_function(pair):
        name, info = pair
        if sort_key == "price":
            return info.get("latest_price", 0.0)
        if sort_key == "change":
            return info.get("percent_change", 0.0)
        return name.lower()

    cases_list = sorted(cases_list, key=sort_function, reverse=reverse)
    return render_template("home.html", cases=cases_list, current_sort=sort_key, current_order=order)


@main.route("/chest_info/<string:case_code>")
def chest_info(case_code):
    case = find_case_by_code(case_code)
    if case is None:
        abort(404)

    analysis = case_technical_analysis(case.market_code, days=365)
    chest_info_dict = {
        "code": case.market_code,
        "image": case.image_url or "",
    }
    return render_template(
        "chest_info.html",
        chest_info=chest_info_dict,
        case_code=case.market_code,
        chest_name=case.name,
        summary=analysis["summary"] if analysis else None,
        anomalies=analysis["anomalies"] if analysis else [],
    )


@main.route("/get_price_history/<path:case_code>")
@limiter.limit("60 per minute")
def get_price_history(case_code):
    period = request.args.get("period", "Total")
    period_days_map = {
        "Weekly": 7,
        "Monthly": 30,
        "Quarterly": 90,
        "Yearly": 365,
        "Total": None,
    }
    days = period_days_map.get(period, None)

    analysis = case_technical_analysis(case_code, days=days)
    if analysis is None:
        return jsonify([])

    return jsonify([[row["date"], row["price"]] for row in analysis["series"]])


@main.route("/api/cases/<path:market_code>/analysis")
@main.route("/api/v1/cases/<path:market_code>/analysis")
@limiter.limit("60 per minute")
def api_case_analysis(market_code):
    period = request.args.get("period", "year").lower()
    days_map = {
        "week": 7,
        "weekly": 7,
        "month": 30,
        "monthly": 30,
        "quarter": 90,
        "quarterly": 90,
        "year": 365,
        "yearly": 365,
        "all": None,
        "total": None,
    }
    days = days_map.get(period, 365)

    analysis = case_technical_analysis(market_code, days=days)
    if analysis is None:
        return jsonify({"error": "Nie znaleziono skrzynki"}), 404
    return jsonify(analysis)


@main.route("/calculate", methods=["GET", "POST"])
def calculate():
    snapshot = get_cases_snapshot()
    cases_dict = _snapshot_as_dict(snapshot)
    price_by_code = {item["code"]: item["latest_price"] for item in snapshot}

    total_value = None
    total_value_after_tax = None
    form_data = {"case_code": [], "quantity": []}

    if request.method == "POST":
        case_codes = request.form.getlist("case_code[]")
        quantities = request.form.getlist("quantity[]")

        form_data["case_code"] = case_codes
        form_data["quantity"] = quantities

        total_value = 0.0
        for case_code, quantity_raw in zip(case_codes, quantities):
            try:
                qty = int(quantity_raw)
            except (TypeError, ValueError):
                continue
            if qty <= 0:
                continue

            unit_price = price_by_code.get(case_code)
            if unit_price is not None:
                total_value += unit_price * qty

        total_value_after_tax = round(total_value * STEAM_NET_MULTIPLIER, 2)

    return render_template(
        "calculate.html",
        cases=cases_dict,
        total_value=round(total_value, 2) if total_value is not None else None,
        form_data=form_data,
        total_value_after_tax=total_value_after_tax,
    )


@main.route("/user_chests", methods=["GET", "POST"])
@login_required
def user_chests():
    snapshot = get_cases_snapshot()
    cases_dict = _snapshot_as_dict(snapshot)
    by_code = {item["code"]: item for item in snapshot}

    if request.method == "POST":
        case_codes = request.form.getlist("case_code[]")
        quantities = request.form.getlist("quantity[]")

        added_any = False
        for case_code, quantity_raw in zip(case_codes, quantities):
            if not quantity_raw or not str(quantity_raw).isdigit():
                continue
            quantity = int(quantity_raw)
            if quantity <= 0 or case_code not in by_code:
                continue

            existing_case = UserCase.query.filter_by(user_id=current_user.id, case_code=case_code).first()
            if existing_case:
                existing_case.quantity += quantity
            else:
                db.session.add(UserCase(user_id=current_user.id, case_code=case_code, quantity=quantity))
            added_any = True

        if added_any:
            db.session.commit()
            flash("Skrzynie zostały dodane!", "success")
        else:
            flash("Podaj poprawną skrzynkę i dodatnią ilość.", "warning")
        return redirect(url_for("main.user_chests"))

    user_cases = UserCase.query.filter_by(user_id=current_user.id).all()
    user_cases_data = []
    total_value = 0.0

    for user_case in user_cases:
        info = by_code.get(user_case.case_code)
        if info is None:
            continue

        quantity = user_case.quantity
        current_price = info["latest_price"] or 0.0
        total_case_value = round(quantity * current_price, 2)

        user_cases_data.append(
            {
                "id": user_case.id,
                "name": info["name"],
                "code": info["code"],
                "quantity": quantity,
                "unit_price": round(current_price, 2),
                "total_price": total_case_value,
                "total_price_after_tax": round(total_case_value * STEAM_NET_MULTIPLIER, 2),
                "change_percent": info["percent_change"],
            }
        )
        total_value += total_case_value

    total_value_after_tax = round(total_value * STEAM_NET_MULTIPLIER, 2)
    portfolio_days = request.args.get("days", 180, type=int)
    if portfolio_days not in (30, 90, 180, 365):
        portfolio_days = 180

    portfolio_stats = portfolio_analytics(user_cases, days=portfolio_days)

    return render_template(
        "user_chests.html",
        user_cases=user_cases_data,
        total_value=round(total_value, 2),
        cases=cases_dict,
        total_value_after_tax=total_value_after_tax,
        portfolio_stats=portfolio_stats,
        portfolio_days=portfolio_days,
    )


@main.route("/user_chests/edit/<int:case_id>", methods=["POST"])
@login_required
def edit_chest(case_id):
    case = db.get_or_404(UserCase, case_id)
    if case.user_id != current_user.id:
        flash("Brak dostępu!", "danger")
        return redirect(url_for("main.user_chests"))

    new_quantity_raw = request.form.get("new_quantity", "")
    try:
        new_quantity = int(new_quantity_raw)
    except (TypeError, ValueError):
        flash("Podaj poprawną liczbę sztuk.", "danger")
        return redirect(url_for("main.user_chests"))

    if new_quantity > 0:
        case.quantity = new_quantity
        db.session.commit()
        flash("Zaktualizowano ilość!", "success")
    else:
        flash("Ilość musi być większa od zera.", "danger")
    return redirect(url_for("main.user_chests"))


@main.route("/user_chests/delete/<int:case_id>", methods=["POST"])
@login_required
def delete_chest(case_id):
    case = db.get_or_404(UserCase, case_id)
    if case.user_id != current_user.id:
        flash("Brak dostępu!", "danger")
        return redirect(url_for("main.user_chests"))

    db.session.delete(case)
    db.session.commit()
    flash("Skrzynia usunięta!", "success")
    return redirect(url_for("main.user_chests"))


@main.route("/user_chests/export.csv")
@login_required
@limiter.limit("20 per minute")
def export_user_portfolio_csv():
    days = request.args.get("days", 180, type=int)
    if days not in (30, 90, 180, 365):
        days = 180

    user_cases = UserCase.query.filter_by(user_id=current_user.id).all()
    stats = portfolio_analytics(user_cases, days=days)

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "case_name",
            "quantity",
            "latest_price_pln",
            "gross_value_pln",
            "net_value_pln",
            "portfolio_share_pct",
            f"return_{days}d_pct",
            f"pnl_{days}d_pln",
            "contribution_pct",
            "ann_volatility_pct",
            "max_drawdown_pct",
            "ath_pln",
            "pct_from_ath",
        ]
    )
    for pos in stats["positions"]:
        writer.writerow(
            [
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
            ]
        )

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=my_cs2_portfolio_{days}d.csv"},
    )


@main.route("/user_chests/export.xlsx")
@login_required
@limiter.limit("15 per minute")
def export_user_portfolio_excel():
    days = request.args.get("days", 180, type=int)
    if days not in (30, 90, 180, 365):
        days = 180

    user_cases = UserCase.query.filter_by(user_id=current_user.id).all()
    xlsx_bytes = build_portfolio_excel(user_cases, days=days)
    return Response(
        xlsx_bytes,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=my_cs2_portfolio_{days}d.xlsx"},
    )


@main.route("/data")
def data():
    period_days = request.args.get("period", 365, type=int)
    if period_days not in (30, 90, 365):
        period_days = 365

    last_ts = latest_database_timestamp()
    ts_key = last_ts.isoformat() if last_ts else "empty"
    cache_key = (period_days, ts_key)
    ttl = current_app.config.get("ANALYTICS_CACHE_TTL", 600)
    now = time.monotonic()

    cached = _ANALYTICS_CACHE.get(cache_key)
    if ttl > 0 and cached is not None and (now - cached[0]) < ttl:
        context = cached[1]
    else:
        context = {
            "gainers": top_movers(days=period_days, limit=5, direction="gainers"),
            "losers": top_movers(days=period_days, limit=5, direction="losers"),
            "volatile": most_volatile(days=period_days, limit=5),
            "extremes": all_time_extremes(),
            "index_series": market_index(days=period_days),
            "risk_return": risk_vs_return(days=period_days),
            "correlation": correlation_matrix(days=period_days, top_n=10),
            "returns_dist": daily_returns_distribution(days=period_days, bins=20),
            "seasonality": monthly_seasonality(),
            "period_days": period_days,
            "last_updated": last_ts.strftime("%Y-%m-%d") if last_ts else "Brak danych",
            "total_cases": Case.query.count(),
            "total_entries": PriceEntry.query.count(),
        }
        if ttl > 0:
            _ANALYTICS_CACHE[cache_key] = (now, context)

    return render_template("data.html", **context)


@main.route("/data/export.csv")
@limiter.limit("20 per minute")
def export_csv():
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["case_name", "market_code", "date", "price_pln"])

    rows = (
        db.session.query(Case.name, Case.market_code, PriceEntry.recorded_at, PriceEntry.price)
        .join(PriceEntry, PriceEntry.case_id == Case.id)
        .order_by(Case.name, PriceEntry.recorded_at)
    )
    for name, code, date, price in rows:
        writer.writerow([name, code, date.strftime("%Y-%m-%d %H:%M"), price])

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=cs2_case_prices.csv"},
    )


@main.route("/data/export.json")
@limiter.limit("20 per minute")
def export_json():
    rows = (
        db.session.query(Case.name, Case.market_code, PriceEntry.recorded_at, PriceEntry.price)
        .join(PriceEntry, PriceEntry.case_id == Case.id)
        .order_by(Case.name, PriceEntry.recorded_at)
    )

    grouped: dict[str, dict] = {}
    for name, code, date, price in rows:
        grouped.setdefault(name, {"market_code": code, "history": []})
        grouped[name]["history"].append(
            {"date": date.strftime("%Y-%m-%d %H:%M"), "price": float(price)}
        )

    return jsonify(grouped)


@main.route("/data/export.xlsx")
@limiter.limit("15 per minute")
def export_excel():
    period_days = request.args.get("period", 365, type=int)
    if period_days not in (30, 90, 365):
        period_days = 365

    xlsx_bytes = build_market_excel(days=period_days)
    return Response(
        xlsx_bytes,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=cs2_case_prices_{period_days}d.xlsx"},
    )


@main.route("/api/cases")
@main.route("/api/v1/cases")
@limiter.limit("60 per minute")
def api_cases():
    snapshot = get_cases_snapshot()
    return jsonify(
        [
            {
                "name": item["name"],
                "market_code": item["code"],
                "image_url": item["image"],
                "latest_price_pln": item["latest_price"],
                "percent_change_24h": item["percent_change"],
                "last_updated": item["last_updated"],
            }
            for item in snapshot
        ]
    )


@main.route("/api/cases/<path:market_code>/prices")
@main.route("/api/v1/cases/<path:market_code>/prices")
@limiter.limit("60 per minute")
def api_case_prices(market_code):
    period = request.args.get("period", "year")
    days_map = {"week": 7, "month": 30, "quarter": 90, "year": 365, "all": None}
    days = days_map.get(period, 365)

    case = find_case_by_code(market_code)
    if case is None:
        return jsonify({"error": "Nie znaleziono skrzynki"}), 404

    query = PriceEntry.query.filter_by(case_id=case.id).order_by(PriceEntry.recorded_at)
    if days is not None:
        anchor = latest_database_timestamp()
        if anchor is not None:
            cutoff = anchor - timedelta(days=days)
            query = query.filter(PriceEntry.recorded_at >= cutoff)

    return jsonify(
        [
            {"date": e.recorded_at.strftime("%Y-%m-%d %H:%M"), "price": float(e.price)}
            for e in query.all()
        ]
    )


@main.route("/api/v1/market/summary")
@limiter.limit("30 per minute")
def api_market_summary():
    period_days = request.args.get("period", 365, type=int)
    if period_days not in (30, 90, 365):
        period_days = 365

    last_ts = latest_database_timestamp()
    gainers = top_movers(days=period_days, limit=5, direction="gainers")
    losers = top_movers(days=period_days, limit=5, direction="losers")

    return jsonify(
        {
            "period_days": period_days,
            "last_updated": last_ts.strftime("%Y-%m-%d") if last_ts else None,
            "total_cases": Case.query.count(),
            "total_entries": PriceEntry.query.count(),
            "top_gainers": [vars(m) for m in gainers],
            "top_losers": [vars(m) for m in losers],
            "risk_vs_return": risk_vs_return(days=period_days),
            "market_index": market_index(days=period_days),
            "seasonality": monthly_seasonality(),
        }
    )


@main.route("/api-docs")
def api_docs():
    return render_template("api_docs.html")


# ─── EDUCATIONAL, TRUST & LEGAL PAGES (SEO + ADSENSE / GDPR) ───


@main.route("/poradnik")
def guide():
    return render_template("guide.html")


@main.route("/o-projekcie")
def about():
    last_ts = latest_database_timestamp()
    return render_template(
        "about.html",
        total_cases=Case.query.count(),
        total_entries=PriceEntry.query.count(),
        last_updated=last_ts.strftime("%Y-%m-%d") if last_ts else "—",
    )


@main.route("/polityka-prywatnosci")
def privacy():
    return render_template("privacy.html")


@main.route("/regulamin")
def terms():
    return render_template("terms.html")


# ─── TECHNICAL SEO, ADS.TXT & HEALTH CHECK ───


@main.route("/robots.txt")
def robots_txt():
    site_url = _get_site_url()
    lines = [
        "User-agent: *",
        "Allow: /",
        "Disallow: /login",
        "Disallow: /register",
        "Disallow: /logout",
        "Disallow: /user_chests",
        "Disallow: /search",
        "Disallow: /api/",
        "Disallow: /get_price_history/",
        "",
        f"Sitemap: {site_url}/sitemap.xml",
    ]
    return Response("\n".join(lines) + "\n", mimetype="text/plain")


@main.route("/sitemap.xml")
def sitemap_xml():
    site_url = _get_site_url()
    last_ts = latest_database_timestamp()
    default_lastmod = last_ts.strftime("%Y-%m-%d") if last_ts else "2026-12-13"

    static_pages = [
        (url_for("main.home"), default_lastmod, "daily", "1.0"),
        (url_for("main.data"), default_lastmod, "daily", "0.9"),
        (url_for("main.calculate"), default_lastmod, "weekly", "0.8"),
        (url_for("main.guide"), default_lastmod, "monthly", "0.8"),
        (url_for("main.api_docs"), default_lastmod, "monthly", "0.75"),
        (url_for("main.about"), default_lastmod, "monthly", "0.6"),
        (url_for("main.privacy"), default_lastmod, "yearly", "0.3"),
        (url_for("main.terms"), default_lastmod, "yearly", "0.3"),
    ]

    xml_entries = []
    for path, lastmod, changefreq, priority in static_pages:
        loc = xml_escape(f"{site_url}{path}")
        xml_entries.append(
            f"  <url>\n"
            f"    <loc>{loc}</loc>\n"
            f"    <lastmod>{lastmod}</lastmod>\n"
            f"    <changefreq>{changefreq}</changefreq>\n"
            f"    <priority>{priority}</priority>\n"
            f"  </url>"
        )

    for case in Case.query.order_by(Case.name).all():
        case_path = url_for("main.chest_info", case_code=case.market_code)
        loc = xml_escape(f"{site_url}{case_path}")
        xml_entries.append(
            f"  <url>\n"
            f"    <loc>{loc}</loc>\n"
            f"    <lastmod>{default_lastmod}</lastmod>\n"
            f"    <changefreq>daily</changefreq>\n"
            f"    <priority>0.85</priority>\n"
            f"  </url>"
        )

    xml_body = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(xml_entries)
        + "\n</urlset>\n"
    )
    return Response(xml_body, mimetype="application/xml")


@main.route("/ads.txt")
def ads_txt():
    client_id = current_app.config.get("ADSENSE_CLIENT_ID", "")
    if client_id:
        pub_id = client_id[3:] if client_id.startswith("ca-") else client_id
        body = f"google.com, {pub_id}, DIRECT, f08c47fec0942fa0\n"
    else:
        body = "# Google AdSense publisher ID not configured yet (set ADSENSE_CLIENT_ID in .env)\n"
    return Response(body, mimetype="text/plain")


@main.route("/health")
def health():
    last_ts = latest_database_timestamp()
    return jsonify(
        {
            "status": "ok",
            "cases": Case.query.count(),
            "last_updated": last_ts.strftime("%Y-%m-%d") if last_ts else None,
        }
    )
