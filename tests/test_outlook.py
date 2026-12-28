"""Tests for directional price-driver classification and Future Scope scenario outlook."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.analysis.outlook import build_future_scope, build_price_drivers
from app.config import Settings
from app.main import create_app
from app.models import DataStatus, FundamentalMetric, Fundamentals, ObservationItem, SourceMeta
from app.providers.manager import ProviderManager


def _meta(is_demo: bool = False) -> SourceMeta:
    return SourceMeta(
        provider_id="test",
        source_name="Test Source",
        data_status=DataStatus.DEMO if is_demo else DataStatus.END_OF_DAY,
        is_demo=is_demo,
        fetched_at=datetime.now(timezone.utc),
    )


def test_build_price_drivers_classifies_upward_downward_and_context() -> None:
    obs = [
        ObservationItem(
            id="OBS-1",
            category="price_change",
            label="1M Price Change",
            statement="TEST.NS declined by -8.50%.",
            value=-8.5,
            source_name="Test",
        ),
        ObservationItem(
            id="OBS-2",
            category="benchmark_relative",
            label="vs ^NSEI",
            statement="NIFTY 50 moved -2.0%; TEST.NS underperformed by -6.50 percentage points.",
            value=-6.5,
            source_name="Test",
        ),
        ObservationItem(
            id="OBS-3",
            category="event",
            label="News",
            statement="Company faces steep annual decline amid tariff headwind.",
            source_name="Test News",
        ),
        ObservationItem(
            id="OBS-4",
            category="event",
            label="News",
            statement="Company signs major expansion partnership in clean energy.",
            source_name="Test News",
        ),
        ObservationItem(
            id="OBS-5",
            category="volume",
            label="Volume Spike",
            statement="Volume reached 2.4x median.",
            value=2.4,
            source_name="Test",
        ),
    ]
    drivers, summary = build_price_drivers(
        symbol="TEST.NS",
        price_change_pct=-8.5,
        observations=obs,
    )
    assert "declined (-8.50%)" in summary
    directions = {d.direction for d in drivers}
    assert directions == {"upward", "downward", "context"}
    # Every driver keeps non-causal, cautious phrasing
    joined = " ".join(d.reasoning.lower() for d in drivers)
    assert "caused by" not in joined
    assert "buy now" not in joined
    assert "price target" not in joined


def test_build_future_scope_returns_balanced_non_advisory_scenarios() -> None:
    fund = Fundamentals(
        symbol="TEST.NS",
        exchange="NSE",
        currency="INR",
        metrics=[
            FundamentalMetric(key="revenue_growth_yoy", label="Rev Growth", value=18.5, unit="percent", available=True),
            FundamentalMetric(key="roe", label="ROE", value=19.0, unit="percent", available=True),
            FundamentalMetric(key="debt_to_equity", label="D/E", value=0.25, unit="ratio", available=True),
            FundamentalMetric(key="pe_ratio", label="P/E", value=42.0, unit="multiple", available=True),
            FundamentalMetric(key="operating_margin", label="Op Margin", value=21.0, unit="percent", available=True),
        ],
        meta=_meta(is_demo=False),
    )
    report = build_future_scope(
        symbol="TEST.NS",
        exchange="NSE",
        profile=None,
        fundamentals=fund,
        financials=None,
        technicals=None,
        peers=None,
        meta=_meta(is_demo=False),
    )
    assert report.data_completeness == "moderate"
    assert [s.scenario for s in report.scenarios] == ["bull", "base", "bear"]
    assert report.growth_drivers
    assert report.key_risks
    assert report.monitor_next
    full_text = (
        report.headline
        + " ".join(s.thesis for s in report.scenarios)
        + " ".join(c for s in report.scenarios for c in s.key_conditions)
    ).lower()
    assert "buy recommendation" not in full_text
    assert "guaranteed" not in full_text


def test_analysis_and_outlook_endpoints_return_drivers_and_scenarios() -> None:
    cfg = Settings(market_data_provider="demo")
    app = create_app(settings=cfg, provider_manager=ProviderManager(cfg))
    with TestClient(app) as c:
        a = c.get("/api/stocks/VELO/analysis?range=1M&exchange=NSE")
        assert a.status_code == 200
        a_json = a.json()
        assert a_json["directional_summary"]
        assert a_json["drivers"]

        o = c.get("/api/stocks/VELO/outlook?exchange=NSE")
        assert o.status_code == 200
        o_json = o.json()
        assert len(o_json["scenarios"]) == 3
        assert any("DEMO DATA NOTICE" in u for u in o_json["uncertainties"])
