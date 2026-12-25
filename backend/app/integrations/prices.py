"""What the AI providers charge, per model and date. The one place to update when a price changes.

Source: https://ai.google.dev/gemini-api/docs/pricing (standard paid tier, read 25 Dec 2026).
USD per million tokens (input, output; output includes thinking tokens), or USD per picture.
"""

from __future__ import annotations

from datetime import date, datetime

# model -> [(valid from, input, output)], oldest first.
TEXT_PRICES: dict[str, list[tuple[date, float, float]]] = {
    "gemini-3.5-flash-lite": [(date(2026, 1, 1), 0.30, 2.50)],
    "gemini-3.6-flash": [(date(2026, 1, 1), 0.75, 3.75), (date(2027, 1, 1), 1.50, 7.50)],
    "gemini-3.8-flash": [(date(2026, 1, 1), 0.75, 3.75), (date(2027, 1, 1), 1.50, 7.50)],
}
# Google answers requests for these with another model, at that model's price.
ROUTED = {
    "gemini-3.5-flash": "gemini-3.6-flash",
    "gemini-2.5-flash": "gemini-3.5-flash-lite",
}
# At about 1K resolution, which is what the app asks for.
IMAGE_PRICES: dict[str, float] = {
    "gemini-2.5-flash-image": 0.039,
    "gemini-3.1-flash-lite-image": 0.0336,
    "gemini-3.1-flash-image": 0.067,
}


def text_price(model: str | None, on: date | datetime | None = None) -> tuple[float, float] | None:
    """(input, output) USD per million tokens on that day; None for a model not in the table."""

    rows = TEXT_PRICES.get(ROUTED.get(model or "", model or ""))
    if not rows:
        return None
    day = on.date() if isinstance(on, datetime) else on or date.today()
    current = rows[0]
    for row in rows:
        if row[0] <= day:
            current = row
    return current[1], current[2]


def image_price(model: str | None, default: float = 0.0) -> float:
    return IMAGE_PRICES.get(model or "", default)
