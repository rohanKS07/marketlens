"""Tests for deterministic technicals, CAGRs, pros/cons, peer medians, and new API endpoints."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.models import DataStatus, FundamentalMetric, PeerComparisonRow, PricePoint, SourceMeta
from app.providers.manager import ProviderManager
from app.services.financial_utils import (
    compute_cagr,
    compute_peer_median,
    compute_pros_cons,
    compute_technicals,
)


def _make_points(count: int = 220, start: float = 100.0, step: float = 0.4) -> list[PricePoint]:
    base = datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)
    pts: list[PricePoint] = []
    for i in range(count):
        c = round(start + i * step, 2)
        dt = base + timedelta(days=i)
        pts.append(PricePoint(timestamp=dt, date=dt.strftime("%Y-%m-%d"), open=c - 0.5, high=c + 1.0, low=c - 1.0, close=c, volume=100000 + i * 100))
    return pts


def test_compute_technicals_on_uptrend() -> None:
    pts = _make_points(220)
    meta = SourceMeta(provider_id="test", source_name="Test", data_status=DataStatus.END_OF_DAY, fetched_at=datetime.now(timezone.utc))
    tech = compute_technicals(symbol="TEST.NS", exchange="NSE", currency="INR", points=pts, meta=meta)
    assert tech.bullish_count >= 4
    assert tech.pivots.pivot is not None
    assert tech.pivots.r1 is not None and tech.pivots.r1 > tech.pivots.pivot
    assert tech.pivots.s1 is not None and tech.pivots.s1 < tech.pivots.pivot
    names = {i.name for i in tech.moving_averages}
    assert {"SMA 20", "SMA 50", "SMA 200", "EMA 20", "EMA 50"} <= names
    osc_names = {i.name for i in tech.oscillators}
    assert {"RSI (14)", "MACD (12,26,9)", "20D Momentum"} <= osc_names


def test_compute_cagr_handles_valid_and_invalid_inputs() -> None:
    assert abs(compute_cagr(100, 121, 2) - 10.0) < 0.05  # type: ignore[operator]
    assert compute_cagr(0, 100, 2) is None
    assert compute_cagr(-50, 100, 2) is None
    assert compute_cagr(100, 200, 0) is None


def test_compute_pros_cons_and_peer_median() -> None:
    metrics = [
        FundamentalMetric(key="debt_to_equity", label="D/E", value=0.1, unit="ratio", available=True),
        FundamentalMetric(key="roe", label="ROE", value=24.0, unit="percent", available=True),
        FundamentalMetric(key="pe_ratio", label="P/E", value=52.0, unit="multiple", available=True),
    ]
    pros, cons = compute_pros_cons(metrics)
    assert any("leverage" in p.statement.lower() for p in pros)
    assert any("return on equity" in p.statement.lower() for p in pros)
    assert any("p/e" in c.statement.lower() for c in cons)

    peers = [
        PeerComparisonRow(symbol="A", name="A", exchange="NSE", pe_ratio=10.0, roe=12.0),
        PeerComparisonRow(symbol="B", name="B", exchange="NSE", pe_ratio=20.0, roe=18.0),
        PeerComparisonRow(symbol="C", name="C", exchange="NSE", pe_ratio=30.0, roe=None),
    ]
    med = compute_peer_median(peers)
    assert med is not None
    assert med.symbol == "MEDIAN"
    assert med.pe_ratio == 20.0
    assert med.roe == 15.0


def test_new_research_api_endpoints_on_demo_mode() -> None:
    cfg = Settings(market_data_provider="demo")
    app = create_app(settings=cfg, provider_manager=ProviderManager(cfg))
    with TestClient(app) as c:
        tech = c.get("/api/stocks/VELO/technicals?exchange=NSE")
        assert tech.status_code == 200
        assert tech.json()["pivots"]["pivot"] is not None

        fin = c.get("/api/stocks/VELO/financials?exchange=NSE")
        assert fin.status_code == 200
        assert fin.json()["quarterly_income"]["title"] == "Quarterly Results"

        peers = c.get("/api/stocks/VELO/peers?exchange=NSE")
        assert peers.status_code == 200

        csv_resp = c.get("/api/stocks/VELO/export.csv?exchange=NSE")
        assert csv_resp.status_code == 200
        assert "text/csv" in csv_resp.headers.get("content-type", "")
        assert "MarketLens Research Export" in csv_resp.text
