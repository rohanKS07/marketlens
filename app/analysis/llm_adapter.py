"""Optional server-side LLM adapter for narrative synthesis.

Disabled by default (``LLM_PROVIDER=none``). When enabled:
- Sends ONLY serialized verified ``ObservationItem`` records (no raw speculation).
- Requests strict JSON output containing ``summary`` and ``interpretations`` with
  explicit ``citation_ids`` referencing supplied observations.
- Never raises past the analyzer boundary: errors or invalid JSON return ``None``
  so the caller falls back cleanly to the deterministic data summary.
"""

from __future__ import annotations

import json
import logging

import httpx

from app.config import Settings, redact_secrets
from app.models import InterpretationItem, ObservationItem

logger = logging.getLogger(__name__)


SYSTEM_PROMPT = """You are a cautious financial research summarizer.
Use ONLY the verified observation records supplied in the user JSON.
Rules:
1. Do NOT invent events, dates, numbers, URLs, or company facts.
2. Every interpretation MUST include citation_ids referencing exact supplied observation IDs.
3. Separate observation from interpretation using cautious language such as "coincided with", "may have contributed", or "corresponds with".
4. Never use causal certainty ("caused by", "proves", "definitely", "guaranteed") or investment advice ("buy", "sell", "price target").
5. Return strictly valid JSON with shape:
{"summary": "string", "interpretations": [{"id": "INT-LLM-1", "headline": "string", "explanation": "string", "citation_ids": ["OBS-1"], "confidence": "moderate|low|insufficient", "time_period": "string", "caveat": "string"}]}
"""


async def synthesize_with_llm(
    settings: Settings,
    symbol: str,
    observations: list[ObservationItem],
    *,
    client: httpx.AsyncClient | None = None,
) -> tuple[str, list[InterpretationItem]] | None:
    """Call an OpenAI-compatible chat endpoint if configured, returning parsed draft."""
    if not settings.has_llm_config() or not observations:
        return None

    base_url = (settings.llm_base_url or "").rstrip("/")
    api_key = settings.llm_api_key.get_secret_value().strip()  # type: ignore[union-attr]
    endpoint = f"{base_url}/chat/completions"

    evidence_payload = [
        {
            "id": obs.id,
            "category": obs.category,
            "label": obs.label,
            "statement": obs.statement,
            "value": obs.value,
            "unit": obs.unit,
            "timestamp": obs.timestamp.isoformat() if obs.timestamp else None,
            "period": obs.period,
            "source_name": obs.source_name,
        }
        for obs in observations
    ]

    body = {
        "model": settings.llm_model,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": json.dumps(
                    {"symbol": symbol, "observations": evidence_payload},
                    ensure_ascii=False,
                ),
            },
        ],
    }

    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=settings.llm_timeout_seconds)
    try:
        resp = await http.post(
            endpoint,
            json=body,
            headers={"Authorization": f"Bearer {api_key}"},
        )
        if resp.status_code != 200:
            logger.warning("LLM synthesis returned HTTP %s", resp.status_code)
            return None
        data = resp.json()
        content = data["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        summary = str(parsed.get("summary") or "").strip()
        raw_items = parsed.get("interpretations")
        if not summary or not isinstance(raw_items, list):
            return None
        items: list[InterpretationItem] = []
        for idx, raw in enumerate(raw_items):
            if not isinstance(raw, dict):
                continue
            items.append(
                InterpretationItem(
                    id=str(raw.get("id") or f"INT-LLM-{idx + 1}"),
                    headline=str(raw.get("headline") or "").strip(),
                    explanation=str(raw.get("explanation") or "").strip(),
                    citation_ids=[str(c) for c in (raw.get("citation_ids") or [])],
                    confidence=raw.get("confidence", "low")
                    if raw.get("confidence") in ("moderate", "low", "insufficient")
                    else "low",
                    time_period=str(raw.get("time_period") or "") or None,
                    caveat=str(raw.get("caveat") or "") or None,
                )
            )
        return summary, items
    except Exception as exc:
        logger.warning(
            "LLM synthesis failed safely: %s",
            redact_secrets(str(exc), settings.secret_values()),
        )
        return None
    finally:
        if owns_client:
            await http.aclose()
