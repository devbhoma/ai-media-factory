"""Correct the recorded cost of past Gemini calls that were logged at outdated rates.

Until 25 Dec 2026 every Gemini text call was logged at $0.10 in / $0.40 out per million tokens and every
picture at $0.02. Text rows store the token total and the cost, so the input/output split can be solved
exactly and priced again. Picture checks store no tokens: they get the smallest possible correction and are
marked as an estimate. Thinking tokens were never stored, so corrected text costs are still a lower limit.

Rows are marked `repriced`, so running it twice changes nothing.
"""

from __future__ import annotations

from sqlalchemy import select

from app.integrations.prices import image_price, text_price
from app.models import APIUsage

OLD_IN, OLD_OUT, OLD_IMAGE = 0.10, 0.40, 0.02
OLD_IMAGE_MODEL = "gemini-2.5-flash-image"
DEFAULT_MODEL = "gemini-3.5-flash-lite"


def split_tokens(total: float, cost: float) -> tuple[float, float]:
    """(input, output) tokens from a row's token total and its cost at the old rates."""

    output = (cost * 1_000_000 - OLD_IN * total) / (OLD_OUT - OLD_IN)
    output = min(max(output, 0.0), total)
    return total - output, output


def corrected(row: APIUsage) -> tuple[float, str] | None:
    """(new cost, how) for a row logged at the old rates; None when the row needs no correction."""

    detail = row.detail or {}
    cost = row.estimated_cost_usd or 0.0
    if cost <= 0 or detail.get("repriced") or detail.get("priced"):
        return None
    if row.operation == "image" and row.provider in ("illustrated", "gemini"):
        return cost / OLD_IMAGE * image_price(OLD_IMAGE_MODEL), "exact"
    if row.provider != "gemini" or row.operation == "hero_shot":
        return None
    prices = text_price(detail.get("model") or DEFAULT_MODEL, row.created_at)
    if prices is None:
        return None
    if row.operation == "picture_check":
        return cost * min(prices[0] / OLD_IN, prices[1] / OLD_OUT), "minimum"
    tokens_in, tokens_out = split_tokens(row.units or 0.0, cost)
    return (tokens_in * prices[0] + tokens_out * prices[1]) / 1_000_000, "exact"


def reprice(db, *, apply: bool = False) -> dict:
    before = after = 0.0
    groups: dict[str, dict] = {}
    rows = db.scalars(select(APIUsage).execution_options(all_workspaces=True)).all()
    for row in rows:
        result = corrected(row)
        if result is None:
            continue
        new, how = result
        old = row.estimated_cost_usd
        group = groups.setdefault(row.operation, {"rows": 0, "before": 0.0, "after": 0.0, "how": how})
        group["rows"] += 1
        group["before"] += old
        group["after"] += new
        before += old
        after += new
        if apply:
            row.estimated_cost_usd = round(new, 6)
            row.detail = {**(row.detail or {}), "repriced": how, "old_cost_usd": old}
    if apply:
        db.commit()
    return {"applied": apply, "before": before, "after": after, "groups": groups}
