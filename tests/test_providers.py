"""Tests for market-data providers, normalization, error handling, and demo labeling."""

from __future__ import annotations

import json

import httpx
import pytest

from app.config import Settings
from app.models import DataStatus, RangeOption
from app.providers.alpha_vantage import AlphaVantageProvider
from app.providers.base import (
    MalformedPayloadError,
    ProviderConfigError,
    ProviderUnavailableError,
    RateLimitError,
    SymbolNotFoundError,
    safe_float,
)
from app.providers.demo import DemoProvider
from app.providers.finnhub import FinnhubProvider
from app.providers.manager import ProviderManager


@pytest.mark.asyncio
async def test_demo_provider_labels_all_outputs_as_demo() -> None:
    provider = DemoProvider()
    results = await provider.search_stocks()
    assert len(results) >= 8
    assert all(r.meta.data_status == DataStatus.DEMO and r.meta.is_demo for r in results)

    quote = await provider.get_quote("VELO", "NSE")
    assert quote.meta.data_status == DataStatus.DEMO
    assert quote.meta.is_demo is True

    history = await provider.get_history("VELO", RangeOption.M1, "NSE")
    assert history.meta.data_status == DataStatus.DEMO
    assert history.benchmark is not None and history.benchmark.meta.is_demo is True

    profile = await provider.get_profile("VELO", "NSE")
    assert profile.meta.data_status == DataStatus.DEMO

    events = await provider.get_events("VELO", "NSE")
    assert events.meta.data_status == DataStatus.DEMO
    assert events.events and all(e.is_demo for e in events.events)


@pytest.mark.asyncio
async def test_demo_provider_distinguishes_zero_from_unavailable() -> None:
    provider = DemoProvider()

    # SOLX has a legitimate 0.0% dividend yield
    solx_fund = await provider.get_fundamentals("SOLX", "NSE")
    solx_div = next(m for m in solx_fund.metrics if m.key == "dividend_yield")
    assert solx_div.value == 0.0
    assert solx_div.available is True

    # KAVR has unavailable debt/equity (banking comparability)
    kavr_fund = await provider.get_fundamentals("KAVR", "NSE")
    kavr_de = next(m for m in kavr_fund.metrics if m.key == "debt_to_equity")
    assert kavr_de.value is None
    assert kavr_de.available is False
    assert kavr_de.unavailable_reason

    # AURA has unavailable P/E (negative earnings)
    aura_fund = await provider.get_fundamentals("AURA", "NASDAQ")
    aura_pe = next(m for m in aura_fund.metrics if m.key == "pe_ratio")
    assert aura_pe.value is None
    assert aura_pe.available is False


@pytest.mark.asyncio
async def test_demo_provider_search_and_filtering() -> None:
    provider = DemoProvider()
    by_ticker = await provider.search_stocks("qntx")
    assert [s.symbol for s in by_ticker] == ["QNTX"]

    by_exchange = await provider.search_stocks(exchange="NASDAQ")
    assert all(s.exchange == "NASDAQ" for s in by_exchange)
    assert len(by_exchange) >= 2

    by_sector = await provider.search_stocks(sector="Healthcare")
    assert all(s.sector == "Healthcare" for s in by_sector)
    assert len(by_sector) >= 2

    by_domain = await provider.search_stocks(domain="Cloud & AI Infrastructure")
    assert {s.symbol for s in by_domain} == {"VELO", "AURA"}

    none_match = await provider.search_stocks("NONEXISTENT_XYZ_999")
    assert none_match == []


def test_safe_float_preserves_zero_and_nulls_missing() -> None:
    assert safe_float(0) == 0.0
    assert safe_float("0.00%") == 0.0
    assert safe_float("None") is None
    assert safe_float("N/A") is None
    assert safe_float("") is None
    assert safe_float(float("nan")) is None
    assert safe_float("1,234.56") == 1234.56


@pytest.mark.asyncio
async def test_alpha_vantage_normalization_and_error_cases() -> None:
    settings = Settings(alpha_vantage_api_key="TEST_AV_SECRET_KEY_12345")

    def handler_ok(request: httpx.Request) -> httpx.Response:
        assert request.url.params.get("apikey") == "TEST_AV_SECRET_KEY_12345"
        fn = request.url.params.get("function")
        if fn == "GLOBAL_QUOTE":
            return httpx.Response(
                200,
                json={
                    "Global Quote": {
                        "01. symbol": "IBM",
                        "02. open": "180.00",
                        "03. high": "185.00",
                        "04. low": "179.50",
                        "05. price": "184.25",
                        "06. volume": "3200000",
                        "07. latest trading day": "2026-12-23",
                        "08. previous close": "181.00",
                        "09. change": "3.25",
                        "10. change percent": "1.7956%",
                    }
                },
            )
        if fn == "TIME_SERIES_DAILY":
            return httpx.Response(
                200,
                json={
                    "Time Series (Daily)": {
                        "2026-12-22": {"1. open": "179", "2. high": "182", "3. low": "178", "4. close": "181", "5. volume": "1000"},
                        "2026-12-23": {"1. open": "180", "2. high": "185", "3. low": "179.5", "4. close": "184.25", "5. volume": "2000"},
                    }
                },
            )
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler_ok)) as client:
        av = AlphaVantageProvider(settings, client=client)
        q = await av.get_quote("IBM")
        assert q.price == 184.25
        assert q.meta.data_status == DataStatus.END_OF_DAY
        assert q.meta.is_demo is False
        h = await av.get_history("IBM", RangeOption.M1)
        assert len(h.points) == 2
        assert h.period_change == 3.25

    # Rate limit Note payload
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(200, json={"Note": "Thank you for using Alpha Vantage! Our standard API rate limit is 25 requests per day."})
        )
    ) as client:
        av = AlphaVantageProvider(settings, client=client)
        with pytest.raises(RateLimitError):
            await av.get_quote("IBM")

    # Malformed non-JSON payload
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, text="<html>oops</html>"))
    ) as client:
        av = AlphaVantageProvider(settings, client=client)
        with pytest.raises(MalformedPayloadError):
            await av.get_quote("IBM")

    # Timeout
    def raise_timeout(_r: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    async with httpx.AsyncClient(transport=httpx.MockTransport(raise_timeout)) as client:
        av = AlphaVantageProvider(settings, client=client)
        with pytest.raises(ProviderUnavailableError):
            await av.get_quote("IBM")


@pytest.mark.asyncio
async def test_finnhub_error_handling_and_unknown_symbol() -> None:
    settings = Settings(finnhub_api_key="TEST_FH_SECRET_KEY_99999")

    # All-zero quote indicates unknown symbol on Finnhub
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(200, json={"c": 0, "d": None, "dp": None, "t": 0})
        )
    ) as client:
        fh = FinnhubProvider(settings, client=client)
        with pytest.raises(SymbolNotFoundError):
            await fh.get_quote("ZZZZZ")

    # 429 rate limit
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _r: httpx.Response(429, text="rate limited"))
    ) as client:
        fh = FinnhubProvider(settings, client=client)
        with pytest.raises(RateLimitError):
            await fh.get_quote("AAPL")

    # 401 unauthorized key
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _r: httpx.Response(401, text="invalid key"))
    ) as client:
        fh = FinnhubProvider(settings, client=client)
        with pytest.raises(ProviderConfigError):
            await fh.get_quote("AAPL")


@pytest.mark.asyncio
async def test_provider_manager_never_silently_substitutes_demo_when_live_selected() -> None:
    settings = Settings(market_data_provider="finnhub", finnhub_api_key=None)
    mgr = ProviderManager(settings)
    assert mgr.active_provider_id == "finnhub"
    assert mgr.is_demo_mode() is False
    with pytest.raises(ProviderConfigError):
        await mgr.get_quote("AAPL")
