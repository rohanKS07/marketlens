"""Open-source live market-data & news provider using Yahoo Finance + Google News RSS.

Data Sources:
- Market quotes, historical OHLCV, search, and index benchmarks via Yahoo Finance
  public JSON endpoints and the open-source ``yfinance`` Python library.
- Company announcements & news via Yahoo Finance ``Ticker.news`` merged with
  public Google News RSS XML feeds (parsed safely via stdlib ``xml.etree``).

Coverage & Provenance:
- Broad coverage of NSE (``.NS``), BSE (``.BO``), NASDAQ, NYSE, and major indices
  (``^NSEI`` NIFTY 50, ``^BSESN`` SENSEX, ``^NSEBANK``, ``^CNXIT``, ``^GSPC``, etc.).
- Honestly labeled ``DELAYED`` (quotes/news) or ``END_OF_DAY`` (daily bars/fundamentals)
  — never misrepresented as exchange-licensed real-time feeds.
- Personal informational research use only; commercial redistribution requires an
  authorized exchange/vendor license.
"""

from __future__ import annotations

import asyncio
import email.utils
import logging
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import quote_plus

import httpx
import yfinance as yf

from app.config import Settings
from app.models import (
    BenchmarkSeries,
    CompanyEvent,
    CompanyProfile,
    CorporateCalendarEvent,
    DataStatus,
    EventsResponse,
    FinancialRow,
    FinancialStatement,
    FundamentalMetric,
    Fundamentals,
    HistoryResponse,
    PeerComparisonResponse,
    PeerComparisonRow,
    PricePoint,
    ProviderCapabilities,
    Quote,
    RangeOption,
    ShareholdingSnapshot,
    SourceMeta,
    StockFinancialsResponse,
    StockSummary,
)
from app.services.financial_utils import (
    compute_growth_metrics,
    compute_peer_median,
    compute_pros_cons,
)
from app.providers.base import (
    BaseMarketDataProvider,
    MalformedPayloadError,
    ProviderError,
    ProviderUnavailableError,
    RateLimitError,
    SymbolNotFoundError,
    safe_float,
    safe_int,
    utc_now,
)

logger = logging.getLogger(__name__)

YAHOO_BASE = "https://query1.finance.yahoo.com"
YAHOO_FALLBACK_BASE = "https://query2.finance.yahoo.com"
GOOGLE_NEWS_RSS_BASE = "https://news.google.com/rss/search"
USER_AGENT = "MarketLensResearch/1.0 (informational stock research)"


@dataclass(frozen=True)
class WatchlistEntry:
    yahoo_symbol: str
    display_symbol: str
    name: str
    exchange: str
    country: str
    currency: str
    sector: str
    industry: str
    domain: str
    sector_benchmark: str | None = None


# Curated multi-exchange, multi-sector discovery basket of verified live listings.
# Users can still search ANY ticker or company worldwide via live Yahoo Search.
DEFAULT_WATCHLIST: tuple[WatchlistEntry, ...] = (
    WatchlistEntry("RELIANCE.NS", "RELIANCE.NS", "Reliance Industries Ltd.", "NSE", "India", "INR", "Energy", "Oil, Gas & Petrochemicals", "Energy, Retail & Telecom", "^CNXENERGY"),
    WatchlistEntry("TCS.NS", "TCS.NS", "Tata Consultancy Services Ltd.", "NSE", "India", "INR", "Information Technology", "IT Services & Consulting", "Software & Cloud Services", "^CNXIT"),
    WatchlistEntry("HDFCBANK.NS", "HDFCBANK.NS", "HDFC Bank Ltd.", "NSE", "India", "INR", "Financial Services", "Private Sector Banking", "Banking & Digital Payments", "^NSEBANK"),
    WatchlistEntry("INFY.NS", "INFY.NS", "Infosys Ltd.", "NSE", "India", "INR", "Information Technology", "IT Services & Consulting", "Software & Cloud Services", "^CNXIT"),
    WatchlistEntry("ICICIBANK.NS", "ICICIBANK.NS", "ICICI Bank Ltd.", "NSE", "India", "INR", "Financial Services", "Private Sector Banking", "Banking & Digital Payments", "^NSEBANK"),
    WatchlistEntry("BHARTIARTL.NS", "BHARTIARTL.NS", "Bharti Airtel Ltd.", "NSE", "India", "INR", "Telecommunication", "Wireless Telecom Services", "Energy, Retail & Telecom", None),
    WatchlistEntry("ITC.NS", "ITC.NS", "ITC Ltd.", "NSE", "India", "INR", "Consumer Staples", "FMCG & Diversified Consumer", "Consumer Goods & Retail", "^CNXFMCG"),
    WatchlistEntry("SUNPHARMA.NS", "SUNPHARMA.NS", "Sun Pharmaceutical Industries Ltd.", "NSE", "India", "INR", "Healthcare", "Pharmaceuticals", "Healthcare & Lifesciences", "^CNXPHARMA"),
    WatchlistEntry("LT.NS", "LT.NS", "Larsen & Toubro Ltd.", "NSE", "India", "INR", "Industrials", "Engineering & Infrastructure", "Infrastructure & Manufacturing", None),
    WatchlistEntry("SBIN.NS", "SBIN.NS", "State Bank of India", "NSE", "India", "INR", "Financial Services", "Public Sector Banking", "Banking & Digital Payments", "^NSEBANK"),
    WatchlistEntry("MARUTI.NS", "MARUTI.NS", "Maruti Suzuki India Ltd.", "NSE", "India", "INR", "Consumer Discretionary", "Automobiles", "Mobility & Automotive", "^CNXAUTO"),
    WatchlistEntry("BAJFINANCE.NS", "BAJFINANCE.NS", "Bajaj Finance Ltd.", "NSE", "India", "INR", "Financial Services", "Consumer NBFC & Lending", "Banking & Digital Payments", "^NSEBANK"),
    WatchlistEntry("RELIANCE.BO", "RELIANCE.BO", "Reliance Industries Ltd. (BSE)", "BSE", "India", "INR", "Energy", "Oil, Gas & Petrochemicals", "Energy, Retail & Telecom", "^CNXENERGY"),
    WatchlistEntry("TCS.BO", "TCS.BO", "Tata Consultancy Services Ltd. (BSE)", "BSE", "India", "INR", "Information Technology", "IT Services & Consulting", "Software & Cloud Services", "^CNXIT"),
    WatchlistEntry("AAPL", "AAPL", "Apple Inc.", "NASDAQ", "United States", "USD", "Information Technology", "Consumer Electronics & Ecosystem", "AI & Big Tech", "^IXIC"),
    WatchlistEntry("NVDA", "NVDA", "NVIDIA Corporation", "NASDAQ", "United States", "USD", "Information Technology", "Semiconductors", "AI & Big Tech", "^IXIC"),
    WatchlistEntry("MSFT", "MSFT", "Microsoft Corporation", "NASDAQ", "United States", "USD", "Information Technology", "Enterprise Software & Cloud", "AI & Big Tech", "^IXIC"),
    WatchlistEntry("GOOGL", "GOOGL", "Alphabet Inc.", "NASDAQ", "United States", "USD", "Communication Services", "Internet Platforms & AI", "AI & Big Tech", "^IXIC"),
)

WATCHLIST_BY_SYMBOL: dict[str, WatchlistEntry] = {w.yahoo_symbol.upper(): w for w in DEFAULT_WATCHLIST}

MARKET_PULSE_INDICES: tuple[tuple[str, str, str], ...] = (
    ("^NSEI", "NIFTY 50", "INR"),
    ("^BSESN", "SENSEX", "INR"),
    ("^CNXIT", "NIFTY IT", "INR"),
    ("^GSPC", "S&P 500", "USD"),
)

SECTOR_TO_INDIA_INDEX: dict[str, tuple[str, str]] = {
    "Information Technology": ("^CNXIT", "NIFTY IT Index"),
    "Technology": ("^CNXIT", "NIFTY IT Index"),
    "Financial Services": ("^NSEBANK", "NIFTY Bank Index"),
    "Healthcare": ("^CNXPHARMA", "NIFTY Pharma Index"),
    "Consumer Defensive": ("^CNXFMCG", "NIFTY FMCG Index"),
    "Consumer Staples": ("^CNXFMCG", "NIFTY FMCG Index"),
    "Energy": ("^CNXENERGY", "NIFTY Energy Index"),
    "Consumer Cyclical": ("^CNXAUTO", "NIFTY Auto Index"),
    "Consumer Discretionary": ("^CNXAUTO", "NIFTY Auto Index"),
}

RANGE_MAP: dict[RangeOption, tuple[str, str]] = {
    RangeOption.W1: ("7d", "1d"),
    RangeOption.M1: ("1mo", "1d"),
    RangeOption.M3: ("3mo", "1d"),
    RangeOption.M6: ("6mo", "1d"),
    RangeOption.Y1: ("1y", "1d"),
    RangeOption.ALL: ("5y", "1wk"),
}

EXCHANGE_DISPLAY_MAP: dict[str, str] = {
    "NSI": "NSE",
    "NSE": "NSE",
    "BSE": "BSE",
    "BO": "BSE",
    "NMS": "NASDAQ",
    "NGM": "NASDAQ",
    "NCM": "NASDAQ",
    "NIM": "NASDAQ",
    "NYQ": "NYSE",
    "ASE": "AMEX",
    "SNP": "INDEX",
}


def normalize_exchange(raw_exchange: str | None, symbol: str = "") -> str:
    sym = symbol.upper()
    if sym.endswith(".NS"):
        return "NSE"
    if sym.endswith(".BO"):
        return "BSE"
    if not raw_exchange:
        return "UNKNOWN"
    return EXCHANGE_DISPLAY_MAP.get(raw_exchange.upper(), raw_exchange.upper())


def resolve_yahoo_symbol(symbol: str, exchange: str | None = None) -> str:
    """Convert user/route ticker + optional exchange into a Yahoo Finance symbol."""
    norm = symbol.strip().upper()
    if norm.startswith("^") or "." in norm:
        return norm
    ex = (exchange or "").strip().upper()
    if ex in ("NSE", "NSI"):
        return f"{norm}.NS"
    if ex in ("BSE", "BO"):
        return f"{norm}.BO"
    return norm


def _parse_rfc2822_or_iso(raw: str | None) -> datetime | None:
    if not raw:
        return None
    text = raw.strip()
    try:
        dt = email.utils.parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        pass
    try:
        iso = text.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def _clean_html_text(text: str | None) -> str:
    if not text:
        return ""
    stripped = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", stripped).strip()


def _parse_google_news_rss(xml_text: str, symbol: str, limit: int = 12) -> list[CompanyEvent]:
    """Safely parse Google News RSS XML into normalized CompanyEvent objects."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    events: list[CompanyEvent] = []
    for idx, item in enumerate(root.findall(".//item")):
        if len(events) >= limit:
            break
        raw_title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip() or None
        pub_raw = item.findtext("pubDate")
        pub_dt = _parse_rfc2822_or_iso(pub_raw)
        if not raw_title or pub_dt is None:
            continue
        source_el = item.find("source")
        source_name = (source_el.text.strip() if source_el is not None and source_el.text else "")
        source_url = source_el.attrib.get("url") if source_el is not None else None
        # Google News often appends " - Publisher" to title; trim cleanly
        title = raw_title
        if source_name and title.endswith(f" - {source_name}"):
            title = title[: -(len(source_name) + 3)].strip()
        elif " - " in title and not source_name:
            parts = title.rsplit(" - ", 1)
            title, source_name = parts[0].strip(), parts[1].strip()
        events.append(
            CompanyEvent(
                id=f"GNR-{idx}-{int(pub_dt.timestamp())}",
                symbol=symbol,
                category="news",
                title=title,
                summary=None,
                published_at=pub_dt,
                period_label=pub_dt.strftime("%Y-%m-%d"),
                source_name=f"{source_name} (via Google News RSS)" if source_name else "Google News RSS",
                source_url=link or source_url,
                is_demo=False,
                direction_hint="not_assessed",
            )
        )
    return events


class YahooPublicProvider(BaseMarketDataProvider):
    """Live open-source market data (Yahoo Finance / yfinance) + Google News RSS."""

    provider_id = "yahoo"
    display_name = "Yahoo Finance (Open-Source) + Google News RSS"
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
        self._info_cache: dict[str, tuple[dict[str, object], float]] = {}

    def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=max(self._settings.provider_timeout_seconds, 10.0),
                headers={"User-Agent": USER_AGENT, "Accept": "application/json, application/xml, text/xml"},
                follow_redirects=True,
            )
        return self._client

    def _meta(
        self,
        *,
        source_name: str = "Yahoo Finance (Open-Source)",
        source_url: str | None = "https://finance.yahoo.com/",
        data_status: DataStatus = DataStatus.DELAYED,
        as_of: datetime | None = None,
        cadence: str = "Delayed public market data (exchange & market-hours dependent)",
        notes: str | None = None,
    ) -> SourceMeta:
        is_stale = False
        if as_of is not None:
            age = (utc_now() - as_of).total_seconds()
            # Markets close on weekends/holidays; only flag stale past 4 days for EOD/delayed
            threshold = 86400 * 4 if data_status == DataStatus.END_OF_DAY else max(self._settings.quote_stale_after_seconds * 4, 86400 * 3)
            is_stale = age > threshold
        return SourceMeta(
            provider_id=self.provider_id,
            source_name=source_name,
            source_url=source_url,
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

    def get_capabilities(self, active: bool = False) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider_id=self.provider_id,
            display_name=self.display_name,
            configured=True,
            active=active,
            coverage="Live NSE (.NS), BSE (.BO), NASDAQ, NYSE equities + major Indian & US indices (NIFTY 50, SENSEX, S&P 500)",
            update_cadence="Delayed quotes & daily OHLCV bars; live news via Yahoo Finance & Google News RSS",
            data_status=DataStatus.DELAYED,
            licensing_notes=(
                "Uses open-source yfinance / Yahoo Finance public endpoints and public Google News RSS "
                "for personal informational research only. Not an exchange-licensed real-time feed; "
                "verify critical figures against official NSE/BSE/SEC filings. Commercial redistribution requires a vendor license."
            ),
            rate_limits="Best-effort public endpoints (protected by server TTL cache & gentle throttling)",
            required_env_vars=[],
            supports_history=True,
            supports_fundamentals=True,
            supports_events=True,
            supports_benchmarks=True,
            is_demo=False,
            docs_url="https://github.com/ranaroussi/yfinance",
        )

    def _fetch_chart_via_yfinance_sync(
        self, yahoo_symbol: str, yf_range: str, interval: str
    ) -> dict[str, object] | None:
        """Fallback chart loader using yfinance (which uses curl_cffi sessions)."""
        try:
            ticker = yf.Ticker(yahoo_symbol)
            hist = ticker.history(period=yf_range, interval=interval, auto_adjust=False)
            if hist is None or hist.empty:
                return None
            timestamps: list[int] = []
            opens: list[float | None] = []
            highs: list[float | None] = []
            lows: list[float | None] = []
            closes: list[float | None] = []
            vols: list[int | None] = []
            for idx, row in hist.iterrows():
                ts = int(idx.timestamp()) if hasattr(idx, "timestamp") else None
                c = safe_float(row.get("Close"))
                if ts is None or c is None:
                    continue
                timestamps.append(ts)
                opens.append(safe_float(row.get("Open")))
                highs.append(safe_float(row.get("High")))
                lows.append(safe_float(row.get("Low")))
                closes.append(c)
                vols.append(safe_int(row.get("Volume")))
            if not closes:
                return None
            return {
                "meta": {
                    "symbol": yahoo_symbol,
                    "regularMarketPrice": closes[-1],
                    "chartPreviousClose": closes[-2] if len(closes) >= 2 else closes[-1],
                    "regularMarketVolume": vols[-1],
                    "regularMarketTime": timestamps[-1],
                    "exchangeName": "NSI" if yahoo_symbol.endswith(".NS") else ("BSE" if yahoo_symbol.endswith(".BO") else ""),
                    "currency": "INR" if yahoo_symbol.endswith((".NS", ".BO")) else None,
                },
                "timestamp": timestamps,
                "indicators": {
                    "quote": [
                        {
                            "open": opens,
                            "high": highs,
                            "low": lows,
                            "close": closes,
                            "volume": vols,
                        }
                    ]
                },
            }
        except Exception as exc:
            logger.warning("yfinance history fallback failed for %s: %s", yahoo_symbol, exc)
            return None

    async def _fetch_chart_json(
        self, yahoo_symbol: str, yf_range: str = "1mo", interval: str = "1d"
    ) -> dict[str, object]:
        client = self._ensure_client()
        encoded = quote_plus(yahoo_symbol, safe="^")
        last_error: ProviderError | None = None

        for base in (YAHOO_BASE, YAHOO_FALLBACK_BASE):
            url = f"{base}/v8/finance/chart/{encoded}"
            try:
                resp = await client.get(url, params={"range": yf_range, "interval": interval})
            except httpx.TimeoutException:
                last_error = ProviderUnavailableError(f"Market data request timed out for {yahoo_symbol}.")
                continue
            except httpx.HTTPError:
                last_error = ProviderUnavailableError(f"Network error contacting market data source for {yahoo_symbol}.")
                continue

            if resp.status_code == 429:
                last_error = RateLimitError(
                    "Upstream public market-data rate limit reached. Please retry shortly.",
                    retry_after_seconds=30,
                )
                continue
            if resp.status_code == 404:
                raise SymbolNotFoundError(yahoo_symbol)
            if resp.status_code >= 500:
                last_error = ProviderUnavailableError("Upstream market-data service is temporarily unavailable.")
                continue
            if resp.status_code != 200:
                last_error = ProviderUnavailableError(f"Market data endpoint returned HTTP {resp.status_code}.")
                continue

            try:
                payload = resp.json()
            except ValueError as exc:
                raise MalformedPayloadError("Market data source returned non-JSON content.") from exc

            chart = payload.get("chart") if isinstance(payload, dict) else None
            if not isinstance(chart, dict):
                raise MalformedPayloadError("Unexpected chart payload structure.")
            results = chart.get("result")
            if not isinstance(results, list) or not results or not isinstance(results[0], dict):
                raise SymbolNotFoundError(yahoo_symbol)
            return results[0]

        # On 429/5xx/network hiccup, try yfinance (curl_cffi) fallback once before surfacing the error
        if isinstance(last_error, (RateLimitError, ProviderUnavailableError)):
            fallback_res = await asyncio.to_thread(
                self._fetch_chart_via_yfinance_sync, yahoo_symbol, yf_range, interval
            )
            if fallback_res is not None:
                return fallback_res
        raise last_error or ProviderUnavailableError(f"Unable to fetch chart data for {yahoo_symbol}.")

    def _extract_points(self, result: dict[str, object]) -> list[PricePoint]:
        timestamps = result.get("timestamp") or []
        indicators = result.get("indicators") or {}
        quote_list = indicators.get("quote") if isinstance(indicators, dict) else []
        q0 = quote_list[0] if isinstance(quote_list, list) and quote_list and isinstance(quote_list[0], dict) else {}
        opens = q0.get("open") or []
        highs = q0.get("high") or []
        lows = q0.get("low") or []
        closes = q0.get("close") or []
        vols = q0.get("volume") or []

        points: list[PricePoint] = []
        seen_dates: dict[str, PricePoint] = {}
        for i, ts in enumerate(timestamps):
            t_int = safe_int(ts)
            c = safe_float(closes[i]) if i < len(closes) else None
            if t_int is None or c is None:
                continue
            dt = datetime.fromtimestamp(t_int, tz=timezone.utc)
            date_str = dt.strftime("%Y-%m-%d")
            pt = PricePoint(
                timestamp=dt,
                date=date_str,
                open=round(safe_float(opens[i]), 2) if i < len(opens) and safe_float(opens[i]) is not None else None,
                high=round(safe_float(highs[i]), 2) if i < len(highs) and safe_float(highs[i]) is not None else None,
                low=round(safe_float(lows[i]), 2) if i < len(lows) and safe_float(lows[i]) is not None else None,
                close=round(c, 2),
                volume=safe_int(vols[i]) if i < len(vols) else None,
            )
            seen_dates[date_str] = pt
        points = sorted(seen_dates.values(), key=lambda p: p.timestamp)
        return points

    def _fetch_yf_info_sync(self, yahoo_symbol: str) -> dict[str, object]:
        try:
            ticker = yf.Ticker(yahoo_symbol)
            info = ticker.info or {}
            return info if isinstance(info, dict) else {}
        except Exception as exc:
            logger.warning("yfinance info unavailable for %s: %s", yahoo_symbol, exc)
            return {}

    async def _get_yf_info(self, yahoo_symbol: str) -> dict[str, object]:
        import time

        now = time.monotonic()
        cached = self._info_cache.get(yahoo_symbol)
        if cached and now < cached[1]:
            return cached[0]
        info = await asyncio.to_thread(self._fetch_yf_info_sync, yahoo_symbol)
        if info:
            self._info_cache[yahoo_symbol] = (info, now + 1800.0)
        return info

    def _fetch_yf_news_sync(self, yahoo_symbol: str) -> list[CompanyEvent]:
        events: list[CompanyEvent] = []
        try:
            raw_news = yf.Ticker(yahoo_symbol).news or []
        except Exception as exc:
            logger.warning("yfinance news unavailable for %s: %s", yahoo_symbol, exc)
            return []
        for idx, item in enumerate(raw_news[:12]):
            if not isinstance(item, dict):
                continue
            content = item.get("content") if isinstance(item.get("content"), dict) else item
            title = str(content.get("title") or "").strip()
            pub_raw = content.get("pubDate") or content.get("displayTime")
            pub_dt = _parse_rfc2822_or_iso(str(pub_raw)) if pub_raw else None
            if not title or pub_dt is None:
                continue
            summary = _clean_html_text(str(content.get("summary") or content.get("description") or "")) or None
            provider_obj = content.get("provider") if isinstance(content.get("provider"), dict) else {}
            publisher = str(provider_obj.get("displayName") or content.get("publisher") or "Yahoo Finance News")
            canon = content.get("canonicalUrl") if isinstance(content.get("canonicalUrl"), dict) else {}
            click = content.get("clickThroughUrl") if isinstance(content.get("clickThroughUrl"), dict) else {}
            url = str(canon.get("url") or click.get("url") or content.get("link") or "") or None
            events.append(
                CompanyEvent(
                    id=f"YFN-{idx}-{int(pub_dt.timestamp())}",
                    symbol=yahoo_symbol,
                    category="news",
                    title=title,
                    summary=summary,
                    published_at=pub_dt,
                    period_label=pub_dt.strftime("%Y-%m-%d"),
                    source_name=f"{publisher} (via Yahoo Finance)",
                    source_url=url,
                    is_demo=False,
                    direction_hint="not_assessed",
                )
            )
        return events

    async def _fetch_watchlist_summary(self, entry: WatchlistEntry) -> StockSummary:
        try:
            result = await self._fetch_chart_json(entry.yahoo_symbol, yf_range="5d", interval="1d")
        except ProviderError as exc:
            logger.warning("Watchlist fetch failed for %s: %s", entry.yahoo_symbol, exc.message)
            # Graceful honest degradation: keep stock discoverable without fabricating prices
            return StockSummary(
                symbol=entry.display_symbol,
                name=entry.name,
                exchange=entry.exchange,
                country=entry.country,
                currency=entry.currency,
                sector=entry.sector,
                industry=entry.industry,
                domain=entry.domain,
                latest_price=None,
                change=None,
                change_percent=None,
                volume=None,
                market_cap=None,
                pe_ratio=None,
                price_as_of=None,
                meta=self._meta(
                    source_url=f"https://finance.yahoo.com/quote/{entry.yahoo_symbol}",
                    data_status=DataStatus.UNAVAILABLE,
                    as_of=None,
                    notes=f"Live quote temporarily unavailable ({exc.message}). Open stock detail for news & profile.",
                ),
            )
        meta_obj = result.get("meta") if isinstance(result.get("meta"), dict) else {}
        points = self._extract_points(result)
        price = safe_float(meta_obj.get("regularMarketPrice")) or (points[-1].close if points else None)
        prev = points[-2].close if len(points) >= 2 else safe_float(meta_obj.get("chartPreviousClose"))
        change = round(price - prev, 2) if (price is not None and prev is not None) else None
        change_pct = round((change / prev) * 100.0, 2) if (change is not None and prev) else None
        vol = safe_int(meta_obj.get("regularMarketVolume")) or (points[-1].volume if points else None)
        ts_raw = safe_int(meta_obj.get("regularMarketTime"))
        as_of = datetime.fromtimestamp(ts_raw, tz=timezone.utc) if ts_raw else (points[-1].timestamp if points else None)
        info_cached = self._info_cache.get(entry.yahoo_symbol)
        info_data = info_cached[0] if info_cached else {}
        return StockSummary(
            symbol=entry.display_symbol,
            name=entry.name,
            exchange=entry.exchange,
            country=entry.country,
            currency=str(meta_obj.get("currency") or entry.currency),
            sector=entry.sector,
            industry=entry.industry,
            domain=entry.domain,
            latest_price=round(price, 2) if price is not None else None,
            change=change,
            change_percent=change_pct,
            volume=vol,
            market_cap=safe_float(info_data.get("marketCap")),
            pe_ratio=safe_float(info_data.get("trailingPE")),
            price_as_of=as_of,
            meta=self._meta(
                source_url=f"https://finance.yahoo.com/quote/{entry.yahoo_symbol}",
                data_status=DataStatus.DELAYED,
                as_of=as_of,
                notes="Live public delayed quote via Yahoo Finance (open-source yfinance). Open stock detail for Market Cap, P/E, fundamentals & news.",
            ),
        )

    def _search_via_yfinance_sync(self, query: str) -> list[dict[str, object]]:
        try:
            search = yf.Search(query, max_results=12, news_count=0)
            quotes = getattr(search, "quotes", None) or []
            return [q for q in quotes if isinstance(q, dict)]
        except Exception as exc:
            logger.warning("yfinance Search fallback failed for %s: %s", query, exc)
            return []

    def _fallback_local_search(
        self, q: str, *, sec: str, ind: str, dom: str, exc: str
    ) -> list[StockSummary]:
        ql = q.lower()
        matches: list[StockSummary] = []
        for w in DEFAULT_WATCHLIST:
            if sec and w.sector.lower() != sec:
                continue
            if ind and w.industry.lower() != ind:
                continue
            if dom and w.domain.lower() != dom:
                continue
            if exc and w.exchange.lower() != exc:
                continue
            hay = f"{w.display_symbol} {w.name} {w.exchange} {w.sector} {w.industry} {w.domain}".lower()
            if ql in hay:
                info_cached = self._info_cache.get(w.yahoo_symbol)
                info_data = info_cached[0] if info_cached else {}
                matches.append(
                    StockSummary(
                        symbol=w.display_symbol,
                        name=w.name,
                        exchange=w.exchange,
                        country=w.country,
                        currency=w.currency,
                        sector=w.sector,
                        industry=w.industry,
                        domain=w.domain,
                        latest_price=None,
                        change=None,
                        change_percent=None,
                        volume=None,
                        market_cap=safe_float(info_data.get("marketCap")),
                        pe_ratio=safe_float(info_data.get("trailingPE")),
                        price_as_of=None,
                        meta=self._meta(
                            source_url=f"https://finance.yahoo.com/quote/{w.yahoo_symbol}",
                            data_status=DataStatus.UNAVAILABLE,
                            as_of=None,
                            notes="Matched local NSE/BSE/Global directory while live Yahoo search was rate-limited.",
                        ),
                    )
                )
        return matches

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
        sec = (sector or "").strip().lower()
        ind = (industry or "").strip().lower()
        dom = (domain or "").strip().lower()
        exc = (exchange or "").strip().lower()

        # Case 1: Browse curated live NSE/BSE/Global watchlist when no free-text query
        if not q:
            filtered = [
                w for w in DEFAULT_WATCHLIST
                if (not sec or w.sector.lower() == sec)
                and (not ind or w.industry.lower() == ind)
                and (not dom or w.domain.lower() == dom)
                and (not exc or w.exchange.lower() == exc)
            ]
            # Limit concurrency gently to respect Yahoo public endpoints
            semaphore = asyncio.Semaphore(6)

            async def load_one(entry: WatchlistEntry) -> StockSummary | None:
                async with semaphore:
                    return await self._fetch_watchlist_summary(entry)

            raw_items = await asyncio.gather(*(load_one(w) for w in filtered))
            return [item for item in raw_items if item is not None]

        # Case 2: Live global search across NSE, BSE, NASDAQ, NYSE via Yahoo Finance v1 search
        # Tries query1 -> query2 -> yfinance.Search -> local watchlist directory fallback on 429
        client = self._ensure_client()
        quotes: list[dict[str, object]] | None = None
        last_search_err: ProviderError | None = None

        for base in (YAHOO_BASE, YAHOO_FALLBACK_BASE):
            try:
                resp = await client.get(
                    f"{base}/v1/finance/search",
                    params={"q": q, "quotesCount": 14, "newsCount": 0, "listsCount": 0},
                )
            except httpx.TimeoutException:
                last_search_err = ProviderUnavailableError("Stock search timed out.")
                continue
            except httpx.HTTPError:
                last_search_err = ProviderUnavailableError("Network error during live stock search.")
                continue

            if resp.status_code == 429:
                last_search_err = RateLimitError(
                    "Search rate limit reached. Please retry briefly.",
                    retry_after_seconds=20,
                )
                continue
            if resp.status_code != 200:
                last_search_err = ProviderUnavailableError(f"Live search returned HTTP {resp.status_code}.")
                continue

            try:
                payload = resp.json()
            except ValueError as exc:
                raise MalformedPayloadError("Search endpoint returned non-JSON content.") from exc
            raw_quotes = payload.get("quotes") if isinstance(payload, dict) else None
            if isinstance(raw_quotes, list):
                quotes = [r for r in raw_quotes if isinstance(r, dict)]
                break

        if quotes is None:
            yf_quotes = await asyncio.to_thread(self._search_via_yfinance_sync, q)
            if yf_quotes:
                quotes = yf_quotes
            else:
                local_hits = self._fallback_local_search(q, sec=sec, ind=ind, dom=dom, exc=exc)
                if local_hits:
                    return local_hits
                raise last_search_err or RateLimitError(
                    "Search rate limit reached. Please wait a few seconds and retry.",
                    retry_after_seconds=20,
                )

        matched_entries: list[dict[str, object]] = []
        for row in quotes:
            if not isinstance(row, dict):
                continue
            qtype = str(row.get("quoteType") or "").upper()
            if qtype not in ("EQUITY", "ETF", "INDEX"):
                continue
            sym = str(row.get("symbol") or "").strip().upper()
            if not sym:
                continue
            norm_ex = normalize_exchange(str(row.get("exchange") or ""), sym)
            if exc and norm_ex.lower() != exc:
                continue
            row_sector = str(row.get("sectorDisp") or row.get("sector") or "")
            if sec and row_sector and row_sector.lower() != sec:
                continue
            matched_entries.append({**row, "_norm_sym": sym, "_norm_ex": norm_ex})

        # Prioritize NSE/BSE/NASDAQ/NYSE listings at the top
        def ex_rank(r: dict[str, object]) -> int:
            ex = str(r["_norm_ex"])
            if ex == "NSE":
                return 0
            if ex == "BSE":
                return 1
            if ex in ("NASDAQ", "NYSE"):
                return 2
            return 3

        matched_entries.sort(key=ex_rank)
        matched_entries = matched_entries[:10]

        # Enrich top search hits concurrently with live latest prices (fast 5d chart fetch)
        semaphore = asyncio.Semaphore(5)

        async def enrich(row: dict[str, object]) -> StockSummary:
            sym = str(row["_norm_sym"])
            norm_ex = str(row["_norm_ex"])
            name = str(row.get("longname") or row.get("shortname") or sym)
            watch = WATCHLIST_BY_SYMBOL.get(sym)
            sec_val = str(row.get("sectorDisp") or row.get("sector") or "") or (watch.sector if watch else None)
            ind_val = str(row.get("industryDisp") or row.get("industry") or "") or (watch.industry if watch else None)
            price = prev = chg = pct = as_of = cur = vol = None
            async with semaphore:
                try:
                    c_res = await self._fetch_chart_json(sym, yf_range="5d", interval="1d")
                    c_meta = c_res.get("meta") if isinstance(c_res.get("meta"), dict) else {}
                    pts = self._extract_points(c_res)
                    price = safe_float(c_meta.get("regularMarketPrice")) or (pts[-1].close if pts else None)
                    prev = pts[-2].close if len(pts) >= 2 else safe_float(c_meta.get("chartPreviousClose"))
                    if price is not None and prev is not None and prev > 0:
                        chg = round(price - prev, 2)
                        pct = round((chg / prev) * 100.0, 2)
                    cur = str(c_meta.get("currency") or "") or (watch.currency if watch else None)
                    vol = safe_int(c_meta.get("regularMarketVolume")) or (pts[-1].volume if pts else None)
                    ts_r = safe_int(c_meta.get("regularMarketTime"))
                    as_of = datetime.fromtimestamp(ts_r, tz=timezone.utc) if ts_r else (pts[-1].timestamp if pts else None)
                except ProviderError:
                    pass
            return StockSummary(
                symbol=sym,
                name=name,
                exchange=norm_ex,
                country=watch.country if watch else None,
                currency=cur,
                sector=sec_val,
                industry=ind_val,
                domain=watch.domain if watch else sec_val,
                latest_price=round(price, 2) if price is not None else None,
                change=chg,
                change_percent=pct,
                volume=vol,
                market_cap=None,
                pe_ratio=None,
                price_as_of=as_of,
                meta=self._meta(
                    source_url=f"https://finance.yahoo.com/quote/{sym}",
                    data_status=DataStatus.DELAYED if price is not None else DataStatus.UNAVAILABLE,
                    as_of=as_of,
                    notes="Live public search via Yahoo Finance.",
                ),
            )

        return list(await asyncio.gather(*(enrich(r) for r in matched_entries)))

    async def get_quote(self, symbol: str, exchange: str | None = None) -> Quote:
        ysym = resolve_yahoo_symbol(symbol, exchange)
        result = await self._fetch_chart_json(ysym, yf_range="5d", interval="1d")
        meta_obj = result.get("meta") if isinstance(result.get("meta"), dict) else {}
        points = self._extract_points(result)
        price = safe_float(meta_obj.get("regularMarketPrice")) or (points[-1].close if points else None)
        if price is None:
            raise SymbolNotFoundError(ysym, exchange)
        prev = points[-2].close if len(points) >= 2 else safe_float(meta_obj.get("chartPreviousClose"))
        chg = round(price - prev, 2) if prev is not None else None
        pct = round((chg / prev) * 100.0, 2) if (chg is not None and prev) else None
        ts_raw = safe_int(meta_obj.get("regularMarketTime"))
        as_of = datetime.fromtimestamp(ts_raw, tz=timezone.utc) if ts_raw else (points[-1].timestamp if points else None)

        return Quote(
            symbol=ysym,
            exchange=normalize_exchange(str(meta_obj.get("exchangeName") or exchange or ""), ysym),
            currency=str(meta_obj.get("currency") or "") or None,
            price=round(price, 2),
            previous_close=round(prev, 2) if prev is not None else None,
            open=points[-1].open if points else None,
            day_high=safe_float(meta_obj.get("regularMarketDayHigh")) or (points[-1].high if points else None),
            day_low=safe_float(meta_obj.get("regularMarketDayLow")) or (points[-1].low if points else None),
            change=chg,
            change_percent=pct,
            volume=safe_int(meta_obj.get("regularMarketVolume")) or (points[-1].volume if points else None),
            avg_volume_30d=None,
            high_52w=safe_float(meta_obj.get("fiftyTwoWeekHigh")),
            low_52w=safe_float(meta_obj.get("fiftyTwoWeekLow")),
            market_cap=None,
            meta=self._meta(
                source_url=f"https://finance.yahoo.com/quote/{ysym}",
                data_status=DataStatus.DELAYED,
                as_of=as_of,
                cadence="Delayed public quote (exchange & market-hours dependent)",
                notes="Sourced from Yahoo Finance public chart endpoint via open-source MarketLens adapter.",
            ),
        )

    async def _fetch_benchmark(self, b_symbol: str, b_name: str, kind: str, yf_range: str, interval: str) -> BenchmarkSeries | None:
        try:
            res = await self._fetch_chart_json(b_symbol, yf_range=yf_range, interval=interval)
            meta_obj = res.get("meta") if isinstance(res.get("meta"), dict) else {}
            pts = self._extract_points(res)
            if len(pts) < 2:
                return None
            return BenchmarkSeries(
                symbol=b_symbol,
                name=b_name,
                kind=kind,  # type: ignore[arg-type]
                currency=str(meta_obj.get("currency") or "") or None,
                points=pts,
                meta=self._meta(
                    source_url=f"https://finance.yahoo.com/quote/{quote_plus(b_symbol)}",
                    data_status=DataStatus.END_OF_DAY,
                    as_of=pts[-1].timestamp,
                    cadence="Daily index close (public feed)",
                ),
            )
        except ProviderError:
            return None

    async def get_history(
        self,
        symbol: str,
        range_option: RangeOption = RangeOption.M1,
        exchange: str | None = None,
    ) -> HistoryResponse:
        ysym = resolve_yahoo_symbol(symbol, exchange)
        yf_range, interval = RANGE_MAP[range_option]
        result = await self._fetch_chart_json(ysym, yf_range=yf_range, interval=interval)
        meta_obj = result.get("meta") if isinstance(result.get("meta"), dict) else {}
        points = self._extract_points(result)
        if not points:
            raise SymbolNotFoundError(ysym, exchange)

        norm_ex = normalize_exchange(str(meta_obj.get("exchangeName") or exchange or ""), ysym)
        start_c = points[0].close
        end_c = points[-1].close
        chg = round(end_c - start_c, 2)
        pct = round((chg / start_c) * 100.0, 2) if start_c else None
        p_high = max((p.high if p.high is not None else p.close for p in points), default=None)
        p_low = min((p.low if p.low is not None else p.close for p in points), default=None)

        # Pair appropriate live market index & sector index
        watch = WATCHLIST_BY_SYMBOL.get(ysym)
        if norm_ex == "NSE":
            mkt_sym, mkt_name = "^NSEI", "NIFTY 50"
        elif norm_ex == "BSE":
            mkt_sym, mkt_name = "^BSESN", "BSE SENSEX"
        elif norm_ex == "NASDAQ":
            mkt_sym, mkt_name = "^IXIC", "NASDAQ Composite"
        else:
            mkt_sym, mkt_name = "^GSPC", "S&P 500"

        sec_pair: tuple[str, str] | None = None
        if watch and watch.sector_benchmark:
            sec_pair = (watch.sector_benchmark, f"{watch.sector} Index ({watch.sector_benchmark})")
        elif norm_ex in ("NSE", "BSE"):
            info = await self._get_yf_info(ysym)
            sec_name = str(info.get("sector") or "")
            if sec_name in SECTOR_TO_INDIA_INDEX:
                sec_pair = SECTOR_TO_INDIA_INDEX[sec_name]

        bench_task = self._fetch_benchmark(mkt_sym, mkt_name, "market_index", yf_range, interval)
        if sec_pair and sec_pair[0] != mkt_sym:
            benchmark, sector_benchmark = await asyncio.gather(
                bench_task,
                self._fetch_benchmark(sec_pair[0], sec_pair[1], "sector_index", yf_range, interval),
            )
        else:
            benchmark = await bench_task
            sector_benchmark = None

        return HistoryResponse(
            symbol=ysym,
            exchange=norm_ex,
            currency=str(meta_obj.get("currency") or "") or None,
            range=range_option,
            points=points,
            period_start_close=start_c,
            period_end_close=end_c,
            period_change=chg,
            period_change_percent=pct,
            period_high=p_high,
            period_low=p_low,
            benchmark=benchmark,
            sector_benchmark=sector_benchmark,
            meta=self._meta(
                source_url=f"https://finance.yahoo.com/quote/{ysym}",
                data_status=DataStatus.END_OF_DAY,
                as_of=points[-1].timestamp,
                cadence=f"OHLCV bars ({interval} interval, {range_option.value} window)",
                notes="Actual historical series sourced from Yahoo Finance public chart API.",
            ),
        )

    async def get_profile(
        self, symbol: str, exchange: str | None = None
    ) -> CompanyProfile:
        ysym = resolve_yahoo_symbol(symbol, exchange)
        info = await self._get_yf_info(ysym)
        watch = WATCHLIST_BY_SYMBOL.get(ysym)
        if not info and not watch:
            raise SymbolNotFoundError(ysym, exchange)

        city = str(info.get("city") or "").strip()
        state = str(info.get("state") or "").strip()
        country = str(info.get("country") or (watch.country if watch else "")).strip() or None
        hq_parts = [p for p in (city, state, country) if p]

        return CompanyProfile(
            symbol=ysym,
            name=str(info.get("longName") or info.get("shortName") or (watch.name if watch else ysym)),
            exchange=normalize_exchange(str(info.get("exchange") or (watch.exchange if watch else exchange or "")), ysym),
            country=country,
            currency=str(info.get("currency") or (watch.currency if watch else "")).strip() or None,
            sector=str(info.get("sector") or (watch.sector if watch else "")).strip() or None,
            industry=str(info.get("industry") or (watch.industry if watch else "")).strip() or None,
            domain=watch.domain if watch else (str(info.get("sector") or "").strip() or None),
            description=str(info.get("longBusinessSummary") or "").strip() or None,
            website=str(info.get("website") or "").strip() or None,
            headquarters=", ".join(hq_parts) if hq_parts else None,
            employees=safe_int(info.get("fullTimeEmployees")),
            founded_year=None,
            isin=None,
            fiscal_year_end=None,
            meta=self._meta(
                source_url=f"https://finance.yahoo.com/quote/{ysym}/profile",
                data_status=DataStatus.END_OF_DAY,
                as_of=utc_now(),
                cadence="Periodic company profile disclosures via yfinance",
            ),
        )

    async def get_fundamentals(
        self, symbol: str, exchange: str | None = None
    ) -> Fundamentals:
        ysym = resolve_yahoo_symbol(symbol, exchange)
        info = await self._get_yf_info(ysym)
        if not info:
            return Fundamentals(
                symbol=ysym,
                exchange=normalize_exchange(exchange, ysym),
                currency=None,
                metrics=[],
                meta=self._meta(
                    data_status=DataStatus.UNAVAILABLE,
                    notes="Fundamental ratios could not be retrieved from Yahoo Finance for this ticker.",
                ),
            )

        def fm(
            key: str,
            label: str,
            value: float | None,
            unit: str,
            desc: str,
            period: str = "Latest Reported / TTM",
        ) -> FundamentalMetric:
            return FundamentalMetric(
                key=key,
                label=label,
                value=value,
                unit=unit,  # type: ignore[arg-type]
                period=period,
                description=desc,
                available=value is not None,
                unavailable_reason="Not reported or not applicable via Yahoo Finance." if value is None else None,
            )

        # Careful unit normalization verified against yfinance 1.9.0 output:
        # - dividendYield is already percentage (e.g. 0.49 => 0.49%)
        # - debtToEquity is percentage points (e.g. 44.325 => 0.44x ratio)
        # - returnOnEquity, revenueGrowth, operatingMargins are decimals (e.g. 0.08759 => 8.76%)
        div_y = safe_float(info.get("dividendYield"))
        de_raw = safe_float(info.get("debtToEquity"))
        roe_raw = safe_float(info.get("returnOnEquity"))
        rev_g_raw = safe_float(info.get("revenueGrowth"))
        op_m_raw = safe_float(info.get("operatingMargins"))

        metrics = [
            fm("market_cap", "Market Cap", safe_float(info.get("marketCap")), "currency_large", "Total market capitalization."),
            fm("pe_ratio", "P/E Ratio (TTM)", safe_float(info.get("trailingPE")), "multiple", "Trailing 12-month price-to-earnings ratio."),
            fm("pb_ratio", "P/B Ratio", safe_float(info.get("priceToBook")), "multiple", "Price-to-book value multiple."),
            fm("dividend_yield", "Dividend Yield", div_y, "percent", "Indicated annual dividend yield."),
            fm("eps", "EPS (TTM)", safe_float(info.get("trailingEps")), "currency", "Trailing 12-month earnings per share."),
            fm("roe", "ROE", round(roe_raw * 100.0, 2) if roe_raw is not None else None, "percent", "Return on equity."),
            fm("revenue_growth_yoy", "Revenue Growth (YoY)", round(rev_g_raw * 100.0, 2) if rev_g_raw is not None else None, "percent", "Year-over-year quarterly revenue growth."),
            fm("operating_margin", "Operating Margin", round(op_m_raw * 100.0, 2) if op_m_raw is not None else None, "percent", "Operating income margin."),
            fm("debt_to_equity", "Debt / Equity", round(de_raw / 100.0, 2) if de_raw is not None else None, "ratio", "Total debt divided by equity."),
            fm("beta", "Beta", safe_float(info.get("beta")), "ratio", "Historical market sensitivity estimate."),
        ]

        has_any_metric = any(m.available for m in metrics)
        return Fundamentals(
            symbol=ysym,
            exchange=normalize_exchange(str(info.get("exchange") or exchange or ""), ysym),
            currency=str(info.get("currency") or "") or None,
            metrics=metrics if has_any_metric else [],
            meta=self._meta(
                source_url=f"https://finance.yahoo.com/quote/{ysym}/key-statistics",
                data_status=DataStatus.END_OF_DAY if has_any_metric else DataStatus.UNAVAILABLE,
                as_of=utc_now() if has_any_metric else None,
                cadence="Periodic financial filings via yfinance",
                notes=(
                    "Actual reported ratios from Yahoo Finance. Unavailable values are shown as N/A."
                    if has_any_metric
                    else "Fundamental ratios were unavailable or rate-limited from the public Yahoo Finance endpoint."
                ),
            ),
        )

    async def get_events(
        self, symbol: str, exchange: str | None = None
    ) -> EventsResponse:
        ysym = resolve_yahoo_symbol(symbol, exchange)
        norm_ex = normalize_exchange(exchange, ysym)
        watch = WATCHLIST_BY_SYMBOL.get(ysym)
        company_name = watch.name if watch else None
        if not company_name:
            info = await self._get_yf_info(ysym)
            company_name = str(info.get("shortName") or info.get("longName") or ysym.split(".")[0])

        # Clean legal suffix for sharper news queries
        query_name = re.sub(r"\b(?:Limited|Ltd|Inc|Corporation|Corp)\b\.?|\(BSE\)", "", company_name, flags=re.IGNORECASE)
        query_name = re.sub(r"\s+", " ", query_name).strip(" ,.-")
        is_indian = norm_ex in ("NSE", "BSE")
        rss_query = f'"{query_name}" stock {norm_ex if is_indian else ""}'.strip()
        rss_params = (
            {"q": rss_query, "hl": "en-IN", "gl": "IN", "ceid": "IN:en"}
            if is_indian
            else {"q": rss_query, "hl": "en-US", "gl": "US", "ceid": "US:en"}
        )

        async def fetch_rss() -> list[CompanyEvent]:
            client = self._ensure_client()
            try:
                resp = await client.get(GOOGLE_NEWS_RSS_BASE, params=rss_params)
                if resp.status_code != 200:
                    return []
                return _parse_google_news_rss(resp.text, ysym, limit=12)
            except Exception as exc:
                logger.warning("Google News RSS failed for %s: %s", ysym, exc)
                return []

        yf_events, rss_events = await asyncio.gather(
            asyncio.to_thread(self._fetch_yf_news_sync, ysym),
            fetch_rss(),
        )

        # Merge and deduplicate by normalized headline prefix
        merged: list[CompanyEvent] = []
        seen_titles: set[str] = set()
        for ev in sorted(yf_events + rss_events, key=lambda e: e.published_at, reverse=True):
            sig = re.sub(r"[^a-z0-9]+", " ", ev.title.lower()).strip()[:64]
            if not sig or sig in seen_titles:
                continue
            seen_titles.add(sig)
            merged.append(ev)
            if len(merged) >= 18:
                break

        latest_ts = merged[0].published_at if merged else None
        return EventsResponse(
            symbol=ysym,
            exchange=norm_ex,
            events=merged,
            meta=self._meta(
                source_name="Yahoo Finance News + Google News RSS",
                source_url=f"https://news.google.com/search?q={quote_plus(rss_query)}",
                data_status=DataStatus.DELAYED if merged else DataStatus.UNAVAILABLE,
                as_of=latest_ts,
                cadence="Aggregated public news headlines (RSS & Yahoo Finance)",
                notes=(
                    "Third-party headlines aggregated for context only; always verify material disclosures on official NSE/BSE/SEC filings."
                    if merged
                    else "No recent news articles returned by Yahoo Finance or Google News RSS."
                ),
            ),
        )

    async def get_market_pulse(self) -> list[BenchmarkSeries]:
        async def load_idx(sym: str, name: str, currency: str) -> BenchmarkSeries | None:
            try:
                res = await self._fetch_chart_json(sym, yf_range="1mo", interval="1d")
                pts = self._extract_points(res)
                if len(pts) < 2:
                    return None
                return BenchmarkSeries(
                    symbol=sym,
                    name=name,
                    kind="market_index",
                    currency=currency,
                    points=pts,
                    meta=self._meta(
                        source_url=f"https://finance.yahoo.com/quote/{quote_plus(sym)}",
                        data_status=DataStatus.DELAYED,
                        as_of=pts[-1].timestamp,
                        cadence="Delayed public index feed",
                    ),
                )
            except ProviderError:
                return None

        items = await asyncio.gather(
            *(load_idx(sym, name, cur) for sym, name, cur in MARKET_PULSE_INDICES)
        )
        return [b for b in items if b is not None]

    def _df_to_statement(
        self,
        df,
        *,
        title: str,
        currency: str | None,
        row_specs: tuple[tuple[str, tuple[str, ...], bool, str], ...],
        max_periods: int = 6,
        is_quarterly: bool = False,
    ) -> FinancialStatement:
        if df is None or getattr(df, "empty", True):
            return FinancialStatement(
                title=title,
                currency=currency,
                available=False,
                notes="Statement rows were not returned by Yahoo Finance for this ticker.",
            )
        cols = list(df.columns)[:max_periods]
        periods: list[str] = []
        for col in cols:
            if hasattr(col, "strftime"):
                periods.append(col.strftime("%b %Y") if is_quarterly else f"FY{col.strftime('%y')} ({col.strftime('%b %Y')})")
            else:
                periods.append(str(col)[:12])

        rows: list[FinancialRow] = []
        for label, candidates, highlight, unit in row_specs:
            matched_idx = None
            for cand in candidates:
                if cand in df.index:
                    matched_idx = cand
                    break
            if matched_idx is None:
                continue
            vals: list[float | None] = []
            for col in cols:
                raw = df.loc[matched_idx, col]
                vals.append(safe_float(raw))
            if any(v is not None for v in vals):
                rows.append(
                    FinancialRow(
                        label=label,
                        values=vals,
                        is_highlight=highlight,
                        unit=unit,  # type: ignore[arg-type]
                    )
                )

        if not rows:
            return FinancialStatement(
                title=title,
                currency=currency,
                available=False,
                notes="No standardized line items matched Yahoo Finance response.",
            )
        return FinancialStatement(
            title=title,
            periods=periods,
            rows=rows,
            currency=currency,
            available=True,
        )

    def _fetch_financials_bundle_sync(self, yahoo_symbol: str) -> dict[str, object]:
        out: dict[str, object] = {}
        try:
            t = yf.Ticker(yahoo_symbol)
            for key in ("quarterly_income_stmt", "income_stmt", "balance_sheet", "cashflow", "major_holders", "calendar"):
                try:
                    out[key] = getattr(t, key)
                except Exception:
                    out[key] = None
        except Exception as exc:
            logger.warning("yfinance statements unavailable for %s: %s", yahoo_symbol, exc)
        return out

    async def get_financials(
        self, symbol: str, exchange: str | None = None
    ) -> StockFinancialsResponse:
        ysym = resolve_yahoo_symbol(symbol, exchange)
        norm_ex = normalize_exchange(exchange, ysym)
        bundle, fundamentals, hist_res = await asyncio.gather(
            asyncio.to_thread(self._fetch_financials_bundle_sync, ysym),
            self.get_fundamentals(ysym, exchange=norm_ex),
            self.get_history(ysym, RangeOption.ALL, exchange=norm_ex),
            return_exceptions=True,
        )
        bundle_map = bundle if isinstance(bundle, dict) else {}
        fund_obj = fundamentals if isinstance(fundamentals, Fundamentals) else None
        hist_obj = hist_res if isinstance(hist_res, HistoryResponse) else None
        currency = (fund_obj.currency if fund_obj else None) or (hist_obj.currency if hist_obj else None)

        income_specs = (
            ("Revenue / Sales", ("Total Revenue", "Operating Revenue"), True, "currency_large"),
            ("Cost of Revenue", ("Cost Of Revenue", "Reconciled Cost Of Revenue"), False, "currency_large"),
            ("Gross Profit", ("Gross Profit",), False, "currency_large"),
            ("EBITDA", ("Normalized EBITDA", "EBITDA"), True, "currency_large"),
            ("Operating Income", ("Operating Income", "EBIT"), False, "currency_large"),
            ("Interest Expense", ("Interest Expense", "Interest Expense Non Operating"), False, "currency_large"),
            ("Profit Before Tax", ("Pretax Income",), False, "currency_large"),
            ("Tax Provision", ("Tax Provision",), False, "currency_large"),
            ("Net Profit", ("Net Income", "Net Income Common Stockholders"), True, "currency_large"),
            ("EPS (Diluted)", ("Diluted EPS", "Basic EPS"), False, "currency"),
        )
        bs_specs = (
            ("Total Assets", ("Total Assets",), True, "currency_large"),
            ("Current Assets", ("Current Assets",), False, "currency_large"),
            ("Cash & Equivalents", ("Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments"), False, "currency_large"),
            ("Total Liabilities", ("Total Liabilities Net Minority Interest",), True, "currency_large"),
            ("Total Debt", ("Total Debt",), False, "currency_large"),
            ("Net Debt", ("Net Debt",), False, "currency_large"),
            ("Shareholders' Equity", ("Stockholders Equity", "Total Equity Gross Minority Interest"), True, "currency_large"),
            ("Retained Earnings", ("Retained Earnings",), False, "currency_large"),
            ("Working Capital", ("Working Capital",), False, "currency_large"),
        )
        cf_specs = (
            ("Operating Cash Flow", ("Operating Cash Flow", "Cash Flow From Continuing Operating Activities"), True, "currency_large"),
            ("Capital Expenditure", ("Capital Expenditure",), False, "currency_large"),
            ("Investing Cash Flow", ("Investing Cash Flow", "Cash Flow From Continuing Investing Activities"), False, "currency_large"),
            ("Financing Cash Flow", ("Financing Cash Flow", "Cash Flow From Continuing Financing Activities"), False, "currency_large"),
            ("Free Cash Flow", ("Free Cash Flow",), True, "currency_large"),
            ("End Cash Position", ("End Cash Position",), False, "currency_large"),
        )

        q_inc = self._df_to_statement(
            bundle_map.get("quarterly_income_stmt"),
            title="Quarterly Results",
            currency=currency,
            row_specs=income_specs,
            max_periods=6,
            is_quarterly=True,
        )
        a_inc = self._df_to_statement(
            bundle_map.get("income_stmt"),
            title="Profit & Loss (Annual)",
            currency=currency,
            row_specs=income_specs,
            max_periods=5,
            is_quarterly=False,
        )
        bal = self._df_to_statement(
            bundle_map.get("balance_sheet"),
            title="Balance Sheet",
            currency=currency,
            row_specs=bs_specs,
            max_periods=5,
            is_quarterly=False,
        )
        cf = self._df_to_statement(
            bundle_map.get("cashflow"),
            title="Cash Flow Statement",
            currency=currency,
            row_specs=cf_specs,
            max_periods=5,
            is_quarterly=False,
        )

        # Shareholding snapshot from major_holders
        mh = bundle_map.get("major_holders")
        sh = ShareholdingSnapshot(available=False, notes="Ownership breakdown unavailable from Yahoo Finance.")
        if mh is not None and not getattr(mh, "empty", True):
            def pick_mh(key: str) -> float | None:
                if key in mh.index:
                    return safe_float(mh.loc[key].iloc[0])
                return None

            insiders = pick_mh("insidersPercentHeld")
            inst = pick_mh("institutionsPercentHeld")
            inst_float = pick_mh("institutionsFloatPercentHeld")
            inst_cnt = pick_mh("institutionsCount")
            if insiders is not None or inst is not None:
                in_pct = round(insiders * 100.0, 2) if insiders is not None else None
                it_pct = round(inst * 100.0, 2) if inst is not None else None
                pub = None
                if in_pct is not None or it_pct is not None:
                    pub = round(max(0.0, 100.0 - (in_pct or 0.0) - (it_pct or 0.0)), 2)
                sh = ShareholdingSnapshot(
                    insiders_percent=in_pct,
                    institutions_percent=it_pct,
                    institutions_float_percent=round(inst_float * 100.0, 2) if inst_float is not None else None,
                    public_other_percent=pub,
                    institutions_count=int(round(inst_cnt)) if inst_cnt is not None else None,
                    available=True,
                    notes="Insiders / Promoters vs Institutional holders per Yahoo Finance. Detailed mutual-fund scheme holdings require licensed depositories.",
                )

        # Upcoming corporate calendar (earnings / ex-dividend)
        cal_events: list[CorporateCalendarEvent] = []
        cal_raw = bundle_map.get("calendar")
        if isinstance(cal_raw, dict):
            ed = cal_raw.get("Earnings Date")
            if isinstance(ed, list) and ed:
                is_est = bool(cal_raw.get("Is Earnings Date Estimate"))
                cal_events.append(
                    CorporateCalendarEvent(
                        event_type="earnings",
                        label="Upcoming Earnings Release",
                        date_str=str(ed[0]),
                        details="Estimated date per Yahoo Finance calendar." if is_est else "Scheduled earnings date.",
                    )
                )
            exd = cal_raw.get("Ex-Dividend Date")
            if exd:
                cal_events.append(
                    CorporateCalendarEvent(
                        event_type="ex_dividend",
                        label="Ex-Dividend Date",
                        date_str=str(exd),
                        details="Reported ex-dividend date.",
                    )
                )

        # Growth summary CAGRs
        sales_row = next((r.values for r in a_inc.rows if "Revenue" in r.label), [])
        profit_row = next((r.values for r in a_inc.rows if r.label == "Net Profit"), [])
        growth_metrics = compute_growth_metrics(
            sales_values=sales_row,
            profit_values=profit_row,
            price_points=hist_obj.points if hist_obj else [],
        )

        # Objective fundamental pros & cons
        pros, cons = compute_pros_cons(fund_obj.metrics if fund_obj else [])

        any_available = any(s.available for s in (q_inc, a_inc, bal, cf)) or sh.available or bool(cal_events)
        return StockFinancialsResponse(
            symbol=ysym,
            exchange=norm_ex,
            currency=currency,
            quarterly_income=q_inc,
            annual_income=a_inc,
            balance_sheet=bal,
            cash_flow=cf,
            growth_metrics=growth_metrics,
            shareholding=sh,
            calendar_events=cal_events,
            pros=pros,
            cons=cons,
            meta=self._meta(
                source_url=f"https://finance.yahoo.com/quote/{ysym}/financials",
                data_status=DataStatus.END_OF_DAY if any_available else DataStatus.UNAVAILABLE,
                as_of=utc_now() if any_available else None,
                cadence="Quarterly & annual reported filings via yfinance",
                notes="Standardized financial statements from Yahoo Finance (open-source yfinance). Always cross-check against official NSE/BSE/SEC filings.",
            ),
        )

    async def get_peers(
        self, symbol: str, exchange: str | None = None
    ) -> PeerComparisonResponse:
        ysym = resolve_yahoo_symbol(symbol, exchange)
        watch = WATCHLIST_BY_SYMBOL.get(ysym)
        target_sector = watch.sector if watch else None
        if not target_sector:
            info = await self._get_yf_info(ysym)
            target_sector = str(info.get("sector") or "") or None

        candidates: list[WatchlistEntry] = []
        if target_sector:
            sec_low = target_sector.lower()
            candidates = [
                w for w in DEFAULT_WATCHLIST
                if w.sector.lower() == sec_low
                or (sec_low == "technology" and w.sector == "Information Technology")
                or (sec_low == "consumer defensive" and w.sector == "Consumer Staples")
                or (sec_low == "consumer cyclical" and w.sector == "Consumer Discretionary")
            ]
        # Ensure current symbol appears in the comparison table
        if ysym not in {w.yahoo_symbol for w in candidates}:
            candidates.insert(
                0,
                watch
                or WatchlistEntry(
                    ysym, ysym, ysym, normalize_exchange(exchange, ysym), "", "", target_sector or "", "", ""
                ),
            )
        candidates = candidates[:6]

        sem = asyncio.Semaphore(4)

        async def build_row(w: WatchlistEntry) -> PeerComparisonRow:
            async with sem:
                summary = await self._fetch_watchlist_summary(w)
                info = await self._get_yf_info(w.yahoo_symbol)
                roe_raw = safe_float(info.get("returnOnEquity"))
                return PeerComparisonRow(
                    symbol=w.display_symbol,
                    name=str(info.get("shortName") or w.name),
                    exchange=w.exchange,
                    currency=summary.currency or str(info.get("currency") or "") or None,
                    latest_price=summary.latest_price,
                    change_percent=summary.change_percent,
                    market_cap=safe_float(info.get("marketCap")),
                    pe_ratio=safe_float(info.get("trailingPE")),
                    pb_ratio=safe_float(info.get("priceToBook")),
                    roe=round(roe_raw * 100.0, 2) if roe_raw is not None else None,
                    dividend_yield=safe_float(info.get("dividendYield")),
                    is_current=(w.yahoo_symbol.upper() == ysym.upper()),
                    data_status=summary.meta.data_status,
                )

        rows = list(await asyncio.gather(*(build_row(c) for c in candidates)))
        # Put current stock first
        rows.sort(key=lambda r: (not r.is_current, -(r.market_cap or 0.0)))
        median_row = compute_peer_median(rows)
        return PeerComparisonResponse(
            symbol=ysym,
            exchange=normalize_exchange(exchange, ysym),
            sector=target_sector,
            peers=rows,
            median=median_row,
            meta=self._meta(
                source_url=f"https://finance.yahoo.com/quote/{ysym}",
                data_status=DataStatus.DELAYED,
                as_of=utc_now(),
                cadence="Same-sector comparison from curated live directory + yfinance ratios",
            ),
        )

    async def aclose(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None
