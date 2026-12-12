from analytics import (
    all_time_extremes,
    case_technical_analysis,
    correlation_matrix,
    daily_returns_distribution,
    find_case_by_code,
    get_cases_snapshot,
    market_index,
    monthly_seasonality,
    most_volatile,
    portfolio_analytics,
    risk_vs_return,
    top_movers,
)
from models import User, UserCase, db


def test_empty_database_analytics_do_not_crash(app):
    with app.app_context():
        assert get_cases_snapshot() == []
        assert top_movers(days=30) == []
        assert most_volatile(days=30) == []
        assert all_time_extremes() == []
        assert market_index(days=30) == []
        assert risk_vs_return(days=30) == []
        assert correlation_matrix(days=30) == {"labels": [], "matrix": []}
        assert daily_returns_distribution(days=30)["bins"] == []
        assert monthly_seasonality() == []
        assert case_technical_analysis("Unknown%20Case") is None
        empty_port = portfolio_analytics([])
        assert empty_port["metrics"] is None
        assert empty_port["positions"] == []
        assert empty_port["history"] == []


def test_snapshot_and_find_case_by_code(seeded_db):
    with seeded_db.app_context():
        snap = get_cases_snapshot()
        assert len(snap) == 3
        names = [item["name"] for item in snap]
        assert names == ["CS:GO Weapon Case", "Gamma Case", "Recoil Case"]
        assert all(item["latest_price"] is not None for item in snap)

        # Resolves both percent-encoded and decoded forms
        assert find_case_by_code("Gamma%20Case").name == "Gamma Case"
        assert find_case_by_code("Gamma Case").name == "Gamma Case"
        assert find_case_by_code("CS%3AGO%20Weapon%20Case").name == "CS:GO Weapon Case"
        assert find_case_by_code("CS:GO Weapon Case").name == "CS:GO Weapon Case"


def test_movers_volatility_and_extremes(seeded_db):
    with seeded_db.app_context():
        gainers = top_movers(days=90, limit=5, direction="gainers")
        losers = top_movers(days=90, limit=5, direction="losers")
        assert gainers[0].case_name == "Gamma Case"
        assert gainers[0].change_pct > 0
        assert losers[0].case_name == "Recoil Case"
        assert losers[0].change_pct < 0

        vol = most_volatile(days=90, limit=3)
        assert len(vol) == 3
        assert vol[0]["volatility_pct"] >= vol[1]["volatility_pct"]

        extremes = all_time_extremes()
        assert len(extremes) == 3
        assert all(e["ath"] >= e["atl"] for e in extremes)


def test_market_index_risk_return_correlation_and_distribution(seeded_db):
    with seeded_db.app_context():
        idx = market_index(days=90)
        assert len(idx) == 65
        assert idx[0]["index"] == 100.0
        assert "ma7" in idx[-1] and "ma30" in idx[-1]

        rr = risk_vs_return(days=90)
        assert len(rr) == 3
        assert all(item["max_drawdown_pct"] <= 0 for item in rr)
        assert all(item["volatility_pct"] > 0 for item in rr)

        corr = correlation_matrix(days=90, top_n=10)
        assert len(corr["labels"]) == 3
        for i in range(3):
            assert corr["matrix"][i][i] == 1.0

        dist = daily_returns_distribution(days=90, bins=10)
        assert len(dist["bins"]) == 10
        assert sum(dist["counts"]) == dist["stats"]["sample_days"]

        seas = monthly_seasonality()
        assert len(seas) >= 2


def test_case_technical_analysis_detects_anomaly(seeded_db):
    with seeded_db.app_context():
        analysis = case_technical_analysis("Gamma%20Case", days=90, z_threshold=2.5)
        assert analysis is not None
        assert analysis["case_name"] == "Gamma Case"
        assert len(analysis["series"]) == 65
        assert analysis["summary"]["max_drawdown_pct"] < 0
        # Day 50 had a +45% jump, which must be detected as a Z-score anomaly
        assert analysis["summary"]["anomaly_count"] >= 1
        assert any(a["change_pct"] > 30 for a in analysis["anomalies"])


def test_portfolio_analytics(seeded_db):
    with seeded_db.app_context():
        user = User(name="analyst", password="hashed-password")
        db.session.add(user)
        db.session.flush()

        uc1 = UserCase(user_id=user.id, case_code="Gamma%20Case", quantity=10)
        uc2 = UserCase(user_id=user.id, case_code="Recoil%20Case", quantity=5)
        db.session.add_all([uc1, uc2])
        db.session.commit()

        result = portfolio_analytics([uc1, uc2], days=90)
        assert result["metrics"] is not None
        assert len(result["history"]) == 65
        assert result["metrics"]["total_net"] < result["metrics"]["total_gross"]
        assert abs(sum(a["share_pct"] for a in result["allocation"]) - 100.0) < 0.5
        assert len(result["positions"]) == 2
        assert result["metrics"]["hhi"] > 0
        assert result["metrics"]["alpha_pct"] is not None
        assert result["metrics"]["beta"] is not None
        assert result["metrics"]["best_performer"]["name"] == "Gamma Case"
        assert result["metrics"]["worst_performer"]["name"] == "Recoil Case"
        assert len(result["correlation"]["labels"]) == 2
        assert result["correlation"]["avg_correlation"] is not None
