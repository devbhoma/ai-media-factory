"""Picture check: a vision model looks at a frame and says whether it shows what the script asks for.

The clip checks before this one test timing, blank frames and motion. This one tests meaning: are the
scene's characters there, is it the right place, is there stray text or a franchise look-alike.
One frame per scene (from the establishing shot, where everyone is in view), a cheap Gemini model.

Used two ways:
- storybook scenes: a failing painted place is repainted with a new seed and the scene drawn again
  (VISION_QC_MAX_REPAINTS times at most);
- every format: the result is stored on the scene report and in the episode QC report, so quality can
  be measured over time. A picture check never fails a render because the vision model is unavailable.
"""

from __future__ import annotations

import io
import logging
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from app.integrations.llm import GeminiLLM, LLMError, extract_json, llm_cost

logger = logging.getLogger(__name__)

SYSTEM = (
    "You check single frames of a children's cartoon against its script. Be strict about what is actually drawn, "
    "not about style. Reply with JSON only."
)


@dataclass
class PictureCheck:
    score: int = 0
    passed: bool = False
    visible: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    place_matches: bool = True
    stray_text: bool = False
    franchise_lookalike: bool = False
    problems: list[str] = field(default_factory=list)
    cost_usd: float = 0.0
    skipped: str = ""

    def as_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items()}


def checker(settings) -> GeminiLLM | None:
    if not settings.vision_qc_enabled or not settings.gemini_api_key:
        return None
    return GeminiLLM(api_key=settings.gemini_api_key, model=settings.vision_qc_model or settings.gemini_model)


def frame_jpeg(ffmpeg: str, clip: Path, at_s: float, *, width: int = 540) -> bytes | None:
    try:
        out = subprocess.run(
            [ffmpeg, "-loglevel", "error", "-ss", f"{max(0.0, at_s):.2f}", "-i", str(clip), "-frames:v", "1",
             "-vf", f"scale={width}:-2", "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"],
            capture_output=True, timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout or None


def image_jpeg(image: Image.Image, *, width: int = 540) -> bytes:
    img = image.convert("RGB")
    if img.width > width:
        img = img.resize((width, max(1, round(img.height * width / img.width))))
    buffer = io.BytesIO()
    img.save(buffer, format="JPEG", quality=85)
    return buffer.getvalue()


def expectation(scene, cast: dict, bg_spec) -> dict:
    characters = []
    for actor in scene.actors:
        spec = cast.get(actor.character_id)
        if spec is None:
            continue
        from app.modules.video_rendering.cinematic import strip_style

        # The look only: the writer's drawing-style words are not what the video uses, and would be marked down.
        look = strip_style(spec.appearance_prompt or "") or f"{spec.rig_type.replace('_', ' ')}"
        characters.append({"name": spec.name, "look": look[:160]})
    place = ""
    if bg_spec is not None:
        place = (bg_spec.description or bg_spec.theme.replace("_", " "))[:200]
    return {
        "characters": characters,
        "place": place or (scene.setting_description or "")[:200],
        "action": (scene.action_description or scene.narration or "")[:240],
        "objects": [p.label or p.kind.replace("_", " ") for p in scene.props][:6],
    }


def build_prompt(expected: dict) -> str:
    people = "; ".join(f"{c['name']}: {c['look']}" for c in expected["characters"]) or "none required"
    objects = ", ".join(expected["objects"]) or "none required"
    return (
        f"Expected characters: {people}.\n"
        f"Expected place: {expected['place'] or 'any'}.\n"
        f"What happens: {expected['action'] or 'n/a'}.\n"
        f"Expected objects: {objects}.\n\n"
        "Look at the frame and return:\n"
        '{"visible_characters": [names of expected characters you can see, matched by their look],\n'
        ' "place_matches": true/false,\n'
        ' "stray_text": true if letters, words, signs, captions or logos are drawn in the picture,\n'
        ' "franchise_lookalike": true if a character looks like a well-known character from a film, game or show,\n'
        ' "problems": [up to 3 short problems, e.g. "car floating in the air", "character cut in half"],\n'
        ' "score": 0-100 for how well the frame shows the expected scene}'
    )


def check_frame(llm, jpeg: bytes, expected: dict, *, min_score: int) -> PictureCheck:
    spent = 0.0
    for attempt in range(2):  # a garbled reply (bad JSON) gets one more try; quota or network errors do not
        try:
            result = llm.complete(SYSTEM, build_prompt(expected), images=[jpeg], temperature=0.1)
        except LLMError as exc:
            logger.warning("Picture check unavailable: %s", exc)
            return PictureCheck(passed=True, skipped=f"vision model unavailable: {str(exc)[:120]}", cost_usd=spent)
        try:
            data = extract_json(result.text)
            break
        except ValueError as exc:
            spent += llm_cost(result.input_tokens, result.output_tokens, "gemini", llm.model)
            if attempt:
                logger.warning("Picture check reply unreadable: %s", exc)
                return PictureCheck(passed=True, skipped=f"vision model reply unreadable: {str(exc)[:120]}", cost_usd=spent)
    if not isinstance(data, dict):
        return PictureCheck(passed=True, skipped="vision model reply was not an object")
    names = [c["name"] for c in expected["characters"]]
    seen = {str(n).strip().casefold() for n in data.get("visible_characters") or []}
    visible = [n for n in names if n.casefold() in seen]
    missing = [n for n in names if n.casefold() not in seen]
    try:
        score = max(0, min(100, int(float(data.get("score", 0)))))
    except (TypeError, ValueError):
        score = 0
    check = PictureCheck(
        score=score, visible=visible, missing=missing,
        place_matches=bool(data.get("place_matches", True)),
        stray_text=bool(data.get("stray_text", False)),
        franchise_lookalike=bool(data.get("franchise_lookalike", False)),
        problems=[str(p)[:120] for p in (data.get("problems") or [])][:3],
        cost_usd=spent + llm_cost(result.input_tokens, result.output_tokens, "gemini", llm.model),
    )
    check.passed = score >= min_score and not check.stray_text and not check.franchise_lookalike
    return check


def summarise(checks: list[dict]) -> dict:
    done = [c for c in checks if not c.get("skipped")]
    return {
        "checked": len(done),
        "passed": sum(1 for c in done if c.get("passed")),
        "average_score": round(sum(c.get("score", 0) for c in done) / len(done), 1) if done else None,
        "repainted": sum(int(c.get("repaints", 0)) for c in checks),
        "skipped": len(checks) - len(done),
    }


LOCAL_SYSTEM = "You check illustrations for drawing mistakes. Report only what is really visible."
LOCAL_MAX_ROUNDS = 2  # redraws of one shot; they cost time, not money


def local_checker(settings):
    """The checker on this Mac when the channel routes "picture.check" to it, else None (the cloud checks)."""

    from app.core.tenant import ai_routes
    from app.integrations.ai_tasks import LOCAL_FIRST, LOCAL_ONLY

    if not settings.vision_qc_enabled or not settings.local_llm_enabled \
            or ai_routes().get("picture.check") not in {LOCAL_FIRST, LOCAL_ONLY}:
        return None
    from app.integrations.ollama import OllamaLLM

    return OllamaLLM()


def check_shot_locally(llm, jpeg: bytes, characters: list[dict], place: str) -> PictureCheck:
    """One drawn shot, judged by a small model: it answers narrow questions well (who is there, is anyone there
    twice, is a body broken) and overall scores badly, so the score is worked out here."""

    who = "; ".join(f"{c['name']}: {c['look'][:140]}" for c in characters) or "nobody"
    prompt = (
        f"This picture should show exactly these characters, once each: {who}.\n"
        f"The place: {place[:200] or 'any'}.\nCount carefully, then return one JSON object:\n"
        '{"people": [short description of every person, head or face you can see, one entry each],\n'
        ' "same_character_twice": true/false,\n'
        ' "missing_or_changed": [names of characters that are absent or look like someone else],\n'
        ' "broken_body": true if a head has no body, two bodies are merged, or limbs are extra,\n'
        ' "wrong_things": [things that clearly cannot be in this place or its time, such as neon signs in an ancient village],\n'
        ' "stray_text": true if letters or words are drawn in the picture,\n'
        ' "other_mistake": "one short sentence, or empty"}'
    )
    try:
        data = extract_json(llm.complete(LOCAL_SYSTEM, prompt, images=[jpeg], temperature=0.0).text)
    except (LLMError, ValueError) as exc:
        logger.warning("Local picture check unavailable: %s", exc)
        return PictureCheck(passed=True, skipped=f"local check unavailable: {str(exc)[:120]}")
    if not isinstance(data, dict):
        return PictureCheck(passed=True, skipped="local check reply was not an object")

    def items(key: str) -> list[str]:
        value = data.get(key)
        return [str(v)[:120] for v in value if str(v).strip().lower() not in {"", "none"}] if isinstance(value, list) else []

    names = [c["name"] for c in characters]
    missing = [n for n in names if any(n.casefold() in m.casefold() for m in items("missing_or_changed"))]
    problems, score = [], 100
    for bad, points, text in (
        (data.get("same_character_twice") is True, 45, "the same character is there twice"),
        (bool(missing), 45, "missing or changed: " + ", ".join(missing)),
        (data.get("broken_body") is True, 45, "a broken body"),
        (bool(items("wrong_things")), 45, "does not belong here: " + ", ".join(items("wrong_things")[:3])),
        (data.get("stray_text") is True, 35, "letters in the picture"),
        # Beside several people a passer-by is no harm; a picture of one person must have one.
        (len(items("people")) > len(names) > 0, 45 if len(names) == 1 else 20, "more people than asked for"),
    ):
        if bad:
            score -= points
            problems.append(text[:120])
    score = max(0, score)
    return PictureCheck(score=score, passed=score >= 70, visible=[n for n in names if n not in missing], missing=missing,
                        place_matches=not items("wrong_things"), stray_text=data.get("stray_text") is True, problems=problems[:3])
