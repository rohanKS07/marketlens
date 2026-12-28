"""Market-data provider interface and normalized error hierarchy."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone

from app.models import (
    BenchmarkSeries,
    CompanyProfile,
    DataStatus,
    EventsResponse,
    FinancialStatement,
    Fundamentals,
    HistoryResponse,
    PeerComparisonResponse,
    ProviderCapabilities,
    Quote,
    RangeOption,
    ShareholdingSnapshot,
    SourceMeta,
    StockFinancialsResponse,
    StockSummary,
    TechnicalSummaryResponse,
)


class ProviderError(Exception):
    """Base error raised by market-data providers."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "provider_error",
        status_code: int = 502,
        retry_after_seconds: int | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.retry_after_seconds = retry_after_seconds


class SymbolNotFoundError(ProviderError):
    def __init__(self, symbol: str, exchange: str | None = None) -> None:
        label = f"{exchange}:{symbol}" if exchange else symbol
        super().__init__(
            f"No market data found for symbol '{label}'.",
            code="symbol_not_found",
            status_code=404,
        )


class RateLimitError(ProviderError):
    def __init__(
        self,
        message: str = "Upstream provider rate limit reached. Please retry shortly.",
        *,
        retry_after_seconds: int = 60,
    ) -> None:
        super().__init__(
            message,
            code="rate_limit_exceeded",
            status_code=429,
            retry_after_seconds=retry_after_seconds,
        )


class ProviderUnavailableError(ProviderError):
    def __init__(
        self,
        message: str = "Market data provider is currently unavailable.",
        *,
        retry_after_seconds: int | None = None,
    ) -> None:
        super().__init__(
            message,
            code="provider_unavailable",
            status_code=503,
            retry_after_seconds=retry_after_seconds,
        )


class MalformedPayloadError(ProviderError):
    def __init__(self, message: str = "Provider returned an unexpected response format.") -> None:
        super().__init__(
            message,
            code="malformed_provider_payload",
            status_code=502,
        )


class ProviderConfigError(ProviderError):
    def __init__(self, message: str) -> None:
        super().__init__(
            message,
            code="provider_not_configured",
            status_code=503,
        )


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def safe_float(value: object) -> float | None:
    """Safely convert a value to float, returning None for missing/invalid values.

    Preserves legitimate ``0`` and ``0.0`` values.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        import math

        f = float(value)
        return None if (math.isnan(f) or math.isinf(f)) else f
    if isinstance(value, str):
        cleaned = value.strip().replace(",", "").replace("%", "")
        if not cleaned or cleaned.lower() in {"none", "null", "n/a", "na", "-", "--"}:
            return None
        try:
            import math

            f = float(cleaned)
            return None if (math.isnan(f) or math.isinf(f)) else f
        except ValueError:
            return None
    return None


def safe_int(value: object) -> int | None:
    """Safely convert a value to int, preserving legitimate ``0``."""
    f = safe_float(value)
    if f is None:
        return None
    try:
        return int(round(f))
    except (ValueError, OverflowError):
        return None


class BaseMarketDataProvider(ABC):
    """Vendor-agnostic contract implemented by every data source."""

    provider_id: str
    display_name: str
    is_demo: bool = False

    @abstractmethod
    def get_capabilities(self, active: bool = False) -> ProviderCapabilities:
        """Return documented coverage, cadence, licensing, and credential metadata."""

    @abstractmethod
    async def search_stocks(
        self,
        query: str | None = None,
        *,
        sector: str | None = None,
        industry: str | None = None,
        domain: str | None = None,
        exchange: str | None = None,
    ) -> list[StockSummary]:
        """Search and filter available stocks."""

    @abstractmethod
    async def get_quote(self, symbol: str, exchange: str | None = None) -> Quote:
        """Fetch latest available quote."""

    @abstractmethod
    async def get_history(
        self,
        symbol: str,
        range_option: RangeOption = RangeOption.M1,
        exchange: str | None = None,
    ) -> HistoryResponse:
        """Fetch OHLCV history and optional benchmarks for the requested range."""

    @abstractmethod
    async def get_profile(
        self, symbol: str, exchange: str | None = None
    ) -> CompanyProfile:
        """Fetch descriptive company metadata."""

    @abstractmethod
    async def get_fundamentals(
        self, symbol: str, exchange: str | None = None
    ) -> Fundamentals:
        """Fetch key financial ratios and metrics."""

    @abstractmethod
    async def get_events(
        self, symbol: str, exchange: str | None = None
    ) -> EventsResponse:
        """Fetch sourced announcements, filings, earnings, or news."""

    async def get_market_pulse(self) -> list[BenchmarkSeries]:
        """Optional overview benchmark indices for discovery header."""
        return []

    async def get_financials(
        self, symbol: str, exchange: str | None = None
    ) -> StockFinancialsResponse:
        """Optional multi-year financial statements, shareholding & calendar."""
        empty_meta = SourceMeta(
            provider_id=self.provider_id,
            source_name=self.display_name,
            data_status=DataStatus.UNAVAILABLE,
            is_demo=self.is_demo,
            fetched_at=utc_now(),
            notes="Full financial statements are not supported by this provider.",
        )
        empty_stmt = lambda title: FinancialStatement(
            title=title, available=False, notes="Unavailable from this provider."
        )
        return StockFinancialsResponse(
            symbol=symbol.strip().upper(),
            exchange=(exchange or "UNKNOWN").upper(),
            quarterly_income=empty_stmt("Quarterly Results"),
            annual_income=empty_stmt("Profit & Loss"),
            balance_sheet=empty_stmt("Balance Sheet"),
            cash_flow=empty_stmt("Cash Flow"),
            shareholding=ShareholdingSnapshot(
                available=False, notes="Shareholding data unavailable from this provider."
            ),
            meta=empty_meta,
        )

    async def get_technicals(
        self, symbol: str, exchange: str | None = None
    ) -> TechnicalSummaryResponse:
        """Compute deterministic technicals from 1Y OHLCV history."""
        from app.services.financial_utils import compute_technicals

        hist = await self.get_history(symbol, RangeOption.Y1, exchange=exchange)
        return compute_technicals(
            symbol=hist.symbol,
            exchange=hist.exchange,
            currency=hist.currency,
            points=hist.points,
            meta=hist.meta,
        )

    async def get_peers(
        self, symbol: str, exchange: str | None = None
    ) -> PeerComparisonResponse:
        """Optional same-sector peer comparison table."""
        return PeerComparisonResponse(
            symbol=symbol.strip().upper(),
            exchange=(exchange or "UNKNOWN").upper(),
            meta=SourceMeta(
                provider_id=self.provider_id,
                source_name=self.display_name,
                data_status=DataStatus.UNAVAILABLE,
                is_demo=self.is_demo,
                fetched_at=utc_now(),
                notes="Peer comparison is not supported by this provider.",
            ),
        )

    async def aclose(self) -> None:
        """Release underlying resources if any."""
        return None
