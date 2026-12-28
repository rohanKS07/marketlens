"""DemoProvider serving clearly labeled synthetic equity data."""

from __future__ import annotations

from app.models import (
    BenchmarkSeries,
    CompanyProfile,
    DataStatus,
    EventsResponse,
    Fundamentals,
    HistoryResponse,
    PricePoint,
    ProviderCapabilities,
    Quote,
    RangeOption,
    SourceMeta,
    StockSummary,
)
from app.providers.base import BaseMarketDataProvider, SymbolNotFoundError, utc_now
from app.providers.demo_data import (
    DEMO_AS_OF_UTC,
    DEMO_BENCHMARKS,
    DEMO_STOCKS,
    DemoStockSpec,
    build_demo_events,
    build_demo_fundamentals,
    generate_series,
)

RANGE_TO_POINTS: dict[RangeOption, int] = {
    RangeOption.W1: 6,
    RangeOption.M1: 22,
    RangeOption.M3: 65,
    RangeOption.M6: 130,
    RangeOption.Y1: 252,
    RangeOption.ALL: 520,
}


class DemoProvider(BaseMarketDataProvider):
    """Self-contained synthetic market-data provider.

    Guaranteed to label every output with ``data_status=DataStatus.DEMO`` and
    ``is_demo=True``. Zero external network requests.
    """

    provider_id = "demo"
    display_name = "MarketLens Demo Dataset (Synthetic)"
    is_demo = True

    def __init__(self) -> None:
        self._specs: list[DemoStockSpec] = list(DEMO_STOCKS)
        self._by_symbol: dict[str, DemoStockSpec] = {s.symbol.upper(): s for s in self._specs}
        self._series_cache: dict[str, list[PricePoint]] = {}
        self._bench_cache: dict[str, list[PricePoint]] = {}

    def _meta(self, category_note: str | None = None) -> SourceMeta:
        base_note = (
            "Synthetic demonstration data for fictional companies. "
            "Not live market data, not real filings, and excluded from real analysis."
        )
        return SourceMeta(
            provider_id=self.provider_id,
            source_name="MarketLens Synthetic Demo Dataset",
            source_url=None,
            data_status=DataStatus.DEMO,
            is_demo=True,
            is_stale=False,
            cache_status="static_demo",
            as_of=DEMO_AS_OF_UTC,
            fetched_at=utc_now(),
            timezone="UTC",
            update_cadence="Static synthetic snapshot",
            notes=f"{base_note} {category_note}".strip() if category_note else base_note,
        )

    def _resolve(self, symbol: str, exchange: str | None = None) -> DemoStockSpec:
        norm = symbol.strip().upper()
        spec = self._by_symbol.get(norm)
        if spec is None:
            raise SymbolNotFoundError(norm, exchange)
        if exchange and exchange.strip().upper() != spec.exchange.upper():
            raise SymbolNotFoundError(norm, exchange.strip().upper())
        return spec

    def _get_full_series(self, spec: DemoStockSpec) -> list[PricePoint]:
        cached = self._series_cache.get(spec.symbol)
        if cached is not None:
            return cached
        pts = generate_series(
            base_price=spec.base_price,
            volatility=spec.volatility,
            drift=spec.drift,
            seed=spec.seed,
            base_volume=spec.base_volume,
            total_days=520,
            volume_spikes=spec.volume_spikes,
            price_shocks=spec.price_shocks,
            flat_quiet=spec.flat_quiet_demo,
        )
        self._series_cache[spec.symbol] = pts
        return pts

    def _get_benchmark(self, key: str, count: int) -> BenchmarkSeries | None:
        cfg = DEMO_BENCHMARKS.get(key)
        if cfg is None:
            return None
        pts = self._bench_cache.get(key)
        if pts is None:
            pts = generate_series(
                base_price=float(cfg["base_price"]),
                volatility=float(cfg["volatility"]),
                drift=float(cfg["drift"]),
                seed=int(cfg["seed"]),
                base_volume=0,
                total_days=520,
            )
            self._bench_cache[key] = pts
        sliced = pts[-count:] if count < len(pts) else pts
        return BenchmarkSeries(
            symbol=str(cfg["symbol"]),
            name=str(cfg["name"]),
            kind=cfg["kind"],  # type: ignore[arg-type]
            currency=str(cfg["currency"]),
            points=sliced,
            meta=self._meta("Synthetic benchmark index."),
        )

    def get_capabilities(self, active: bool = False) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider_id=self.provider_id,
            display_name=self.display_name,
            configured=True,
            active=active,
            coverage="10 fictional demo equities across NSE, BSE, NASDAQ, and NYSE",
            update_cadence="Static synthetic snapshot (no live market feed)",
            data_status=DataStatus.DEMO,
            licensing_notes=(
                "Synthetic in-repo fixture data; safe for local demos and testing. "
                "Does not represent real issuers, quotes, or exchange feeds."
            ),
            rate_limits="Local in-memory (no external quota)",
            required_env_vars=[],
            supports_history=True,
            supports_fundamentals=True,
            supports_events=True,
            supports_benchmarks=True,
            is_demo=True,
            docs_url=None,
        )

    async def search_stocks(
        self,
        query: str | None = None,
        *,
        sector: str | None = None,
        industry: str | None = None,
        domain: str | None = None,
        exchange: str | None = None,
    ) -> list[StockSummary]:
        q = (query or "").strip().lower()
        sec = (sector or "").strip().lower()
        ind = (industry or "").strip().lower()
        dom = (domain or "").strip().lower()
        exc = (exchange or "").strip().lower()

        results: list[StockSummary] = []
        for spec in self._specs:
            if sec and spec.sector.lower() != sec:
                continue
            if ind and spec.industry.lower() != ind:
                continue
            if dom and spec.domain.lower() != dom:
                continue
            if exc and spec.exchange.lower() != exc:
                continue
            if q:
                haystack = " ".join(
                    [
                        spec.symbol,
                        spec.name,
                        spec.exchange,
                        spec.sector,
                        spec.industry,
                        spec.domain,
                        spec.country,
                    ]
                ).lower()
                if q not in haystack:
                    continue

            series = self._get_full_series(spec)
            latest = series[-1]
            prev = series[-2]
            change = round(latest.close - prev.close, 2)
            change_pct = round((change / prev.close) * 100, 2) if prev.close else None
            results.append(
                StockSummary(
                    symbol=spec.symbol,
                    name=spec.name,
                    exchange=spec.exchange,
                    country=spec.country,
                    currency=spec.currency,
                    sector=spec.sector,
                    industry=spec.industry,
                    domain=spec.domain,
                    latest_price=latest.close,
                    change=change,
                    change_percent=change_pct,
                    volume=latest.volume,
                    market_cap=spec.market_cap,
                    pe_ratio=spec.pe_ratio,
                    price_as_of=latest.timestamp,
                    meta=self._meta(),
                )
            )
        return results

    async def get_quote(self, symbol: str, exchange: str | None = None) -> Quote:
        spec = self._resolve(symbol, exchange)
        series = self._get_full_series(spec)
        latest = series[-1]
        prev = series[-2]
        last_30 = series[-31:-1] if len(series) > 31 else series[:-1]
        vols = [p.volume for p in last_30 if p.volume is not None]
        avg_vol = int(round(sum(vols) / len(vols))) if vols else None
        last_year = series[-252:]
        high_52w = max((p.high for p in last_year if p.high is not None), default=None)
        low_52w = min((p.low for p in last_year if p.low is not None), default=None)
        change = round(latest.close - prev.close, 2)
        change_pct = round((change / prev.close) * 100, 2) if prev.close else None

        return Quote(
            symbol=spec.symbol,
            exchange=spec.exchange,
            currency=spec.currency,
            price=latest.close,
            previous_close=prev.close,
            open=latest.open,
            day_high=latest.high,
            day_low=latest.low,
            change=change,
            change_percent=change_pct,
            volume=latest.volume,
            avg_volume_30d=avg_vol,
            high_52w=high_52w,
            low_52w=low_52w,
            market_cap=spec.market_cap,
            meta=self._meta(),
        )

    async def get_history(
        self,
        symbol: str,
        range_option: RangeOption = RangeOption.M1,
        exchange: str | None = None,
    ) -> HistoryResponse:
        spec = self._resolve(symbol, exchange)
        full = self._get_full_series(spec)
        count = RANGE_TO_POINTS[range_option]
        points = full[-count:] if count < len(full) else list(full)
        start_c = points[0].close if points else None
        end_c = points[-1].close if points else None
        change = round(end_c - start_c, 2) if (start_c is not None and end_c is not None) else None
        change_pct = (
            round((change / start_c) * 100, 2) if (change is not None and start_c) else None
        )
        p_high = max((p.high if p.high is not None else p.close for p in points), default=None)
        p_low = min((p.low if p.low is not None else p.close for p in points), default=None)

        return HistoryResponse(
            symbol=spec.symbol,
            exchange=spec.exchange,
            currency=spec.currency,
            range=range_option,
            points=points,
            period_start_close=start_c,
            period_end_close=end_c,
            period_change=change,
            period_change_percent=change_pct,
            period_high=p_high,
            period_low=p_low,
            benchmark=self._get_benchmark(spec.benchmark_key, len(points)),
            sector_benchmark=self._get_benchmark(spec.sector_benchmark_key, len(points)),
            meta=self._meta(f"Range: {range_option.value} ({len(points)} synthetic sessions)."),
        )

    async def get_profile(
        self, symbol: str, exchange: str | None = None
    ) -> CompanyProfile:
        spec = self._resolve(symbol, exchange)
        return CompanyProfile(
            symbol=spec.symbol,
            name=spec.name,
            exchange=spec.exchange,
            country=spec.country,
            currency=spec.currency,
            sector=spec.sector,
            industry=spec.industry,
            domain=spec.domain,
            description=spec.description,
            website=spec.website,
            headquarters=spec.headquarters,
            employees=spec.employees,
            founded_year=spec.founded_year,
            isin=spec.isin,
            fiscal_year_end=spec.fiscal_year_end,
            meta=self._meta("Fictional issuer profile."),
        )

    async def get_fundamentals(
        self, symbol: str, exchange: str | None = None
    ) -> Fundamentals:
        spec = self._resolve(symbol, exchange)
        return Fundamentals(
            symbol=spec.symbol,
            exchange=spec.exchange,
            currency=spec.currency,
            metrics=build_demo_fundamentals(spec),
            meta=self._meta("Synthetic ratios; unavailable items are explicitly marked N/A."),
        )

    async def get_events(
        self, symbol: str, exchange: str | None = None
    ) -> EventsResponse:
        spec = self._resolve(symbol, exchange)
        events = build_demo_events(spec)
        return EventsResponse(
            symbol=spec.symbol,
            exchange=spec.exchange,
            events=events,
            meta=self._meta(
                "Synthetic corporate disclosures for UI demonstration only."
                if events
                else "No synthetic events recorded for this demo equity."
            ),
        )

    async def get_market_pulse(self) -> list[BenchmarkSeries]:
        out: list[BenchmarkSeries] = []
        for key in ("MKT_IN_DEMO", "MKT_US_DEMO", "SEC_IT_DEMO", "SEC_SEMI_DEMO"):
            series = self._get_benchmark(key, 22)
            if series is not None:
                out.append(series)
        return out
