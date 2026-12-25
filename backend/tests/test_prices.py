from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

from app.integrations.llm import GeminiLLM, llm_cost
from app.integrations.prices import image_price, text_price
from app.modules.costs.reprice import corrected, split_tokens


def _row(**kw):
    base = dict(provider="gemini", operation="script", units=0.0, estimated_cost_usd=0.0, detail={},
                created_at=datetime(2026, 12, 20, tzinfo=timezone.utc))
    return SimpleNamespace(**{**base, **kw})


def test_prices_follow_the_date_and_the_model_google_routes_to():
    assert text_price("gemini-3.5-flash", date(2026, 12, 31)) == (0.75, 3.75)
    assert text_price("gemini-3.5-flash", date(2027, 1, 1)) == (1.50, 7.50)
    assert text_price("gemini-3.5-flash-lite", date(2027, 1, 1)) == (0.30, 2.50)
    assert text_price("someone-elses-model") is None


def test_llm_cost_uses_the_price_table_for_gemini():
    assert llm_cost(1_000_000, 1_000_000, "gemini", "gemini-3.5-flash-lite") == pytest.approx(2.80)


def test_llm_cost_without_a_model_uses_the_default_model():
    assert llm_cost(1_000_000, 0, "gemini") == pytest.approx(0.30)


def test_thinking_tokens_are_billed_as_output():
    class Client:
        def post(self, *args, **kwargs):
            return SimpleNamespace(status_code=200, headers={}, text="", json=lambda: {
                "candidates": [{"content": {"parts": [{"text": "ok"}]}}],
                "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5, "thoughtsTokenCount": 40}})

    result = GeminiLLM("k", "gemini-3.5-flash-lite", client=Client()).complete("s", "u")
    assert (result.input_tokens, result.output_tokens) == (10, 45)


def test_old_text_rows_split_back_into_input_and_output():
    old_cost = (8000 * 0.10 + 2000 * 0.40) / 1e6
    assert split_tokens(10_000, old_cost) == pytest.approx((8000, 2000))
    new, how = corrected(_row(units=10_000, estimated_cost_usd=old_cost, detail={"model": "gemini-3.5-flash-lite"}))
    assert how == "exact" and new == pytest.approx((8000 * 0.30 + 2000 * 2.50) / 1e6)


def test_old_pictures_and_checks():
    new, _ = corrected(_row(provider="illustrated", operation="image", estimated_cost_usd=0.06))
    assert new == pytest.approx(3 * image_price("gemini-2.5-flash-image"))
    new, how = corrected(_row(operation="picture_check", estimated_cost_usd=0.001))
    assert how == "minimum" and new == pytest.approx(0.003)


def test_rows_already_right_are_left_alone():
    assert corrected(_row(units=10, estimated_cost_usd=1.0, detail={"repriced": "exact"})) is None
    assert corrected(_row(units=10, estimated_cost_usd=1.0, detail={"priced": 2})) is None
    assert corrected(_row(provider="openai", units=10, estimated_cost_usd=1.0)) is None
    assert corrected(_row(estimated_cost_usd=0.0)) is None
