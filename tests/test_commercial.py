import io
import re
import xml.etree.ElementTree as ET

from openpyxl import load_workbook

from __init__ import create_app, db
from models import Case, User


def test_robots_txt_and_sitemap_xml(seeded_db):
    client = seeded_db.test_client()

    robots = client.get("/robots.txt")
    assert robots.status_code == 200
    assert "text/plain" in robots.content_type
    body = robots.get_data(as_text=True)
    assert "Disallow: /login" in body
    assert "Disallow: /user_chests" in body
    assert "Sitemap: https://cs2.example.com/sitemap.xml" in body

    sitemap = client.get("/sitemap.xml")
    assert sitemap.status_code == 200
    assert "application/xml" in sitemap.content_type
    xml_text = sitemap.get_data(as_text=True)
    root = ET.fromstring(xml_text)
    locs = [el.text for el in root.findall(".//{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
    assert "https://cs2.example.com/" in locs
    assert "https://cs2.example.com/data" in locs
    assert "https://cs2.example.com/poradnik" in locs
    assert any("Gamma" in loc for loc in locs)


def test_ads_txt_and_health_endpoint(seeded_db):
    client = seeded_db.test_client()

    # Unconfigured AdSense
    ads_empty = client.get("/ads.txt")
    assert ads_empty.status_code == 200
    assert "not configured" in ads_empty.get_data(as_text=True)

    # Configured AdSense publisher ID
    seeded_db.config["ADSENSE_CLIENT_ID"] = "ca-pub-1234567890123456"
    ads_active = client.get("/ads.txt")
    assert ads_active.status_code == 200
    assert "google.com, pub-1234567890123456, DIRECT, f08c47fec0942fa0" in ads_active.get_data(as_text=True)

    health = client.get("/health")
    assert health.status_code == 200
    payload = health.get_json()
    assert payload["status"] == "ok"
    assert payload["cases"] == 3


def test_guide_legal_about_and_custom_404(seeded_db):
    client = seeded_db.test_client()

    guide = client.get("/poradnik")
    assert guide.status_code == 200
    guide_html = guide.get_data(as_text=True)
    assert "Z-score" in guide_html
    assert "HHI" in guide_html
    assert "FAQPage" in guide_html

    for path in ("/o-projekcie", "/polityka-prywatnosci", "/regulamin"):
        resp = client.get(path)
        assert resp.status_code == 200

    terms_html = client.get("/regulamin").get_data(as_text=True)
    assert "Valve Corporation" in terms_html

    not_found = client.get("/nieistniejaca-podstrona")
    assert not_found.status_code == 404
    assert "Nie znaleziono strony" in not_found.get_data(as_text=True)


def test_security_headers_present(seeded_db):
    client = seeded_db.test_client()
    resp = client.get("/")
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "SAMEORIGIN"
    assert resp.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert "Content-Security-Policy" in resp.headers
    assert "Permissions-Policy" in resp.headers


def test_password_min_length_enforced(seeded_db):
    client = seeded_db.test_client()
    resp = client.post(
        "/register",
        data={"name": "shortpwuser", "password": "123"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert "co najmniej 8 znaków" in resp.get_data(as_text=True)
    with seeded_db.app_context():
        assert User.query.filter_by(name="shortpwuser").first() is None


def test_csrf_protection_rejects_post_without_token_and_accepts_valid_token():
    strict_app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "SECRET_KEY": "csrf-test-secret",
            "WTF_CSRF_ENABLED": True,
            "RATELIMIT_ENABLED": False,
        }
    )
    with strict_app.app_context():
        db.create_all()
        db.session.add(Case(name="Gamma Case", market_code="Gamma%20Case"))
        db.session.commit()

        client = strict_app.test_client()

        # POST without CSRF token must be blocked (400)
        blocked = client.post("/search", data={"query": "Gamma"})
        assert blocked.status_code == 400

        # Extract valid CSRF token from GET / and submit cleanly
        home_html = client.get("/").get_data(as_text=True)
        match = re.search(r'name="csrf_token"\s+value="([^"]+)"', home_html)
        assert match is not None
        token = match.group(1)

        allowed = client.post("/search", data={"query": "Gamma", "csrf_token": token})
        assert allowed.status_code == 200
        assert "Gamma Case" in allowed.get_data(as_text=True)

        db.session.remove()
        db.drop_all()


def test_public_api_v1_cors_and_docs(seeded_db):
    client = seeded_db.test_client()

    docs = client.get("/api-docs")
    assert docs.status_code == 200
    assert "/api/v1/market/summary" in docs.get_data(as_text=True)

    cases_resp = client.get("/api/v1/cases")
    assert cases_resp.status_code == 200
    assert cases_resp.headers.get("Access-Control-Allow-Origin") == "*"
    items = cases_resp.get_json()
    assert len(items) == 3
    assert items[0]["latest_price_pln"] is not None

    summary_resp = client.get("/api/v1/market/summary?period=90")
    assert summary_resp.status_code == 200
    assert summary_resp.headers.get("Access-Control-Allow-Origin") == "*"
    summary = summary_resp.get_json()
    assert summary["total_cases"] == 3
    assert len(summary["top_gainers"]) == 3
    assert len(summary["market_index"]) == 65


def test_excel_exports_market_and_portfolio(seeded_db):
    client = seeded_db.test_client()

    # Market Excel export (.xlsx with 4 sheets)
    xlsx_resp = client.get("/data/export.xlsx?period=90")
    assert xlsx_resp.status_code == 200
    assert "spreadsheetml.sheet" in xlsx_resp.content_type
    wb = load_workbook(io.BytesIO(xlsx_resp.data))
    assert wb.sheetnames == ["Podsumowanie", "Indeks_Rynku", "Sezonowosc", "Historia_Cen"]
    assert wb["Podsumowanie"].max_row == 4  # header + 3 cases
    assert wb["Historia_Cen"].max_row == 1 + 3 * 65

    # User portfolio Excel export (.xlsx with 2 sheets)
    client.post("/register", data={"name": "exceluser", "password": "strongpassword"})
    client.post("/user_chests", data={"case_code[]": ["Gamma%20Case"], "quantity[]": ["5"]})
    port_resp = client.get("/user_chests/export.xlsx?days=90")
    assert port_resp.status_code == 200
    assert "spreadsheetml.sheet" in port_resp.content_type
    pwb = load_workbook(io.BytesIO(port_resp.data))
    assert pwb.sheetnames == ["Pozycje_Portfela", "Historia_Wyceny"]
    assert pwb["Pozycje_Portfela"].max_row == 2
    assert pwb["Historia_Wyceny"].max_row == 66
