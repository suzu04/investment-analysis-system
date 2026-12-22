from fastapi.testclient import TestClient

from app.main import app


def test_dashboard_page_is_served_and_uses_overview_api():
    with TestClient(app) as client:
        response = client.get("/dashboard")
        assert response.status_code == 200
        assert "text/html" in response.headers["content-type"]
        assert "Investment Analysis System" in response.text
        assert "/api/v1/dashboard/overview" in response.text
        assert "自動注文執行" in response.text
        assert "鮮度：" in response.text
        assert "freshness_age_days" in response.text
        assert 's==="stale"' in response.text


def test_root_redirects_to_dashboard():
    with TestClient(app, follow_redirects=False) as client:
        response = client.get("/")
        assert response.status_code == 307
        assert response.headers["location"] == "/dashboard"
