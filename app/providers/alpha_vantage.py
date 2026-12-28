"""Alpha Vantage official REST API provider.

Documentation: https://www.alphavantage.co/documentation/
Notes:
- Requires server-side ``ALPHA_VANTAGE_API_KEY`` env var (never sent to browser).
- Free tier is strictly rate limited (typically 5 req/min, 25 req/day).
- Market data cadence is typically end-of-day / delayed depending on plan & exchange.
- Handles rate-limit ``Note`` / ``Information`` responses, invalid payloads,
  missing fields (preserved as ``None``), and timeouts gracefully.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx

from app.config import Settings, redact_secrets
from app.models import (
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


class AlphaVantageProvider(BaseMarketDataProvider):
    provider_id = "alphavantage"
    display_name = "Alpha Vantage REST API"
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
        if not self._settings.has_alpha_vantage_key():
            raise ProviderConfigError(
                "Alpha Vantage API key is not configured on the server (set ALPHA_VANTAGE_API_KEY)."
            )
        return self._settings.alpha_vantage_api_key.get_secret_value().strip()  # type: ignore[union-attr]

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
        data_status: DataStatus = DataStatus.END_OF_DAY,
        as_of: datetime | None = None,
        cadence: str = "End-of-day / delayed (plan dependent)",
        notes: str | None = None,
    ) -> SourceMeta:
        is_stale = False
        if as_of is not None:
            age = (utc_now() - as_of).total_seconds()
            is_stale = age > max(self._settings.quote_stale_after_seconds, 86400 * 4)
        return SourceMeta(
            provider_id=self.provider_id,
            source_name="Alpha Vantage",
            source_url="https://www.alphavantage.co/",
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

    async def _request(self, params: dict[str, str]) -> dict[str, object]:
        key = self._api_key()
        query = {**params, "apikey": key}
        client = self._ensure_client()
        try:
            resp = await client.get(self._settings.alpha_vantage_base_url, params=query)
        except httpx.TimeoutException as exc:
            raise ProviderUnavailableError("Alpha Vantage request timed out.") from exc
        except httpx.HTTPError as exc:
            safe_msg = redact_secrets(str(exc), self._settings.secret_values())
            raise ProviderUnavailableError(
                f"Alpha Vantage network error: {safe_msg}"
            ) from exc

        if resp.status_code == 429:
            raise RateLimitError(
                "Alpha Vantage rate limit reached. Please retry later.",
                retry_after_seconds=60,
            )
        if resp.status_code >= 500:
            raise ProviderUnavailableError("Alpha Vantage service is temporarily unavailable.")
        if resp.status_code != 200:
            raise ProviderUnavailableError(
                f"Alpha Vantage returned HTTP {resp.status_code}."
            )

        try:
            payload = resp.json()
        except ValueError as exc:
            raise MalformedPayloadError(
                "Alpha Vantage returned non-JSON content."
            ) from exc

        if not isinstance(payload, dict):
            raise MalformedPayloadError("Alpha Vantage payload was not a JSON object.")

        if "Note" in payload or "Information" in payload:
            msg = str(payload.get("Note") or payload.get("Information"))
            low = msg.lower()
            if "rate" in low or "limit" in low or "call frequency" in low or "per day" in low:
                raise RateLimitError(
                    "Alpha Vantage API quota or rate limit reached.",
                    retry_after_seconds=60,
                )
            raise ProviderUnavailableError(
                redact_secrets(msg[:220], self._settings.secret_values())
            )
        if "Error Message" in payload:
            raise SymbolNotFoundError(params.get("symbol", "UNKNOWN"))
        return payload

    def get_capabilities(self, active: bool = False) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider_id=self.provider_id,
            display_name=self.display_name,
            configured=self._settings.has_alpha_vantage_key(),
            active=active,
            coverage="US equities broadly; partial international tickers (e.g., .BSE suffixes)",
            update_cadence="End-of-day on free tier; delayed/intraday requires paid tier",
            data_status=DataStatus.END_OF_DAY,
            licensing_notes=(
                "Subject to Alpha Vantage Terms of Service. Redistribution may require a "
                "commercial license. Verify exchange licensing before production launch."
            ),
            rate_limits="Free tier: typically 5 req/min and 25 req/day",
            required_env_vars=["ALPHA_VANTAGE_API_KEY"],
            supports_history=True,
            supports_fundamentals=True,
            supports_events=False,
            supports_benchmarks=False,
            is_demo=False,
            docs_url="https://www.alphavantage.co/documentation/",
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
        payload = await self._request({"function": "SYMBOL_SEARCH", "keywords": q})
        matches = payload.get("bestMatches")
        if not isinstance(matches, list):
            return []

        results: list[StockSummary] = []
        meta = self._meta(
            data_status=DataStatus.DELAYED,
            cadence="Symbol directory lookup (quotes fetched on detail view)",
            notes="Search endpoint returns matching tickers without live prices to conserve quota.",
        )
        for item in matches:
            if not isinstance(item, dict):
                continue
            sym = str(item.get("1. symbol") or "").strip().upper()
            name = str(item.get("2. name") or "").strip()
            region = str(item.get("4. region") or "").strip() or None
            currency = str(item.get("8. currency") or "").strip() or None
            if not sym or not name:
                continue
            if exchange and region and exchange.lower() not in region.lower() and exchange.lower() not in sym.lower():
                continue
            results.append(
                StockSummary(
                    symbol=sym,
                    name=name,
                    exchange=region or "UNKNOWN",
                    country=region,
                    currency=currency,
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
        payload = await self._request({"function": "GLOBAL_QUOTE", "symbol": norm})
        gq = payload.get("Global Quote")
        if not isinstance(gq, dict) or not gq:
            raise SymbolNotFoundError(norm, exchange)

        price = safe_float(gq.get("05. price"))
        if price is None:
            raise MalformedPayloadError("Alpha Vantage quote missing numeric price field.")
        prev_close = safe_float(gq.get("08. previous close"))
        open_p = safe_float(gq.get("02. open"))
        high_p = safe_float(gq.get("03. high"))
        low_p = safe_float(gq.get("04. low"))
        change = safe_float(gq.get("09. change"))
        change_pct = safe_float(gq.get("10. change percent"))
        volume = safe_int(gq.get("06. volume"))
        day_str = str(gq.get("07. latest trading day") or "").strip()
        as_of: datetime | None = None
        if day_str:
            try:
                as_of = datetime.strptime(day_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            except ValueError:
                as_of = None

        return Quote(
            symbol=norm,
            exchange=(exchange or "US").upper(),
            currency=None,
            price=price,
            previous_close=prev_close,
            open=open_p,
            day_high=high_p,
            day_low=low_p,
            change=change,
            change_percent=change_pct,
            volume=volume,
            avg_volume_30d=None,
            high_52w=None,
            low_52w=None,
            market_cap=None,
            meta=self._meta(
                data_status=DataStatus.END_OF_DAY,
                as_of=as_of,
                notes="Latest trading-day close reported by Alpha Vantage GLOBAL_QUOTE.",
            ),
        )

    async def get_history(
        self,
        symbol: str,
        range_option: RangeOption = RangeOption.M1,
        exchange: str | None = None,
    ) -> HistoryResponse:
        norm = symbol.strip().upper()
        outputsize = "full" if range_option in (RangeOption.Y1, RangeOption.ALL) else "compact"
        payload = await self._request(
            {
                "function": "TIME_SERIES_DAILY",
                "symbol": norm,
                "outputsize": outputsize,
            }
        )
        series = payload.get("Time Series (Daily)")
        if not isinstance(series, dict) or not series:
            raise SymbolNotFoundError(norm, exchange)

        points: list[PricePoint] = []
        for date_str, bar in series.items():
            if not isinstance(bar, dict):
                continue
            close = safe_float(bar.get("4. close"))
            if close is None:
                continue
            try:
                dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            points.append(
                PricePoint(
                    timestamp=dt,
                    date=date_str,
                    open=safe_float(bar.get("1. open")),
                    high=safe_float(bar.get("2. high")),
                    low=safe_float(bar.get("3. low")),
                    close=close,
                    volume=safe_int(bar.get("5. volume")),
                )
            )
        points.sort(key=lambda p: p.timestamp)
        if not points:
            raise MalformedPayloadError("Alpha Vantage time series contained no valid rows.")

        # Slice to requested range window
        latest_dt = points[-1].timestamp
        window_days = {
            RangeOption.W1: 8,
            RangeOption.M1: 31,
            RangeOption.M3: 92,
            RangeOption.M6: 184,
            RangeOption.Y1: 366,
            RangeOption.ALL: 36500,
        }[range_option]
        cutoff = latest_dt - timedelta(days=window_days)
        sliced = [p for p in points if p.timestamp >= cutoff] or points[-5:]

        start_c = sliced[0].close
        end_c = sliced[-1].close
        change = round(end_c - start_c, 2)
        change_pct = round((change / start_c) * 100, 2) if start_c else None
        p_high = max((p.high if p.high is not None else p.close for p in sliced), default=None)
        p_low = min((p.low if p.low is not None else p.close for p in sliced), default=None)

        return HistoryResponse(
            symbol=norm,
            exchange=(exchange or "US").upper(),
            currency=None,
            range=range_option,
            points=sliced,
            period_start_close=start_c,
            period_end_close=end_c,
            period_change=change,
            period_change_percent=change_pct,
            period_high=p_high,
            period_low=p_low,
            benchmark=None,
            sector_benchmark=None,
            meta=self._meta(
                data_status=DataStatus.END_OF_DAY,
                as_of=sliced[-1].timestamp,
                notes="Daily unadjusted OHLCV bars from Alpha Vantage.",
            ),
        )

    async def get_profile(
        self, symbol: str, exchange: str | None = None
    ) -> CompanyProfile:
        norm = symbol.strip().upper()
        payload = await self._request({"function": "OVERVIEW", "symbol": norm})
        if not payload.get("Symbol"):
            raise SymbolNotFoundError(norm, exchange)
        return CompanyProfile(
            symbol=norm,
            name=str(payload.get("Name") or norm),
            exchange=str(payload.get("Exchange") or (exchange or "UNKNOWN")),
            country=str(payload.get("Country") or "") or None,
            currency=str(payload.get("Currency") or "") or None,
            sector=str(payload.get("Sector") or "") or None,
            industry=str(payload.get("Industry") or "") or None,
            domain=str(payload.get("Sector") or "") or None,
            description=str(payload.get("Description") or "") or None,
            website=str(payload.get("OfficialSite") or "") or None,
            headquarters=str(payload.get("Address") or "") or None,
            employees=None,
            founded_year=None,
            isin=None,
            fiscal_year_end=str(payload.get("FiscalYearEnd") or "") or None,
            meta=self._meta(
                data_status=DataStatus.END_OF_DAY,
                cadence="Periodic filing updates",
            ),
        )

    async def get_fundamentals(
        self, symbol: str, exchange: str | None = None
    ) -> Fundamentals:
        norm = symbol.strip().upper()
        payload = await self._request({"function": "OVERVIEW", "symbol": norm})
        if not payload.get("Symbol"):
            raise SymbolNotFoundError(norm, exchange)

        def m(key: str, label: str, raw: object, unit: str, desc: str) -> FundamentalMetric:
            val = safe_float(raw)
            return FundamentalMetric(
                key=key,
                label=label,
                value=val,
                unit=unit,  # type: ignore[arg-type]
                period="Latest reported",
                description=desc,
                available=val is not None,
                unavailable_reason="Not reported by Alpha Vantage." if val is None else None,
            )

        div_raw = safe_float(payload.get("DividendYield"))
        roe_raw = safe_float(payload.get("ReturnOnEquityTTM"))
        op_raw = safe_float(payload.get("OperatingMarginTTM"))
        rev_raw = safe_float(payload.get("QuarterlyRevenueGrowthYOY"))

        metrics = [
            m("market_cap", "Market Cap", payload.get("MarketCapitalization"), "currency_large", "Total market capitalization."),
            m("pe_ratio", "P/E Ratio", payload.get("PERatio"), "multiple", "Trailing price-to-earnings ratio."),
            m("pb_ratio", "P/B Ratio", payload.get("PriceToBookRatio"), "multiple", "Price-to-book ratio."),
            m("dividend_yield", "Dividend Yield", div_raw * 100 if div_raw is not None else None, "percent", "Annual dividend yield."),
            m("eps", "EPS (TTM)", payload.get("EPS"), "currency", "Trailing earnings per share."),
            m("roe", "ROE (TTM)", roe_raw * 100 if roe_raw is not None else None, "percent", "Return on equity."),
            m("operating_margin", "Operating Margin", op_raw * 100 if op_raw is not None else None, "percent", "Operating margin TTM."),
            m("revenue_growth_yoy", "Revenue Growth (YoY)", rev_raw * 100 if rev_raw is not None else None, "percent", "Quarterly YoY revenue growth."),
            m("beta", "Beta", payload.get("Beta"), "ratio", "Market sensitivity estimate."),
        ]
        return Fundamentals(
            symbol=norm,
            exchange=str(payload.get("Exchange") or (exchange or "UNKNOWN")),
            currency=str(payload.get("Currency") or "") or None,
            metrics=metrics,
            meta=self._meta(
                data_status=DataStatus.END_OF_DAY,
                cadence="Periodic filing updates",
            ),
        )

    async def get_events(
        self, symbol: str, exchange: str | None = None
    ) -> EventsResponse:
        return EventsResponse(
            symbol=symbol.strip().upper(),
            exchange=(exchange or "UNKNOWN").upper(),
            events=[],
            meta=self._meta(
                data_status=DataStatus.UNAVAILABLE,
                cadence="Not fetched on free tier",
                notes="Company news/filings require an authorized news feed or higher API tier.",
            ),
        )

    async def aclose(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None
