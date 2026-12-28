"""Deterministic, evidence-grounded price-movement analyzer.

Strictly separates:
1. Verified observations (direct measurements & sourced events).
2. Data-supported interpretations (hedged phrasing + explicit citation_ids).
3. Uncertainties & limitations (freshness, missing feeds, unmeasured macro factors).

If evidence is insufficient (e.g., flat move, missing events, short history),
explicitly states that there is insufficient evidence to explain the movement.
"""

from __future__ import annotations

import math
import statistics
from datetime import timedelta

from app.analysis.llm_adapter import synthesize_with_llm
from app.analysis.validator import validate_interpretations
from app.config import Settings
from app.models import (
    DataStatus,
    EventsResponse,
    HistoryResponse,
    InterpretationItem,
    ObservationItem,
    PriceMovementAnalysis,
    PricePoint,
    Quote,
    SourceMeta,
)
from app.providers.base import utc_now


def _period_return(points: list[PricePoint]) -> float | None:
    if len(points) < 2 or not points[0].close:
        return None
    return round(((points[-1].close - points[0].close) / points[0].close) * 100.0, 2)


def _daily_returns(points: list[PricePoint]) -> list[float]:
    rets: list[float] = []
    for i in range(1, len(points)):
        prev_c = points[i - 1].close
        if prev_c and prev_c > 0:
            rets.append((points[i].close - prev_c) / prev_c)
    return rets


def _annualized_vol_pct(returns: list[float]) -> float | None:
    if len(returns) < 5:
        return None
    return round(statistics.pstdev(returns) * math.sqrt(252) * 100.0, 1)


def _align_benchmark_return(
    stock_points: list[PricePoint], bench_points: list[PricePoint]
) -> float | None:
    if len(stock_points) < 2 or len(bench_points) < 2:
        return None
    start_date = stock_points[0].date
    end_date = stock_points[-1].date
    by_date = {p.date: p.close for p in bench_points if p.close}
    start_val = by_date.get(start_date) or bench_points[0].close
    end_val = by_date.get(end_date) or bench_points[-1].close
    if not start_val:
        return None
    return round(((end_val - start_val) / start_val) * 100.0, 2)


async def analyze_price_movement(
    *,
    settings: Settings,
    history: HistoryResponse,
    quote: Quote | None = None,
    events_response: EventsResponse | None = None,
    llm_synthesizer=None,
) -> PriceMovementAnalysis:
    """Produce a validated, transparent price-movement analysis."""
    points = history.points
    is_demo = history.meta.is_demo
    currency_label = history.currency or (quote.currency if quote else None) or ""
    source_name = history.meta.source_name
    source_url = history.meta.source_url

    uncertainties: list[str] = []
    limitations: list[str] = [
        "Price movement analysis identifies temporal coincidence and statistical context; it cannot independently prove market causation.",
        "Unobserved factors such as institutional flows, macro rate expectations, FX shifts, and off-exchange positioning are outside this dataset.",
    ]
    if is_demo:
        uncertainties.append(
            "DEMO DATA NOTICE: All prices, volumes, benchmarks, and events in this view are synthetic fixtures for fictional companies and are excluded from real-world market analysis."
        )
    if history.meta.data_status in (DataStatus.DELAYED, DataStatus.END_OF_DAY, DataStatus.CACHED):
        uncertainties.append(
            f"Underlying price series is labeled '{history.meta.data_status.value}'; intraday volatility and after-hours moves may not be reflected."
        )
    if history.meta.is_stale:
        uncertainties.append(
            "The latest price timestamp is flagged as stale relative to the configured freshness window."
        )

    observations: list[ObservationItem] = []
    interpretations: list[InterpretationItem] = []

    if len(points) < 2:
        reason = "Insufficient historical price observations were returned by the data provider to assess movement."
        validation = validate_interpretations([], [], mode="deterministic_verified")
        return PriceMovementAnalysis(
            symbol=history.symbol,
            exchange=history.exchange,
            range=history.range,
            evidence_level="insufficient",
            insufficient_evidence=True,
            insufficient_reason=reason,
            summary="Insufficient evidence to explain price movement.",
            observations=[],
            interpretations=[],
            uncertainties=uncertainties + [reason],
            limitations=limitations,
            validation=validation,
            meta=history.meta,
        )

    start_pt = points[0]
    end_pt = points[-1]
    period_str = f"{start_pt.date} to {end_pt.date}"
    abs_change = round(end_pt.close - start_pt.close, 2)
    pct_change = round((abs_change / start_pt.close) * 100.0, 2) if start_pt.close else 0.0
    direction = "rose" if abs_change > 0 else ("declined" if abs_change < 0 else "was unchanged")

    # 1. Core price-change observation
    obs_price = ObservationItem(
        id="OBS-1",
        category="price_change",
        label=f"{history.range.value} Price Change",
        statement=(
            f"{history.symbol} {direction} by {abs_change:+.2f} {currency_label} "
            f"({pct_change:+.2f}%), moving from {start_pt.close:.2f} to {end_pt.close:.2f}."
        ).replace("  ", " "),
        value=pct_change,
        unit="percent",
        timestamp=end_pt.timestamp,
        period=period_str,
        source_name=source_name,
        source_url=source_url,
        is_demo=is_demo,
    )
    observations.append(obs_price)

    # 2. Range position observation (high/low span)
    highs = [p.high if p.high is not None else p.close for p in points]
    lows = [p.low if p.low is not None else p.close for p in points]
    p_high = max(highs)
    p_low = min(lows)
    span = p_high - p_low
    position_pct = round(((end_pt.close - p_low) / span) * 100.0, 1) if span > 0 else None
    obs_range = ObservationItem(
        id="OBS-2",
        category="range_position",
        label="Range High / Low",
        statement=(
            f"Trading range spanned {p_low:.2f} to {p_high:.2f}"
            + (
                f", closing at the {position_pct:.1f}% mark of that window."
                if position_pct is not None
                else "."
            )
        ),
        value=position_pct,
        unit="percent",
        timestamp=end_pt.timestamp,
        period=period_str,
        source_name=source_name,
        source_url=source_url,
        is_demo=is_demo,
    )
    observations.append(obs_range)

    # 3. Volume anomaly detection
    vol_points = [p for p in points if p.volume is not None and p.volume > 0]
    volume_spike_obs: ObservationItem | None = None
    if len(vol_points) >= 5:
        vols = [p.volume for p in vol_points if p.volume is not None]
        median_vol = statistics.median(vols)
        peak_pt = max(vol_points, key=lambda p: p.volume or 0)
        if median_vol > 0 and peak_pt.volume is not None:
            ratio = round(peak_pt.volume / median_vol, 2)
            # Measure same-day price move on peak volume day if possible
            idx_peak = next((i for i, p in enumerate(points) if p.date == peak_pt.date), -1)
            day_move_str = ""
            if idx_peak > 0 and points[idx_peak - 1].close:
                dm = ((points[idx_peak].close - points[idx_peak - 1].close) / points[idx_peak - 1].close) * 100.0
                day_move_str = f" (session close move: {dm:+.2f}%)"
            if ratio >= 1.65:
                obs_vol = ObservationItem(
                    id=f"OBS-{len(observations) + 1}",
                    category="volume",
                    label="Elevated Trading Volume",
                    statement=(
                        f"Peak session volume on {peak_pt.date} reached {peak_pt.volume:,} shares, "
                        f"which was {ratio:.2f}x the window median of {int(round(median_vol)):,}{day_move_str}."
                    ),
                    value=ratio,
                    unit="multiple",
                    timestamp=peak_pt.timestamp,
                    period=peak_pt.date,
                    source_name=source_name,
                    source_url=source_url,
                    is_demo=is_demo,
                )
                observations.append(obs_vol)
                volume_spike_obs = obs_vol

    # 4. Volatility context
    rets = _daily_returns(points)
    ann_vol = _annualized_vol_pct(rets)
    if ann_vol is not None:
        observations.append(
            ObservationItem(
                id=f"OBS-{len(observations) + 1}",
                category="volatility",
                label="Realized Volatility",
                statement=f"Annualized close-to-close volatility across {len(rets)} sessions was {ann_vol:.1f}%.",
                value=ann_vol,
                unit="percent",
                timestamp=end_pt.timestamp,
                period=period_str,
                source_name=source_name,
                source_url=source_url,
                is_demo=is_demo,
            )
        )

    # 5. Market benchmark comparison (when sourced)
    bench_obs: ObservationItem | None = None
    if history.benchmark and len(history.benchmark.points) >= 2:
        b_ret = _align_benchmark_return(points, history.benchmark.points)
        if b_ret is not None:
            spread = round(pct_change - b_ret, 2)
            rel_word = "outperformed" if spread > 0 else ("underperformed" if spread < 0 else "matched")
            bench_obs = ObservationItem(
                id=f"OBS-{len(observations) + 1}",
                category="benchmark_relative",
                label=f"vs {history.benchmark.symbol}",
                statement=(
                    f"{history.benchmark.name} moved {b_ret:+.2f}% over the same window; "
                    f"{history.symbol} {rel_word} the index by {spread:+.2f} percentage points."
                ),
                value=spread,
                unit="percentage_points",
                timestamp=end_pt.timestamp,
                period=period_str,
                source_name=history.benchmark.meta.source_name,
                source_url=history.benchmark.meta.source_url,
                is_demo=history.benchmark.meta.is_demo,
            )
            observations.append(bench_obs)
    else:
        uncertainties.append("No broader market benchmark series was available from this provider for relative comparison.")

    # 6. Sector benchmark comparison (when sourced)
    sec_obs: ObservationItem | None = None
    if history.sector_benchmark and len(history.sector_benchmark.points) >= 2:
        s_ret = _align_benchmark_return(points, history.sector_benchmark.points)
        if s_ret is not None:
            spread = round(pct_change - s_ret, 2)
            rel_word = "outperformed" if spread > 0 else ("underperformed" if spread < 0 else "matched")
            sec_obs = ObservationItem(
                id=f"OBS-{len(observations) + 1}",
                category="sector_relative",
                label=f"vs {history.sector_benchmark.symbol}",
                statement=(
                    f"{history.sector_benchmark.name} moved {s_ret:+.2f}% over the same window; "
                    f"{history.symbol} {rel_word} its sector index by {spread:+.2f} percentage points."
                ),
                value=spread,
                unit="percentage_points",
                timestamp=end_pt.timestamp,
                period=period_str,
                source_name=history.sector_benchmark.meta.source_name,
                source_url=history.sector_benchmark.meta.source_url,
                is_demo=history.sector_benchmark.meta.is_demo,
            )
            observations.append(sec_obs)

    # 7. Chronologically aligned sourced events/filings
    aligned_event_obs: list[ObservationItem] = []
    if events_response is None or events_response.meta.data_status == DataStatus.UNAVAILABLE:
        uncertainties.append(
            "No authorized company announcements, filings, or news feed was available to evaluate event alignment."
        )
    else:
        start_bound = start_pt.timestamp - timedelta(days=2)
        end_bound = end_pt.timestamp + timedelta(days=1)
        matching_events = [
            ev
            for ev in events_response.events
            if start_bound <= ev.published_at <= end_bound
        ]
        if not matching_events:
            uncertainties.append(
                f"No sourced company filings or announcements fell within {period_str}."
            )
        for ev in matching_events[:5]:
            ev_obs = ObservationItem(
                id=f"OBS-{len(observations) + 1}",
                category="event",
                label=f"{ev.category.replace('_', ' ').title()} ({ev.published_at.strftime('%Y-%m-%d')})",
                statement=f"{ev.title}" + (f" — {ev.summary}" if ev.summary else ""),
                timestamp=ev.published_at,
                period=ev.period_label or ev.published_at.strftime("%Y-%m-%d"),
                source_name=ev.source_name,
                source_url=ev.source_url,
                is_demo=ev.is_demo,
            )
            observations.append(ev_obs)
            aligned_event_obs.append(ev_obs)

    # Determine whether we have meaningful evidence to interpret
    is_flat_move = abs(pct_change) < 1.25
    has_signal = bool(aligned_event_obs or volume_spike_obs)
    insufficient = (is_flat_move and not has_signal) or (
        not aligned_event_obs and volume_spike_obs is None and bench_obs is None
    )

    insufficient_reason: str | None = None
    if insufficient:
        if is_flat_move and not has_signal:
            insufficient_reason = (
                f"Price moved only {pct_change:+.2f}% with no elevated trading volume "
                "and no sourced announcements or filings during this window."
            )
        else:
            insufficient_reason = (
                "No sourced announcements, volume anomalies, or benchmark comparisons "
                "were available to contextualize this price movement."
            )
        evidence_level = "insufficient"
        summary = f"Insufficient evidence to explain {history.symbol}'s movement over {history.range.value}."
        interpretations.append(
            InterpretationItem(
                id="INT-1",
                headline="Insufficient observable catalysts in window",
                explanation=(
                    f"Over {period_str}, {history.symbol} moved {pct_change:+.2f}%, "
                    "but available sourced data does not contain sufficient event or volume signals "
                    "to associate that move with a specific factor."
                ),
                citation_ids=[obs_price.id] + ([obs_range.id] if obs_range else []),
                confidence="insufficient",
                time_period=period_str,
                caveat="Absence of evidence in this feed does not mean no external market information existed.",
            )
        )
    else:
        # Build cautious, strictly grounded interpretations
        if aligned_event_obs and volume_spike_obs is not None:
            cite_ids = [obs_price.id, volume_spike_obs.id] + [e.id for e in aligned_event_obs[:2]]
            interpretations.append(
                InterpretationItem(
                    id=f"INT-{len(interpretations) + 1}",
                    headline="Price and volume activity coincided with dated disclosures",
                    explanation=(
                        f"The {pct_change:+.2f}% move over {period_str} coincided with "
                        f"elevated trading volume ({volume_spike_obs.value:.2f}x window median) "
                        "and sourced company event(s) inside the same period. These factors may have "
                        "contributed to investor repositioning, though timing alone does not establish causation."
                    ),
                    citation_ids=cite_ids,
                    confidence="moderate",
                    time_period=period_str,
                    caveat="Multiple concurrent factors may interact; no single event should be treated as the sole driver.",
                )
            )
        elif aligned_event_obs:
            cite_ids = [obs_price.id] + [e.id for e in aligned_event_obs[:2]]
            interpretations.append(
                InterpretationItem(
                    id=f"INT-{len(interpretations) + 1}",
                    headline="Dated corporate event(s) occurred during the period",
                    explanation=(
                        f"Sourced disclosure(s) overlapped with {history.symbol}'s "
                        f"{pct_change:+.2f}% price change during {period_str}. While the event(s) "
                        "may have contributed to market reaction, independent confirmation would be needed "
                        "to establish a direct causal link."
                    ),
                    citation_ids=cite_ids,
                    confidence="low",
                    time_period=period_str,
                    caveat="Check exact release timestamp relative to exchange hours before drawing conclusions.",
                )
            )
        elif volume_spike_obs is not None:
            interpretations.append(
                InterpretationItem(
                    id=f"INT-{len(interpretations) + 1}",
                    headline="Volume surge without a matching disclosure in this feed",
                    explanation=(
                        f"Trading volume peaked at {volume_spike_obs.value:.2f}x the median "
                        f"alongside a {pct_change:+.2f}% period move over {period_str}. "
                        "Without aligned filings in the current feed, this activity may reflect "
                        "untracked news, sector rotation, or institutional rebalancing."
                    ),
                    citation_ids=[obs_price.id, volume_spike_obs.id],
                    confidence="low",
                    time_period=period_str,
                    caveat="Elevated volume shows heightened participation, not the underlying motive.",
                )
            )

        if bench_obs is not None or sec_obs is not None:
            rel_ids = [obs_price.id]
            parts: list[str] = []
            if bench_obs is not None:
                rel_ids.append(bench_obs.id)
                parts.append(
                    f"broad market benchmark ({bench_obs.value:+.2f} pp relative)"
                )
            if sec_obs is not None:
                rel_ids.append(sec_obs.id)
                parts.append(
                    f"sector benchmark ({sec_obs.value:+.2f} pp relative)"
                )
            interpretations.append(
                InterpretationItem(
                    id=f"INT-{len(interpretations) + 1}",
                    headline="Comparison against broader market and sector context",
                    explanation=(
                        f"Relative to the {' and '.join(parts)}, the {pct_change:+.2f}% change "
                        "suggests how much of the move aligned with index-level shifts versus "
                        "company-specific movement during this window."
                    ),
                    citation_ids=rel_ids,
                    confidence="moderate" if (bench_obs and sec_obs) else "low",
                    time_period=period_str,
                    caveat="Simple return spreads do not adjust for beta, dividend reinvestment, or FX exposure.",
                )
            )

        evidence_level = (
            "moderate" if (aligned_event_obs and (volume_spike_obs or bench_obs)) else "limited"
        )
        summary = (
            f"{history.symbol} moved {pct_change:+.2f}% over {history.range.value} ({period_str}). "
            f"Available evidence is {evidence_level}: {len(observations)} verified observation(s) "
            f"and {len(aligned_event_obs)} aligned disclosure(s)."
        )

    # Optional LLM synthesis with strict post-generation claim validation
    validation = validate_interpretations(
        observations, interpretations, mode="deterministic_verified"
    )
    if settings.has_llm_config() or llm_synthesizer is not None:
        synth_fn = llm_synthesizer or (
            lambda: synthesize_with_llm(settings, history.symbol, observations)
        )
        llm_draft = await synth_fn()
        if llm_draft is not None:
            llm_summary, llm_interps = llm_draft
            llm_check = validate_interpretations(
                observations, llm_interps, mode="llm_verified"
            )
            if llm_check.passed and llm_interps:
                summary = llm_summary
                interpretations = llm_interps
                validation = llm_check
            else:
                # Reject unverified LLM output and fall back cleanly to deterministic summary
                validation = validation.model_copy(
                    update={
                        "fallback_triggered": True,
                        "mode": "fallback_to_data_summary",
                        "rejected_claims": llm_check.rejected_claims,
                        "notes": validation.notes
                        + [
                            "Optional LLM draft failed citation/grounding validation and was rejected. Displaying verified deterministic data summary instead."
                        ],
                    }
                )
                uncertainties.append(
                    "Automated narrative synthesis was discarded because one or more claims lacked valid citations or used unsupported language."
                )

    return PriceMovementAnalysis(
        symbol=history.symbol,
        exchange=history.exchange,
        range=history.range,
        period_start=start_pt.date,
        period_end=end_pt.date,
        price_change=abs_change,
        price_change_percent=pct_change,
        evidence_level=evidence_level,  # type: ignore[arg-type]
        insufficient_evidence=insufficient,
        insufficient_reason=insufficient_reason,
        summary=summary,
        observations=observations,
        interpretations=interpretations,
        uncertainties=uncertainties,
        limitations=limitations,
        validation=validation,
        meta=history.meta.model_copy(update={"fetched_at": utc_now()}),
    )
