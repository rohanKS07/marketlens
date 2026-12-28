"""Normalized data models for MarketLens.

Design rule: Unavailable numeric fields are strictly ``None`` (serialized as JSON ``null``),
never silently coerced to ``0``. Every data category carries explicit ``SourceMeta``.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class DataStatus(str, Enum):
    """Explicit freshness / provenance label for all market data."""

    LIVE = "live"
    DELAYED = "delayed"
    END_OF_DAY = "end_of_day"
    CACHED = "cached"
    DEMO = "demo"
    UNAVAILABLE = "unavailable"


class RangeOption(str, Enum):
    """Supported historical chart and analysis windows."""

    W1 = "1W"
    M1 = "1M"
    M3 = "3M"
    M6 = "6M"
    Y1 = "1Y"
    ALL = "ALL"


class SourceMeta(BaseModel):
    """Source attribution and freshness metadata attached to every data category."""

    provider_id: str
    source_name: str
    source_url: str | None = None
    data_status: DataStatus
    is_demo: bool = False
    is_stale: bool = False
    cache_status: Literal["live_fetch", "hit", "miss", "bypass", "static_demo"] = "miss"
    as_of: datetime | None = None
    fetched_at: datetime
    timezone: str = "UTC"
    update_cadence: str = "unknown"
    notes: str | None = None


class StockSummary(BaseModel):
    """Compact summary returned in search and discovery listings."""

    symbol: str
    name: str
    exchange: str
    country: str | None = None
    currency: str | None = None
    sector: str | None = None
    industry: str | None = None
    domain: str | None = None
    latest_price: float | None = None
    change: float | None = None
    change_percent: float | None = None
    volume: int | None = None
    market_cap: float | None = None
    pe_ratio: float | None = None
    price_as_of: datetime | None = None
    meta: SourceMeta


class Quote(BaseModel):
    """Latest available quote snapshot."""

    symbol: str
    exchange: str
    currency: str | None = None
    price: float | None = None
    previous_close: float | None = None
    open: float | None = None
    day_high: float | None = None
    day_low: float | None = None
    change: float | None = None
    change_percent: float | None = None
    volume: int | None = None
    avg_volume_30d: int | None = None
    high_52w: float | None = None
    low_52w: float | None = None
    market_cap: float | None = None
    meta: SourceMeta


class PricePoint(BaseModel):
    """Single OHLCV observation."""

    timestamp: datetime
    date: str
    open: float | None = None
    high: float | None = None
    low: float | None = None
    close: float
    volume: int | None = None


class BenchmarkSeries(BaseModel):
    """Optional comparable market index or sector benchmark series."""

    symbol: str
    name: str
    kind: Literal["market_index", "sector_index", "peer_basket"]
    currency: str | None = None
    points: list[PricePoint] = Field(default_factory=list)
    meta: SourceMeta


class HistoryResponse(BaseModel):
    """Historical price series with optional benchmark comparison."""

    symbol: str
    exchange: str
    currency: str | None = None
    range: RangeOption
    points: list[PricePoint] = Field(default_factory=list)
    period_start_close: float | None = None
    period_end_close: float | None = None
    period_change: float | None = None
    period_change_percent: float | None = None
    period_high: float | None = None
    period_low: float | None = None
    benchmark: BenchmarkSeries | None = None
    sector_benchmark: BenchmarkSeries | None = None
    meta: SourceMeta


class CompanyProfile(BaseModel):
    """Descriptive company metadata."""

    symbol: str
    name: str
    exchange: str
    country: str | None = None
    currency: str | None = None
    sector: str | None = None
    industry: str | None = None
    domain: str | None = None
    description: str | None = None
    website: str | None = None
    headquarters: str | None = None
    employees: int | None = None
    founded_year: int | None = None
    isin: str | None = None
    fiscal_year_end: str | None = None
    meta: SourceMeta


class FundamentalMetric(BaseModel):
    """Single labeled financial metric distinguishing missing from zero."""

    key: str
    label: str
    value: float | None = None
    unit: Literal["ratio", "percent", "currency", "currency_large", "number", "multiple"]
    period: str | None = None
    description: str | None = None
    available: bool = True
    unavailable_reason: str | None = None


class Fundamentals(BaseModel):
    """Structured key ratios and financial metrics."""

    symbol: str
    exchange: str
    currency: str | None = None
    metrics: list[FundamentalMetric] = Field(default_factory=list)
    meta: SourceMeta


class CompanyEvent(BaseModel):
    """Sourced company announcement, filing, earnings release, or news item."""

    id: str
    symbol: str
    category: Literal["earnings", "filing", "announcement", "corporate_action", "market", "news"]
    title: str
    summary: str | None = None
    published_at: datetime
    period_label: str | None = None
    source_name: str
    source_url: str | None = None
    is_demo: bool = False
    direction_hint: Literal["neutral", "mixed", "not_assessed"] = "not_assessed"


class EventsResponse(BaseModel):
    """Company events collection with provenance."""

    symbol: str
    exchange: str
    events: list[CompanyEvent] = Field(default_factory=list)
    meta: SourceMeta


class StockDetailResponse(BaseModel):
    """Complete stock detail payload with per-category provenance."""

    symbol: str
    exchange: str
    quote: Quote | None = None
    profile: CompanyProfile | None = None
    fundamentals: Fundamentals | None = None
    events: EventsResponse | None = None
    availability: dict[str, DataStatus] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class ObservationItem(BaseModel):
    """Verified factual observation directly derived from supplied data."""

    id: str
    category: Literal[
        "price_change",
        "range_position",
        "volume",
        "volatility",
        "benchmark_relative",
        "sector_relative",
        "event",
        "fundamental",
    ]
    label: str
    statement: str
    value: float | None = None
    unit: str | None = None
    timestamp: datetime | None = None
    period: str | None = None
    source_name: str
    source_url: str | None = None
    is_demo: bool = False


class InterpretationItem(BaseModel):
    """Cautious data-supported interpretation referencing verified evidence IDs."""

    id: str
    headline: str
    explanation: str
    citation_ids: list[str] = Field(default_factory=list)
    confidence: Literal["moderate", "low", "insufficient"] = "low"
    time_period: str | None = None
    caveat: str | None = None


class ValidationReport(BaseModel):
    """Audit result of automated claim, citation, and causal-language validation."""

    passed: bool
    validator_version: str = "1.0.0"
    checked_claims: int = 0
    rejected_claims: list[dict[str, str]] = Field(default_factory=list)
    fallback_triggered: bool = False
    mode: Literal["deterministic_verified", "llm_verified", "fallback_to_data_summary"] = (
        "deterministic_verified"
    )
    notes: list[str] = Field(default_factory=list)


class PriceMovementAnalysis(BaseModel):
    """Transparent, evidence-grounded price movement analysis."""

    symbol: str
    exchange: str
    range: RangeOption
    period_start: str | None = None
    period_end: str | None = None
    price_change: float | None = None
    price_change_percent: float | None = None
    evidence_level: Literal["moderate", "limited", "insufficient"]
    insufficient_evidence: bool = False
    insufficient_reason: str | None = None
    summary: str
    observations: list[ObservationItem] = Field(default_factory=list)
    interpretations: list[InterpretationItem] = Field(default_factory=list)
    drivers: list[PriceDriverItem] = Field(default_factory=list)
    directional_summary: str | None = None
    uncertainties: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    validation: ValidationReport
    disclaimer: str = (
        "Informational research summary only — not investment advice. "
        "Observed relationships indicate temporal coincidence or statistical association, "
        "not proven causation."
    )
    meta: SourceMeta


class FacetBucket(BaseModel):
    """Discovery filter bucket with count."""

    name: str
    count: int
    description: str | None = None


class FacetsResponse(BaseModel):
    """Available sectors, industries, domains, and exchanges."""

    sectors: list[FacetBucket] = Field(default_factory=list)
    industries: list[FacetBucket] = Field(default_factory=list)
    domains: list[FacetBucket] = Field(default_factory=list)
    exchanges: list[FacetBucket] = Field(default_factory=list)
    total_stocks: int = 0
    meta: SourceMeta


class SearchResponse(BaseModel):
    """Search and discovery response."""

    query: str | None = None
    filters: dict[str, str | None] = Field(default_factory=dict)
    total: int = 0
    limit: int
    offset: int
    results: list[StockSummary] = Field(default_factory=list)
    meta: SourceMeta


class ProviderCapabilities(BaseModel):
    """Documented metadata for a market-data provider."""

    provider_id: str
    display_name: str
    configured: bool
    active: bool = False
    coverage: str
    update_cadence: str
    data_status: DataStatus
    licensing_notes: str
    rate_limits: str
    required_env_vars: list[str] = Field(default_factory=list)
    supports_history: bool = True
    supports_fundamentals: bool = True
    supports_events: bool = True
    supports_benchmarks: bool = False
    is_demo: bool = False
    docs_url: str | None = None


class ServiceStatusResponse(BaseModel):
    """Safe runtime status exposed to the frontend."""

    app_name: str
    version: str
    active_provider: str
    active_provider_name: str
    data_status: DataStatus
    is_demo_mode: bool
    selection_reason: str
    providers: list[ProviderCapabilities]
    llm_enabled: bool
    llm_mode: str
    cache_stats: dict[str, int | float]
    server_time_utc: datetime
    disclaimer: str


class ApiErrorResponse(BaseModel):
    """Consistent safe error envelope."""

    error_code: str
    message: str
    details: dict[str, object] | None = None
    retry_after_seconds: int | None = None


class FinancialRow(BaseModel):
    """Single row in a Quarterly, P&L, Balance Sheet, or Cash Flow table."""

    label: str
    values: list[float | None] = Field(default_factory=list)
    is_highlight: bool = False
    unit: Literal["currency_large", "currency", "percent", "ratio"] = "currency_large"


class FinancialStatement(BaseModel):
    """Tabular financial statement (Screener-inspired)."""

    title: str
    periods: list[str] = Field(default_factory=list)
    rows: list[FinancialRow] = Field(default_factory=list)
    currency: str | None = None
    available: bool = True
    notes: str | None = None


class GrowthMetric(BaseModel):
    """Computed compounded or YoY growth readout."""

    category: Literal["sales", "profit", "price"]
    label: str
    period: str
    value_percent: float | None = None


class ShareholdingSnapshot(BaseModel):
    """High-level ownership breakdown sourced from provider disclosures."""

    insiders_percent: float | None = None
    institutions_percent: float | None = None
    institutions_float_percent: float | None = None
    public_other_percent: float | None = None
    institutions_count: int | None = None
    available: bool = True
    notes: str | None = None


class CorporateCalendarEvent(BaseModel):
    """Upcoming earnings or dividend calendar date."""

    event_type: Literal["earnings", "dividend", "ex_dividend"]
    label: str
    date_str: str
    details: str | None = None


class ProsConsItem(BaseModel):
    """Objective threshold-based observation derived purely from reported metrics."""

    kind: Literal["pro", "con"]
    statement: str
    basis: str


class StockFinancialsResponse(BaseModel):
    """Complete Screener/Groww-style fundamentals & statements payload."""

    symbol: str
    exchange: str
    currency: str | None = None
    quarterly_income: FinancialStatement
    annual_income: FinancialStatement
    balance_sheet: FinancialStatement
    cash_flow: FinancialStatement
    growth_metrics: list[GrowthMetric] = Field(default_factory=list)
    shareholding: ShareholdingSnapshot
    calendar_events: list[CorporateCalendarEvent] = Field(default_factory=list)
    pros: list[ProsConsItem] = Field(default_factory=list)
    cons: list[ProsConsItem] = Field(default_factory=list)
    meta: SourceMeta


class TechnicalIndicator(BaseModel):
    """Individual technical indicator readout computed from OHLCV history."""

    name: str
    value: float | None = None
    formatted: str
    stance: Literal["bullish", "neutral", "bearish", "unavailable"]
    note: str | None = None


class PivotLevels(BaseModel):
    """Classic daily pivot support & resistance levels."""

    pivot: float | None = None
    r1: float | None = None
    r2: float | None = None
    s1: float | None = None
    s2: float | None = None


class TechnicalSummaryResponse(BaseModel):
    """Deterministic technical indicator summary (informational, not trade signals)."""

    symbol: str
    exchange: str
    currency: str | None = None
    latest_close: float | None = None
    bullish_count: int = 0
    neutral_count: int = 0
    bearish_count: int = 0
    moving_averages: list[TechnicalIndicator] = Field(default_factory=list)
    oscillators: list[TechnicalIndicator] = Field(default_factory=list)
    pivots: PivotLevels
    meta: SourceMeta


class PeerComparisonRow(BaseModel):
    """Row inside the Screener-style peer comparison table."""

    symbol: str
    name: str
    exchange: str
    currency: str | None = None
    latest_price: float | None = None
    change_percent: float | None = None
    market_cap: float | None = None
    pe_ratio: float | None = None
    pb_ratio: float | None = None
    roe: float | None = None
    dividend_yield: float | None = None
    is_current: bool = False
    data_status: DataStatus = DataStatus.UNAVAILABLE


class PeerComparisonResponse(BaseModel):
    """Same-sector peer comparison with computed median row."""

    symbol: str
    exchange: str
    sector: str | None = None
    peers: list[PeerComparisonRow] = Field(default_factory=list)
    median: PeerComparisonRow | None = None
    meta: SourceMeta


class PriceDriverItem(BaseModel):
    """Single directional factor explaining price strength, weakness, or context."""

    direction: Literal["upward", "downward", "context"]
    category: Literal["market", "sector", "technical", "volume", "news_theme", "fundamental", "valuation"]
    theme_tag: str
    title: str
    reasoning: str
    citation_ids: list[str] = Field(default_factory=list)
    source_name: str | None = None
    source_url: str | None = None
    timestamp: datetime | None = None


class ScenarioOutlook(BaseModel):
    """Condition-based research scenario (no invented target prices or advice)."""

    scenario: Literal["bull", "base", "bear"]
    title: str
    thesis: str
    key_conditions: list[str] = Field(default_factory=list)


class OutlookFactor(BaseModel):
    """Evidence-backed growth driver or risk factor for future scope."""

    kind: Literal["growth_driver", "risk", "monitor"]
    title: str
    reasoning: str
    metric_reference: str | None = None


class FutureScopeReport(BaseModel):
    """Structured, non-advisory future scope & scenario outlook grounded in sourced data."""

    symbol: str
    exchange: str
    sector: str | None = None
    headline: str
    horizon_note: str = "Medium-to-long-term qualitative framework (1–3 years); NOT a price prediction or investment recommendation."
    growth_drivers: list[OutlookFactor] = Field(default_factory=list)
    key_risks: list[OutlookFactor] = Field(default_factory=list)
    scenarios: list[ScenarioOutlook] = Field(default_factory=list)
    monitor_next: list[OutlookFactor] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    data_completeness: Literal["rich", "moderate", "limited"] = "limited"
    disclaimer: str = (
        "Informational research framework only — not investment advice, a price target, "
        "or a buy/sell recommendation. Future business performance depends on macro, "
        "regulatory, competitive, and execution factors outside historical data."
    )
    meta: SourceMeta
