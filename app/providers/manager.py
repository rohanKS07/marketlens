"""Provider manager handling selection, TTL caching, throttling, and safe degradation."""

from __future__ import annotations

import logging
from typing import Awaitable, Callable, TypeVar

from app.config import Settings
from app.models import (
    BenchmarkSeries,
    CompanyProfile,
    DataStatus,
    EventsResponse,
    FacetBucket,
    FacetsResponse,
    Fundamentals,
    HistoryResponse,
    PeerComparisonResponse,
    ProviderCapabilities,
    Quote,
    RangeOption,
    SourceMeta,
    StockDetailResponse,
    StockFinancialsResponse,
    StockSummary,
    TechnicalSummaryResponse,
)
from app.providers.alpha_vantage import AlphaVantageProvider
from app.providers.base import (
    BaseMarketDataProvider,
    ProviderConfigError,
    ProviderError,
    RateLimitError,
    utc_now,
)
from app.providers.demo import DemoProvider
from app.providers.finnhub import FinnhubProvider
from app.providers.yahoo import YahooPublicProvider
from app.services.cache import TTLCache
from app.services.rate_limiter import SlidingWindowRateLimiter

logger = logging.getLogger(__name__)
T = TypeVar("T")

SECTOR_DESCRIPTIONS: dict[str, str] = {
    "Information Technology": "Cloud platforms, enterprise software, and semiconductors.",
    "Financial Services": "Banking, lending, payments, and treasury services.",
    "Energy": "Power generation, renewables, and grid-scale storage.",
    "Healthcare": "Pharmaceuticals, biologics, diagnostics, and medical devices.",
    "Consumer Staples": "Household goods, packaged foods, and essentials.",
    "Consumer Discretionary": "Mobility, automotive, EVs, and discretionary retail.",
    "Industrials": "Automation, robotics, manufacturing, and engineering.",
    "Telecommunication": "Mobile networks, fiber broadband, and digital connectivity.",
    "Communication Services": "Internet platforms, digital advertising, and AI ecosystems.",
}


class ProviderManager:
    """Coordinates active provider resolution, caching, and rate limiting.

    Safety rule: Never silently substitute synthetic demo data when an explicitly
    configured live provider fails. Demo mode is only used when explicitly chosen
    or when ``MARKET_DATA_PROVIDER=auto`` detects no configured live API keys.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        providers: dict[str, BaseMarketDataProvider] | None = None,
    ) -> None:
        self._settings = settings
        self.cache = TTLCache(max_entries=settings.cache_max_entries)
        if providers is not None:
            self._providers = providers
        else:
            self._providers = {
                "yahoo": YahooPublicProvider(settings),
                "finnhub": FinnhubProvider(settings),
                "alphavantage": AlphaVantageProvider(settings),
                "demo": DemoProvider(),
            }
        self._limiters: dict[str, SlidingWindowRateLimiter] = {
            "yahoo": SlidingWindowRateLimiter(90, 60.0),
            "finnhub": SlidingWindowRateLimiter(settings.finnhub_rpm, 60.0),
            "alphavantage": SlidingWindowRateLimiter(settings.alpha_vantage_rpm, 60.0),
        }
        self._active_id, self._selection_reason = self._resolve_active_provider()

    def _resolve_active_provider(self) -> tuple[str, str]:
        mode = self._settings.market_data_provider
        if mode == "yahoo":
            return (
                "yahoo",
                "Using live open-source Yahoo Finance (NSE/BSE/Global) & Google News RSS feeds.",
            )
        if mode == "demo":
            return (
                "demo",
                "Explicitly configured to use clearly labeled synthetic demo dataset.",
            )
        if mode == "finnhub":
            if self._settings.has_finnhub_key():
                return ("finnhub", "Configured via MARKET_DATA_PROVIDER=finnhub.")
            return (
                "finnhub",
                "Finnhub selected, but FINNHUB_API_KEY is missing. Requests will return unavailable (no silent demo substitution).",
            )
        if mode == "alphavantage":
            if self._settings.has_alpha_vantage_key():
                return ("alphavantage", "Configured via MARKET_DATA_PROVIDER=alphavantage.")
            return (
                "alphavantage",
                "Alpha Vantage selected, but ALPHA_VANTAGE_API_KEY is missing. Requests will return unavailable (no silent demo substitution).",
            )
        # Auto mode: prefer keyed commercial APIs if configured, otherwise live open-source Yahoo + Google News RSS
        if self._settings.has_finnhub_key():
            return ("finnhub", "Auto-selected Finnhub because FINNHUB_API_KEY is configured.")
        if self._settings.has_alpha_vantage_key():
            return (
                "alphavantage",
                "Auto-selected Alpha Vantage because ALPHA_VANTAGE_API_KEY is configured.",
            )
        return (
            "yahoo",
            "Auto-selected open-source Yahoo Finance (NSE/BSE/Global) + Google News RSS for real market data and news (no API key required).",
        )

    @property
    def active_provider_id(self) -> str:
        return self._active_id

    @property
    def selection_reason(self) -> str:
        return self._selection_reason

    @property
    def active_provider(self) -> BaseMarketDataProvider:
        return self._providers[self._active_id]

    def is_demo_mode(self) -> bool:
        return self.active_provider.is_demo

    def list_capabilities(self) -> list[ProviderCapabilities]:
        return [
            p.get_capabilities(active=(pid == self._active_id))
            for pid, p in self._providers.items()
        ]

    def _check_provider_rate_limit(self, provider_id: str) -> None:
        limiter = self._limiters.get(provider_id)
        if limiter is None:
            return
        allowed, retry_after = limiter.allow(provider_id)
        if not allowed:
            raise RateLimitError(
                f"Local throttle protecting {provider_id} quota. Retry in {retry_after}s.",
                retry_after_seconds=retry_after,
            )

    def _mark_cached(self, meta: SourceMeta, cached_at) -> SourceMeta:
        status = meta.data_status if meta.is_demo else DataStatus.CACHED
        return meta.model_copy(
            update={
                "data_status": status,
                "cache_status": "static_demo" if meta.is_demo else "hit",
                "notes": (
                    meta.notes
                    if meta.is_demo
                    else f"Served from server cache (cached {cached_at.strftime('%Y-%m-%d %H:%M:%S UTC')}). Original source status: {meta.data_status.value}."
                ),
            }
        )

    async def _cached_call(
        self,
        cache_key: str,
        ttl_seconds: int,
        fetcher: Callable[[], Awaitable[T]],
        meta_updater: Callable[[T, object], T] | None = None,
    ) -> T:
        hit = self.cache.get(cache_key)
        if hit is not None:
            value, cached_at = hit
            if meta_updater is not None:
                return meta_updater(value, cached_at)  # type: ignore[arg-type]
            return value  # type: ignore[return-value]

        # Enforce provider-level quota guard only on cache misses
        if not self.active_provider.is_demo:
            self._check_provider_rate_limit(self._active_id)

        result = await fetcher()
        self.cache.set(cache_key, result, ttl_seconds)
        return result

    async def search_stocks(
        self,
        query: str | None = None,
        *,
        sector: str | None = None,
        industry: str | None = None,
        domain: str | None = None,
        exchange: str | None = None,
    ) -> tuple[list[StockSummary], SourceMeta]:
        pid = self._active_id
        cache_key = f"{pid}:search:{(query or '').lower()}:{(sector or '').lower()}:{(industry or '').lower()}:{(domain or '').lower()}:{(exchange or '').lower()}"
        results = await self._cached_call(
            cache_key,
            self._settings.cache_ttl_search_seconds,
            lambda: self.active_provider.search_stocks(
                query,
                sector=sector,
                industry=industry,
                domain=domain,
                exchange=exchange,
            ),
        )
        if results:
            return results, results[0].meta
        caps = self.active_provider.get_capabilities(active=True)
        return (
            [],
            SourceMeta(
                provider_id=caps.provider_id,
                source_name=caps.display_name,
                source_url=caps.docs_url,
                data_status=caps.data_status,
                is_demo=caps.is_demo,
                cache_status="static_demo" if caps.is_demo else "live_fetch",
                fetched_at=utc_now(),
                timezone="UTC",
                update_cadence=caps.update_cadence,
                notes="No matching equities returned for the supplied query and filters.",
            ),
        )

    async def get_facets(self) -> FacetsResponse:
        # Use curated watchlist metadata directly for instant facet counts on Yahoo mode
        if self._active_id == "yahoo":
            from app.providers.yahoo import DEFAULT_WATCHLIST

            sectors: dict[str, int] = {}
            industries: dict[str, int] = {}
            domains: dict[str, int] = {}
            exchanges: dict[str, int] = {}
            for w in DEFAULT_WATCHLIST:
                sectors[w.sector] = sectors.get(w.sector, 0) + 1
                industries[w.industry] = industries.get(w.industry, 0) + 1
                domains[w.domain] = domains.get(w.domain, 0) + 1
                exchanges[w.exchange] = exchanges.get(w.exchange, 0) + 1
            caps = self.active_provider.get_capabilities(active=True)

            def to_b(counts: dict[str, int], descs: dict[str, str] | None = None) -> list[FacetBucket]:
                return [
                    FacetBucket(name=k, count=v, description=descs.get(k) if descs else None)
                    for k, v in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
                ]

            return FacetsResponse(
                sectors=to_b(sectors, SECTOR_DESCRIPTIONS),
                industries=to_b(industries),
                domains=to_b(domains),
                exchanges=to_b(exchanges),
                total_stocks=len(DEFAULT_WATCHLIST),
                meta=SourceMeta(
                    provider_id=caps.provider_id,
                    source_name=caps.display_name,
                    source_url=caps.docs_url,
                    data_status=caps.data_status,
                    is_demo=False,
                    cache_status="live_fetch",
                    fetched_at=utc_now(),
                    timezone="UTC",
                    update_cadence=caps.update_cadence,
                    notes="Curated NSE, BSE, NASDAQ & NYSE watchlist facets. Use Search to query any global symbol.",
                ),
            )

        items, meta = await self.search_stocks()
        sectors: dict[str, int] = {}
        industries: dict[str, int] = {}
        domains: dict[str, int] = {}
        exchanges: dict[str, int] = {}
        for item in items:
            if item.sector:
                sectors[item.sector] = sectors.get(item.sector, 0) + 1
            if item.industry:
                industries[item.industry] = industries.get(item.industry, 0) + 1
            if item.domain:
                domains[item.domain] = domains.get(item.domain, 0) + 1
            if item.exchange:
                exchanges[item.exchange] = exchanges.get(item.exchange, 0) + 1

        def to_buckets(counts: dict[str, int], descs: dict[str, str] | None = None) -> list[FacetBucket]:
            return [
                FacetBucket(
                    name=k,
                    count=v,
                    description=descs.get(k) if descs else None,
                )
                for k, v in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
            ]

        return FacetsResponse(
            sectors=to_buckets(sectors, SECTOR_DESCRIPTIONS),
            industries=to_buckets(industries),
            domains=to_buckets(domains),
            exchanges=to_buckets(exchanges),
            total_stocks=len(items),
            meta=meta,
        )

    async def get_quote(self, symbol: str, exchange: str | None = None) -> Quote:
        norm = symbol.strip().upper()
        ex_key = (exchange or "").strip().upper()
        return await self._cached_call(
            f"{self._active_id}:quote:{ex_key}:{norm}",
            self._settings.cache_ttl_quote_seconds,
            lambda: self.active_provider.get_quote(norm, exchange=ex_key or None),
            meta_updater=lambda q, ca: q.model_copy(update={"meta": self._mark_cached(q.meta, ca)}),
        )

    async def get_history(
        self,
        symbol: str,
        range_option: RangeOption = RangeOption.M1,
        exchange: str | None = None,
    ) -> HistoryResponse:
        norm = symbol.strip().upper()
        ex_key = (exchange or "").strip().upper()
        return await self._cached_call(
            f"{self._active_id}:history:{ex_key}:{norm}:{range_option.value}",
            self._settings.cache_ttl_history_seconds,
            lambda: self.active_provider.get_history(
                norm, range_option=range_option, exchange=ex_key or None
            ),
            meta_updater=lambda h, ca: h.model_copy(update={"meta": self._mark_cached(h.meta, ca)}),
        )

    async def get_profile(
        self, symbol: str, exchange: str | None = None
    ) -> CompanyProfile:
        norm = symbol.strip().upper()
        ex_key = (exchange or "").strip().upper()
        return await self._cached_call(
            f"{self._active_id}:profile:{ex_key}:{norm}",
            self._settings.cache_ttl_profile_seconds,
            lambda: self.active_provider.get_profile(norm, exchange=ex_key or None),
            meta_updater=lambda p, ca: p.model_copy(update={"meta": self._mark_cached(p.meta, ca)}),
        )

    async def get_fundamentals(
        self, symbol: str, exchange: str | None = None
    ) -> Fundamentals:
        norm = symbol.strip().upper()
        ex_key = (exchange or "").strip().upper()
        return await self._cached_call(
            f"{self._active_id}:fundamentals:{ex_key}:{norm}",
            self._settings.cache_ttl_profile_seconds,
            lambda: self.active_provider.get_fundamentals(norm, exchange=ex_key or None),
            meta_updater=lambda f, ca: f.model_copy(update={"meta": self._mark_cached(f.meta, ca)}),
        )

    async def get_events(
        self, symbol: str, exchange: str | None = None
    ) -> EventsResponse:
        norm = symbol.strip().upper()
        ex_key = (exchange or "").strip().upper()
        return await self._cached_call(
            f"{self._active_id}:events:{ex_key}:{norm}",
            self._settings.cache_ttl_events_seconds,
            lambda: self.active_provider.get_events(norm, exchange=ex_key or None),
            meta_updater=lambda e, ca: e.model_copy(update={"meta": self._mark_cached(e.meta, ca)}),
        )

    async def get_financials(
        self, symbol: str, exchange: str | None = None
    ) -> StockFinancialsResponse:
        norm = symbol.strip().upper()
        ex_key = (exchange or "").strip().upper()
        return await self._cached_call(
            f"{self._active_id}:financials:{ex_key}:{norm}",
            self._settings.cache_ttl_profile_seconds,
            lambda: self.active_provider.get_financials(norm, exchange=ex_key or None),
            meta_updater=lambda f, ca: f.model_copy(update={"meta": self._mark_cached(f.meta, ca)}),
        )

    async def get_technicals(
        self, symbol: str, exchange: str | None = None
    ) -> TechnicalSummaryResponse:
        norm = symbol.strip().upper()
        ex_key = (exchange or "").strip().upper()
        return await self._cached_call(
            f"{self._active_id}:technicals:{ex_key}:{norm}",
            self._settings.cache_ttl_history_seconds,
            lambda: self.active_provider.get_technicals(norm, exchange=ex_key or None),
            meta_updater=lambda t, ca: t.model_copy(update={"meta": self._mark_cached(t.meta, ca)}),
        )

    async def get_peers(
        self, symbol: str, exchange: str | None = None
    ) -> PeerComparisonResponse:
        norm = symbol.strip().upper()
        ex_key = (exchange or "").strip().upper()
        return await self._cached_call(
            f"{self._active_id}:peers:{ex_key}:{norm}",
            self._settings.cache_ttl_events_seconds,
            lambda: self.active_provider.get_peers(norm, exchange=ex_key or None),
            meta_updater=lambda p, ca: p.model_copy(update={"meta": self._mark_cached(p.meta, ca)}),
        )

    async def get_market_pulse(self) -> list[BenchmarkSeries]:
        try:
            return await self._cached_call(
                f"{self._active_id}:market_pulse",
                self._settings.cache_ttl_history_seconds,
                lambda: self.active_provider.get_market_pulse(),
            )
        except ProviderError:
            return []

    async def get_stock_detail(
        self, symbol: str, exchange: str | None = None
    ) -> StockDetailResponse:
        """Assemble partial-resilient detail view.

        If optional categories (fundamentals/events) fail, returns available
        sections with explicit ``UNAVAILABLE`` statuses and user-friendly warnings.
        """
        norm = symbol.strip().upper()
        ex_key = (exchange or "").strip().upper() or None
        warnings: list[str] = []
        availability: dict[str, DataStatus] = {}

        quote: Quote | None = None
        profile: CompanyProfile | None = None
        fundamentals: Fundamentals | None = None
        events: EventsResponse | None = None

        # Quote & profile are primary; propagate SymbolNotFound / ConfigError if both fail
        primary_error: ProviderError | None = None
        try:
            quote = await self.get_quote(norm, ex_key)
            availability["quote"] = quote.meta.data_status
        except ProviderConfigError:
            raise
        except ProviderError as exc:
            primary_error = exc
            availability["quote"] = DataStatus.UNAVAILABLE
            warnings.append(f"Quote unavailable: {exc.message}")

        try:
            profile = await self.get_profile(norm, ex_key)
            availability["profile"] = profile.meta.data_status
        except ProviderConfigError:
            raise
        except ProviderError as exc:
            if quote is None:
                raise (primary_error or exc)
            availability["profile"] = DataStatus.UNAVAILABLE
            warnings.append(f"Company profile unavailable: {exc.message}")

        # Optional sections degrade cleanly without failing the whole page
        try:
            fundamentals = await self.get_fundamentals(norm, ex_key)
            availability["fundamentals"] = fundamentals.meta.data_status
        except ProviderError as exc:
            availability["fundamentals"] = DataStatus.UNAVAILABLE
            warnings.append(f"Fundamentals unavailable: {exc.message}")

        try:
            events = await self.get_events(norm, ex_key)
            availability["events"] = events.meta.data_status
        except ProviderError as exc:
            availability["events"] = DataStatus.UNAVAILABLE
            warnings.append(f"Announcements/news unavailable: {exc.message}")

        resolved_exchange = (
            (quote.exchange if quote else None)
            or (profile.exchange if profile else None)
            or (ex_key or "UNKNOWN")
        )
        return StockDetailResponse(
            symbol=norm,
            exchange=resolved_exchange,
            quote=quote,
            profile=profile,
            fundamentals=fundamentals,
            events=events,
            availability=availability,
            warnings=warnings,
        )

    async def aclose(self) -> None:
        for provider in self._providers.values():
            await provider.aclose()
