"""API integration tests for validation, security headers, secret scrubbing, and routes."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.config import Settings, redact_secrets
from app.main import create_app
from app.providers.manager import ProviderManager


def _make_client(**overrides) -> TestClient:
    defaults = dict(
        market_data_provider="demo",
        alpha_vantage_api_key="SUPER_SECRET_AV_KEY_DO_NOT_LEAK",
        finnhub_api_key="SUPER_SECRET_FH_KEY_DO_NOT_LEAK",
        llm_api_key="SUPER_SECRET_LLM_KEY_DO_NOT_LEAK",
        client_rate_limit_rpm=200,
    )
    defaults.update(overrides)
    cfg = Settings(**defaults)
    mgr = ProviderManager(cfg)
    app = create_app(settings=cfg, provider_manager=mgr)
    return TestClient(app)


def test_health_and_status_never_leak_secrets() -> None:
    with _make_client() as client:
        h = client.get("/api/health")
        assert h.status_code == 200
        assert "SUPER_SECRET" not in h.text

        s = client.get("/api/status")
        assert s.status_code == 200
        assert "SUPER_SECRET" not in s.text
        data = s.json()
        assert data["is_demo_mode"] is True
        assert data["active_provider"] == "demo"
        assert data["data_status"] == "demo"


def test_security_headers_present() -> None:
    with _make_client() as client:
        resp = client.get("/api/status")
        assert resp.headers.get("x-content-type-options") == "nosniff"
        assert resp.headers.get("x-frame-options") == "DENY"
        assert "default-src 'self'" in (resp.headers.get("content-security-policy") or "")


def test_search_facets_detail_history_and_analysis_endpoints() -> None:
    with _make_client() as client:
        facets = client.get("/api/discovery/facets")
        assert facets.status_code == 200
        assert facets.json()["total_stocks"] >= 8

        search = client.get("/api/stocks/search?q=VELO&sort=change_desc")
        assert search.status_code == 200
        assert search.json()["results"][0]["symbol"] == "VELO"

        detail = client.get("/api/stocks/VELO?exchange=NSE")
        assert detail.status_code == 200
        body = detail.json()
        assert body["quote"]["meta"]["data_status"] == "demo"
        assert body["fundamentals"]["meta"]["data_status"] == "demo"

        history = client.get("/api/stocks/VELO/history?range=3M&exchange=NSE")
        assert history.status_code == 200
        assert len(history.json()["points"]) >= 50

        analysis = client.get("/api/stocks/VELO/analysis?range=1M&exchange=NSE")
        assert analysis.status_code == 200
        a_body = analysis.json()
        assert a_body["validation"]["passed"] is True
        assert a_body["observations"]


def test_input_validation_and_unknown_symbol_errors() -> None:
    with _make_client() as client:
        bad_sym = client.get("/api/stocks/BAD$SYMBOL!!")
        assert bad_sym.status_code == 400
        assert bad_sym.json()["error_code"] == "invalid_symbol"

        bad_range = client.get("/api/stocks/VELO/history?range=100Y")
        assert bad_range.status_code == 400
        assert bad_range.json()["error_code"] == "invalid_request"

        bad_filter = client.get("/api/stocks/search?sector=<script>alert(1)</script>")
        assert bad_filter.status_code == 400
        assert bad_filter.json()["error_code"] == "invalid_filter"

        missing = client.get("/api/stocks/NOTREAL999")
        assert missing.status_code == 404
        assert missing.json()["error_code"] == "symbol_not_found"


def test_spa_routes_serve_index_html() -> None:
    with _make_client() as client:
        root = client.get("/")
        assert root.status_code == 200
        assert "MarketLens" in root.text

        deep = client.get("/stock/NSE/VELO")
        assert deep.status_code == 200
        assert "MarketLens" in deep.text


def test_client_rate_limiting_returns_429() -> None:
    with _make_client(client_rate_limit_rpm=10) as client:
        codes = [client.get("/api/status").status_code for _ in range(12)]
        assert 429 in codes


def test_redact_secrets_scrubs_keys_and_query_tokens() -> None:
    raw = "Failed calling https://example.com/q?apikey=MYKEY123&token=TOK999 with SECRET_ABC"
    cleaned = redact_secrets(raw, secrets=["SECRET_ABC"])
    assert "MYKEY123" not in cleaned
    assert "TOK999" not in cleaned
    assert "SECRET_ABC" not in cleaned
    assert "[REDACTED]" in cleaned
