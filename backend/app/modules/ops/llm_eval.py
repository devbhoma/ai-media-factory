"""Compare writing models on this channel's own stories (`app.cli eval-llm`).

Each saved story is written again by every model, through the same prompts, checks and retries as production.
Nothing is saved to the channel. The report shows the lines without model names (the key is in a separate
file), so the owner can judge them blind.
"""

from __future__ import annotations

import json
import random
import time
from pathlib import Path

from sqlalchemy import select

from app.core.errors import AppError
from app.models import Channel, Script, Story, TopicIdea
from app.modules.script_generation.lint import lint_script
from app.schemas.script import ScriptPayload


class Counted:
    """Passes calls through and counts them, so a reply that needed a second try is visible."""

    def __init__(self, llm):
        self.llm, self.calls, self.tokens = llm, 0, 0

    def __getattr__(self, name):
        return getattr(self.llm, name)

    def complete(self, system, user, **options):
        self.calls += 1
        result = self.llm.complete(system, user, **options)
        self.tokens += result.output_tokens
        return result


def lines_of(script: dict) -> list[str]:
    out = []
    names = {c.get("id"): c.get("name") for c in script.get("characters") or [] if isinstance(c, dict)}
    for scene in script.get("scenes") or []:
        for line in scene.get("lines") or []:
            speaker = line.get("speaker") or "narrator"
            out.append(f"{names.get(speaker) or speaker}: {line.get('text')}")
    return out


def pick_scripts(db, channel: Channel, count: int) -> list[Script]:
    """The newest script of each story, spread over the shows."""
    rows = db.scalars(select(Script).where(Script.channel_id == channel.id, Script.story_id.is_not(None))
                      .order_by(Script.created_at.desc())).all()
    by_show: dict = {}
    seen = set()
    for row in rows:
        topic = db.get(TopicIdea, row.topic_id)
        if topic is None or row.story_id in seen or not lines_of(row.payload or {}):
            continue
        seen.add(row.story_id)
        by_show.setdefault(topic.series_id, []).append(row)
    picked = []
    while len(picked) < count and any(by_show.values()):
        for group in by_show.values():
            if group and len(picked) < count:
                picked.append(group.pop(0))
    return picked


def write_once(db, channel: Channel, script: Script, llm) -> dict:
    from app.modules.script_generation.service import _from_model, _story_brief
    from app.modules.content_config.service import prompt_brief

    topic, story = db.get(TopicIdea, script.topic_id), db.get(Story, script.story_id)
    language = (script.payload or {}).get("language") or "hi"
    counted = Counted(llm)
    started = time.monotonic()
    row = {"ok": False, "error": "", "lines": [], "title": ""}
    try:
        payload = _from_model(db, channel.id, topic, (story.target_audience if story else "") or "general",
                              counted, "", language=language, visual_style="", voice_style="", video_type=script.video_type,
                              report=lambda *_a, **_k: None, story=_story_brief(story), preferences=prompt_brief(script.content_config or {}), enhanced=True,
                              writer=counted, made_for_kids=bool(channel.made_for_kids))
        parsed = ScriptPayload.model_validate(payload)
        row.update(ok=True, title=parsed.title, lines=lines_of(payload), problems=lint_script(parsed, language),
                   seconds_of_video=round(sum(s.duration_seconds for s in parsed.scenes), 1))
    except AppError as exc:
        row["error"] = exc.message[:300]
    finally:
        db.rollback()  # usage rows of a test run are not the channel's
    row.update(seconds=round(time.monotonic() - started), calls=counted.calls, output_tokens=counted.tokens)
    return row


def run_eval(db, channel: Channel, models: dict, *, count: int, out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    scripts = pick_scripts(db, channel, count)
    result = {name: [] for name in models}
    for name, llm in models.items():  # one model at a time: it stays loaded
        for script in scripts:
            row = {"script_id": str(script.id), **write_once(db, channel, script, llm)}
            result[name].append(row)
            print(f"{name}  {row['seconds']}s  calls={row['calls']}  {'ok' if row['ok'] else row['error']}", flush=True)
            (out / "results.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    sheet, key = ["# Which version is funnier and more natural? Write A, B or C under each story.", ""], {}
    for n, script in enumerate(scripts):
        versions = [("published version", script.title, lines_of(script.payload or {}))]
        versions += [(name, rows[n]["title"], rows[n]["lines"]) for name, rows in result.items() if rows[n]["ok"]]
        random.Random(str(script.id)).shuffle(versions)
        sheet.append(f"## Story {n + 1}")
        for letter, (name, title, lines) in zip("ABCDEF", versions):
            key[f"{n + 1}{letter}"] = name
            sheet += [f"### {n + 1}{letter}. {title}", *[f"- {line}" for line in lines], ""]
        sheet += ["Best: ", ""]
    (out / "blind-test.md").write_text("\n".join(sheet), encoding="utf-8")
    (out / "answer-key.json").write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
    return result
