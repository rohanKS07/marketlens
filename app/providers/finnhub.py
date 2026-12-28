"""Finnhub official REST API provider.

Documentation: https://finnhub.io/docs/api
Notes:
- Requires server-side ``FINNHUB_API_KEY`` env var (never sent to browser).
- Free tier provides US real-time/delayed quotes, profiles, basic financials,
  and recent company news (typically 60 req/min). Historical candles may require
  a paid Finnhub plan; unavailable endpoints degrade cleanly without fabrication.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx

from app.config import Settings, redact_secrets
from app.models import (
    CompanyEvent,
    CompanyProfile,
    DataStatus,
    EventsResponse,
    FundamentalMetric,
    Fundamentals,
    HistoryResponse,
    PricePoint,
    ProviderCapabilities,
    Quote,
    RangeOption,
    SourceMeta,
    StockSummary,
)
from app.providers.base import (
    BaseMarketDataProvider,
    MalformedPayloadError,
    ProviderConfigError,
    ProviderUnavailableError,
    RateLimitError,
    SymbolNotFoundError,
    safe_float,
    safe_int,
    utc_now,
)


class FinnhubProvider(BaseMarketDataProvider):
    provider_id = "finnhub"
    display_name = "Finnhub Stock API"
    is_demo = False

    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings
        self._client = client
        self._owns_client = client is None

    def _api_key(self) -> str:
        if not self._settings.has_finnhub_key():
            raise ProviderConfigError(
                "Finnhub API key is not configured on the server (set FINNHUB_API_KEY)."
            )
        return self._settings.finnhub_api_key.get_secret_value().strip()  # type: ignore[union-attr]

    def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=self._settings.provider_timeout_seconds,
                headers={"User-Agent": "MarketLens/1.0"},
            )
        return self._client

    def _meta(
        self,
        *,
        data_status: DataStatus = DataStatus.DELAYED,
        as_of: datetime | None = None,
        cadence: str = "Delayed / live depending on exchange & Finnhub plan",
        notes: str | None = None,
    ) -> SourceMeta:
        is_stale = False
        if as_of is not None:
            age = (utc_now() - as_of).total_seconds()
            is_stale = age > self._settings.quote_stale_after_seconds
        return SourceMeta(
            provider_id=self.provider_id,
            source_name="Finnhub",
            source_url="https://finnhub.io/",
            data_status=data_status,
            is_demo=False,
            is_stale=is_stale,
            cache_status="live_fetch",
            as_of=as_of,
            fetched_at=utc_now(),
            timezone="UTC",
            update_cadence=cadence,
            notes=notes,
        )

    async def _request(self, path: str, params: dict[str, str]) -> object:
        key = self._api_key()
        client = self._ensure_client()
        url = f"{self._settings.finnhub_base_url.rstrip('/')}/{path.lstrip('/')}"
        try:
            resp = await client.get(url, params=params, headers={"X-Finnhub-Token": key})
        except httpx.TimeoutException as exc:
            raise ProviderUnavailableError("Finnhub request timed out.") from exc
        except httpx.HTTPError as exc:
            safe_msg = redact_secrets(str(exc), self._settings.secret_values())
            raise ProviderUnavailableError(f"Finnhub network error: {safe_msg}") from exc

        if resp.status_code == 429:
            raise RateLimitError(
                "Finnhub API rate limit exceeded. Please wait briefly before retrying.",
                retry_after_seconds=30,
            )
        if resp.status_code == 401:
            raise ProviderConfigError("Finnhub rejected the configured server API key.")
        if resp.status_code == 403:
            raise ProviderUnavailableError(
                "This Finnhub endpoint requires a higher API plan or exchange entitlement."
            )
        if resp.status_code >= 500:
            raise ProviderUnavailableError("Finnhub service is temporarily unavailable.")
        if resp.status_code != 200:
            raise ProviderUnavailableError(f"Finnhub returned HTTP {resp.status_code}.")

        try:
            return resp.json()
        except ValueError as exc:
            raise MalformedPayloadError("Finnhub returned non-JSON content.") from exc

    def get_capabilities(self, active: bool = False) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider_id=self.provider_id,
            display_name=self.display_name,
            configured=self._settings.has_finnhub_key(),
            active=active,
            coverage="US equities broadly; international availability depends on API plan",
            update_cadence="Real-time/delayed US quotes (plan & market-hours dependent)",
            data_status=DataStatus.DELAYED,
            licensing_notes=(
                "Subject to Finnhub API Terms. Display/redistribution rights and exchange "
                "real-time entitlements depend on your Finnhub subscription."
            ),
            rate_limits="Free tier: typically 60 req/min",
            required_env_vars=["FINNHUB_API_KEY"],
            supports_history=True,
            supports_fundamentals=True,
            supports_events=True,
            supports_benchmarks=False,
            is_demo=False,
            docs_url="https://finnhub.io/docs/api",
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
        q = (query or "").strip()
        if not q:
            return []
        payload = await self._request("search", {"q": q})
        if not isinstance(payload, dict) or not isinstance(payload.get("result"), list):
            raise MalformedPayloadError("Unexpected Finnhub search response shape.")
        meta = self._meta(
            data_status=DataStatus.DELAYED,
            cadence="Symbol lookup (live quotes fetched on detail view)",
        )
        results: list[StockSummary] = []
        for row in payload["result"]:
            if not isinstance(row, dict):
                continue
            sym = str(row.get("symbol") or "").strip().upper()
            name = str(row.get("description") or "").strip()
            if not sym or not name:
                continue
            results.append(
                StockSummary(
                    symbol=sym,
                    name=name,
                    exchange=(exchange or "US/GLOBAL").upper(),
                    country=None,
                    currency=None,
                    sector=None,
                    industry=None,
                    domain=None,
                    latest_price=None,
                    change=None,
                    change_percent=None,
                    volume=None,
                    market_cap=None,
                    pe_ratio=None,
                    price_as_of=None,
                    meta=meta,
                )
            )
        return results

    async def get_quote(self, symbol: str, exchange: str | None = None) -> Quote:
        norm = symbol.strip().upper()
        payload = await self._request("quote", {"symbol": norm})
        if not isinstance(payload, dict):
            raise MalformedPayloadError("Unexpected Finnhub quote response shape.")
        price = safe_float(payload.get("c"))
        if price is None or price == 0:
            # Finnhub returns all zeros for unknown tickers
            if safe_float(payload.get("t")) in (None, 0):
                raise SymbolNotFoundError(norm, exchange)
        ts_raw = safe_int(payload.get("t"))
        as_of = (
            datetime.fromtimestamp(ts_raw, tz=timezone.utc)
            if ts_raw and ts_raw > 0
            else None
        )
        return Quote(
            symbol=norm,
            exchange=(exchange or "US").upper(),
            currency=None,
            price=price,
            previous_close=safe_float(payload.get("pc")),
            open=safe_float(payload.get("o")),
            day_high=safe_float(payload.get("h")),
            day_low=safe_float(payload.get("l")),
            change=safe_float(payload.get("d")),
            change_percent=safe_float(payload.get("dp")),
            volume=None,
            avg_volume_30d=None,
            high_52w=None,
            low_52w=None,
            market_cap=None,
            meta=self._meta(
                data_status=DataStatus.DELAYED,
                as_of=as_of,
                notes="Labeled delayed unless exchange real-time entitlement is verified.",
            ),
        )

    async def get_history(
        self,
        symbol: str,
        range_option: RangeOption = RangeOption.M1,
        exchange: str | None = None,
    ) -> HistoryResponse:
        norm = symbol.strip().upper()
        days = {
            RangeOption.W1: 10,
            RangeOption.M1: 32,
            RangeOption.M3: 95,
            RangeOption.M6: 185,
            RangeOption.Y1: 370,
            RangeOption.ALL: 1825,
        }[range_option]
        now_dt = utc_now()
        from_ts = int((now_dt - timedelta(days=days)).timestamp())
        to_ts = int(now_dt.timestamp())
        payload = await self._request(
            "stock/candle",
            {
                "symbol": norm,
                "resolution": "D",
                "from": str(from_ts),
                "to": str(to_ts),
            },
        )
        if not isinstance(payload, dict) or payload.get("s") != "ok":
            return HistoryResponse(
                symbol=norm,
                exchange=(exchange or "US").upper(),
                currency=None,
                range=range_option,
                points=[],
                meta=self._meta(
                    data_status=DataStatus.UNAVAILABLE,
                    notes="Historical candle data was not returned (may require a paid Finnhub plan).",
                ),
            )
        closes = payload.get("c") or []
        timestamps = payload.get("t") or []
        opens = payload.get("o") or []
        highs = payload.get("h") or []
        lows = payload.get("l") or []
        vols = payload.get("v") or []
        if not isinstance(closes, list) or not isinstance(timestamps, list):
            raise MalformedPayloadError("Malformed Finnhub candle arrays.")

        points: list[PricePoint] = []
        for idx, (c_raw, t_raw) in enumerate(zip(closes, timestamps)):
            c = safe_float(c_raw)
            t = safe_int(t_raw)
            if c is None or t is None:
                continue
            dt = datetime.fromtimestamp(t, tz=timezone.utc)
            points.append(
                PricePoint(
                    timestamp=dt,
                    date=dt.strftime("%Y-%m-%d"),
                    open=safe_float(opens[idx]) if idx < len(opens) else None,
                    high=safe_float(highs[idx]) if idx < len(highs) else None,
                    low=safe_float(lows[idx]) if idx < len(lows) else None,
                    close=c,
                    volume=safe_int(vols[idx]) if idx < len(vols) else None,
                )
            )
        points.sort(key=lambda p: p.timestamp)
        start_c = points[0].close if points else None
        end_c = points[-1].close if points else None
        change = round(end_c - start_c, 2) if (start_c is not None and end_c is not None) else None
        change_pct = (
            round((change / start_c) * 100, 2) if (change is not None and start_c) else None
        )
        return HistoryResponse(
            symbol=norm,
            exchange=(exchange or "US").upper(),
            currency=None,
            range=range_option,
            points=points,
            period_start_close=start_c,
            period_end_close=end_c,
            period_change=change,
            period_change_percent=change_pct,
            period_high=max((p.high if p.high is not None else p.close for p in points), default=None),
            period_low=min((p.low if p.low is not None else p.close for p in points), default=None),
            meta=self._meta(
                data_status=DataStatus.END_OF_DAY,
                as_of=points[-1].timestamp if points else None,
                notes="Daily OHLCV candles from Finnhub.",
            ),
        )

    async def get_profile(
        self, symbol: str, exchange: str | None = None
    ) -> CompanyProfile:
        norm = symbol.strip().upper()
        payload = await self._request("stock/profile2", {"symbol": norm})
        if not isinstance(payload, dict) or not payload.get("name"):
            raise SymbolNotFoundError(norm, exchange)
        return CompanyProfile(
            symbol=norm,
            name=str(payload.get("name") or norm),
            exchange=str(payload.get("exchange") or (exchange or "UNKNOWN")),
            country=str(payload.get("country") or "") or None,
            currency=str(payload.get("currency") or "") or None,
            sector=str(payload.get("finnhubIndustry") or "") or None,
            industry=str(payload.get("finnhubIndustry") or "") or None,
            domain=str(payload.get("finnhubIndustry") or "") or None,
            description=None,
            website=str(payload.get("weburl") or "") or None,
            headquarters=None,
            employees=None,
            founded_year=None,
            isin=None,
            fiscal_year_end=None,
            meta=self._meta(data_status=DataStatus.DELAYED, cadence="Company directory"),
        )

    async def get_fundamentals(
        self, symbol: str, exchange: str | None = None
    ) -> Fundamentals:
        norm = symbol.strip().upper()
        payload = await self._request("stock/metric", {"symbol": norm, "metric": "all"})
        metric_map = payload.get("metric") if isinstance(payload, dict) else None
        if not isinstance(metric_map, dict):
            metric_map = {}

        def fm(key: str, label: str, raw: object, unit: str, desc: str) -> FundamentalMetric:
            val = safe_float(raw)
            return FundamentalMetric(
                key=key,
                label=label,
                value=val,
                unit=unit,  # type: ignore[arg-type]
                period="Latest reported",
                description=desc,
                available=val is not None,
                unavailable_reason="Not returned by Finnhub." if val is None else None,
            )

        mcap_millions = safe_float(metric_map.get("marketCapitalization"))
        metrics = [
            fm(
                "market_cap",
                "Market Cap",
                mcap_millions * 1_000_000 if mcap_millions is not None else None,
                "currency_large",
                "Market capitalization reported by Finnhub.",
            ),
            fm("pe_ratio", "P/E Ratio", metric_map.get("peBasicExclExtraTTM"), "multiple", "Trailing P/E."),
            fm("pb_ratio", "P/B Ratio", metric_map.get("pbAnnual"), "multiple", "Annual price-to-book."),
            fm("dividend_yield", "Dividend Yield", metric_map.get("dividendYieldIndicatedAnnual"), "percent", "Indicated annual dividend yield."),
            fm("eps", "EPS (TTM)", metric_map.get("epsBasicExclExtraItemsTTM"), "currency", "Trailing diluted EPS."),
            fm("roe", "ROE (TTM)", metric_map.get("roeTTM"), "percent", "Return on equity TTM."),
            fm("debt_to_equity", "Debt / Equity", metric_map.get("totalDebt/totalEquityAnnual"), "ratio", "Annual total debt to equity."),
            fm("beta", "Beta", metric_map.get("beta"), "ratio", "Market sensitivity estimate."),
        ]
        return Fundamentals(
            symbol=norm,
            exchange=(exchange or "US").upper(),
            currency=None,
            metrics=metrics,
            meta=self._meta(data_status=DataStatus.END_OF_DAY, cadence="Periodic filings"),
        )

    async def get_events(
        self, symbol: str, exchange: str | None = None
    ) -> EventsResponse:
        norm = symbol.strip().upper()
        now_dt = utc_now()
        from_date = (now_dt - timedelta(days=45)).strftime("%Y-%m-%d")
        to_date = now_dt.strftime("%Y-%m-%d")
        payload = await self._request(
            "company-news", {"symbol": norm, "from": from_date, "to": to_date}
        )
        if not isinstance(payload, list):
            raise MalformedPayloadError("Unexpected Finnhub company-news response shape.")
        events: list[CompanyEvent] = []
        for idx, item in enumerate(payload[:20]):
            if not isinstance(item, dict):
                continue
            headline = str(item.get("headline") or "").strip()
            dt_raw = safe_int(item.get("datetime"))
            if not headline or not dt_raw:
                continue
            events.append(
                CompanyEvent(
                    id=f"FH-{item.get('id', idx)}",
                    symbol=norm,
                    category="news",
                    title=headline,
                    summary=str(item.get("summary") or "") or None,
                    published_at=datetime.fromtimestamp(dt_raw, tz=timezone.utc),
                    period_label=None,
                    source_name=str(item.get("source") or "Finnhub News Feed"),
                    source_url=str(item.get("url") or "") or None,
                    is_demo=False,
                    direction_hint="not_assessed",
                )
            )
        events.sort(key=lambda e: e.published_at, reverse=True)
        return EventsResponse(
            symbol=norm,
            exchange=(exchange or "US").upper(),
            events=events,
            meta=self._meta(
                data_status=DataStatus.DELAYED,
                as_of=events[0].published_at if events else None,
                cadence="Third-party news headlines via Finnhub",
            ),
        )

    async def aclose(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None
