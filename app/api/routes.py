"""MarketLens REST API routes with strict input validation and safe errors."""

from __future__ import annotations

import csv
import io
import re

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse

from app import __version__
from app.analysis.analyzer import analyze_price_movement
from app.analysis.outlook import build_future_scope, build_price_drivers
from app.config import Settings, get_settings
from app.models import (
    ApiErrorResponse,
    BenchmarkSeries,
    DataStatus,
    FacetsResponse,
    FutureScopeReport,
    HistoryResponse,
    PeerComparisonResponse,
    PriceMovementAnalysis,
    RangeOption,
    SearchResponse,
    ServiceStatusResponse,
    StockDetailResponse,
    StockFinancialsResponse,
    TechnicalSummaryResponse,
)
from app.providers.base import ProviderError, utc_now
from app.providers.manager import ProviderManager

router = APIRouter(prefix="/api", tags=["MarketLens API"])

SYMBOL_REGEX = re.compile(r"^[A-Za-z0-9.\-^]{1,20}$")
FILTER_REGEX = re.compile(r"^[A-Za-z0-9 &/\-().]{1,80}$")


def get_manager(request: Request) -> ProviderManager:
    return request.app.state.provider_manager


def _validate_symbol(symbol: str) -> str:
    cleaned = symbol.strip().upper()
    if not SYMBOL_REGEX.match(cleaned):
        raise HTTPException(
            status_code=400,
            detail={
                "error_code": "invalid_symbol",
                "message": "Ticker symbol must be 1–20 characters (letters, digits, '.', '-', '^').",
            },
        )
    return cleaned


def _validate_filter(value: str | None, field_name: str) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if not FILTER_REGEX.match(cleaned):
        raise HTTPException(
            status_code=400,
            detail={
                "error_code": "invalid_filter",
                "message": f"Invalid characters in '{field_name}' filter.",
            },
        )
    return cleaned


def _provider_error_response(exc: ProviderError) -> JSONResponse:
    payload = ApiErrorResponse(
        error_code=exc.code,
        message=exc.message,
        retry_after_seconds=exc.retry_after_seconds,
    )
    headers = (
        {"Retry-After": str(exc.retry_after_seconds)}
        if exc.retry_after_seconds
        else None
    )
    return JSONResponse(
        status_code=exc.status_code,
        content=payload.model_dump(exclude_none=True),
        headers=headers,
    )


@router.get("/health")
async def health_check(settings: Settings = Depends(get_settings)) -> dict[str, object]:
    """Liveness check exposing zero secrets."""
    return {
        "status": "ok",
        "version": __version__,
        "config": settings.safe_summary(),
        "server_time_utc": utc_now().isoformat(),
    }


@router.get("/status", response_model=ServiceStatusResponse)
async def service_status(
    manager: ProviderManager = Depends(get_manager),
    settings: Settings = Depends(get_settings),
) -> ServiceStatusResponse:
    """Expose active data source, freshness mode, capabilities, and cache stats."""
    caps = manager.active_provider.get_capabilities(active=True)
    return ServiceStatusResponse(
        app_name=settings.app_name,
        version=__version__,
        active_provider=manager.active_provider_id,
        active_provider_name=caps.display_name,
        data_status=caps.data_status,
        is_demo_mode=manager.is_demo_mode(),
        selection_reason=manager.selection_reason,
        providers=manager.list_capabilities(),
        llm_enabled=settings.has_llm_config(),
        llm_mode=settings.llm_provider if settings.has_llm_config() else "none (deterministic analysis only)",
        cache_stats=manager.cache.stats(),
        server_time_utc=utc_now(),
        disclaimer=(
            "MarketLens is an informational research tool, not an investment-advice "
            "or trading platform. Data freshness depends on provider licensing, plan, "
            "exchange, and market hours."
        ),
    )


@router.get("/market-pulse", response_model=list[BenchmarkSeries])
async def market_pulse(
    manager: ProviderManager = Depends(get_manager),
) -> list[BenchmarkSeries]:
    """Return optional overview indices for the discovery header."""
    return await manager.get_market_pulse()


@router.get("/discovery/facets", response_model=FacetsResponse)
async def discovery_facets(
    manager: ProviderManager = Depends(get_manager),
):
    """Return available sectors, industries, domains, and exchanges with counts."""
    try:
        return await manager.get_facets()
    except ProviderError as exc:
        return _provider_error_response(exc)


@router.get("/stocks/search", response_model=SearchResponse)
async def search_stocks(
    q: str | None = Query(default=None, max_length=80, description="Company name, ticker, or exchange"),
    sector: str | None = Query(default=None, max_length=80),
    industry: str | None = Query(default=None, max_length=80),
    domain: str | None = Query(default=None, max_length=80),
    exchange: str | None = Query(default=None, max_length=24),
    sort: str = Query(default="name", pattern="^(name|symbol|change_desc|change_asc|price_desc|price_asc|mcap_desc)$"),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=500),
    manager: ProviderManager = Depends(get_manager),
):
    """Search and filter equities by name, ticker, exchange, sector, industry, or domain."""
    clean_q = q.strip() if q else None
    clean_sec = _validate_filter(sector, "sector")
    clean_ind = _validate_filter(industry, "industry")
    clean_dom = _validate_filter(domain, "domain")
    clean_exc = _validate_filter(exchange, "exchange")

    try:
        items, meta = await manager.search_stocks(
            clean_q,
            sector=clean_sec,
            industry=clean_ind,
            domain=clean_dom,
            exchange=clean_exc,
        )
    except ProviderError as exc:
        return _provider_error_response(exc)

    # Safe deterministic sorting placing None values last
    if sort == "symbol":
        items.sort(key=lambda s: s.symbol)
    elif sort == "change_desc":
        items.sort(key=lambda s: (s.change_percent is None, -(s.change_percent or 0.0)))
    elif sort == "change_asc":
        items.sort(key=lambda s: (s.change_percent is None, s.change_percent or 0.0))
    elif sort == "price_desc":
        items.sort(key=lambda s: (s.latest_price is None, -(s.latest_price or 0.0)))
    elif sort == "price_asc":
        items.sort(key=lambda s: (s.latest_price is None, s.latest_price or 0.0))
    elif sort == "mcap_desc":
        items.sort(key=lambda s: (s.market_cap is None, -(s.market_cap or 0.0)))
    else:
        items.sort(key=lambda s: s.name.lower())

    total = len(items)
    sliced = items[offset : offset + limit]
    return SearchResponse(
        query=clean_q,
        filters={
            "sector": clean_sec,
            "industry": clean_ind,
            "domain": clean_dom,
            "exchange": clean_exc,
            "sort": sort,
        },
        total=total,
        limit=limit,
        offset=offset,
        results=sliced,
        meta=meta,
    )


@router.get("/stocks/{symbol}", response_model=StockDetailResponse)
async def get_stock_detail(
    symbol: str,
    exchange: str | None = Query(default=None, max_length=24),
    manager: ProviderManager = Depends(get_manager),
):
    """Fetch normalized stock detail with per-category provenance and availability."""
    clean_sym = _validate_symbol(symbol)
    clean_exc = _validate_filter(exchange, "exchange")
    try:
        return await manager.get_stock_detail(clean_sym, exchange=clean_exc)
    except ProviderError as exc:
        return _provider_error_response(exc)


@router.get("/stocks/{symbol}/history", response_model=HistoryResponse)
async def get_stock_history(
    symbol: str,
    range: RangeOption = Query(default=RangeOption.M1),
    exchange: str | None = Query(default=None, max_length=24),
    manager: ProviderManager = Depends(get_manager),
):
    """Fetch OHLCV history and optional benchmark series for the chosen window."""
    clean_sym = _validate_symbol(symbol)
    clean_exc = _validate_filter(exchange, "exchange")
    try:
        return await manager.get_history(clean_sym, range_option=range, exchange=clean_exc)
    except ProviderError as exc:
        return _provider_error_response(exc)


@router.get("/stocks/{symbol}/analysis", response_model=PriceMovementAnalysis)
async def get_stock_analysis(
    symbol: str,
    range: RangeOption = Query(default=RangeOption.M1),
    exchange: str | None = Query(default=None, max_length=24),
    manager: ProviderManager = Depends(get_manager),
    settings: Settings = Depends(get_settings),
):
    """Run evidence-based, validated price-movement analysis for the chosen window."""
    clean_sym = _validate_symbol(symbol)
    clean_exc = _validate_filter(exchange, "exchange")
    try:
        history = await manager.get_history(clean_sym, range_option=range, exchange=clean_exc)
    except ProviderError as exc:
        return _provider_error_response(exc)

    quote = None
    try:
        quote = await manager.get_quote(clean_sym, exchange=clean_exc)
    except ProviderError:
        quote = None

    events_resp = None
    try:
        events_resp = await manager.get_events(clean_sym, exchange=clean_exc)
    except ProviderError:
        events_resp = None

    analysis = await analyze_price_movement(
        settings=settings,
        history=history,
        quote=quote,
        events_response=events_resp,
    )
    # Enrich with directional "Why rising / Why falling" breakdown using sourced technicals & fundamentals
    technicals = None
    fundamentals = None
    try:
        technicals = await manager.get_technicals(clean_sym, exchange=clean_exc)
    except ProviderError:
        technicals = None
    try:
        fundamentals = await manager.get_fundamentals(clean_sym, exchange=clean_exc)
    except ProviderError:
        fundamentals = None

    drivers, directional_summary = build_price_drivers(
        symbol=analysis.symbol,
        price_change_pct=analysis.price_change_percent,
        observations=analysis.observations,
        technicals=technicals,
        fundamentals=fundamentals,
    )
    return analysis.model_copy(
        update={
            "drivers": drivers,
            "directional_summary": directional_summary,
        }
    )


@router.get("/stocks/{symbol}/outlook", response_model=FutureScopeReport)
async def get_stock_outlook(
    symbol: str,
    exchange: str | None = Query(default=None, max_length=24),
    manager: ProviderManager = Depends(get_manager),
):
    """Return structured, non-advisory Future Scope & Bull/Base/Bear scenario framework."""
    clean_sym = _validate_symbol(symbol)
    clean_exc = _validate_filter(exchange, "exchange")
    try:
        detail = await manager.get_stock_detail(clean_sym, exchange=clean_exc)
    except ProviderError as exc:
        return _provider_error_response(exc)

    financials = None
    technicals = None
    peers = None
    try:
        financials = await manager.get_financials(clean_sym, exchange=clean_exc)
    except ProviderError:
        financials = None
    try:
        technicals = await manager.get_technicals(clean_sym, exchange=clean_exc)
    except ProviderError:
        technicals = None
    try:
        peers = await manager.get_peers(clean_sym, exchange=clean_exc)
    except ProviderError:
        peers = None

    meta = (
        (financials.meta if financials else None)
        or (detail.fundamentals.meta if detail.fundamentals else None)
        or (detail.quote.meta if detail.quote else None)
        or (detail.profile.meta if detail.profile else None)
    )
    return build_future_scope(
        symbol=detail.symbol,
        exchange=detail.exchange,
        profile=detail.profile,
        fundamentals=detail.fundamentals,
        financials=financials,
        technicals=technicals,
        peers=peers,
        meta=meta,
    )


@router.get("/stocks/{symbol}/financials", response_model=StockFinancialsResponse)
async def get_stock_financials(
    symbol: str,
    exchange: str | None = Query(default=None, max_length=24),
    manager: ProviderManager = Depends(get_manager),
):
    """Fetch Screener/Groww-style quarterly, P&L, balance sheet, cash flow, shareholding & calendar."""
    clean_sym = _validate_symbol(symbol)
    clean_exc = _validate_filter(exchange, "exchange")
    try:
        return await manager.get_financials(clean_sym, exchange=clean_exc)
    except ProviderError as exc:
        return _provider_error_response(exc)


@router.get("/stocks/{symbol}/technicals", response_model=TechnicalSummaryResponse)
async def get_stock_technicals(
    symbol: str,
    exchange: str | None = Query(default=None, max_length=24),
    manager: ProviderManager = Depends(get_manager),
):
    """Compute moving averages, RSI(14), MACD, and classic pivot levels from OHLCV history."""
    clean_sym = _validate_symbol(symbol)
    clean_exc = _validate_filter(exchange, "exchange")
    try:
        return await manager.get_technicals(clean_sym, exchange=clean_exc)
    except ProviderError as exc:
        return _provider_error_response(exc)


@router.get("/stocks/{symbol}/peers", response_model=PeerComparisonResponse)
async def get_stock_peers(
    symbol: str,
    exchange: str | None = Query(default=None, max_length=24),
    manager: ProviderManager = Depends(get_manager),
):
    """Return same-sector peer comparison table with median row."""
    clean_sym = _validate_symbol(symbol)
    clean_exc = _validate_filter(exchange, "exchange")
    try:
        return await manager.get_peers(clean_sym, exchange=clean_exc)
    except ProviderError as exc:
        return _provider_error_response(exc)


@router.get("/stocks/{symbol}/export.csv")
async def export_stock_csv(
    symbol: str,
    exchange: str | None = Query(default=None, max_length=24),
    manager: ProviderManager = Depends(get_manager),
):
    """Export key ratios and multi-year financial statements as Excel-compatible CSV."""
    clean_sym = _validate_symbol(symbol)
    clean_exc = _validate_filter(exchange, "exchange")
    try:
        detail = await manager.get_stock_detail(clean_sym, exchange=clean_exc)
        fin = await manager.get_financials(clean_sym, exchange=clean_exc)
    except ProviderError as exc:
        return _provider_error_response(exc)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["MarketLens Research Export (Informational Only - Not Investment Advice)"])
    writer.writerow(["Symbol", detail.symbol, "Exchange", detail.exchange])
    if detail.quote:
        writer.writerow(["Latest Price", detail.quote.price, "Currency", detail.quote.currency or ""])
        writer.writerow(["Source Status", detail.quote.meta.data_status.value, "Source", detail.quote.meta.source_name])
    writer.writerow([])

    if detail.fundamentals and detail.fundamentals.metrics:
        writer.writerow(["Key Ratios"])
        writer.writerow(["Metric", "Value", "Period"])
        for m in detail.fundamentals.metrics:
            writer.writerow([m.label, m.value if m.value is not None else "N/A", m.period or ""])
        writer.writerow([])

    for stmt in (fin.quarterly_income, fin.annual_income, fin.balance_sheet, fin.cash_flow):
        if stmt.available and stmt.rows:
            writer.writerow([f"{stmt.title} ({stmt.currency or ''})"])
            writer.writerow(["Line Item"] + stmt.periods)
            for row in stmt.rows:
                writer.writerow([row.label] + [v if v is not None else "N/A" for v in row.values])
            writer.writerow([])

    buf.seek(0)
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", clean_sym)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}_marketlens.csv"'},
    )
