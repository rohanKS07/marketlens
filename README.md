# MarketLens — Evidence-Based Stock Research

MarketLens is a responsive, informational stock-analysis web service built with **FastAPI**, **Pydantic**, and zero-build **ES6 JavaScript / HTML5 Canvas**. It helps users search and discover equities, review market data and fundamentals, and read **transparent, evidence-based explanations** of price movements that strictly separate:

1. **Verified Observations** (sourced numbers, volume ratios, benchmark deltas, dated events)
2. **Data-Supported Analysis** (cautious, hedged interpretations with structured citation chips)
3. **Uncertainty & Limitations** (freshness caveats, missing feeds, unmeasured macro factors, non-causal reminders)

> **Non-Advisory Notice:** MarketLens is strictly an informational research tool — not an investment-advice, trading, or brokerage platform.

---

## Quick Start

### Option A: Using `uv` (recommended in this environment)

```powershell
cd c:\Games\marketlens
uv sync
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### Option B: Standard Python (`venv` + `pip`)

```powershell
cd c:\Games\marketlens
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000** in your browser. Interactive OpenAPI docs are available at **http://127.0.0.1:8000/api/docs**.

---

## Configuration & Environment Variables

Copy `.env.example` to `.env` (never commit `.env` with real secrets):

```powershell
Copy-Item .env.example .env
```

All API keys are loaded **strictly server-side** via `SecretStr` in `app/config.py` and are never exposed to browser JavaScript or API responses.

| Variable | Default | Purpose |
|---|---|---|
| `MARKET_DATA_PROVIDER` | `auto` | `auto` (uses keyed API if set, else live open-source `yahoo` NSE/BSE/Global + Google News RSS), `yahoo`, `demo`, `finnhub`, or `alphavantage` |
| `FINNHUB_API_KEY` | *(empty)* | Server-side API key for Finnhub REST API |
| `FINNHUB_RPM` | `50` | Local sliding-window throttle protecting Finnhub quota |
| `ALPHA_VANTAGE_API_KEY` | *(empty)* | Server-side API key for Alpha Vantage REST API |
| `ALPHA_VANTAGE_RPM` | `5` | Local sliding-window throttle protecting Alpha Vantage quota |
| `PROVIDER_TIMEOUT_SECONDS` | `8` | Upstream HTTP request timeout |
| `CACHE_TTL_QUOTE_SECONDS` | `60` | Server-side TTL cache for quotes |
| `CACHE_TTL_HISTORY_SECONDS` | `300` | Server-side TTL cache for historical series |
| `CACHE_TTL_PROFILE_SECONDS` | `3600` | Server-side TTL cache for profiles and fundamentals |
| `CACHE_TTL_EVENTS_SECONDS` | `300` | Server-side TTL cache for announcements/news |
| `QUOTE_STALE_AFTER_SECONDS` | `900` | Age threshold before non-demo quotes are flagged `STALE` |
| `CLIENT_RATE_LIMIT_RPM` | `120` | Per-IP API request rate limit |
| `ALLOWED_ORIGINS` | `http://127.0.0.1:8000,http://localhost:8000` | Allowed CORS origins |
| `LLM_PROVIDER` | `none` | Optional `openai_compatible` synthesis hook (disabled by default) |
| `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL` | *(empty)* | Optional server-side LLM configuration |

> **No Silent Substitution:** When `MARKET_DATA_PROVIDER` is explicitly set to `finnhub` or `alphavantage`, missing keys or provider failures return explicit `unavailable` / `503` / `429` errors. Synthetic demo data is **never** silently substituted for a failed live lookup.

---

## Market-Data Providers

| Provider | Coverage | Update Cadence | Rate Limits | Credentials | Licensing / Notes |
|---|---|---|---|---|---|
| **Yahoo Finance + Google News RSS (`yahoo`, default)** | Real **NSE (`.NS`)**, **BSE (`.BO`)**, NASDAQ, NYSE equities + indices (`^NSEI`, `^BSESN`, `^CNXIT`, `^NSEBANK`, `^GSPC`) | Delayed quotes & daily OHLCV bars; live public RSS news | Best-effort public endpoints (cached & throttled) | None | Uses open-source `yfinance` + public Google News RSS for **personal informational research**. Not an exchange-licensed real-time feed; commercial redistribution requires vendor licensing. |
| **Demo (`demo`)** | 10 fictional equities across NSE, BSE, NASDAQ, NYSE + synthetic indices | Static synthetic snapshot | Local in-memory | None | Clearly marked `DEMO` everywhere; excluded from real market analysis. Use `MARKET_DATA_PROVIDER=demo` for offline testing. |
| **Finnhub (`finnhub`)** | Broad US equities; selected international coverage by plan | Delayed / live (plan & market-hours dependent) | Free tier: typically 60 req/min | `FINNHUB_API_KEY` | Subject to Finnhub API Terms. Historical candles (`stock/candle`) may require a paid subscription; degrades gracefully to `UNAVAILABLE`. |
| **Alpha Vantage (`alphavantage`)** | Broad US equities; partial international tickers (e.g., `.BSE`) | End-of-day on free tier; delayed/intraday requires paid tier | Free tier: typically 5 req/min, 25 req/day | `ALPHA_VANTAGE_API_KEY` | Subject to Alpha Vantage Terms of Service. Events/filings endpoint not fetched on free tier (marked `UNAVAILABLE`). |

Groww and Screener.in are used **solely as UX/clarity inspiration** — MarketLens does not scrape, copy branding, or fetch proprietary assets from either service.

---

## Architecture Overview

```
marketlens/
├── app/
│   ├── main.py              # FastAPI app factory, security headers, IP throttling, SPA fallback
│   ├── config.py            # Server-side Settings (SecretStr) & secret redaction helper
│   ├── models.py            # Normalized Pydantic models (None != 0, SourceMeta everywhere)
│   ├── api/routes.py        # Validated REST API routes (/health, /status, /search, /detail, /history, /analysis)
│   ├── providers/
│   │   ├── base.py          # Vendor-agnostic BaseMarketDataProvider interface & error hierarchy
│   │   ├── demo_data.py     # Fictional multi-exchange synthetic fixtures
│   │   ├── demo.py          # DemoProvider (strictly tagged data_status=demo)
│   │   ├── finnhub.py       # Official Finnhub REST adapter
│   │   ├── alpha_vantage.py # Official Alpha Vantage REST adapter
│   │   └── manager.py       # Provider selection, TTL caching, throttling, partial degradation
│   ├── services/
│   │   ├── cache.py         # Thread-safe bounded TTL cache with hit/miss diagnostics
│   │   └── rate_limiter.py  # Sliding-window rate limiter
│   └── analysis/
│       ├── analyzer.py      # Deterministic evidence-based price-movement analyzer
│       ├── llm_adapter.py   # Optional server-side LLM synthesis (off by default)
│       └── validator.py     # Citation, causal-language, URL & numeric grounding validator
├── static/
│   ├── index.html           # Accessible semantic SPA shell (CSP-compliant)
│   ├── css/styles.css       # Light/dark responsive design system (tabular numerals)
│   └── js/
│       ├── api.js           # Safe fetch wrapper with abort & error normalization
│       ├── format.js        # Numeric, currency, timezone (UTC/IST/ET), badge & delta helpers
│       ├── chart.js         # Interactive HiDPI Canvas chart (Line/Candles, Volume, Benchmarks)
│       ├── ui.js            # Sparklines, source footers, provider modal, skeletons
│       └── app.js           # Routing, search dropdown, filters, detail view & citation highlights
├── tests/                   # 24 automated pytest tests
├── .env.example             # Safe configuration template (no secrets)
├── pyproject.toml           # uv / Python project metadata
└── requirements.txt         # Standard pip dependencies
```

---

## Price-Movement Analysis & Validation

1. **Observations (`OBS-x`)** are generated deterministically from supplied data: period return, range position, volume spikes vs median, annualized volatility, market & sector benchmark spreads (when sourced), and chronologically aligned company announcements/filings.
2. **Interpretations (`INT-x`)** must cite exact `citation_ids` and use cautious wording (`coincided with`, `may have contributed`, `corresponds with`).
3. **Insufficient Evidence** is surfaced explicitly (e.g., demo stock `TRVA` demonstrates a quiet period with no events and minimal price movement).
4. **Claim Validator (`app/analysis/validator.py`)** audits every interpretation for:
   - Non-empty, valid `citation_ids` referencing the evidence ledger
   - Absence of overstated causal, certainty, or advisory phrases (`caused by`, `proves that`, `guaranteed`, `buy now`, etc.)
   - Numeric grounding against cited observations (within rounding tolerance)
   - Absence of unverified URLs
5. **Optional LLM Safety Fallback:** If `LLM_PROVIDER=openai_compatible` is enabled and the LLM returns any claim that fails validation, the draft is **automatically discarded** and MarketLens falls back to the verified deterministic data summary (`mode: "fallback_to_data_summary"`).

---

## Running Tests

```powershell
cd c:\Games\marketlens
uv run pytest -v
```

Test coverage includes:
- `tests/test_providers.py`: Demo labeling, `0` vs `N/A` distinction, search/filtering, Alpha Vantage & Finnhub normalization, rate-limit/timeout/malformed payload handling, no silent demo fallback.
- `tests/test_analysis.py`: Grounded observations, insufficient evidence detection, validator rejection of uncited/causal/advisory/hallucinated claims, LLM rejection fallback, and verified LLM acceptance.
- `tests/test_cache_and_limits.py`: TTL cache expiration/eviction and sliding-window throttling.
- `tests/test_api.py`: Secret non-leakage, security headers/CSP, input validation, 400/404/429 responses, SPA fallback, and `redact_secrets`.

---

## Security & Privacy

- Strict `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `Referrer-Policy` headers.
- Server-side input validation for tickers, filter strings, ranges, sort keys, and pagination bounds.
- Safe error envelopes with secret scrubbing — zero stack traces or API keys leaked to clients.
- No personal data or accounts stored server-side. Only UI preferences (`ml_theme`, `ml_timezone`) are saved in browser `localStorage`.

---

## Known Limitations & Production Requirements

The following require external credentials, commercial licenses, or further authorization before production deployment:

1. **Live Market Data & Exchange Licensing:** Real-time NSE/BSE or US consolidated quotes require authorized exchange data feeds or commercial vendor plans (e.g., Finnhub paid tiers, Polygon.io, Twelve Data, or licensed Indian exchange data partners).
2. **Official Filings & News Feeds:** Authoritative NSE/BSE corporate announcements, SEC EDGAR filings, or licensed financial news require authorized API integrations with proper attribution and redistribution rights.
3. **Production Deployment Hardening:** Place behind HTTPS/TLS reverse proxy, use distributed caching/rate-limiting (e.g., Redis) for multi-worker deployments, configure structured monitoring/alerting, and tune CORS origins.
4. **LLM Synthesis (Optional):** Requires supplying your own `LLM_API_KEY`, `LLM_BASE_URL`, and `LLM_MODEL` if narrative synthesis beyond the deterministic data summary is desired.
