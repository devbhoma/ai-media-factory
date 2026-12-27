"""Step one of a script: the words.

One giant prompt used to write the Hindi lines and, at the same time, fill in colour codes, stage
positions, props and camera data. The language suffered ("कैनopy" in a title). Now a writer step,
on the stronger story model, writes only what is heard and seen in plain words. A director step then
turns exactly those lines into scene data; it may not change a word (merge_written enforces it).
"""

from __future__ import annotations

import json
import logging

from app.core.errors import AppError
from app.integrations.llm import LLMError, extract_json, llm_cost
from app.modules.costs.service import record_usage
from app.modules.video_types.vocabulary import drawable_vocabulary, vocabulary_rule
from app.textutil import foreign_words

logger = logging.getLogger(__name__)

WRITER_SYSTEM = (
    "You are the writer of one original YouTube Short. Write only what viewers hear and, in plain words, what they "
    "see. Return one JSON object: {title, hook, description, tags (5-10), cta, thumbnail_concept, fact_claims "
    "(empty list for fiction), characters: [{name, role, voice: {gender (female|male|neutral), age (child|young|adult|elder)}}], "
    "scenes: [{story_beat (intro|inciting|rising|climax|resolution), place, action, duration_seconds, "
    "lines: [{speaker, text, emotion, intensity (0-1), pace (slow|normal|fast)}]}]}. "
    "Rules: 6 to 9 scenes, 28 to 48 seconds in total unless the brief gives another range (never above 58). "
    "The first line of the first scene is the hook and must make a viewer stay within 2 seconds. speaker is a "
    "character's exact name or 'narrator'; when a character speaks, the text is only their words. Use real dialogue "
    "where characters meet. action says what happens on screen in one short sentence. "
    "LANGUAGE: write title, hook and every line in the requested language only. For Hindi use everyday spoken "
    "Devanagari a child understands; write English loanwords in Devanagari (टैबलेट, not tablet; कैनोपी, not canopy); "
    "write numbers as words; never mix Latin letters into Hindi. For English use plain spoken English. "
    "Punctuate every line naturally (commas, ?, !, and । or full stops): the narrator uses punctuation for pauses "
    "and tone, so a question must end with ?. "
    "COMIC TIMING (comedy and dialogue stories): the punchline is the last line of the climax scene, short and "
    "said by a different character from the set-up line before it; a comeback that lands flat gets emotion "
    "deadpan or sarcastic; a line that trails off before a reveal ends with ...; keep set-up lines short and let "
    "the reaction be a few words (\"क्या?!\", \"ओह नो...\"), never an explanation of the joke. "
    "Follow the story brief exactly: its title idea, hook, cast, setting, beats, conflict, climax and ending. "
    "Never use existing franchises, brands, games or celebrities. When made_for_kids is true, keep it gentle and positive. "
    "When drawable is given, follow drawable_rule for place and action. When opening_rule is given, it comes from "
    "this channel's real viewer data: follow it for the first scenes."
)

# With good Shorts of the same show at hand (see review.good_shorts).
EXAMPLES_RULE = (
    " GOOD EXAMPLES: good_examples are Shorts of this same show that worked. Learn how they are built, never reuse their "
    "plot, props or jokes: 10 to 14 lines of 3 to 10 words, each an answer to the line before it, at least three speakers, "
    "the surprise only near the end. No line announces what will happen, describes what is seen, or says that something is "
    "funny, strong or dangerous."
)
# Nobody chose the story of a video made by the schedule. Small models write flat endings and then copy them faithfully,
# so the writer gets only the idea and finds the joke itself.
FREE_RULE = (
    " FREE PLOT: the brief gives only the idea, the cast and the place; you invent what happens. Start your JSON object "
    "with two more fields. plans: three clearly different plans for this idea, each {want: the small everyday thing "
    "somebody wants, mistake: the one rule, plan or misunderstanding that is taken much too seriously, backfires: how it "
    "turns against the one who started it, last_line: a short Hindi answer nobody expects, said by the character who "
    "seemed to lose or to understand nothing}; the three last lines must be different jokes. best: the number of the plan "
    "whose last_line is funniest. Then write the scenes from that plan, with that last_line as the very last line."
)
IDEA_FIELDS = ("title", "summary", "characters", "setting", "content_nature", "estimated_duration_s", "rewrite")

# "narrator" is asked for in English, but smaller models translate it.
_NARRATOR_NAMES = {"", "narrator", "नरेटर", "नैरेटर", "कथावाचक", "सूत्रधार", "वाचक"}


def _speaker(name) -> str:
    name = str(name or "").strip()
    return "narrator" if name.lower() in _NARRATOR_NAMES else name[:40]


# A model on this Mac writes correct Hindi but thin stories: the key event happens on screen and nobody says it
# ("a miracle happened!"). Its calls are free, so its first draft is always edited once.
POLISH_SYSTEM = (
    "You are the script editor of a Hindi YouTube Short. You get the story brief and a first draft. Return one JSON "
    "object: {\"weak\": [each line number that is vague, filler or a one-word cry, and each event of the brief that no "
    "line tells], \"title\", \"hook\", \"scenes\": [...]}. Fill in weak first, then rewrite the scenes so that nothing in "
    "it remains; returning the draft unchanged is a failure. Read the lines as someone who only listens: every important event of the brief must be "
    "said in concrete words (who does what, with what), never vague words like 'a miracle happened' or 'something "
    "strange'. Each line must follow from the one before it. Give every named character lines only they would say. "
    "Replace filler lines with story. For comedy, the last line is one short, surprising comeback that uses something "
    "set up earlier. For devotional stories keep the known events exactly, speak of the deities respectfully, and end "
    "with one clear lesson. Keep the scene count, total length, language, speakers' exact names ('narrator' stays "
    "'narrator') and every field. Natural spoken Hindi, correct gender and verb forms, no Latin letters."
)

REPAIR_SYSTEM = (
    "You fix the language of a YouTube Short script. Return the same JSON object with the same structure, the same "
    "scenes and the same meaning, but rewrite the listed words so that every title, hook and line is in the requested "
    "language only. For Hindi, write each listed English or mixed word in Devanagari as it is spoken (canopy -> "
    "कैनोपी, tablet -> टैबलेट) or use a simple Hindi word."
)


def _usage(db, channel_id, result, operation: str, topic_id) -> None:
    record_usage(
        db, channel_id=channel_id, provider=getattr(result, "provider", "openai"), operation=operation,
        units=result.input_tokens + result.output_tokens,
        estimated_cost_usd=llm_cost(result.input_tokens, result.output_tokens, getattr(result, "provider", None), result.model),
        detail={"model": result.model, "topic_id": str(topic_id)},
    )


def spoken_texts(written: dict) -> list[str]:
    texts = [str(written.get("title") or ""), str(written.get("hook") or "")]
    for scene in written.get("scenes") or []:
        texts += [str(line.get("text") or "") for line in scene.get("lines") or [] if isinstance(line, dict)]
    return texts


def language_problems(written: dict, language: str) -> list[str]:
    return foreign_words("\n".join(spoken_texts(written)), language)


def _validate_written(written) -> dict:
    if isinstance(written, list) and written:
        written = written[0]
    if not isinstance(written, dict):
        raise ValueError("Expected a script object")
    scenes = [s for s in written.get("scenes") or [] if isinstance(s, dict)]
    clean = []
    for scene in scenes:
        if not scene.get("lines") and str(scene.get("narration") or "").strip():
            # A reply with plain narration instead of lines: one narrator line, same words.
            scene["lines"] = [{"speaker": "narrator", "text": scene["narration"]}]
        lines = [
            {"speaker": _speaker(line.get("speaker")), "text": " ".join(str(line.get("text") or "").split())[:400],
             "emotion": str(line.get("emotion") or "")[:30], "intensity": line.get("intensity", 0.5), "pace": line.get("pace") or ""}
            for line in scene.get("lines") or [] if isinstance(line, dict) and str(line.get("text") or "").strip()
        ]
        if lines:
            clean.append({**scene, "lines": lines[:12]})
    if len(clean) < 4:
        raise ValueError("Write at least 4 scenes, each with spoken lines")
    written["scenes"] = clean[:12]
    if not str(written.get("title") or "").strip():
        raise ValueError("The writer returned no title")
    written["hook"] = str(written.get("hook") or clean[0]["lines"][0]["text"])
    return written


def _with_examples(system: str, context: dict) -> str:
    if not context.get("good_examples"):
        return system
    return system + EXAMPLES_RULE + (FREE_RULE if context.get("free_plot") and system is WRITER_SYSTEM else "")


def _polish(db, channel_id, topic, writer, context: dict, draft: dict) -> dict:
    """One editing pass over a local model's draft; the draft is kept when the edit is unusable."""

    try:
        result = writer.complete(_with_examples(POLISH_SYSTEM, context), json.dumps(
            {"story_brief": context.get("story") or context.get("topic"), "language": context.get("language"),
             **({"good_examples": context["good_examples"]} if context.get("good_examples") else {}),
             "draft": draft}, ensure_ascii=False), temperature=0.5)
        _usage(db, channel_id, result, "script.polish", topic.id)
        reply = extract_json(result.text)
        edited = _validate_written({**draft, **(reply.get("draft") or reply)})
    except (LLMError, ValueError, TypeError, AttributeError) as exc:
        logger.warning("Script edit skipped: %s", exc)
        return draft
    for scene in edited["scenes"]:
        if scene.get("story_beat") not in {"intro", "inciting", "rising", "climax", "resolution"}:
            scene.pop("story_beat", None)  # the director step fills it in
    return edited if abs(len(edited["scenes"]) - len(draft["scenes"])) <= 2 else draft


def _respell(db, channel_id, topic, writer, written: dict, words: list[str]) -> dict:
    """A smaller question than rewriting the whole script: only how each leftover English word is spelled in Hindi."""

    try:
        result = writer.complete(
            "You write English words in Devanagari exactly as Hindi speakers say them (canopy -> कैनोपी). "
            "Return one JSON object: each given text as a key, its Devanagari spelling as the value.",
            json.dumps(words, ensure_ascii=False), temperature=0.1)
        _usage(db, channel_id, result, "script.language_fix", topic.id)
        spelled = extract_json(result.text)
    except (LLMError, ValueError, TypeError) as exc:
        logger.warning("Spelling fix failed: %s", exc)
        return written
    fixes = {str(k): str(v).strip() for k, v in spelled.items() if str(v).strip() and not foreign_words(str(v), "hi")} \
        if isinstance(spelled, dict) else {}

    def fix(text: str) -> str:
        for word in sorted(fixes, key=len, reverse=True):
            text = text.replace(word, fixes[word])
        return text

    out = {**written, "title": fix(str(written.get("title") or "")), "hook": fix(str(written.get("hook") or ""))}
    out["scenes"] = [{**scene, "lines": [{**line, "text": fix(line["text"])} for line in scene["lines"]]} for scene in written["scenes"]]
    return out


def write_lines(db, channel_id, topic, writer, context: dict, *, language: str, video_type: str, report) -> dict:
    """The written script (title, lines, plain-word actions), in the right language, or AppError."""

    rule = vocabulary_rule(video_type)
    if context.get("free_plot") and context.get("story"):
        context = {**context, "story": {key: value for key, value in context["story"].items() if key in IDEA_FIELDS}}
    user = json.dumps({**context, "drawable": drawable_vocabulary(video_type) if rule else None, "drawable_rule": rule},
                      ensure_ascii=False)
    written = None
    last_error = ""
    for attempt in range(2):
        report("writing" if attempt == 0 else "revising")
        prompt = user if attempt == 0 else user + f"\n\nThe previous reply failed: {last_error}. Return corrected JSON."
        try:
            result = writer.complete(_with_examples(WRITER_SYSTEM, context), prompt)
        except LLMError as exc:
            raise AppError(exc.message, 503) from exc
        _usage(db, channel_id, result, "script.write", topic.id)
        try:
            written = _validate_written(extract_json(result.text))
            break
        except (ValueError, TypeError) as exc:
            last_error = str(exc) or "unreadable JSON"
            written = None
    if written is None:
        raise AppError(f"Script writing failed: {last_error}")
    if result.provider == "ollama":
        report("revising")
        written = _polish(db, channel_id, topic, writer, context, written)

    problems = language_problems(written, language)
    if problems:
        report("revising")
        logger.info("Repairing %d wrong-script words: %s", len(problems), ", ".join(problems[:10]))
        try:
            result = writer.complete(REPAIR_SYSTEM, json.dumps(
                {"language": "Hindi (Devanagari)" if language == "hi" else "English", "words_to_fix": problems,
                 "script": written}, ensure_ascii=False))
            _usage(db, channel_id, result, "script.language_fix", topic.id)
            repaired = _validate_written(extract_json(result.text))
            if len(repaired["scenes"]) == len(written["scenes"]):
                written = repaired
        except (LLMError, ValueError, TypeError) as exc:
            logger.warning("Language repair failed: %s", exc)
        problems = language_problems(written, language)
        if problems and language == "hi":
            written = _respell(db, channel_id, topic, writer, written, problems)
            problems = language_problems(written, language)
        if problems:
            raise AppError(
                "The script mixes in words from another script, which the narrator would read badly: "
                + ", ".join(problems[:8]) + ". Try again, or edit the lines.", 422,
            )
    for note in ("plans", "best"):  # the writer's own notes; the scenes are made from the lines
        written.pop(note, None)
    return written


DIRECTOR_RULE = (
    "WRITTEN SCRIPT: written_script holds the final words. Produce exactly len(written_script.scenes) scenes in the "
    "same order, as the list \"scenes\" at the top level of your JSON object (never repeat "
    "written_script). For scene i, narration is written_script.scenes[i].lines joined with spaces, and lines are those "
    "same lines (speaker as the matching character id, or narrator). Never change, add or drop a spoken word. Use "
    "the written title, hook, description and tags. Your job is the characters' design, environments, actors, "
    "props, camera, transitions and sound: every field the schema asks for beyond the words, matching each scene's place and action."
)


def merge_written(payload: dict, written: dict) -> dict:
    """Put the writer's exact words into the director's scenes. ValueError when the scenes don't line up."""

    nested = payload.pop("written_script", None)  # smaller models fill in the scenes where they found them
    scenes = payload.get("scenes") or payload.get("beats") or (nested.get("scenes") if isinstance(nested, dict) else None) or []
    wanted = written["scenes"]
    if len(scenes) != len(wanted):
        raise ValueError(f"Return exactly {len(wanted)} scenes, one per written scene (got {len(scenes)})")
    ids = {}
    for character in payload.get("characters") or []:
        if isinstance(character, dict) and character.get("name"):
            ids[str(character["name"]).strip().lower()] = str(character.get("id") or character["name"])
    for scene, source in zip(scenes, wanted):
        lines = []
        for line in source["lines"]:
            speaker = line["speaker"].strip()
            key = speaker.lower()
            lines.append({**line, "speaker": "narrator" if key in _NARRATOR_NAMES else ids.get(key, speaker)})
        scene["lines"] = lines
        scene["narration"] = " ".join(line["text"] for line in lines)
        try:
            scene["duration_seconds"] = float(source.get("duration_seconds") or scene.get("duration_seconds") or 5)
        except (TypeError, ValueError):
            pass
        if source.get("story_beat"):
            scene["story_beat"] = source["story_beat"]
        if source.get("action") and not scene.get("action_description"):
            scene["action_description"] = str(source["action"])[:300]
    payload["scenes"] = scenes
    # The writer's words win, unless a field is too short for the schema (then the director's version stays).
    for key, minimum in (("title", 8), ("hook", 1), ("description", 20), ("cta", 8), ("thumbnail_concept", 8)):
        value = str(written.get(key) or "").strip()
        if len(value) >= minimum:
            payload[key] = value
    for key in ("tags", "fact_claims"):
        if isinstance(written.get(key), list) and (written[key] or key == "fact_claims"):
            payload[key] = written[key]
    payload["narration"] = " ".join(scene["narration"] for scene in scenes)
    return payload
