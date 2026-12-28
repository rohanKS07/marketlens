"""Pure deterministic calculations for technical indicators, CAGRs, pros/cons, and peer medians.

Design rule:
- Every number is derived directly from verified OHLCV bars or sourced financial statements.
- Missing inputs remain ``None`` (never fabricated or coerced to ``0``).
- Language stays strictly observational and informational (never buy/sell advice).
"""

from __future__ import annotations

import statistics

from app.models import (
    FundamentalMetric,
    GrowthMetric,
    PeerComparisonRow,
    PivotLevels,
    PricePoint,
    ProsConsItem,
    SourceMeta,
    TechnicalIndicator,
    TechnicalSummaryResponse,
)


def _sma(closes: list[float], period: int) -> float | None:
    if len(closes) < period:
        return None
    return sum(closes[-period:]) / period


def _ema_series(values: list[float], period: int) -> list[float]:
    if len(values) < period:
        return []
    k = 2.0 / (period + 1)
    ema = [sum(values[:period]) / period]
    for v in values[period:]:
        ema.append(v * k + ema[-1] * (1.0 - k))
    return ema


def _rsi_14(closes: list[float], period: int = 14) -> float | None:
    if len(closes) <= period:
        return None
    gains: list[float] = []
    losses: list[float] = []
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i - 1]
        gains.append(max(0.0, diff))
        losses.append(max(0.0, -diff))
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def compute_technicals(
    *,
    symbol: str,
    exchange: str,
    currency: str | None,
    points: list[PricePoint],
    meta: SourceMeta,
) -> TechnicalSummaryResponse:
    """Compute moving averages, RSI(14), MACD, and classic pivots from OHLCV points."""
    closes = [p.close for p in points if p.close is not None and p.close > 0]
    latest = closes[-1] if closes else None

    ma_items: list[TechnicalIndicator] = []
    osc_items: list[TechnicalIndicator] = []
    bull = neut = bear = 0

    def record_stance(stance: str) -> None:
        nonlocal bull, neut, bear
        if stance == "bullish":
            bull += 1
        elif stance == "bearish":
            bear += 1
        elif stance == "neutral":
            neut += 1

    # Moving averages
    for label, fn_val in (
        ("SMA 20", _sma(closes, 20)),
        ("SMA 50", _sma(closes, 50)),
        ("SMA 200", _sma(closes, 200)),
        ("EMA 20", (_ema_series(closes, 20)[-1] if len(closes) >= 20 else None)),
        ("EMA 50", (_ema_series(closes, 50)[-1] if len(closes) >= 50 else None)),
    ):
        if fn_val is None or latest is None:
            ma_items.append(
                TechnicalIndicator(
                    name=label,
                    value=None,
                    formatted="N/A",
                    stance="unavailable",
                    note="Insufficient historical sessions",
                )
            )
            continue
        diff_pct = ((latest - fn_val) / fn_val) * 100.0
        stance = "bullish" if diff_pct > 0.35 else ("bearish" if diff_pct < -0.35 else "neutral")
        record_stance(stance)
        ma_items.append(
            TechnicalIndicator(
                name=label,
                value=round(fn_val, 2),
                formatted=f"{fn_val:,.2f}",
                stance=stance,  # type: ignore[arg-type]
                note=f"Price is {diff_pct:+.2f}% vs {label}",
            )
        )

    # RSI (14)
    rsi = _rsi_14(closes, 14)
    if rsi is None:
        osc_items.append(
            TechnicalIndicator(name="RSI (14)", value=None, formatted="N/A", stance="unavailable", note="Need ≥15 sessions")
        )
    else:
        if rsi >= 70:
            stance, note = "bearish", "Above 70 (elevated / overbought zone)"
        elif rsi <= 30:
            stance, note = "bullish", "Below 30 (oversold zone)"
        elif rsi >= 55:
            stance, note = "bullish", "55–70 (positive momentum zone)"
        elif rsi <= 45:
            stance, note = "bearish", "30–45 (soft momentum zone)"
        else:
            stance, note = "neutral", "45–55 (balanced momentum)"
        record_stance(stance)
        osc_items.append(
            TechnicalIndicator(name="RSI (14)", value=round(rsi, 1), formatted=f"{rsi:.1f}", stance=stance, note=note)  # type: ignore[arg-type]
        )

    # MACD (12, 26, 9)
    if len(closes) >= 35:
        ema12 = _ema_series(closes, 12)
        ema26 = _ema_series(closes, 26)
        offset = len(ema12) - len(ema26)
        macd_line = [ema12[offset + i] - ema26[i] for i in range(len(ema26))]
        signal_line = _ema_series(macd_line, 9)
        if signal_line:
            m_val = macd_line[-1]
            s_val = signal_line[-1]
            hist = m_val - s_val
            stance = "bullish" if hist > 0 else ("bearish" if hist < 0 else "neutral")
            record_stance(stance)
            osc_items.append(
                TechnicalIndicator(
                    name="MACD (12,26,9)",
                    value=round(m_val, 2),
                    formatted=f"{m_val:+.2f}",
                    stance=stance,  # type: ignore[arg-type]
                    note=f"Signal: {s_val:+.2f} | Histogram: {hist:+.2f}",
                )
            )
    else:
        osc_items.append(
            TechnicalIndicator(name="MACD (12,26,9)", value=None, formatted="N/A", stance="unavailable", note="Need ≥35 sessions")
        )

    # 20-day Price Momentum
    if len(closes) >= 21 and closes[-21] > 0:
        roc = ((closes[-1] - closes[-21]) / closes[-21]) * 100.0
        stance = "bullish" if roc > 1.0 else ("bearish" if roc < -1.0 else "neutral")
        record_stance(stance)
        osc_items.append(
            TechnicalIndicator(
                name="20D Momentum",
                value=round(roc, 2),
                formatted=f"{roc:+.2f}%",
                stance=stance,  # type: ignore[arg-type]
                note="20-session price change",
            )
        )

    # Classic pivot points from the latest complete session bar
    pivots = PivotLevels()
    if points:
        last_pt = points[-1]
        h = last_pt.high if last_pt.high is not None else last_pt.close
        l = last_pt.low if last_pt.low is not None else last_pt.close
        c = last_pt.close
        p = (h + l + c) / 3.0
        pivots = PivotLevels(
            pivot=round(p, 2),
            r1=round(2 * p - l, 2),
            r2=round(p + (h - l), 2),
            s1=round(2 * p - h, 2),
            s2=round(p - (h - l), 2),
        )

    return TechnicalSummaryResponse(
        symbol=symbol,
        exchange=exchange,
        currency=currency,
        latest_close=round(latest, 2) if latest is not None else None,
        bullish_count=bull,
        neutral_count=neut,
        bearish_count=bear,
        moving_averages=ma_items,
        oscillators=osc_items,
        pivots=pivots,
        meta=meta,
    )


def compute_cagr(start: float | None, end: float | None, years: float) -> float | None:
    if start is None or end is None or years <= 0 or start <= 0 or end <= 0:
        return None
    return round((((end / start) ** (1.0 / years)) - 1.0) * 100.0, 2)


def compute_growth_metrics(
    *,
    sales_values: list[float | None],
    profit_values: list[float | None],
    price_points: list[PricePoint],
) -> list[GrowthMetric]:
    """Compute Screener-style sales, profit & price growth summaries."""
    out: list[GrowthMetric] = []

    def add_series_growth(cat: str, label: str, vals: list[float | None]) -> None:
        # Values are ordered newest-first in our tables
        clean = [v for v in vals if v is not None]
        if len(clean) >= 2 and clean[1] > 0:
            yoy = round(((clean[0] - clean[1]) / abs(clean[1])) * 100.0, 2)
            out.append(GrowthMetric(category=cat, label=label, period="1Y / YoY", value_percent=yoy))  # type: ignore[arg-type]
        if len(clean) >= 4:
            c3 = compute_cagr(clean[3], clean[0], 3.0)
            if c3 is not None:
                out.append(GrowthMetric(category=cat, label=label, period="3Y CAGR", value_percent=c3))  # type: ignore[arg-type]
        if len(clean) >= 5:
            c4 = compute_cagr(clean[4], clean[0], 4.0)
            if c4 is not None:
                out.append(GrowthMetric(category=cat, label=label, period="4Y CAGR", value_percent=c4))  # type: ignore[arg-type]

    add_series_growth("sales", "Sales Growth", sales_values)
    add_series_growth("profit", "Profit Growth", profit_values)

    closes = [p.close for p in price_points if p.close > 0]
    if len(closes) >= 200:
        p1 = compute_cagr(closes[-252] if len(closes) >= 252 else closes[0], closes[-1], 1.0)
        if p1 is not None:
            out.append(GrowthMetric(category="price", label="Stock Return", period="1Y", value_percent=p1))
    if len(closes) >= 700:
        p3 = compute_cagr(closes[-756] if len(closes) >= 756 else closes[0], closes[-1], 3.0)
        if p3 is not None:
            out.append(GrowthMetric(category="price", label="Stock Price CAGR", period="3Y CAGR", value_percent=p3))
    return out


def compute_pros_cons(metrics: list[FundamentalMetric]) -> tuple[list[ProsConsItem], list[ProsConsItem]]:
    """Build objective Screener-style fundamental checklist bullets from real ratios only."""
    by_key = {m.key: m.value for m in metrics if m.available and m.value is not None}
    pros: list[ProsConsItem] = []
    cons: list[ProsConsItem] = []

    de = by_key.get("debt_to_equity")
    if de is not None:
        if de <= 0.25:
            pros.append(ProsConsItem(kind="pro", statement=f"Low reported leverage (Debt/Equity of {de:.2f}).", basis="Debt / Equity ≤ 0.25"))
        elif de >= 1.5:
            cons.append(ProsConsItem(kind="con", statement=f"Elevated reported leverage (Debt/Equity of {de:.2f}).", basis="Debt / Equity ≥ 1.50"))

    roe = by_key.get("roe")
    if roe is not None:
        if roe >= 15.0:
            pros.append(ProsConsItem(kind="pro", statement=f"Strong return on equity ({roe:.2f}%).", basis="ROE ≥ 15%"))
        elif roe < 8.0:
            cons.append(ProsConsItem(kind="con", statement=f"Modest or negative return on equity ({roe:.2f}%).", basis="ROE < 8%"))

    rev_g = by_key.get("revenue_growth_yoy")
    if rev_g is not None:
        if rev_g >= 12.0:
            pros.append(ProsConsItem(kind="pro", statement=f"Double-digit YoY revenue growth ({rev_g:.2f}%).", basis="YoY Revenue Growth ≥ 12%"))
        elif rev_g < 0:
            cons.append(ProsConsItem(kind="con", statement=f"Contracting YoY revenue ({rev_g:.2f}%).", basis="YoY Revenue Growth < 0%"))

    op_m = by_key.get("operating_margin")
    if op_m is not None:
        if op_m >= 20.0:
            pros.append(ProsConsItem(kind="pro", statement=f"Healthy operating margin ({op_m:.2f}%).", basis="Operating Margin ≥ 20%"))
        elif op_m < 8.0:
            cons.append(ProsConsItem(kind="con", statement=f"Thin or negative operating margin ({op_m:.2f}%).", basis="Operating Margin < 8%"))

    pe = by_key.get("pe_ratio")
    if pe is not None:
        if pe >= 40.0:
            cons.append(ProsConsItem(kind="con", statement=f"Trading at a relatively rich trailing P/E multiple ({pe:.1f}x).", basis="P/E ≥ 40x"))
        elif 0 < pe <= 18.0:
            pros.append(ProsConsItem(kind="pro", statement=f"Lower trailing P/E valuation multiple ({pe:.1f}x).", basis="0 < P/E ≤ 18x"))

    pb = by_key.get("pb_ratio")
    if pb is not None and pb >= 8.0:
        cons.append(ProsConsItem(kind="con", statement=f"High price-to-book valuation ({pb:.2f}x book value).", basis="P/B ≥ 8x"))

    div = by_key.get("dividend_yield")
    if div is not None and div >= 2.0:
        pros.append(ProsConsItem(kind="pro", statement=f"Notable dividend yield ({div:.2f}%).", basis="Dividend Yield ≥ 2%"))

    return pros, cons


def compute_peer_median(peers: list[PeerComparisonRow]) -> PeerComparisonRow | None:
    if not peers:
        return None

    def med(attr: str) -> float | None:
        vals = [getattr(p, attr) for p in peers if getattr(p, attr) is not None]
        return round(float(statistics.median(vals)), 2) if vals else None

    return PeerComparisonRow(
        symbol="MEDIAN",
        name=f"Peer Median ({len(peers)} companies)",
        exchange="—",
        currency=peers[0].currency,
        latest_price=med("latest_price"),
        change_percent=med("change_percent"),
        market_cap=med("market_cap"),
        pe_ratio=med("pe_ratio"),
        pb_ratio=med("pb_ratio"),
        roe=med("roe"),
        dividend_yield=med("dividend_yield"),
        is_current=False,
        data_status=peers[0].data_status,
    )
