"""Tests for Yahoo Finance + Google News RSS live provider."""

from __future__ import annotations

import httpx
import pytest

from app.config import Settings
from app.models import DataStatus, RangeOption
from app.providers.base import MalformedPayloadError, RateLimitError, SymbolNotFoundError
from app.providers.manager import ProviderManager
from app.providers.yahoo import (
    YahooPublicProvider,
    _parse_google_news_rss,
    normalize_exchange,
    resolve_yahoo_symbol,
)


def test_symbol_and_exchange_normalization() -> None:
    assert resolve_yahoo_symbol("RELIANCE", "NSE") == "RELIANCE.NS"
    assert resolve_yahoo_symbol("RELIANCE", "BSE") == "RELIANCE.BO"
    assert resolve_yahoo_symbol("TCS.NS", "NSE") == "TCS.NS"
    assert resolve_yahoo_symbol("^NSEI") == "^NSEI"
    assert resolve_yahoo_symbol("AAPL", "NASDAQ") == "AAPL"

    assert normalize_exchange("NSI", "RELIANCE.NS") == "NSE"
    assert normalize_exchange("BSE", "TCS.BO") == "BSE"
    assert normalize_exchange("NMS", "AAPL") == "NASDAQ"
    assert normalize_exchange("NYQ", "IBM") == "NYSE"


def test_parse_google_news_rss_extracts_clean_events() -> None:
    sample_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><item>
      <title>Reliance Industries announces quarterly update - Economic Times</title>
      <link>https://example.com/news/1</link>
      <pubDate>Fri, 18 Dec 2026 10:15:00 GMT</pubDate>
      <source url="https://economictimes.indiatimes.com">Economic Times</source>
    </item></channel></rss>"""
    events = _parse_google_news_rss(sample_xml, "RELIANCE.NS", limit=5)
    assert len(events) == 1
    assert events[0].title == "Reliance Industries announces quarterly update"
    assert "Economic Times" in events[0].source_name
    assert events[0].source_url == "https://example.com/news/1"
    assert events[0].is_demo is False

    # Malformed XML returns empty list safely
    assert _parse_google_news_rss("<not valid xml", "RELIANCE.NS") == []


@pytest.mark.asyncio
async def test_yahoo_provider_quote_history_and_errors() -> None:
    settings = Settings()

    def handler_ok(request: httpx.Request) -> httpx.Response:
        if "chart" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "chart": {
                        "result": [
                            {
                                "meta": {
                                    "currency": "INR",
                                    "exchangeName": "NSI",
                                    "regularMarketPrice": 1230.4,
                                    "chartPreviousClose": 1220.0,
                                    "regularMarketVolume": 7600000,
                                    "regularMarketTime": 1766570400,
                                },
                                "timestamp": [1766484000, 1766570400],
                                "indicators": {
                                    "quote": [
                                        {
                                            "open": [1218.0, 1225.0],
                                            "high": [1232.0, 1235.0],
                                            "low": [1215.0, 1221.0],
                                            "close": [1220.0, 1230.4],
                                            "volume": [6500000, 7600000],
                                        }
                                    ]
                                },
                            }
                        ]
                    }
                },
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler_ok)) as client:
        yp = YahooPublicProvider(settings, client=client)
        q = await yp.get_quote("RELIANCE", "NSE")
        assert q.symbol == "RELIANCE.NS"
        assert q.exchange == "NSE"
        assert q.price == 1230.4
        assert q.change == 10.4
        assert q.meta.is_demo is False
        assert q.meta.data_status == DataStatus.DELAYED

        h = await yp.get_history("RELIANCE", RangeOption.M1, "NSE")
        assert len(h.points) == 2
        assert h.period_change == 10.4
        assert h.meta.data_status == DataStatus.END_OF_DAY

    # 429 rate limit (also disable yfinance fallback in unit test via monkeypatch)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _r: httpx.Response(429, text="too many"))
    ) as client:
        yp = YahooPublicProvider(settings, client=client)
        yp._fetch_chart_via_yfinance_sync = lambda *_a, **_kw: None  # type: ignore[method-assign]
        with pytest.raises(RateLimitError):
            await yp.get_quote("RELIANCE.NS")
        # Ensure search_stocks handles ProviderError/RateLimitError cleanly (no NameError -> 500)
        # and keeps watchlist stocks discoverable with explicit UNAVAILABLE status (no fake prices)
        degraded = await yp.search_stocks()
        assert len(degraded) >= 10
        assert all(s.latest_price is None and s.meta.data_status == DataStatus.UNAVAILABLE for s in degraded)

        # Free-text search falls back to curated local directory when Yahoo search returns 429
        yp._search_via_yfinance_sync = lambda *_a, **_kw: []  # type: ignore[method-assign]
        local_hits = await yp.search_stocks("RELIANCE")
        assert {s.symbol for s in local_hits} == {"RELIANCE.NS", "RELIANCE.BO"}
        assert all(s.meta.data_status == DataStatus.UNAVAILABLE for s in local_hits)

    # Malformed payload
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, text="<html>err</html>"))
    ) as client:
        yp = YahooPublicProvider(settings, client=client)
        with pytest.raises(MalformedPayloadError):
            await yp.get_quote("RELIANCE.NS")

    # Empty result => SymbolNotFoundError
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(200, json={"chart": {"result": None, "error": {"description": "No data"}}})
        )
    ) as client:
        yp = YahooPublicProvider(settings, client=client)
        with pytest.raises(SymbolNotFoundError):
            await yp.get_quote("NONEXISTENT.NS")


def test_auto_mode_defaults_to_live_yahoo_provider() -> None:
    settings = Settings(market_data_provider="auto", finnhub_api_key=None, alpha_vantage_api_key=None)
    mgr = ProviderManager(settings)
    assert mgr.active_provider_id == "yahoo"
    assert mgr.is_demo_mode() is False
