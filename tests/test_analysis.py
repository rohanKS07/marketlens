"""Tests for evidence-based price-movement analysis and claim validation."""

from __future__ import annotations

import pytest

from app.analysis.analyzer import analyze_price_movement
from app.analysis.validator import validate_interpretations
from app.config import Settings
from app.models import InterpretationItem, ObservationItem, RangeOption
from app.providers.demo import DemoProvider


def _sample_obs() -> list[ObservationItem]:
    return [
        ObservationItem(
            id="OBS-1",
            category="price_change",
            label="1M Price Change",
            statement="VELO rose by +82.50 INR (+5.29%), moving from 1560.00 to 1642.50.",
            value=5.29,
            unit="percent",
            source_name="Demo Source",
            is_demo=True,
        ),
        ObservationItem(
            id="OBS-2",
            category="volume",
            label="Elevated Volume",
            statement="Peak session volume reached 2.70x the window median.",
            value=2.70,
            unit="multiple",
            source_name="Demo Source",
            is_demo=True,
        ),
    ]


def test_validator_passes_well_cited_cautious_claim() -> None:
    obs = _sample_obs()
    interps = [
        InterpretationItem(
            id="INT-1",
            headline="Price rise coincided with elevated volume",
            explanation=(
                "The +5.29% move coincided with peak volume of 2.70x the median; "
                "this activity may have contributed to the shift, though causation is not proven."
            ),
            citation_ids=["OBS-1", "OBS-2"],
            confidence="moderate",
        )
    ]
    report = validate_interpretations(obs, interps)
    assert report.passed is True
    assert report.rejected_claims == []


def test_validator_rejects_missing_or_unknown_citations() -> None:
    obs = _sample_obs()
    missing = InterpretationItem(
        id="INT-1",
        headline="Uncited move",
        explanation="The move coincided with news.",
        citation_ids=[],
    )
    unknown = InterpretationItem(
        id="INT-2",
        headline="Bad ref",
        explanation="The move coincided with news.",
        citation_ids=["OBS-999"],
    )
    report = validate_interpretations(obs, [missing, unknown])
    assert report.passed is False
    assert len(report.rejected_claims) == 2


def test_validator_rejects_causal_overclaims_and_investment_advice() -> None:
    obs = _sample_obs()
    bad_claims = [
        InterpretationItem(
            id="INT-CAUSAL",
            headline="Overclaimed cause",
            explanation="The rally was directly caused by earnings.",
            citation_ids=["OBS-1"],
        ),
        InterpretationItem(
            id="INT-ADVICE",
            headline="Advice",
            explanation="Investors should buy now before it rises.",
            citation_ids=["OBS-1"],
        ),
        InterpretationItem(
            id="INT-URL",
            headline="Fake source",
            explanation="Confirmed at https://fake-news.example.com/article.",
            citation_ids=["OBS-1"],
        ),
        InterpretationItem(
            id="INT-NUM",
            headline="Hallucinated number",
            explanation="Revenue jumped 42.8% over the window.",
            citation_ids=["OBS-1"],
        ),
    ]
    report = validate_interpretations(obs, bad_claims)
    assert report.passed is False
    assert len(report.rejected_claims) == 4


@pytest.mark.asyncio
async def test_analyzer_grounds_active_demo_stock_and_flags_demo_mode() -> None:
    settings = Settings()
    provider = DemoProvider()
    hist = await provider.get_history("VELO", RangeOption.M1, "NSE")
    quote = await provider.get_quote("VELO", "NSE")
    events = await provider.get_events("VELO", "NSE")

    analysis = await analyze_price_movement(
        settings=settings,
        history=hist,
        quote=quote,
        events_response=events,
    )
    assert analysis.validation.passed is True
    assert analysis.meta.is_demo is True
    assert analysis.observations
    assert analysis.interpretations
    assert any("DEMO DATA NOTICE" in u for u in analysis.uncertainties)
    assert analysis.insufficient_evidence is False


@pytest.mark.asyncio
async def test_analyzer_detects_insufficient_evidence_for_flat_quiet_stock() -> None:
    settings = Settings()
    provider = DemoProvider()
    hist = await provider.get_history("TRVA", RangeOption.M1, "NSE")
    quote = await provider.get_quote("TRVA", "NSE")
    events = await provider.get_events("TRVA", "NSE")

    analysis = await analyze_price_movement(
        settings=settings,
        history=hist,
        quote=quote,
        events_response=events,
    )
    assert analysis.insufficient_evidence is True
    assert analysis.evidence_level == "insufficient"
    assert "Insufficient evidence" in analysis.summary


@pytest.mark.asyncio
async def test_analyzer_falls_back_when_llm_fails_validation() -> None:
    settings = Settings()
    provider = DemoProvider()
    hist = await provider.get_history("VELO", RangeOption.M1, "NSE")
    events = await provider.get_events("VELO", "NSE")

    async def bad_llm():
        return (
            "Guaranteed rally caused by secret deal!",
            [
                InterpretationItem(
                    id="INT-LLM-1",
                    headline="Speculative claim",
                    explanation="Price will rise because it was caused by insider buying of 99.5%.",
                    citation_ids=["OBS-99"],
                )
            ],
        )

    analysis = await analyze_price_movement(
        settings=settings,
        history=hist,
        events_response=events,
        llm_synthesizer=bad_llm,
    )
    assert analysis.validation.fallback_triggered is True
    assert analysis.validation.mode == "fallback_to_data_summary"
    assert "Guaranteed" not in analysis.summary
    assert any("discarded" in u.lower() for u in analysis.uncertainties)


@pytest.mark.asyncio
async def test_analyzer_accepts_llm_when_strictly_grounded() -> None:
    settings = Settings()
    provider = DemoProvider()
    hist = await provider.get_history("VELO", RangeOption.M1, "NSE")
    events = await provider.get_events("VELO", "NSE")

    async def good_llm():
        return (
            "Verified summary referencing supplied demo observations.",
            [
                InterpretationItem(
                    id="INT-LLM-1",
                    headline="Observed timing overlap",
                    explanation="Observed trading shifts coincided with dated records in the supplied evidence.",
                    citation_ids=["OBS-1"],
                    confidence="low",
                )
            ],
        )

    analysis = await analyze_price_movement(
        settings=settings,
        history=hist,
        events_response=events,
        llm_synthesizer=good_llm,
    )
    assert analysis.validation.passed is True
    assert analysis.validation.mode == "llm_verified"
    assert analysis.validation.fallback_triggered is False
