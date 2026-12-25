"""Second-opinion check of a script's fact claims, so only doubtful claims need a human.

The result is stored on the script payload as `fact_review`:
    {"status": "verified" | "needs_review" | "not_needed", "mode": ..., "claims": [{claim, verdict, note}], "checked_at"}
The release step publishes automatically only when the status is not "needs_review".
"""

import json
import logging

from app.core.time import iso, utcnow
from app.integrations.llm import LLMError, extract_json, llm_cost, maybe_llm
from app.models import Script
from app.modules.costs.service import record_usage

logger = logging.getLogger(__name__)

FACT_SYSTEM = (
    "You check facts for a short educational video. For each claim decide: "
    "'established' (textbook or widely documented, safe to state), 'disputed' (contested, outdated, or often misquoted), "
    "or 'unknown' (you cannot be confident). Be strict: popular myths and exaggerated numbers are 'disputed'. "
    "Return a JSON array only: [{\"claim\": str, \"verdict\": \"established|disputed|unknown\", \"note\": str (short reason or correction)}]."
)


def review_facts(db, script: Script, mode: str, *, llm="auto") -> dict:
    claims = [str(item) for item in (script.payload or {}).get("fact_claims") or [] if str(item).strip()]
    now = iso(utcnow())
    if not claims:
        return {"status": "not_needed", "mode": mode, "claims": [], "checked_at": now}
    if mode == "off":
        return {"status": "verified", "mode": mode, "claims": [{"claim": c, "verdict": "trusted", "note": ""} for c in claims], "checked_at": now}
    if mode == "review":
        return {"status": "needs_review", "mode": mode, "claims": [{"claim": c, "verdict": "unchecked", "note": ""} for c in claims], "checked_at": now}

    model = maybe_llm("fact_check") if llm == "auto" else llm
    if model is None:
        return {"status": "needs_review", "mode": mode, "claims": [{"claim": c, "verdict": "unchecked", "note": "No writing model configured"} for c in claims], "checked_at": now}
    try:
        result = model.complete(FACT_SYSTEM, json.dumps({"title": script.title, "claims": claims}, ensure_ascii=False))
    except LLMError as exc:
        logger.warning("Fact check failed for script %s: %s", script.id, exc)
        return {"status": "needs_review", "mode": mode, "claims": [{"claim": c, "verdict": "unchecked", "note": "Fact check unavailable"} for c in claims], "checked_at": now}
    finally:
        close = getattr(model, "close", None)
        if close:
            close()
    record_usage(
        db, channel_id=script.channel_id, provider=getattr(result, "provider", "llm"), operation="fact_check",
        units=result.input_tokens + result.output_tokens, estimated_cost_usd=llm_cost(result.input_tokens, result.output_tokens, getattr(result, "provider", None), result.model),
        detail={"script_id": str(script.id), "model": result.model},
    )
    verdicts = _parse(result.text, claims)
    ok = all(item["verdict"] == "established" for item in verdicts)
    return {"status": "verified" if ok else "needs_review", "mode": mode, "claims": verdicts, "checked_at": now}


def _parse(text: str, claims: list[str]) -> list[dict]:
    try:
        parsed = extract_json(text)
    except Exception:
        parsed = None
    rows = parsed if isinstance(parsed, list) else []
    out = []
    for index, claim in enumerate(claims):
        row = rows[index] if index < len(rows) and isinstance(rows[index], dict) else {}
        verdict = str(row.get("verdict") or "unknown").strip().lower()
        if verdict not in {"established", "disputed", "unknown"}:
            verdict = "unknown"
        out.append({"claim": claim, "verdict": verdict, "note": str(row.get("note") or "")[:300]})
    return out
