import json

from app.integrations.llm import extract_json, maybe_llm
from app.textutil import contains_devanagari


def translate_lines(lines: list[str]) -> list[str]:
    """Turn scene lines into spoken Hindi. Lines already in Devanagari are kept."""
    if lines and all(contains_devanagari(line) for line in lines):
        return lines
    model = maybe_llm("translate")
    if model is None:
        raise RuntimeError("Hindi narration needs GEMINI_API_KEY or OPENAI_API_KEY")
    system = (
        "You write the spoken Hindi for a warm, clear, energetic YouTube Short narrator. "
        "Return only a JSON array of strings. Keep the same number of lines, in the same order. "
        "Use everyday Devanagari that is easy to say aloud. Do not add titles, notes, or English sentences."
    )
    try:
        result = model.complete(system, json.dumps(lines, ensure_ascii=False))
    finally:
        close = getattr(model, "close", None)
        if close:
            close()
    parsed = extract_json(result.text)
    if isinstance(parsed, dict):
        parsed = parsed.get("lines") or parsed.get("scenes")
    if not isinstance(parsed, list) or len(parsed) != len(lines):
        raise RuntimeError("Hindi translation did not match the scene count")
    spoken = [str(item).strip() for item in parsed]
    if not all(contains_devanagari(line) for line in spoken):
        raise RuntimeError("Hindi translation was not in Devanagari")
    return spoken
