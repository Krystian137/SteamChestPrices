def test_home_search_and_sorting(seeded_db):
    client = seeded_db.test_client()

    resp = client.get("/")
    assert resp.status_code == 200
    assert b"Gamma Case" in resp.data
    assert b"Recoil Case" in resp.data

    resp_sorted = client.get("/?sort=price&order=desc")
    assert resp_sorted.status_code == 200

    resp_search = client.post("/search", data={"query": "gamma"})
    assert resp_search.status_code == 200
    assert b"Gamma Case" in resp_search.data
    assert b"Recoil Case" not in resp_search.data


def test_case_info_and_api_endpoints(seeded_db):
    client = seeded_db.test_client()

    assert client.get("/chest_info/Gamma%2520Case").status_code == 200
    assert client.get("/chest_info/NonExistentCase").status_code == 404

    api_cases = client.get("/api/cases")
    assert api_cases.status_code == 200
    assert len(api_cases.get_json()) == 3

    api_prices = client.get("/api/cases/Gamma%2520Case/prices?period=month")
    assert api_prices.status_code == 200
    assert len(api_prices.get_json()) >= 25

    api_analysis = client.get("/api/cases/Gamma%2520Case/analysis?period=year")
    assert api_analysis.status_code == 200
    payload = api_analysis.get_json()
    assert payload["case_name"] == "Gamma Case"
    assert payload["summary"]["anomaly_count"] >= 1

    legacy_history = client.get("/get_price_history/Gamma%2520Case?period=Monthly")
    assert legacy_history.status_code == 200
    assert len(legacy_history.get_json()) >= 25


def test_data_dashboard_and_exports(seeded_db):
    client = seeded_db.test_client()

    for period in (30, 90, 365):
        resp = client.get(f"/data?period={period}")
        assert resp.status_code == 200
        assert b"Indeks rynku skrzynek" in resp.data
        assert b"Risk" in resp.data

    csv_resp = client.get("/data/export.csv")
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.content_type
    lines = csv_resp.get_data(as_text=True).strip().splitlines()
    assert lines[0] == "case_name,market_code,date,price_pln"
    assert len(lines) == 1 + 3 * 65

    json_resp = client.get("/data/export.json")
    assert json_resp.status_code == 200
    data = json_resp.get_json()
    assert "Gamma Case" in data
    assert len(data["Gamma Case"]["history"]) == 65


def test_calculator_post(seeded_db):
    client = seeded_db.test_client()

    resp = client.post(
        "/calculate",
        data={
            "case_code[]": ["Gamma%20Case", "Recoil%20Case"],
            "quantity[]": ["2", "invalid"],
        },
    )
    assert resp.status_code == 200
    assert "Łączna wartość:".encode("utf-8") in resp.data


def test_auth_and_portfolio_crud_with_ownership_protection(seeded_db):
    client = seeded_db.test_client()

    # Register user A
    resp = client.post(
        "/register",
        data={"name": "alice", "password": "strongpassword"},
        follow_redirects=True,
    )
    assert resp.status_code == 200

    # Add cases to Alice's portfolio
    resp = client.post(
        "/user_chests",
        data={"case_code[]": ["Gamma%20Case", "Recoil%20Case"], "quantity[]": ["4", "2"]},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Gamma Case" in resp.data
    assert b"Analityka portfela" in resp.data
    assert b"Alpha vs rynek CS2" in resp.data
    assert b"Macierz korelacji Twoich skrzynek" in resp.data

    # Export portfolio CSV
    csv_resp = client.get("/user_chests/export.csv?days=90")
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.content_type
    assert "Gamma Case" in csv_resp.get_data(as_text=True)

    # Edit Alice's case quantity
    resp = client.post(
        "/user_chests/edit/1",
        data={"new_quantity": "10"},
        follow_redirects=True,
    )
    assert resp.status_code == 200

    # Logout Alice & register Bob -> Bob cannot delete Alice's case
    client.get("/logout")
    client.post(
        "/register",
        data={"name": "bob", "password": "otherpassword"},
        follow_redirects=True,
    )
    resp = client.post("/user_chests/delete/1", follow_redirects=True)
    assert resp.status_code == 200
    assert "Brak dostępu!".encode("utf-8") in resp.data
