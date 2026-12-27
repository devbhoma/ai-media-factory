"""The app's own check of a script, for shows whose scripts the owner does not read first.

The model that wrote a script also judges it, so a plain "is this good?" would always be yes. Two questions measured
to separate this channel's good Shorts from weak drafts are asked instead: a strict mark after naming the want, the
surprise and the joke, and a comparison with good Shorts of the same show, in both orders.
A weak script is written once more with the problems named. If that one is weak too, the idea is dropped.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import timedelta

from sqlalchemy import select

from app.core.db import get_session
from app.core.errors import AppError
from app.core.tenant import bind_channel_id
from app.core.time import as_utc, iso, utcnow
from app.integrations.llm import LLMError, extract_json, maybe_llm
from app.models import Episode, Script, ScriptDraftRun, Series, TopicIdea
from app.modules.costs.service import record_usage
from app.modules.work.context import checkpoint, progress

logger = logging.getLogger(__name__)

REVIEW = "auto_review"
OWNER = "owner_has_it"
ENOUGH = 5.5  # the mark (0-10) plus up to 2 for the comparisons won; see good_enough
KNOWN_MARK = 7  # devotional scripts: correct ones got 8 to 10
REWRITES = 1

COMEDY = (
    "You are a strict comedy editor for Hindi family Shorts. Most drafts you get are weak: say so. You see only the "
    "spoken lines; a viewer must understand and laugh. Work in this order and return one JSON object: "
    "{\"what_happens\": the story in one sentence, using only what the lines say, \"wants\": who wants what (\"\" when "
    "nobody wants anything clear), \"twist\": what turns out differently than expected (\"\" when it only goes as "
    "announced), \"last_line_joke\": why the last line is funny (\"\" when it only describes, comments or laughs), "
    "\"bad_lines\": [{\"line\": number, \"why\": \"announces\"|\"explains the joke\"|\"does not follow\"|\"empty\"}], "
    "\"score\": 0-10 where 3 = usual weak draft, 6 = fine, 9 = people send it to friends}."
)
PAIR = (
    "You compare two Hindi family comedy Shorts by their spoken lines. Which one would make a family laugh and watch to "
    "the end: a clear want, one simple misunderstanding or plan, a surprise, a last line that is a real joke? Lines that "
    "only announce, scream or comment make it worse. Return one JSON object {\"why\": one sentence, \"better\": \"A\" or \"B\"}."
)
KNOWN = (
    "You check a Hindi devotional Short about a known event of the Ramayan or of Shri Krishna's life. You see its "
    "spoken lines. Be strict. Return one JSON object: {\"event\": the known event in one sentence, \"wrong\": [each line "
    "that adds an event or words nobody knows, mixes up who does what, or contradicts the known story, with the reason], "
    "\"disrespectful\": [lines that speak of a deity without respect], \"unclear\": [lines a listener cannot follow], "
    "\"lesson\": the lesson the end gives (\"\" when there is none), \"score\": 0-10 where 3 = wrong or empty, 6 = correct and clear}."
)


def review_of(script: Script) -> dict:
    """Kept in content_config: saving a script drops fields of its payload that the renderer does not know."""

    return (script.content_config or {}).get(REVIEW) or {}


def owner_has_it(script: Script, note: str) -> None:
    """The owner changed or reopened this script: the app must not approve it. Not committed here."""

    script.content_config = {**(script.content_config or {}), OWNER: note}


def held(script: Script) -> str:
    """Why the app must leave this draft to the owner; "" when it may go on."""

    return " ".join((script.payload or {}).get("new_video_hold") or []) or (script.content_config or {}).get(OWNER) or ""


def lines_of(payload: dict) -> list[tuple[str, str]]:
    names = {c.get("id"): c.get("name") for c in payload.get("characters") or [] if isinstance(c, dict)}
    return [(names.get(line.get("speaker"), line.get("speaker")) or "narrator", line.get("text") or "")
            for scene in payload.get("scenes") or [] for line in scene.get("lines") or []]


def _numbered(payload: dict) -> str:
    return "\n".join(f"{i}. {who}: {text}" for i, (who, text) in enumerate(lines_of(payload), 1))


def good_shorts(db, series_id, count: int = 2, *, besides=None) -> list[Script]:
    """Good Shorts of a show: the ones a person wrote or edited into the show first, then the latest published ones."""

    if series_id is None:
        return []
    rows = db.scalars(select(Script).join(TopicIdea, TopicIdea.id == Script.topic_id).join(Episode, Episode.script_id == Script.id).where(
        TopicIdea.series_id == series_id, Script.status == "approved", Script.id != besides, Episode.format == "short",
        Episode.youtube_video_id.is_not(None)).order_by(Script.created_at.desc()).limit(30)).all()
    rows = [row for row in rows if not review_of(row) and len(lines_of(row.payload or {})) >= 5]
    rows.sort(key=lambda row: (row.payload or {}).get("generator") != "hand_written")  # keeps newest first within each
    return rows[:count]


def _ask(db, script: Script, model, system: str, user: str) -> dict:
    checkpoint()
    result = model.complete(system, user, temperature=0.1)
    record_usage(db, channel_id=script.channel_id, provider=getattr(result, "provider", "openai"), operation="script.review",
                 units=result.input_tokens + result.output_tokens, estimated_cost_usd=0.0,
                 detail={"model": result.model, "topic_id": str(script.topic_id)})
    reply = extract_json(result.text)
    if not isinstance(reply, dict):
        raise ValueError("Expected an object")
    return reply


def _mark(value) -> float:
    try:
        return max(0.0, min(10.0, float(value)))
    except (TypeError, ValueError):
        return 0.0


def judge(db, script: Script, series: Series | None, model) -> dict:
    """{ok, score, wins, of, problems}. Raises when the model gives no usable answer."""

    payload = script.payload or {}
    mine = _numbered(payload)
    if series is not None and series.content_nature != "fiction":
        said = _ask(db, script, model, KNOWN, mine)
        problems = [str(row.get("reason") or row.get("line") if isinstance(row, dict) else row)[:200]
                    for key in ("wrong", "disrespectful", "unclear") for row in said.get(key) or []]
        if not str(said.get("lesson") or "").strip():
            problems.append("The end gives no lesson.")
        score = _mark(said.get("score"))
        # Only the mark decides: the model lists "mistakes" for correct scripts too (measured), but marks those 8 to 10.
        return {"ok": score >= KNOWN_MARK, "score": score, "wins": 0, "of": 0,
                "problems": problems[:6]}
    said = _ask(db, script, model, COMEDY, mine)
    wins = games = 0
    for good in good_shorts(db, script_series_id(db, script), besides=script.id):
        other = _numbered(good.payload or {})
        for mine_first in (True, False):  # a small model likes the first one: ask both ways round
            first, second = (mine, other) if mine_first else (other, mine)
            reply = _ask(db, script, model, PAIR, f"A:\n{first}\n\nB:\n{second}")
            games += 1
            wins += str(reply.get("better") or "").strip().upper()[:1] == ("A" if mine_first else "B")
    problems = []
    if not str(said.get("wants") or "").strip():
        problems.append("Nobody clearly wants something.")
    if not str(said.get("twist") or "").strip():
        problems.append("Nothing surprising happens.")
    if not str(said.get("last_line_joke") or "").strip():
        problems.append("The last line is not a joke.")
    texts = [text for _who, text in lines_of(payload)]
    for row in said.get("bad_lines") or []:
        number = row.get("line") if isinstance(row, dict) else None
        if isinstance(number, int) and 0 < number <= len(texts):
            problems.append(f"\"{texts[number - 1][:60]}\" {row.get('why') or 'is weak'}.")
    score = _mark(said.get("score"))
    return {"ok": good_enough(score, wins, games), "score": score, "wins": wins, "of": games, "problems": problems[:6]}


def good_enough(score: float, wins: int, games: int) -> bool:
    """Measured on 17 scripts of this channel: weak drafts reach 4 to 5, good Shorts 5.5 to 7."""

    return score + (2 * wins / games if games else 1) >= ENOUGH


def script_series_id(db, script: Script) -> uuid.UUID | None:
    topic = db.get(TopicIdea, script.topic_id)
    return topic.series_id if topic else None


# ---------------------------------------------------------------- the background task

def submit_review(db, script: Script, by: str = "schedule") -> None:
    from app.modules.work.queue import submit

    ref = str(script.id)
    submit(db, "check", ref, by=by, celery=lambda: execute_review(ref))


def execute_review(script_id: str) -> None:
    """Judge a draft, keep the result with the script and go on: make the video, write it again, or drop it."""

    with get_session() as db:
        script = db.get(Script, uuid.UUID(str(script_id)))
        if script is None or script.status != "draft" or held(script):
            return
        bind_channel_id(db, script.channel_id)
        if not review_of(script):
            progress("Checking the script", 30)
            series_id = script_series_id(db, script)
            model = maybe_llm("story.review")
            try:
                result = judge(db, script, db.get(Series, series_id) if series_id else None, model) if model is not None \
                    else {"ok": True, "score": 0, "wins": 0, "of": 0, "problems": [], "skipped": "No text model is set up."}
            except LLMError as exc:
                raise AppError(exc.message, 503) from exc
            except (ValueError, TypeError, AttributeError) as exc:
                raise AppError("The script check gave no usable answer. Try again.", 502) from exc
            finally:
                if model is not None and hasattr(model, "close"):
                    model.close()
            script = db.get(Script, script.id, with_for_update=True, populate_existing=True)
            if script.status != "draft" or held(script):
                db.commit()
                return
            script.content_config = {**(script.content_config or {}), REVIEW: {**result, "at": iso(utcnow())}}
            db.commit()
        go_on(db, script)


def go_on(db, script: Script, *, again: bool = False) -> None:
    """The step after the check. Safe to repeat."""

    from app.modules.new_video.service import approve_and_render
    from app.modules.script_generation.jobs import queue_draft, submit_draft
    from app.modules.script_generation.service import reject_script
    from app.modules.work.queue import is_passing

    review = review_of(script)
    if review.get("ok"):
        return approve_and_render(db, script)
    broken = db.scalars(select(ScriptDraftRun).where(ScriptDraftRun.topic_id == script.topic_id, ScriptDraftRun.status == "failed",
                                                     ScriptDraftRun.created_at > script.created_at)
                        .order_by(ScriptDraftRun.created_at.desc()).limit(1)).first()
    if broken is not None and not again:  # writing it again did not work
        if not is_passing(broken.error):
            reject_script(db, script.id)
            return
        if as_utc(broken.updated_at) > utcnow() - timedelta(hours=1):
            raise AppError(f"{broken.error} It tries again by itself every hour.", 503)
    if script.story_id is not None and weak_before(db, script) < REWRITES:
        run, created = queue_draft(db, script.topic_id, story_id=script.story_id, replaces=script.id,
                                   guidance=" ".join(review.get("problems") or [])[:600], auto=True)
        if created:
            submit_draft(db, run, by="schedule")
        return
    reject_script(db, script.id)


def weak_before(db, script: Script) -> int:
    """How often this idea's script was already found weak and replaced."""

    rows = db.scalars(select(Script).where(Script.topic_id == script.topic_id, Script.id != script.id, Script.status == "rejected"))
    return sum(1 for row in rows if review_of(row).get("ok") is False)
