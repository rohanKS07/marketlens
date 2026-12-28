"""Clearly labeled synthetic demo dataset for MarketLens.

IMPORTANT:
- All companies listed here are FICTIONAL demonstration entities with synthetic
  tickers, prices, fundamentals, and events so they can never be confused with
  live market quotes or real investor disclosures.
- Every record is served with ``data_status="demo"`` and ``is_demo=True``.
- Excluded from real-world market analysis; provided strictly for UI exploration,
  offline testing, and illustrating evidence-based analysis structure.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.models import CompanyEvent, FundamentalMetric, PricePoint


# Fixed reference timestamp for deterministic, reproducible demo outputs
DEMO_AS_OF_UTC = datetime(2026, 12, 24, 10, 0, 0, tzinfo=timezone.utc)


@dataclass(frozen=True)
class DemoStockSpec:
    symbol: str
    name: str
    exchange: str
    country: str
    currency: str
    sector: str
    industry: str
    domain: str
    description: str
    headquarters: str
    website: str
    employees: int | None
    founded_year: int | None
    fiscal_year_end: str
    isin: str
    base_price: float
    volatility: float
    drift: float
    base_volume: int
    market_cap: float | None
    pe_ratio: float | None
    pb_ratio: float | None
    dividend_yield: float | None
    eps: float | None
    roe: float | None
    debt_to_equity: float | None
    revenue_growth_yoy: float | None
    operating_margin: float | None
    beta: float | None
    benchmark_key: str
    sector_benchmark_key: str
    seed: int
    # Optional controlled narrative events tied to specific days ago
    events: tuple[dict[str, object], ...]
    # Optional volume surge (days_ago, multiplier)
    volume_spikes: tuple[tuple[int, float], ...] = ()
    # Optional controlled price shock (days_ago, pct_delta)
    price_shocks: tuple[tuple[int, float], ...] = ()
    # Flag to demonstrate "insufficient evidence" state cleanly
    flat_quiet_demo: bool = False


DEMO_BENCHMARKS: dict[str, dict[str, object]] = {
    "MKT_IN_DEMO": {
        "symbol": "D-NIFTY50",
        "name": "Demo India Broad Index (Synthetic)",
        "kind": "market_index",
        "currency": "INR",
        "base_price": 24120.0,
        "volatility": 0.009,
        "drift": 0.0004,
        "seed": 9001,
    },
    "MKT_US_DEMO": {
        "symbol": "D-SP500",
        "name": "Demo US Large-Cap Index (Synthetic)",
        "kind": "market_index",
        "currency": "USD",
        "base_price": 5640.0,
        "volatility": 0.0085,
        "drift": 0.00045,
        "seed": 9002,
    },
    "SEC_IT_DEMO": {
        "symbol": "D-TECH",
        "name": "Demo IT & Software Sector Index (Synthetic)",
        "kind": "sector_index",
        "currency": "INR",
        "base_price": 41250.0,
        "volatility": 0.012,
        "drift": 0.0006,
        "seed": 9011,
    },
    "SEC_FIN_DEMO": {
        "symbol": "D-BANK",
        "name": "Demo Financial Services Index (Synthetic)",
        "kind": "sector_index",
        "currency": "INR",
        "base_price": 52400.0,
        "volatility": 0.010,
        "drift": 0.00035,
        "seed": 9012,
    },
    "SEC_ENG_DEMO": {
        "symbol": "D-ENERGY",
        "name": "Demo Energy & Renewables Index (Synthetic)",
        "kind": "sector_index",
        "currency": "INR",
        "base_price": 18700.0,
        "volatility": 0.013,
        "drift": 0.0002,
        "seed": 9013,
    },
    "SEC_SEMI_DEMO": {
        "symbol": "D-SEMI",
        "name": "Demo Semiconductor Index (Synthetic)",
        "kind": "sector_index",
        "currency": "USD",
        "base_price": 4890.0,
        "volatility": 0.018,
        "drift": 0.0008,
        "seed": 9014,
    },
    "SEC_HLTH_DEMO": {
        "symbol": "D-HEALTH",
        "name": "Demo Healthcare Index (Synthetic)",
        "kind": "sector_index",
        "currency": "INR",
        "base_price": 21650.0,
        "volatility": 0.0095,
        "drift": 0.0005,
        "seed": 9015,
    },
    "SEC_CONS_DEMO": {
        "symbol": "D-FMCG",
        "name": "Demo Consumer Staples Index (Synthetic)",
        "kind": "sector_index",
        "currency": "INR",
        "base_price": 59300.0,
        "volatility": 0.0075,
        "drift": 0.00025,
        "seed": 9016,
    },
    "SEC_AUTO_DEMO": {
        "symbol": "D-AUTO",
        "name": "Demo Mobility & EV Index (Synthetic)",
        "kind": "sector_index",
        "currency": "USD",
        "base_price": 2840.0,
        "volatility": 0.015,
        "drift": 0.0003,
        "seed": 9017,
    },
}


DEMO_STOCKS: tuple[DemoStockSpec, ...] = (
    DemoStockSpec(
        symbol="VELO",
        name="Velora Cloud Systems Ltd. (Demo)",
        exchange="NSE",
        country="India",
        currency="INR",
        sector="Information Technology",
        industry="Enterprise Software & Cloud",
        domain="Cloud & AI Infrastructure",
        description=(
            "Fictional demo company providing enterprise cloud migration, managed data "
            "pipelines, and workflow automation services across APAC and Europe."
        ),
        headquarters="Bengaluru, Karnataka, India",
        website="https://example.invalid/velora-demo",
        employees=42800,
        founded_year=2008,
        fiscal_year_end="March 31",
        isin="DEMO00000101",
        base_price=1642.50,
        volatility=0.015,
        drift=0.0009,
        base_volume=3_400_000,
        market_cap=482_500_000_000.0,
        pe_ratio=28.4,
        pb_ratio=6.7,
        dividend_yield=1.15,
        eps=57.83,
        roe=24.6,
        debt_to_equity=0.08,
        revenue_growth_yoy=14.8,
        operating_margin=21.9,
        beta=1.12,
        benchmark_key="MKT_IN_DEMO",
        sector_benchmark_key="SEC_IT_DEMO",
        seed=101,
        volume_spikes=((6, 2.7), (5, 1.9), (14, 1.8)),
        price_shocks=((6, 0.048), (14, -0.022)),
        events=(
            {
                "id": "EVT-VELO-1",
                "days_ago": 6,
                "category": "earnings",
                "title": "Q2 FY27 synthetic results update: cloud services segment revenue rose 18% YoY",
                "summary": (
                    "Fictional demo filing reporting quarterly operating margin expansion "
                    "of 90 bps alongside larger multi-year cloud contract renewals."
                ),
                "period_label": "Q2 FY27",
                "source_name": "Demo Exchange Filing Feed (Synthetic)",
            },
            {
                "id": "EVT-VELO-2",
                "days_ago": 14,
                "category": "announcement",
                "title": "Synthetic press release: client billing deferral in European retail unit",
                "summary": (
                    "Fictional demo announcement noting a one-quarter rollout deferral "
                    "affecting a small regional customer group."
                ),
                "period_label": "Q2 FY27",
                "source_name": "Demo Corporate Releases (Synthetic)",
            },
            {
                "id": "EVT-VELO-3",
                "days_ago": 42,
                "category": "corporate_action",
                "title": "Board approves interim dividend review schedule (demo)",
                "summary": "Fictional governance notice setting synthetic record date criteria.",
                "period_label": "FY27",
                "source_name": "Demo Exchange Filing Feed (Synthetic)",
            },
        ),
    ),
    DemoStockSpec(
        symbol="KAVR",
        name="Kaveri Mercantile Bank Ltd. (Demo)",
        exchange="NSE",
        country="India",
        currency="INR",
        sector="Financial Services",
        industry="Commercial Banking",
        domain="Retail & Digital Banking",
        description=(
            "Fictional demo universal bank offering retail deposits, SME lending, "
            "treasury services, and digital payment rails."
        ),
        headquarters="Mumbai, Maharashtra, India",
        website="https://example.invalid/kaveri-demo",
        employees=68500,
        founded_year=1996,
        fiscal_year_end="March 31",
        isin="DEMO00000102",
        base_price=918.40,
        volatility=0.011,
        drift=0.0005,
        base_volume=6_200_000,
        market_cap=890_000_000_000.0,
        pe_ratio=15.9,
        pb_ratio=2.4,
        dividend_yield=1.65,
        eps=57.76,
        roe=15.8,
        debt_to_equity=None,  # Deliberately unavailable for banking comparability
        revenue_growth_yoy=11.2,
        operating_margin=None,
        beta=0.98,
        benchmark_key="MKT_IN_DEMO",
        sector_benchmark_key="SEC_FIN_DEMO",
        seed=102,
        volume_spikes=((9, 2.1),),
        price_shocks=((9, -0.029),),
        events=(
            {
                "id": "EVT-KAVR-1",
                "days_ago": 9,
                "category": "filing",
                "title": "Synthetic quarterly asset-quality disclosure notes modest uptick in SME slippage",
                "summary": (
                    "Fictional regulatory filing highlighting net interest margin compression "
                    "of 12 bps while capital adequacy remained above policy minimums."
                ),
                "period_label": "Q2 FY27",
                "source_name": "Demo Exchange Filing Feed (Synthetic)",
            },
            {
                "id": "EVT-KAVR-2",
                "days_ago": 28,
                "category": "announcement",
                "title": "Digital payments volume crossed synthetic milestone in festive period",
                "summary": "Fictional operational update covering merchant settlement activity.",
                "period_label": "Monthly Update",
                "source_name": "Demo Corporate Releases (Synthetic)",
            },
        ),
    ),
    DemoStockSpec(
        symbol="SOLX",
        name="Solaxis Grid & Renewables Ltd. (Demo)",
        exchange="NSE",
        country="India",
        currency="INR",
        sector="Energy",
        industry="Renewable Power Generation",
        domain="Clean Energy & Grid Storage",
        description=(
            "Fictional demo energy producer operating utility-scale solar parks, "
            "wind assets, and grid-scale battery storage facilities."
        ),
        headquarters="Ahmedabad, Gujarat, India",
        website="https://example.invalid/solaxis-demo",
        employees=8400,
        founded_year=2013,
        fiscal_year_end="March 31",
        isin="DEMO00000103",
        base_price=482.20,
        volatility=0.019,
        drift=0.0004,
        base_volume=9_100_000,
        market_cap=215_400_000_000.0,
        pe_ratio=34.2,
        pb_ratio=4.1,
        dividend_yield=0.0,  # Legitimate zero dividend yield (distinct from unavailable!)
        eps=14.10,
        roe=12.3,
        debt_to_equity=1.42,
        revenue_growth_yoy=22.5,
        operating_margin=31.4,
        beta=1.34,
        benchmark_key="MKT_IN_DEMO",
        sector_benchmark_key="SEC_ENG_DEMO",
        seed=103,
        volume_spikes=((4, 3.1), (19, 2.2)),
        price_shocks=((4, 0.056), (19, -0.041)),
        events=(
            {
                "id": "EVT-SOLX-1",
                "days_ago": 4,
                "category": "announcement",
                "title": "Synthetic award of 450 MW hybrid storage tender",
                "summary": (
                    "Fictional disclosure stating receipt of a conditional letter of award "
                    "subject to grid connectivity approvals."
                ),
                "period_label": "Q3 FY27",
                "source_name": "Demo Exchange Filing Feed (Synthetic)",
            },
            {
                "id": "EVT-SOLX-2",
                "days_ago": 19,
                "category": "filing",
                "title": "Scheduled turbine maintenance window announced for coastal plant (demo)",
                "summary": "Fictional filing projecting temporary capacity outage for 14 days.",
                "period_label": "Q2 FY27",
                "source_name": "Demo Exchange Filing Feed (Synthetic)",
            },
        ),
    ),
    DemoStockSpec(
        symbol="NVRA",
        name="Nuvora Biosciences Ltd. (Demo)",
        exchange="BSE",
        country="India",
        currency="INR",
        sector="Healthcare",
        industry="Pharmaceuticals & Formulations",
        domain="Specialty Healthcare & Biologics",
        description=(
            "Fictional demo pharmaceutical company developing specialty formulations, "
            "contract manufacturing, and regulated-market generics."
        ),
        headquarters="Hyderabad, Telangana, India",
        website="https://example.invalid/nuvora-demo",
        employees=19200,
        founded_year=2001,
        fiscal_year_end="March 31",
        isin="DEMO00000104",
        base_price=1288.75,
        volatility=0.013,
        drift=0.00055,
        base_volume=1_650_000,
        market_cap=308_900_000_000.0,
        pe_ratio=24.8,
        pb_ratio=4.6,
        dividend_yield=0.95,
        eps=51.97,
        roe=19.1,
        debt_to_equity=0.22,
        revenue_growth_yoy=9.4,
        operating_margin=24.1,
        beta=0.72,
        benchmark_key="MKT_IN_DEMO",
        sector_benchmark_key="SEC_HLTH_DEMO",
        seed=104,
        volume_spikes=((11, 2.4),),
        price_shocks=((11, 0.036),),
        events=(
            {
                "id": "EVT-NVRA-1",
                "days_ago": 11,
                "category": "filing",
                "title": "Synthetic facility inspection concluded with zero critical observations",
                "summary": (
                    "Fictional regulatory update summarizing completion of a routine "
                    "quality audit at Plant B."
                ),
                "period_label": "Q3 FY27",
                "source_name": "Demo Exchange Filing Feed (Synthetic)",
            },
        ),
    ),
    DemoStockSpec(
        symbol="TRVA",
        name="Trivana Consumer Goods Ltd. (Demo)",
        exchange="NSE",
        country="India",
        currency="INR",
        sector="Consumer Staples",
        industry="Packaged Foods & Personal Care",
        domain="Consumer Brands & Distribution",
        description=(
            "Fictional demo fast-moving consumer goods company distributing household "
            "staples, packaged beverages, and personal care products."
        ),
        headquarters="Pune, Maharashtra, India",
        website="https://example.invalid/trivana-demo",
        employees=14300,
        founded_year=1984,
        fiscal_year_end="March 31",
        isin="DEMO00000105",
        base_price=624.00,
        volatility=0.0025,
        drift=0.0,
        base_volume=1_100_000,
        market_cap=198_200_000_000.0,
        pe_ratio=39.6,
        pb_ratio=9.8,
        dividend_yield=2.1,
        eps=15.76,
        roe=26.2,
        debt_to_equity=0.05,
        revenue_growth_yoy=4.2,
        operating_margin=18.5,
        beta=0.58,
        benchmark_key="MKT_IN_DEMO",
        sector_benchmark_key="SEC_CONS_DEMO",
        seed=105,
        events=(),  # Deliberately no events + flat price to demonstrate insufficient evidence!
        flat_quiet_demo=True,
    ),
    DemoStockSpec(
        symbol="QNTX",
        name="Quantix Semiconductor Corp. (Demo)",
        exchange="NASDAQ",
        country="United States",
        currency="USD",
        sector="Information Technology",
        industry="Semiconductors",
        domain="AI Hardware & Semiconductors",
        description=(
            "Fictional demo fabless semiconductor designer building low-power inference "
            "accelerators and high-speed networking interconnects."
        ),
        headquarters="San Jose, California, USA",
        website="https://example.invalid/quantix-demo",
        employees=11800,
        founded_year=2011,
        fiscal_year_end="December 31",
        isin="DEMO00000201",
        base_price=148.60,
        volatility=0.023,
        drift=0.0012,
        base_volume=14_500_000,
        market_cap=184_000_000_000.0,
        pe_ratio=41.5,
        pb_ratio=12.4,
        dividend_yield=0.22,
        eps=3.58,
        roe=31.4,
        debt_to_equity=0.19,
        revenue_growth_yoy=34.2,
        operating_margin=33.8,
        beta=1.62,
        benchmark_key="MKT_US_DEMO",
        sector_benchmark_key="SEC_SEMI_DEMO",
        seed=201,
        volume_spikes=((5, 2.9), (16, 2.3)),
        price_shocks=((5, 0.064), (16, -0.048)),
        events=(
            {
                "id": "EVT-QNTX-1",
                "days_ago": 5,
                "category": "earnings",
                "title": "Q3 synthetic earnings release: data-center accelerator shipments ahead of prior guidance",
                "summary": (
                    "Fictional quarterly release disclosing higher gross margin mix "
                    "while noting customer concentration risks."
                ),
                "period_label": "Q3 2026",
                "source_name": "Demo SEC-Style Filing Feed (Synthetic)",
            },
            {
                "id": "EVT-QNTX-2",
                "days_ago": 16,
                "category": "market",
                "title": "Synthetic sector note: supply-chain lead time variance reported among foundries",
                "summary": (
                    "Fictional industry note discussing packaging bottleneck concerns "
                    "across fabless peers."
                ),
                "period_label": "November 2026",
                "source_name": "Demo Market Briefs (Synthetic)",
            },
        ),
    ),
    DemoStockSpec(
        symbol="AURA",
        name="Aurion Cloud Analytics Inc. (Demo)",
        exchange="NASDAQ",
        country="United States",
        currency="USD",
        sector="Information Technology",
        industry="Enterprise Software & Cloud",
        domain="Cloud & AI Infrastructure",
        description=(
            "Fictional demo software vendor offering observability dashboards, "
            "log analytics, and FinOps cost-governance tools."
        ),
        headquarters="Austin, Texas, USA",
        website="https://example.invalid/aurion-demo",
        employees=5600,
        founded_year=2016,
        fiscal_year_end="January 31",
        isin="DEMO00000202",
        base_price=82.35,
        volatility=0.021,
        drift=0.0005,
        base_volume=4_800_000,
        market_cap=28_700_000_000.0,
        pe_ratio=None,  # Negative/unavailable P/E shown transparently as N/A
        pb_ratio=7.2,
        dividend_yield=0.0,
        eps=-0.42,
        roe=-3.1,
        debt_to_equity=0.35,
        revenue_growth_yoy=21.0,
        operating_margin=-4.2,
        beta=1.45,
        benchmark_key="MKT_US_DEMO",
        sector_benchmark_key="SEC_SEMI_DEMO",
        seed=202,
        volume_spikes=((8, 2.5),),
        price_shocks=((8, -0.052),),
        events=(
            {
                "id": "EVT-AURA-1",
                "days_ago": 8,
                "category": "earnings",
                "title": "Synthetic guidance update trims annual net retention forecast range",
                "summary": (
                    "Fictional quarterly commentary citing longer enterprise procurement "
                    "cycles among mid-market accounts."
                ),
                "period_label": "Q3 FY27",
                "source_name": "Demo SEC-Style Filing Feed (Synthetic)",
            },
        ),
    ),
    DemoStockSpec(
        symbol="MBLY",
        name="Meridian Mobility Systems Inc. (Demo)",
        exchange="NYSE",
        country="United States",
        currency="USD",
        sector="Consumer Discretionary",
        industry="Electric Vehicles & Mobility",
        domain="Mobility & EV Supply Chain",
        description=(
            "Fictional demo manufacturer of commercial electric delivery vans, "
            "fleet telematics software, and charging depots."
        ),
        headquarters="Detroit, Michigan, USA",
        website="https://example.invalid/meridian-demo",
        employees=22400,
        founded_year=2014,
        fiscal_year_end="December 31",
        isin="DEMO00000203",
        base_price=36.90,
        volatility=0.022,
        drift=-0.0002,
        base_volume=8_900_000,
        market_cap=42_100_000_000.0,
        pe_ratio=18.2,
        pb_ratio=2.1,
        dividend_yield=0.0,
        eps=2.03,
        roe=11.4,
        debt_to_equity=0.88,
        revenue_growth_yoy=6.8,
        operating_margin=7.1,
        beta=1.38,
        benchmark_key="MKT_US_DEMO",
        sector_benchmark_key="SEC_AUTO_DEMO",
        seed=203,
        volume_spikes=((3, 2.0), (22, 1.9)),
        price_shocks=((3, -0.035), (22, 0.038)),
        events=(
            {
                "id": "EVT-MBLY-1",
                "days_ago": 3,
                "category": "announcement",
                "title": "Synthetic monthly delivery report slightly below prior-quarter run rate",
                "summary": "Fictional logistics note citing supplier harness changeover.",
                "period_label": "December 2026",
                "source_name": "Demo Corporate Releases (Synthetic)",
            },
            {
                "id": "EVT-MBLY-2",
                "days_ago": 22,
                "category": "corporate_action",
                "title": "Fleet depot partnership signed with regional parcel carrier (demo)",
                "summary": "Fictional multi-year memorandum covering charging infrastructure.",
                "period_label": "Q4 2026",
                "source_name": "Demo Corporate Releases (Synthetic)",
            },
        ),
    ),
    DemoStockSpec(
        symbol="HLON",
        name="Helion Precision Industrials Ltd. (Demo)",
        exchange="BSE",
        country="India",
        currency="INR",
        sector="Industrials",
        industry="Industrial Automation & Robotics",
        domain="Manufacturing & Automation",
        description=(
            "Fictional demo engineering firm designing CNC tooling, automated warehouse "
            "conveyors, and industrial sensor assemblies."
        ),
        headquarters="Chennai, Tamil Nadu, India",
        website="https://example.invalid/helion-demo",
        employees=9600,
        founded_year=1999,
        fiscal_year_end="March 31",
        isin="DEMO00000106",
        base_price=2415.00,
        volatility=0.014,
        drift=0.0007,
        base_volume=840_000,
        market_cap=156_700_000_000.0,
        pe_ratio=31.0,
        pb_ratio=5.9,
        dividend_yield=0.78,
        eps=77.90,
        roe=20.4,
        debt_to_equity=0.14,
        revenue_growth_yoy=16.9,
        operating_margin=17.8,
        beta=1.08,
        benchmark_key="MKT_IN_DEMO",
        sector_benchmark_key="SEC_ENG_DEMO",
        seed=106,
        volume_spikes=((7, 2.3),),
        price_shocks=((7, 0.042),),
        events=(
            {
                "id": "EVT-HLON-1",
                "days_ago": 7,
                "category": "announcement",
                "title": "Synthetic order-book update adds INR 1,240 Cr automation contracts",
                "summary": (
                    "Fictional disclosure indicating execution timelines spread across "
                    "the next 18 months."
                ),
                "period_label": "Q3 FY27",
                "source_name": "Demo Exchange Filing Feed (Synthetic)",
            },
        ),
    ),
    DemoStockSpec(
        symbol="VRDG",
        name="Verdant Health Devices Inc. (Demo)",
        exchange="NYSE",
        country="United States",
        currency="USD",
        sector="Healthcare",
        industry="Medical Devices & Diagnostics",
        domain="Specialty Healthcare & Biologics",
        description=(
            "Fictional demo medical technology business producing portable diagnostic "
            "imaging units and remote patient-monitoring sensors."
        ),
        headquarters="Boston, Massachusetts, USA",
        website="https://example.invalid/verdant-demo",
        employees=13100,
        founded_year=2005,
        fiscal_year_end="December 31",
        isin="DEMO00000204",
        base_price=114.80,
        volatility=0.012,
        drift=0.0005,
        base_volume=2_300_000,
        market_cap=54_900_000_000.0,
        pe_ratio=26.3,
        pb_ratio=4.8,
        dividend_yield=1.05,
        eps=4.37,
        roe=18.2,
        debt_to_equity=0.41,
        revenue_growth_yoy=8.7,
        operating_margin=22.4,
        beta=0.81,
        benchmark_key="MKT_US_DEMO",
        sector_benchmark_key="SEC_HLTH_DEMO",
        seed=204,
        volume_spikes=((12, 1.9),),
        price_shocks=((12, 0.025),),
        events=(
            {
                "id": "EVT-VRDG-1",
                "days_ago": 12,
                "category": "filing",
                "title": "Synthetic clearance filing for next-gen handheld ultrasound probe",
                "summary": "Fictional notice regarding commercial launch timeline in Q1 2027.",
                "period_label": "Q4 2026",
                "source_name": "Demo SEC-Style Filing Feed (Synthetic)",
            },
        ),
    ),
)


def _trading_days(count: int, end_date: datetime = DEMO_AS_OF_UTC) -> list[datetime]:
    """Generate ``count`` past weekday timestamps ending at ``end_date``."""
    days: list[datetime] = []
    cur = end_date
    while len(days) < count:
        if cur.weekday() < 5:
            days.append(cur)
        cur -= timedelta(days=1)
    days.reverse()
    return days


def generate_series(
    *,
    base_price: float,
    volatility: float,
    drift: float,
    seed: int,
    base_volume: int = 0,
    total_days: int = 520,
    volume_spikes: tuple[tuple[int, float], ...] = (),
    price_shocks: tuple[tuple[int, float], ...] = (),
    flat_quiet: bool = False,
) -> list[PricePoint]:
    """Generate deterministic OHLCV synthetic series ending near ``base_price``."""
    rng = random.Random(seed)
    dates = _trading_days(total_days)
    shock_map = dict(price_shocks)
    spike_map = dict(volume_spikes)

    closes: list[float] = [base_price]
    for i in range(1, total_days):
        days_ago = total_days - i
        if flat_quiet and days_ago <= 35:
            ret = rng.gauss(0.0, 0.0012)
        else:
            ret = drift + rng.gauss(0.0, volatility)
            # Subtle cyclic factor for realistic chart texture
            ret += 0.0018 * math.sin(i / 17.0)
        if days_ago in shock_map:
            ret += shock_map[days_ago]
        nxt = max(1.0, closes[-1] * (1.0 + ret))
        closes.append(nxt)

    # Scale so the latest close matches base_price cleanly
    scale = base_price / closes[-1]
    points: list[PricePoint] = []
    for idx, dt in enumerate(dates):
        days_ago = total_days - 1 - idx
        c = round(closes[idx] * scale, 2)
        prev_c = round(closes[idx - 1] * scale, 2) if idx > 0 else c
        gap = rng.gauss(0.0, volatility * 0.35)
        o = round(max(0.5, prev_c * (1.0 + gap)), 2)
        spread = abs(rng.gauss(0.0, volatility * 0.7))
        h = round(max(o, c) * (1.0 + spread * 0.65), 2)
        l = round(min(o, c) * max(0.05, 1.0 - spread * 0.65), 2)
        vol: int | None = None
        if base_volume > 0:
            v_mult = max(0.45, 1.0 + rng.gauss(0.0, 0.24))
            if days_ago in spike_map:
                v_mult *= spike_map[days_ago]
            elif flat_quiet and days_ago <= 35:
                v_mult = 0.85 + rng.uniform(0.0, 0.25)
            vol = int(round(base_volume * v_mult))
        points.append(
            PricePoint(
                timestamp=dt,
                date=dt.strftime("%Y-%m-%d"),
                open=o,
                high=h,
                low=l,
                close=c,
                volume=vol,
            )
        )
    return points


def build_demo_events(spec: DemoStockSpec) -> list[CompanyEvent]:
    """Convert spec event templates into timestamped synthetic events."""
    trading = _trading_days(120)
    out: list[CompanyEvent] = []
    for raw in spec.events:
        days_ago = int(raw["days_ago"])
        idx = max(0, min(len(trading) - 1, len(trading) - 1 - days_ago))
        published_at = trading[idx] - timedelta(hours=2)
        out.append(
            CompanyEvent(
                id=str(raw["id"]),
                symbol=spec.symbol,
                category=raw["category"],  # type: ignore[arg-type]
                title=str(raw["title"]),
                summary=str(raw.get("summary") or ""),
                published_at=published_at,
                period_label=str(raw.get("period_label") or "") or None,
                source_name=str(raw["source_name"]),
                source_url=None,
                is_demo=True,
                direction_hint="not_assessed",
            )
        )
    out.sort(key=lambda e: e.published_at, reverse=True)
    return out


def build_demo_fundamentals(spec: DemoStockSpec) -> list[FundamentalMetric]:
    """Build Screener-style fundamental metrics preserving None vs 0."""
    def metric(
        key: str,
        label: str,
        value: float | None,
        unit: str,
        period: str,
        description: str,
        reason: str | None = None,
    ) -> FundamentalMetric:
        return FundamentalMetric(
            key=key,
            label=label,
            value=value,
            unit=unit,  # type: ignore[arg-type]
            period=period,
            description=description,
            available=value is not None,
            unavailable_reason=(reason or "Not available in demo dataset.") if value is None else None,
        )

    return [
        metric(
            "market_cap",
            "Market Cap",
            spec.market_cap,
            "currency_large",
            "Synthetic Snapshot",
            "Total equity value based on synthetic share count and latest demo close.",
        ),
        metric(
            "pe_ratio",
            "P/E Ratio",
            spec.pe_ratio,
            "multiple",
            "TTM (Demo)",
            "Price-to-earnings ratio. Shown as N/A when earnings are negative or unavailable.",
            reason="Not meaningful or negative trailing earnings in demo dataset.",
        ),
        metric(
            "pb_ratio",
            "P/B Ratio",
            spec.pb_ratio,
            "multiple",
            "Latest Qtr (Demo)",
            "Price-to-book value multiple.",
        ),
        metric(
            "dividend_yield",
            "Dividend Yield",
            spec.dividend_yield,
            "percent",
            "Annualized (Demo)",
            "Annual dividend per share divided by price. 0.00% indicates no demo dividend paid.",
        ),
        metric(
            "eps",
            "EPS (TTM)",
            spec.eps,
            "currency",
            "TTM (Demo)",
            "Trailing twelve-month diluted earnings per share.",
        ),
        metric(
            "roe",
            "ROE",
            spec.roe,
            "percent",
            "FY26 (Demo)",
            "Return on average shareholders' equity.",
        ),
        metric(
            "revenue_growth_yoy",
            "Revenue Growth (YoY)",
            spec.revenue_growth_yoy,
            "percent",
            "YoY (Demo)",
            "Year-over-year top-line revenue growth rate.",
        ),
        metric(
            "operating_margin",
            "Operating Margin",
            spec.operating_margin,
            "percent",
            "TTM (Demo)",
            "Operating income as a share of revenue.",
            reason="Operating margin not reported for banking institutions in this schema.",
        ),
        metric(
            "debt_to_equity",
            "Debt / Equity",
            spec.debt_to_equity,
            "ratio",
            "Latest Qtr (Demo)",
            "Total borrowings divided by shareholders' equity.",
            reason="Standard D/E is excluded for banking firms where deposits form core liabilities.",
        ),
        metric(
            "beta",
            "Beta (1Y)",
            spec.beta,
            "ratio",
            "1Y vs Index (Demo)",
            "Synthetic sensitivity estimate relative to the paired demo market index.",
        ),
    ]
