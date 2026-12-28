"""Deterministic validator for analysis claims, citations, numbers, and causal phrasing.

Rejects:
- Missing or nonexistent ``citation_ids`` on any interpretation claim.
- Overconfident / unverified causal or advisory wording ("caused by", "proves",
  "guaranteed", "buy now", "sell now", "will rise", "definitely", etc.).
- Numeric claims that cannot be traced (within tolerance) to cited evidence items.
- URLs that are not present in cited evidence metadata.
"""

from __future__ import annotations

import re

from app.models import (
    InterpretationItem,
    ObservationItem,
    ValidationReport,
)

# Phrases that imply unverified causation, certainty, or investment advice.
DISALLOWED_PHRASES: tuple[tuple[str, str], ...] = (
    (r"\bcaused\s+by\b", "Overstated causal claim ('caused by'); use 'coincided with' or 'may have contributed'."),
    (r"\bdirectly\s+caused\b", "Overstated causal claim ('directly caused')."),
    (r"\bsolely\s+due\s+to\b", "Overstated causal claim ('solely due to')."),
    (r"\bproves?\s+that\b", "Overstated certainty ('proves that')."),
    (r"\bguarantee[ds]?\b", "Certainty/promissory phrasing ('guarantee')."),
    (r"\bdefinitely\b", "Overstated certainty ('definitely')."),
    (r"\bundoubtedly\b", "Overstated certainty ('undoubtedly')."),
    (r"\bcertainly\b", "Overstated certainty ('certainly')."),
    (r"\bwill\s+(rise|fall|surge|drop|rally|crash)\b", "Speculative future price prediction."),
    (r"\b(buy|sell)\s+(now|immediately|recommendation)\b", "Disallowed investment advice language."),
    (r"\bstrong\s+(buy|sell)\b", "Disallowed investment recommendation phrasing."),
    (r"\bprice\s+target\b", "Disallowed price-target recommendation."),
    (r"\bguaranteed\s+return\b", "Disallowed return guarantee."),
)

NUMBER_PATTERN = re.compile(r"(?<![A-Za-z0-9_-])[-+]?\d+(?:,\d{3})*(?:\.\d+)?(?![A-Za-z0-9_-])")
URL_PATTERN = re.compile(r"https?://[^\s)\]>]+", re.IGNORECASE)


def _extract_numbers(text: str) -> list[float]:
    values: list[float] = []
    for match in NUMBER_PATTERN.finditer(text):
        raw = match.group(0).replace(",", "")
        # Ignore standalone small integers that commonly refer to counts/days/years
        try:
            num = float(raw)
        except ValueError:
            continue
        # Skip 4-digit calendar years (1990..2099)
        if 1990 <= num <= 2099 and "." not in raw:
            continue
        values.append(num)
    return values


def _numbers_match(claim_num: float, evidence_nums: list[float]) -> bool:
    for ev in evidence_nums:
        if abs(claim_num - ev) <= max(0.06, abs(ev) * 0.015):
            return True
        if abs(abs(claim_num) - abs(ev)) <= max(0.06, abs(ev) * 0.015):
            return True
    return False


def validate_interpretations(
    observations: list[ObservationItem],
    interpretations: list[InterpretationItem],
    *,
    mode: str = "deterministic_verified",
    check_numeric_grounding: bool = True,
) -> ValidationReport:
    """Validate every interpretation against supplied verified observations."""
    obs_by_id = {obs.id: obs for obs in observations}
    rejected: list[dict[str, str]] = []
    notes: list[str] = []

    for item in interpretations:
        text = f"{item.headline} {item.explanation}".strip()

        # 1. Must cite at least one observation ID
        if not item.citation_ids:
            rejected.append(
                {
                    "claim_id": item.id,
                    "reason": "Missing citation_ids: every interpretation must reference verified evidence.",
                }
            )
            continue

        # 2. All cited IDs must exist in the evidence ledger
        unknown = [cid for cid in item.citation_ids if cid not in obs_by_id]
        if unknown:
            rejected.append(
                {
                    "claim_id": item.id,
                    "reason": f"References unknown citation ID(s): {', '.join(unknown)}.",
                }
            )
            continue

        # 3. Reject overstated causal, certainty, or advisory phrases
        phrase_failed = False
        for pattern, reason in DISALLOWED_PHRASES:
            if re.search(pattern, text, flags=re.IGNORECASE):
                rejected.append({"claim_id": item.id, "reason": reason})
                phrase_failed = True
                break
        if phrase_failed:
            continue

        cited_obs = [obs_by_id[cid] for cid in item.citation_ids]

        # 4. Reject fabricated URLs not present in cited evidence
        cited_urls = {obs.source_url.lower() for obs in cited_obs if obs.source_url}
        for url in URL_PATTERN.findall(text):
            if url.lower().rstrip(".,;") not in cited_urls:
                rejected.append(
                    {
                        "claim_id": item.id,
                        "reason": f"Contains unverified URL not present in cited evidence: {url}",
                    }
                )
                phrase_failed = True
                break
        if phrase_failed:
            continue

        # 5. Numeric grounding check: every numeric value in interpretation must
        #    appear in (or match within rounding tolerance) the cited observations.
        if check_numeric_grounding:
            ev_numbers: list[float] = []
            for obs in cited_obs:
                ev_numbers.extend(_extract_numbers(f"{obs.label} {obs.statement}"))
                if obs.value is not None:
                    ev_numbers.append(obs.value)
            for num in _extract_numbers(text):
                # Allow small structural integers (e.g. "2 sessions", "1 event")
                if abs(num) <= 5 and float(int(num)) == num and f"{num}%" not in text:
                    continue
                if not _numbers_match(num, ev_numbers):
                    rejected.append(
                        {
                            "claim_id": item.id,
                            "reason": (
                                f"Ungrounded numeric value ({num}) does not match "
                                f"cited evidence ({', '.join(item.citation_ids)})."
                            ),
                        }
                    )
                    break

    passed = len(rejected) == 0
    if passed:
        notes.append(
            f"All {len(interpretations)} interpretation claim(s) passed citation, causal-language, URL, and numeric checks."
        )
    else:
        notes.append(
            f"{len(rejected)} of {len(interpretations)} interpretation claim(s) failed validation."
        )

    return ValidationReport(
        passed=passed,
        checked_claims=len(interpretations),
        rejected_claims=rejected,
        fallback_triggered=False,
        mode=mode,  # type: ignore[arg-type]
        notes=notes,
    )
