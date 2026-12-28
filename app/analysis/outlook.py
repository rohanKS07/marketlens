"""Evidence-grounded directional price-driver breakdown and future-scope scenario engine.

Design principles:
- Strictly grounded in verified observations, sourced news headlines, real financial
  statements, valuation ratios, technical indicators, and peer medians.
- Uses cautious, non-causal language ("coincided with", "may have weighed on",
  "may have supported") and NEVER invents events, target prices, or buy/sell calls.
- Condition-based Bull / Base / Bear scenarios describe *what conditions would drive*
  each path rather than predicting future stock prices.
"""

from __future__ import annotations

import re

from app.models import (
    CompanyProfile,
    Fundamentals,
    FutureScopeReport,
    ObservationItem,
    OutlookFactor,
    PeerComparisonResponse,
    PriceDriverItem,
    ScenarioOutlook,
    SourceMeta,
    StockFinancialsResponse,
    TechnicalSummaryResponse,
)

# Transparent headline keyword-theme classifiers (labeled as theme tags, not proven causality)
_POSITIVE_THEMES: tuple[tuple[str, str], ...] = (
    (r"\b(profit jump|record profit|beats? estimate|revenue surge|strong earnings|margin expansion|raises? guidance)\b", "Earnings Strength"),
    (r"\b(order win|wins? contract|deal signed|partnership|expansion|redevelop|launches?|approval|clearance|acquire|investment)\b", "Expansion / Deals"),
    (r"\b(dividend|buyback|bonus share|stock split|upgrade|outperform)\b", "Shareholder / Analyst"),
)

_NEGATIVE_THEMES: tuple[tuple[str, str], ...] = (
    (r"\b(steepest.*decline|slump|plunge|tumble|falls?|drop|selloff|sell-off|losses?|miss(es)? estimate|weak earnings|cuts? guidance|decline)\b", "Price / Earnings Weakness"),
    (r"\b(penalty|fine|probe|investigation|lawsuit|litigation|tariff|sanction|downgrade|outage|delay|deferral|headwind|pressure)\b", "Risk / Regulatory"),
    (r"\b(debt concern|default|slippage|downturn|slowdown|layoff)\b", "Operational Caution"),
)


def _classify_headline(text: str) -> tuple[str, str]:
    low = text.lower()
    for pattern, tag in _POSITIVE_THEMES:
        if re.search(pattern, low):
            return "upward", tag
    for pattern, tag in _NEGATIVE_THEMES:
        if re.search(pattern, low):
            return "downward", tag
    return "context", "Corporate / Market News"


def build_price_drivers(
    *,
    symbol: str,
    price_change_pct: float | None,
    observations: list[ObservationItem],
    technicals: TechnicalSummaryResponse | None = None,
    fundamentals: Fundamentals | None = None,
) -> tuple[list[PriceDriverItem], str]:
    """Classify observed factors into upward tailwinds, downward headwinds, and context."""
    drivers: list[PriceDriverItem] = []

    for obs in observations:
        if obs.category == "benchmark_relative" and obs.value is not None:
            if obs.value <= -1.0:
                drivers.append(
                    PriceDriverItem(
                        direction="downward",
                        category="market",
                        theme_tag="Relative Weakness",
                        title=f"Lagged broad market benchmark by {abs(obs.value):.2f} pp",
                        reasoning=(
                            f"Company-specific pressure may have weighed on {symbol}: "
                            f"{obs.statement} This points to stock-specific factors beyond the broader index alone."
                        ),
                        citation_ids=[obs.id],
                        source_name=obs.source_name,
                        source_url=obs.source_url,
                        timestamp=obs.timestamp,
                    )
                )
            elif obs.value >= 1.0:
                drivers.append(
                    PriceDriverItem(
                        direction="upward",
                        category="market",
                        theme_tag="Relative Strength",
                        title=f"Outperformed broad market benchmark by {obs.value:.2f} pp",
                        reasoning=(
                            f"Relative strength may have reflected positive company-specific sentiment: "
                            f"{obs.statement}"
                        ),
                        citation_ids=[obs.id],
                        source_name=obs.source_name,
                        source_url=obs.source_url,
                        timestamp=obs.timestamp,
                    )
                )
            else:
                drivers.append(
                    PriceDriverItem(
                        direction="context",
                        category="market",
                        theme_tag="In-Line With Market",
                        title="Moved broadly in line with market index",
                        reasoning=obs.statement,
                        citation_ids=[obs.id],
                        source_name=obs.source_name,
                        source_url=obs.source_url,
                        timestamp=obs.timestamp,
                    )
                )
        elif obs.category == "sector_relative" and obs.value is not None:
            if obs.value <= -1.0:
                drivers.append(
                    PriceDriverItem(
                        direction="downward",
                        category="sector",
                        theme_tag="Sector Lag",
                        title=f"Trailed sector index by {abs(obs.value):.2f} pp",
                        reasoning=(
                            f"Movement lagged sector peers over the same window ({obs.statement}), "
                            "suggesting headwinds may be more company-specific than sector-wide."
                        ),
                        citation_ids=[obs.id],
                        source_name=obs.source_name,
                        source_url=obs.source_url,
                        timestamp=obs.timestamp,
                    )
                )
            elif obs.value >= 1.0:
                drivers.append(
                    PriceDriverItem(
                        direction="upward",
                        category="sector",
                        theme_tag="Sector Leadership",
                        title=f"Outpaced sector index by {obs.value:.2f} pp",
                        reasoning=f"{obs.statement} Company-level factors may have supported outperformance vs sector peers.",
                        citation_ids=[obs.id],
                        source_name=obs.source_name,
                        source_url=obs.source_url,
                        timestamp=obs.timestamp,
                    )
                )
        elif obs.category == "volume" and obs.value is not None:
            drivers.append(
                PriceDriverItem(
                    direction="context",
                    category="volume",
                    theme_tag="Volume Surge",
                    title=f"Trading activity spiked to {obs.value:.2f}x median",
                    reasoning=(
                        f"{obs.statement} Higher turnover indicates heightened investor participation "
                        "and repositioning, though volume alone does not indicate who drove the move."
                    ),
                    citation_ids=[obs.id],
                    source_name=obs.source_name,
                    source_url=obs.source_url,
                    timestamp=obs.timestamp,
                )
            )
        elif obs.category == "event":
            direction, tag = _classify_headline(obs.statement)
            verb = (
                "may have supported positive sentiment"
                if direction == "upward"
                else ("may have weighed on sentiment" if direction == "downward" else "coincided with this trading window")
            )
            drivers.append(
                PriceDriverItem(
                    direction=direction,  # type: ignore[arg-type]
                    category="news_theme",
                    theme_tag=tag,
                    title=obs.label,
                    reasoning=(
                        f"{obs.statement} — Headline theme tag ({tag}) {verb}; "
                        "temporal overlap does not by itself prove direct causation."
                    ),
                    citation_ids=[obs.id],
                    source_name=obs.source_name,
                    source_url=obs.source_url,
                    timestamp=obs.timestamp,
                )
            )

    # Add concise technical momentum context if available
    if technicals is not None and (technicals.bullish_count + technicals.bearish_count) > 0:
        if technicals.bearish_count > technicals.bullish_count + 1:
            drivers.append(
                PriceDriverItem(
                    direction="downward",
                    category="technical",
                    theme_tag="Technical Momentum",
                    title=f"Trading below key moving averages ({technicals.bearish_count} bearish vs {technicals.bullish_count} bullish readings)",
                    reasoning=(
                        "Sustained closes beneath short- and medium-term moving averages often coincide "
                        "with cautious institutional positioning or profit-taking pressure."
                    ),
                    citation_ids=["OBS-1"] if any(o.id == "OBS-1" for o in observations) else [],
                    source_name=technicals.meta.source_name,
                )
            )
        elif technicals.bullish_count > technicals.bearish_count + 1:
            drivers.append(
                PriceDriverItem(
                    direction="upward",
                    category="technical",
                    theme_tag="Technical Momentum",
                    title=f"Trading above key moving averages ({technicals.bullish_count} bullish vs {technicals.bearish_count} bearish readings)",
                    reasoning=(
                        "Price holding above moving averages coincides with constructive trend momentum, "
                        "though past technical trends do not guarantee future continuation."
                    ),
                    citation_ids=["OBS-1"] if any(o.id == "OBS-1" for o in observations) else [],
                    source_name=technicals.meta.source_name,
                )
            )

    # Add concise fundamental backdrop note when valuation/growth ratios exist
    if fundamentals and fundamentals.metrics:
        by_key = {m.key: m.value for m in fundamentals.metrics if m.available and m.value is not None}
        pe = by_key.get("pe_ratio")
        rev_g = by_key.get("revenue_growth_yoy")
        if rev_g is not None and rev_g >= 15.0:
            drivers.append(
                PriceDriverItem(
                    direction="upward",
                    category="fundamental",
                    theme_tag="Growth Backdrop",
                    title=f"Strong YoY revenue growth backdrop ({rev_g:.1f}%)",
                    reasoning="Double-digit top-line expansion provides fundamental support when sustained alongside stable margins.",
                    citation_ids=["OBS-1"] if any(o.id == "OBS-1" for o in observations) else [],
                    source_name=fundamentals.meta.source_name,
                )
            )
        if pe is not None and pe >= 45.0:
            drivers.append(
                PriceDriverItem(
                    direction="downward",
                    category="valuation",
                    theme_tag="Valuation Sensitivity",
                    title=f"Elevated P/E multiple ({pe:.1f}x) heightens sensitivity",
                    reasoning="Higher valuation multiples leave less margin for disappointment if earnings growth slows or rates rise.",
                    citation_ids=["OBS-1"] if any(o.id == "OBS-1" for o in observations) else [],
                    source_name=fundamentals.meta.source_name,
                )
            )

    up_count = sum(1 for d in drivers if d.direction == "upward")
    down_count = sum(1 for d in drivers if d.direction == "downward")
    if price_change_pct is None:
        summary = "Directional summary unavailable due to missing price history."
    elif price_change_pct < -1.0:
        summary = (
            f"Why {symbol} declined ({price_change_pct:+.2f}%): {down_count} downward pressure factor(s) "
            f"and {up_count} offsetting positive factor(s) coincided with this window."
        )
    elif price_change_pct > 1.0:
        summary = (
            f"Why {symbol} rose ({price_change_pct:+.2f}%): {up_count} supportive factor(s) "
            f"and {down_count} offsetting headwind(s) coincided with this window."
        )
    else:
        summary = (
            f"Why {symbol} traded sideways ({price_change_pct:+.2f}%): price stayed range-bound "
            f"with {up_count} upward, {down_count} downward, and balanced context factors."
        )

    return drivers, summary


def build_future_scope(
    *,
    symbol: str,
    exchange: str,
    profile: CompanyProfile | None,
    fundamentals: Fundamentals | None,
    financials: StockFinancialsResponse | None,
    technicals: TechnicalSummaryResponse | None,
    peers: PeerComparisonResponse | None,
    meta: SourceMeta,
) -> FutureScopeReport:
    """Build a structured, non-advisory Future Scope & Bull/Base/Bear scenario framework."""
    sector = profile.sector if profile else (peers.sector if peers else None)
    by_key = (
        {m.key: m.value for m in fundamentals.metrics if m.available and m.value is not None}
        if fundamentals
        else {}
    )
    growth_map: dict[str, float] = {}
    if financials and financials.growth_metrics:
        for g in financials.growth_metrics:
            if g.value_percent is not None:
                growth_map[f"{g.category}:{g.period}"] = g.value_percent

    growth_drivers: list[OutlookFactor] = []
    key_risks: list[OutlookFactor] = []
    monitor_next: list[OutlookFactor] = []
    uncertainties: list[str] = [
        "Macroeconomic shifts (interest rates, inflation, currency, commodity prices) can alter trajectories independent of company fundamentals.",
        "Historical financials and multi-year CAGRs describe past performance and do not guarantee future growth.",
    ]
    if meta.is_demo:
        uncertainties.insert(
            0,
            "DEMO DATA NOTICE: This outlook uses synthetic demo figures for fictional companies and must not be used for real-world decisions.",
        )

    # 1. Growth Drivers
    rev_g = by_key.get("revenue_growth_yoy")
    sales_cagr = growth_map.get("sales:3Y CAGR") or growth_map.get("sales:1Y / YoY")
    profit_cagr = growth_map.get("profit:3Y CAGR") or growth_map.get("profit:1Y / YoY")
    roe = by_key.get("roe")
    op_m = by_key.get("operating_margin")
    de = by_key.get("debt_to_equity")
    pe = by_key.get("pe_ratio")
    pb = by_key.get("pb_ratio")
    beta = by_key.get("beta")
    div_y = by_key.get("dividend_yield")

    if rev_g is not None and rev_g > 5:
        growth_drivers.append(
            OutlookFactor(
                kind="growth_driver",
                title="Top-line revenue expansion",
                reasoning=f"Latest reported YoY revenue growth of {rev_g:.1f}% indicates active demand across core business segments.",
                metric_reference=f"Rev Growth YoY: {rev_g:.1f}%",
            )
        )
    if sales_cagr is not None and sales_cagr > 4:
        growth_drivers.append(
            OutlookFactor(
                kind="growth_driver",
                title="Multi-year compounding track record",
                reasoning=f"Sustained historical sales compounding ({sales_cagr:.1f}%) demonstrates capacity to scale revenue across cycles.",
                metric_reference=f"Sales CAGR: {sales_cagr:.1f}%",
            )
        )
    if profit_cagr is not None and profit_cagr > 5:
        growth_drivers.append(
            OutlookFactor(
                kind="growth_driver",
                title="Earnings compounding momentum",
                reasoning=f"Profit growth ({profit_cagr:.1f}%) supports reinvestment capacity and long-term intrinsic value build-up if sustained.",
                metric_reference=f"Profit Growth: {profit_cagr:.1f}%",
            )
        )
    if roe is not None and roe >= 12:
        growth_drivers.append(
            OutlookFactor(
                kind="growth_driver",
                title="Capital efficiency (ROE)",
                reasoning=f"Return on equity of {roe:.1f}% suggests the business generates solid returns on retained capital.",
                metric_reference=f"ROE: {roe:.1f}%",
            )
        )
    if de is not None and de <= 0.6:
        growth_drivers.append(
            OutlookFactor(
                kind="growth_driver",
                title="Balance-sheet headroom",
                reasoning=f"Manageable leverage (Debt/Equity of {de:.2f}) leaves flexibility to fund future capex, R&D, or downturn resilience.",
                metric_reference=f"D/E: {de:.2f}",
            )
        )
    if financials and financials.cash_flow.available:
        fcf_row = next((r for r in financials.cash_flow.rows if r.label == "Free Cash Flow"), None)
        if fcf_row and fcf_row.values and fcf_row.values[0] is not None and fcf_row.values[0] > 0:
            growth_drivers.append(
                OutlookFactor(
                    kind="growth_driver",
                    title="Positive Free Cash Flow generation",
                    reasoning="Positive latest-year free cash flow helps self-fund growth initiatives, debt reduction, or shareholder returns without excessive dilution.",
                    metric_reference="Latest FCF > 0",
                )
            )
        elif fcf_row and fcf_row.values and fcf_row.values[0] is not None and fcf_row.values[0] < 0:
            key_risks.append(
                OutlookFactor(
                    kind="risk",
                    title="Negative Free Cash Flow",
                    reasoning="Latest reported free cash flow was negative (often reflecting heavy capex or working-capital build). Sustained deficits can pressure debt or dilution.",
                    metric_reference="Latest FCF < 0",
                )
            )

    if not growth_drivers:
        growth_drivers.append(
            OutlookFactor(
                kind="growth_driver",
                title="Limited growth-ratio coverage",
                reasoning="Detailed fundamental growth ratios were not available from the active provider; monitor upcoming quarterly revenue and margin disclosures directly.",
            )
        )

    # 2. Key Risks & Constraints
    peer_med_pe = peers.median.pe_ratio if (peers and peers.median) else None
    if pe is not None and peer_med_pe is not None and pe > peer_med_pe * 1.2:
        key_risks.append(
            OutlookFactor(
                kind="risk",
                title="Valuation premium vs sector peers",
                reasoning=f"P/E of {pe:.1f}x sits noticeably above the peer median ({peer_med_pe:.1f}x), leaving less cushion if growth moderates.",
                metric_reference=f"P/E {pe:.1f}x vs {peer_med_pe:.1f}x median",
            )
        )
    elif pe is not None and pe >= 35:
        key_risks.append(
            OutlookFactor(
                kind="risk",
                title="Elevated trailing earnings multiple",
                reasoning=f"A {pe:.1f}x P/E multiple embeds higher market expectations for future earnings growth.",
                metric_reference=f"P/E: {pe:.1f}x",
            )
        )
    if roe is not None and roe < 10:
        key_risks.append(
            OutlookFactor(
                kind="risk",
                title="Sub-10% return on equity",
                reasoning=f"ROE of {roe:.1f}% indicates moderate capital efficiency; sustained re-rating typically requires higher profitability on equity.",
                metric_reference=f"ROE: {roe:.1f}%",
            )
        )
    if op_m is not None and op_m < 10:
        key_risks.append(
            OutlookFactor(
                kind="risk",
                title="Margin sensitivity",
                reasoning=f"Operating margin of {op_m:.1f}% provides limited buffer against input-cost spikes, pricing pressure, or demand slowdowns.",
                metric_reference=f"Op Margin: {op_m:.1f}%",
            )
        )
    if de is not None and de >= 1.2:
        key_risks.append(
            OutlookFactor(
                kind="risk",
                title="Higher debt / interest-rate exposure",
                reasoning=f"Debt/Equity of {de:.2f} raises sensitivity to borrowing costs and refinancing conditions.",
                metric_reference=f"D/E: {de:.2f}",
            )
        )
    if beta is not None and beta >= 1.3:
        key_risks.append(
            OutlookFactor(
                kind="risk",
                title="Higher historical volatility (Beta)",
                reasoning=f"Beta of {beta:.2f} indicates wider historical swings relative to the broader market during risk-off phases.",
                metric_reference=f"Beta: {beta:.2f}",
            )
        )
    if technicals is not None and technicals.bearish_count > technicals.bullish_count + 2:
        key_risks.append(
            OutlookFactor(
                kind="risk",
                title="Near-term technical downtrend",
                reasoning=f"Price sits beneath most tracked moving averages ({technicals.bearish_count} bearish vs {technicals.bullish_count} bullish readings), which can weigh on short-term sentiment.",
                metric_reference=f"{technicals.bearish_count} bearish MAs/oscillators",
            )
        )
    if not key_risks:
        key_risks.append(
            OutlookFactor(
                kind="risk",
                title="Sector, execution & macro risks",
                reasoning="Even without flagged balance-sheet extremes, competitive intensity, regulatory changes, and broader market cycles remain ongoing risks.",
            )
        )

    # 3. Condition-based Bull / Base / Bear scenarios (zero invented price targets!)
    base_sales_ref = f"~{sales_cagr:.1f}%" if sales_cagr is not None else "mid-single-to-low-double digits"
    base_pe_ref = f"{pe:.1f}x" if pe is not None else "current sector levels"
    scenarios = [
        ScenarioOutlook(
            scenario="bull",
            title="Bull Case — Accelerating Execution",
            thesis=(
                "Fundamental upside case requires both stronger-than-historical earnings growth and resilient cash conversion "
                "across core business lines."
            ),
            key_conditions=[
                f"Top-line growth sustains above its multi-year baseline ({base_sales_ref}).",
                f"Operating margins expand from current levels ({f'{op_m:.1f}%' if op_m is not None else 'reported baseline'}) while ROE improves.",
                "Free cash flow remains healthy and market sentiment supports steady-to-higher valuation multiples.",
            ],
        ),
        ScenarioOutlook(
            scenario="base",
            title="Base Case — Steady Compounding",
            thesis=(
                "Continuation case assumes business performance broadly tracks historical compounding rates "
                "with valuation anchored near current levels."
            ),
            key_conditions=[
                f"Revenue and earnings grow roughly in line with multi-year trend ({base_sales_ref}).",
                "Operating margins, leverage, and capital efficiency stay range-bound.",
                f"Valuation stays broadly near {base_pe_ref} without sharp multiple expansion or contraction.",
            ],
        ),
        ScenarioOutlook(
            scenario="bear",
            title="Bear Case — Growth or Margin Pressure",
            thesis=(
                "Downside case materializes if macro headwinds, input costs, or execution delays slow earnings "
                "or compress the valuation multiple."
            ),
            key_conditions=[
                "Revenue growth decelerates meaningfully below multi-year averages or turns negative.",
                "Margin compression or higher capex/debt weakens free cash flow and ROE.",
                "Broader sector risk-off triggers valuation multiple contraction alongside technical weakness.",
            ],
        ),
    ]

    # 4. Concrete milestones to monitor next
    if financials and financials.calendar_events:
        for ev in financials.calendar_events:
            monitor_next.append(
                OutlookFactor(
                    kind="monitor",
                    title=ev.label,
                    reasoning=f"Scheduled/estimated date: {ev.date_str}. {ev.details or ''}".strip(),
                    metric_reference=ev.date_str,
                )
            )
    monitor_next.append(
        OutlookFactor(
            kind="monitor",
            title="Quarterly margin & revenue trend",
            reasoning="Compare upcoming quarterly sales growth and operating margins against the multi-year trend to verify whether momentum is strengthening or cooling.",
        )
    )
    if div_y is not None and div_y > 0:
        monitor_next.append(
            OutlookFactor(
                kind="monitor",
                title="Dividend sustainability",
                reasoning=f"Track free cash flow coverage relative to current dividend yield ({div_y:.2f}%).",
            )
        )
    if technicals is not None and technicals.pivots.pivot is not None:
        monitor_next.append(
            OutlookFactor(
                kind="monitor",
                title="Key technical levels",
                reasoning=f"Observe whether price stabilizes above Pivot ({technicals.pivots.pivot:.2f}) / R1 ({technicals.pivots.r1:.2f}) or tests S1 ({technicals.pivots.s1:.2f}) and moving averages.",
            )
        )

    filled = sum(
        1
        for x in (rev_g, sales_cagr, profit_cagr, roe, op_m, de, pe, pb)
        if x is not None
    )
    completeness = "rich" if filled >= 6 else ("moderate" if filled >= 3 else "limited")
    headline = (
        f"Future scope for {symbol}"
        + (f" ({sector})" if sector else "")
        + f": {len(growth_drivers)} supportive growth factor(s), {len(key_risks)} key risk(s), and 3 condition-based scenarios."
    )

    return FutureScopeReport(
        symbol=symbol,
        exchange=exchange,
        sector=sector,
        headline=headline,
        growth_drivers=growth_drivers,
        key_risks=key_risks,
        scenarios=scenarios,
        monitor_next=monitor_next,
        uncertainties=uncertainties,
        data_completeness=completeness,  # type: ignore[arg-type]
        meta=meta,
    )
