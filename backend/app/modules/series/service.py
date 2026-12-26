"""Series and their fixed cast (the character bible), and topic generation inside a series.

A kids channel grows on recurring shows: the same few characters, a familiar premise, one lesson per
episode. Trend research is built for news and gaming and gives a kids channel the wrong ideas, so
topics are generated from the series instead (with what people actually search, when available).
"""

from __future__ import annotations

import logging
import re
import uuid

from sqlalchemy import func, select

from app.core.errors import AppError
from app.core.time import utcnow
from app.integrations.llm import LLMError, extract_json, llm_cost, maybe_llm
from app.models import Channel, Character, Series, TopicIdea
from app.modules.channels.service import channel_profile, narration_language
from app.modules.costs.service import record_usage
from app.modules.voice_generation.casting import VOICE_EFFECTS
from app.schemas.script import CharacterSpec, _VALID_RIGS
from app.textutil import cluster_key_from_title, find_blocklist, find_kids_unsafe, text_similarity

logger = logging.getLogger(__name__)

KINDS = ("human", "cartoon", "animal", "robot", "fantasy", "talking_object", "custom")
PILLARS = ("stories", "moral_story", "animal_facts", "why_questions", "good_habits", "festivals", "science", "adventure", "custom")
LOOK_FIELDS = ("costume", "skin_color", "outfit_color", "accent", "hair_style", "hair_color", "accessory", "block")
MAX_CAST = 12
MAX_TOPICS_PER_CALL = 12


# ---------------------------------------------------------------- safety

def safety_issues(text: str, channel: Channel) -> list[str]:
    """Reasons this text must not be used on this channel (empty when it is fine)."""

    issues = [f"names someone else's character or brand: {term}" for term in find_blocklist(text, channel.blocked_terms or [])]
    if channel.made_for_kids:
        issues += [f"not suitable for a kids channel: {term}" for term in find_kids_unsafe(text)]
    return issues


# ---------------------------------------------------------------- cast (character bible)

def _slug(name: str) -> str:
    ascii_part = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return (ascii_part or "c")[:40] + "-" + uuid.uuid4().hex[:6]


def cast_spec(character: Character) -> CharacterSpec:
    """The locked render spec for a cast member."""

    palette = character.palette or {}
    return CharacterSpec.model_validate({
        "id": character.slug[:40], "name": character.name, "role": (character.role or "companion")[:60],
        "rig_type": character.rig_type or "human", "personality": (character.personality or "")[:160],
        "appearance_prompt": (character.appearance_prompt or character.description or "")[:400],
        "voice": character.voice_profile or None, "locked": True,
        "cast_id": str(character.id), "voice_locks": character.voice_locks or {},
        **{key: palette[key] for key in LOOK_FIELDS if palette.get(key)},
    })


def _apply_cast_fields(character: Character, data: dict) -> None:
    if "name" in data:
        name = " ".join(str(data["name"] or "").split())[:80]
        if not name:
            raise AppError("A cast member needs a name", 422)
        character.name = name
    if "kind" in data:
        kind = str(data["kind"] or "custom")
        character.kind = kind if kind in KINDS else "custom"
    if "rig_type" in data:
        rig = str(data["rig_type"] or "human")
        if rig not in _VALID_RIGS:
            raise AppError(f"Unknown body type: {rig}", 422)
        character.rig_type = rig
    for field, limit in (("role", 60), ("personality", 400), ("description", 600), ("appearance_prompt", 400)):
        if field in data:
            setattr(character, field, str(data[field] or "")[:limit])
    if "name_variants" in data:
        variants = data["name_variants"] if isinstance(data["name_variants"], list) else []
        cleaned: list[str] = []
        for item in variants:
            text = " ".join(str(item or "").split())[:80]
            if text and text.lower() != character.name.lower() and text not in cleaned:
                cleaned.append(text)
        character.name_variants = cleaned[:12]
    if "voice_locks" in data:
        locks = data["voice_locks"] if isinstance(data["voice_locks"], dict) else {}
        clean: dict[str, dict] = {}
        for key, lock in locks.items():
            if not re.fullmatch(r"[a-z]+:(hi|en)", str(key)) or not isinstance(lock, dict) or not lock.get("voice"):
                continue
            clean[key] = {"voice": str(lock["voice"])[:64], "pitch": max(-40, min(40, int(lock.get("pitch") or 0))),
                          "style": str(lock.get("style") or "")[:60], "locked_at": utcnow().isoformat(),
                          "source": "owner"}
            if lock.get("rate") is not None:
                clean[key]["rate"] = max(-20, min(20, int(lock["rate"])))
            before = (character.voice_locks or {}).get(key) or {}
            # A form that knows nothing of effects must not take a character's effect away.
            effect = lock.get("effect", before.get("effect") if before.get("voice") == lock["voice"] else "")
            if effect in VOICE_EFFECTS:
                clean[key]["effect"] = effect
        character.voice_locks = clean
    if "look" in data and isinstance(data["look"], dict):
        character.palette = {**(character.palette or {}), **{k: v for k, v in data["look"].items() if k in LOOK_FIELDS}}
    if "voice" in data:
        voice = data["voice"] if isinstance(data["voice"], dict) else {}
        character.voice_profile = {k: str(voice.get(k) or "") for k in ("gender", "age")} if voice else None
    # Normalise through the render schema so stored colours and enums are always drawable.
    spec = cast_spec(character)
    character.palette = {key: getattr(spec, key) for key in LOOK_FIELDS}
    character.rig_type = spec.rig_type
    if not character.appearance_prompt:
        character.appearance_prompt = (
            f"{character.name}, {character.description or character.kind or 'character'}; outfit {spec.outfit_color}, "
            f"skin {spec.skin_color}, {spec.costume.replace('_', ' ')}"
        )[:400]
    character.updated_at = utcnow()


def list_cast(db, channel: Channel) -> list[Character]:
    return list(db.scalars(select(Character).where(Character.channel_id == channel.id, Character.is_cast.is_(True))
                           .order_by(Character.created_at)).all())


def create_cast_member(db, channel: Channel, data: dict, *, commit: bool = True) -> Character:
    if db.scalar(select(func.count()).select_from(Character).where(
            Character.channel_id == channel.id, Character.is_cast.is_(True))) >= 40:
        raise AppError("A channel can have at most 40 cast members", 422)
    issues = safety_issues(f"{data.get('name', '')} {data.get('description', '')}", channel)
    if issues:
        raise AppError("This character can't be used: " + "; ".join(issues), 422)
    character = Character(channel_id=channel.id, slug=_slug(str(data.get("name") or "")), name="x", is_cast=True,
                          palette={}, appearance_prompt="")
    _apply_cast_fields(character, {"kind": "custom", "rig_type": "human", **data})
    db.add(character)
    if commit:
        db.commit()
        db.refresh(character)
    return character


def get_cast_member(db, channel: Channel, character_id: uuid.UUID) -> Character:
    character = db.get(Character, character_id)
    if character is None or character.channel_id != channel.id or not character.is_cast:
        raise AppError("Cast member not found", 404)
    return character


def update_cast_member(db, channel: Channel, character_id: uuid.UUID, data: dict) -> Character:
    character = get_cast_member(db, channel, character_id)
    if "name" in data or "description" in data:
        issues = safety_issues(f"{data.get('name', character.name)} {data.get('description', character.description)}", channel)
        if issues:
            raise AppError("This character can't be used: " + "; ".join(issues), 422)
    _apply_cast_fields(character, data)
    db.commit()
    db.refresh(character)
    return character


def delete_cast_member(db, channel: Channel, character_id: uuid.UUID) -> None:
    character = get_cast_member(db, channel, character_id)
    key = str(character.id)
    for series in db.scalars(select(Series).where(Series.channel_id == channel.id)).all():
        if key in (series.cast_ids or []):
            series.cast_ids = [cid for cid in series.cast_ids if cid != key]
    db.delete(character)
    db.commit()


# ---------------------------------------------------------------- series

def list_series(db, channel: Channel, *, active_only: bool = False) -> list[Series]:
    query = select(Series).where(Series.channel_id == channel.id)
    if active_only:
        query = query.where(Series.status == "active")
    return list(db.scalars(query.order_by(Series.sort_order, Series.created_at)).all())


def get_series(db, channel: Channel, series_id: uuid.UUID) -> Series:
    series = db.get(Series, series_id)
    if series is None or series.channel_id != channel.id:
        raise AppError("Series not found", 404)
    return series


def series_cast(db, series: Series) -> list[Character]:
    ids = [uuid.UUID(cid) for cid in series.cast_ids or []]
    if not ids:
        return []
    rows = {row.id: row for row in db.scalars(select(Character).where(
        Character.id.in_(ids), Character.channel_id == series.channel_id, Character.is_cast.is_(True))).all()}
    return [rows[cid] for cid in ids if cid in rows]


def _apply_series_fields(db, channel: Channel, series: Series, data: dict) -> None:
    if "name" in data:
        name = " ".join(str(data["name"] or "").split())[:120]
        if not name:
            raise AppError("A series needs a name", 422)
        series.name = name
    if "pillar" in data:
        pillar = str(data["pillar"] or "stories")
        series.pillar = pillar if pillar in PILLARS else "custom"
    for field, limit in (("premise", 1200), ("lesson_focus", 600), ("audience", 200)):
        if field in data:
            setattr(series, field, str(data[field] or "")[:limit])
    if "language" in data:
        series.language = data["language"] if data["language"] in ("hi", "en", "") else ""
    if "content_nature" in data:
        series.content_nature = data["content_nature"] if data["content_nature"] in ("fiction", "factual", "mixed") else "fiction"
    if "status" in data:
        if data["status"] not in ("active", "paused", "archived"):
            raise AppError("Status must be active, paused or archived", 422)
        series.status = data["status"]
    if "image_provider" in data:
        from app.modules.channels.service import checked_image_provider

        choice = data["image_provider"]
        series.image_provider = checked_image_provider(db, channel, choice) if choice else None
    if "schedule" in data:
        from app.modules.autopilot.show_schedule import normalize_schedule

        series.schedule = normalize_schedule(data["schedule"])
    if "seed_keywords" in data:
        series.seed_keywords = [str(k).strip()[:60] for k in (data["seed_keywords"] or []) if str(k).strip()][:12]
    if "template_id" in data:
        from app.modules.templates.service import get_template, is_template

        if data["template_id"]:
            row = get_template(db, channel, data["template_id"])
            if not is_template(row):
                raise AppError("Choose a video template for the series (not an older profile)", 422)
            series.template_id = row.id
        else:
            series.template_id = None
    if "cast_ids" in data:
        wanted = [str(cid) for cid in data["cast_ids"] or []]
        if len(wanted) > MAX_CAST:
            raise AppError(f"A series can have at most {MAX_CAST} cast members", 422)
        valid = {str(row.id) for row in list_cast(db, channel)}
        unknown = [cid for cid in wanted if cid not in valid]
        if unknown:
            raise AppError("Cast member not found", 404)
        series.cast_ids = list(dict.fromkeys(wanted))
    issues = safety_issues(f"{series.name} {series.premise}", channel)
    if issues:
        raise AppError("This series can't be used: " + "; ".join(issues), 422)
    series.updated_at = utcnow()


def create_series(db, channel: Channel, data: dict) -> Series:
    """Create a series; `cast` may hold new cast members to create with it (from a suggestion)."""

    if db.scalar(select(func.count()).select_from(Series).where(Series.channel_id == channel.id)) >= 30:
        raise AppError("A channel can have at most 30 series", 422)
    new_cast = [create_cast_member(db, channel, member, commit=False) for member in (data.get("cast") or [])[:MAX_CAST]]
    db.flush()
    series = Series(channel_id=channel.id, name="x", cast_ids=[], seed_keywords=[],
                    sort_order=db.scalar(select(func.count()).select_from(Series).where(Series.channel_id == channel.id)) or 0)
    fields = {k: v for k, v in data.items() if k != "cast"}
    fields["cast_ids"] = list(fields.get("cast_ids") or []) + [str(member.id) for member in new_cast]
    _apply_series_fields(db, channel, series, {"pillar": "stories", **fields})
    db.add(series)
    db.commit()
    db.refresh(series)
    return series


def update_series(db, channel: Channel, series_id: uuid.UUID, data: dict) -> Series:
    series = get_series(db, channel, series_id)
    _apply_series_fields(db, channel, series, data)
    db.commit()
    db.refresh(series)
    return series


def delete_series(db, channel: Channel, series_id: uuid.UUID) -> None:
    series = get_series(db, channel, series_id)
    db.delete(series)  # topics keep their content; their series link is cleared by the database
    db.commit()


# ---------------------------------------------------------------- model calls

def _complete(db, channel: Channel, model, system: str, prompt: str, operation: str):
    try:
        result = model.complete(system, prompt)
    except LLMError as exc:
        raise AppError(exc.message, 503) from exc
    cost = llm_cost(result.input_tokens, result.output_tokens, getattr(result, "provider", None), result.model)
    record_usage(db, channel_id=channel.id, provider=getattr(result, "provider", "openai"), operation=operation,
                 units=result.input_tokens + result.output_tokens, estimated_cost_usd=cost, detail={"model": result.model})
    return result, cost


def _model(llm):
    model = maybe_llm("series") if llm == "auto" else llm  # creative work: series ideas and episode topics
    if model is None:
        raise AppError("Add an AI key on the Account page to generate series and topics", 422)
    return model


def _close(model) -> None:
    close = getattr(model, "close", None)
    if close:
        close()


SUGGEST_SYSTEM = (
    "You plan recurring shows for a YouTube Shorts channel. Return a JSON array only. Each item: "
    "name (short, original), pillar (one of: " + ", ".join(PILLARS) + "), premise (2 sentences: the world and what "
    "happens in every episode), lesson_focus (what each episode teaches or the payoff viewers get), audience, "
    "seed_keywords (4-6 phrases parents or viewers would search, in the channel language), "
    "cast: [2-3 recurring characters {name, kind (human|cartoon|animal|robot|fantasy|talking_object|custom), "
    "rig_type (one of: " + ", ".join(sorted(_VALID_RIGS)) + "), description (look: colours, clothing, size), "
    "personality, role (lead|friend|mentor|rival), look {outfit_color, skin_color, hair_color, accent as #RRGGBB, "
    "costume (casual|doctor_coat|lab_coat|detective_coat|uniform|cape|apron|armor|scarf_outfit|none), "
    "accessory (none|glasses|backpack|scarf|headphones|hat|cape)}, voice {gender (female|male|neutral), age (child|young|adult|elder)}}]. "
    "Rules: 100% original characters and worlds; never use or imitate existing franchises, cartoons, games, brands "
    "or celebrities; every show must be different from the others and from existing_series; names in the channel "
    "language's usual script. For a made-for-kids channel: gentle, positive, no violence, no fear, no romance."
)

TOPICS_SYSTEM = (
    "You write episode ideas for one recurring YouTube Shorts series. Return a JSON array only. Each item: "
    "event (write this first: the one specific incident, as an action you could film: who does what, to whom, where. "
    "\"A warrior plants his foot in the enemy court and nobody can move it\" is an event; \"his devotion\" is not), "
    "title (the episode title viewers see, curious and honest, max 80 characters, no emoji), "
    "angle (two sentences telling that event: what happens, then the turn and how it ends; no moral, no praise), lesson (what the viewer learns or feels), "
    "keywords (3-5 search phrases). Write title, angle and lesson in the language given (hi = Hindi in Devanagari). Rules: every idea fits the series premise and lesson focus, uses only the "
    "listed cast as recurring characters, is different from avoid_titles and from each other, is original (no "
    "existing franchises, brands, games or celebrities), and can be told in under 60 seconds in one or two places. "
    "Every angle is one concrete event: who does what, what changes, how it ends. Never only praise or describe someone. "
    "For a show that retells scripture, epics or history, use a real, specific episode from it. avoid_titles are already "
    "told: do not tell the same event under another title. Prefer ideas matching what people search (search_suggestions) when they fit. For a made-for-kids channel: "
    "gentle, positive, nothing scary or violent."
)


def suggest_series(db, channel: Channel, count: int = 4, *, llm="auto") -> list[dict]:
    """Original series ideas with a proposed cast. Nothing is saved; the owner picks and edits."""

    profile = channel_profile(db, channel)
    model = _model(llm)
    try:
        prompt = {
            "count": max(1, min(count, 6)),
            "channel_language": narration_language(channel),
            "made_for_kids": bool(channel.made_for_kids),
            "audience": profile.audience if profile else "",
            "existing_series": [s.name for s in list_series(db, channel)],
        }
        import json

        result, _cost = _complete(db, channel, model, SUGGEST_SYSTEM, json.dumps(prompt, ensure_ascii=False), "series.suggest")
    finally:
        _close(model)
    db.commit()
    try:
        items = extract_json(result.text)
    except (ValueError, TypeError) as exc:
        raise AppError("The AI reply could not be read. Try again.", 502) from exc
    ideas = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or not str(item.get("name") or "").strip():
            continue
        cast = [c for c in item.get("cast") or [] if isinstance(c, dict) and str(c.get("name") or "").strip()][:3]
        text = " ".join([str(item.get("name")), str(item.get("premise") or "")] + [f"{c.get('name')} {c.get('description', '')}" for c in cast])
        if safety_issues(text, channel):
            continue
        ideas.append({
            "name": str(item["name"])[:120], "pillar": item.get("pillar") if item.get("pillar") in PILLARS else "custom",
            "premise": str(item.get("premise") or "")[:1200], "lesson_focus": str(item.get("lesson_focus") or "")[:600],
            "audience": str(item.get("audience") or "")[:200],
            "seed_keywords": [str(k)[:60] for k in item.get("seed_keywords") or []][:8],
            "cast": [{
                "name": str(c["name"])[:80], "kind": c.get("kind") if c.get("kind") in KINDS else "custom",
                "rig_type": c.get("rig_type") if c.get("rig_type") in _VALID_RIGS else "human",
                "description": str(c.get("description") or "")[:600], "personality": str(c.get("personality") or "")[:400],
                "role": str(c.get("role") or "")[:60], "look": c.get("look") if isinstance(c.get("look"), dict) else {},
                "voice": c.get("voice") if isinstance(c.get("voice"), dict) else {},
            } for c in cast],
        })
    return ideas


def show_brief(db, channel: Channel, series: Series | None) -> dict:
    """What a writer needs to know about the show (or about the channel, for a video outside every show)."""

    if series is None:
        profile = channel_profile(db, channel)
        return {"series": channel.name, "premise": "One-off episodes that fit this channel.", "lesson_focus": "",
                "audience": profile.audience if profile else "", "made_for_kids": bool(channel.made_for_kids), "cast": []}
    return {
        "series": series.name, "pillar": series.pillar, "premise": series.premise, "lesson_focus": series.lesson_focus,
        "audience": series.audience, "made_for_kids": bool(channel.made_for_kids),
        "cast": [{"name": c.name, "role": c.role, "personality": c.personality} for c in series_cast(db, series)],
    }


def episode_ideas(db, channel: Channel, series: Series | None, count: int, *, model, hint: str = "", avoid=(),
                  suggest=None) -> tuple[list[dict], list[dict], list[str]]:
    """New ideas as text, not saved: (candidates {title, angle, item, vector}, rejected {title, reason}, searches)."""

    import json

    language = (series.language if series else "") or narration_language(channel)
    existing = [row.title for row in db.scalars(select(TopicIdea).where(TopicIdea.channel_id == channel.id)
                                                   .order_by(TopicIdea.first_seen_at.desc()).limit(200)).all()]
    existing = [str(title) for title in avoid] + existing
    if suggest is None:
        from app.integrations.search_suggest import suggestions as suggest
    searches = suggest((series.seed_keywords or [series.name]), language=language) if series else []
    prompt = {
        **show_brief(db, channel, series), "language": language,
        "search_suggestions": searches[:20], "avoid_titles": existing[:80], "count": count + 2,
        **({"owner_hint": f"Every idea must follow this wish: {hint}"} if hint else {}),
    }
    result, _cost = _complete(db, channel, model, TOPICS_SYSTEM, json.dumps(prompt, ensure_ascii=False), "series.topics")
    try:
        items = extract_json(result.text)
    except (ValueError, TypeError) as exc:
        db.commit()
        raise AppError("The AI reply could not be read. Try again.", 502) from exc
    rejected: list[dict] = []
    seen = list(existing)
    candidates: list[dict] = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        title = " ".join(str(item.get("title") or "").split())[:200]
        if len(title) < 4:
            continue
        angle = str(item.get("angle") or "")[:600]
        issues = safety_issues(f"{title} {angle}", channel)
        if issues:
            rejected.append({"title": title, "reason": "; ".join(issues)})
            continue
        if any(text_similarity(title, other) >= 0.6 or title.strip().lower() == other.strip().lower() for other in seen):
            rejected.append({"title": title, "reason": "too close to an existing topic"})
            continue
        seen.append(title)
        candidates.append({"title": title, "angle": angle, "item": item})
    # Same idea in other words (or the other language) as an existing topic: skipped.
    from app.core.tenant import ai_settings
    from app.modules.stories import meaning

    meaning.screen_topics(db, channel.id, candidates, meaning.embedder(ai_settings()), series_id=series.id if series else None)
    kept: list[dict] = []
    for candidate in candidates:
        if len(kept) >= count:
            break
        if candidate.get("duplicate_of"):
            rejected.append({"title": candidate["title"], "reason": f"same idea as \"{candidate['duplicate_of']}\""})
            continue
        kept.append(candidate)
    return kept, rejected, searches


def generate_topics(db, channel: Channel, series_id: uuid.UUID, count: int = 6, *, llm="auto", suggest=None) -> dict:
    """New topics (status "new") inside a series. Returns {"created": [...], "rejected": [{title, reason}]}."""

    series = get_series(db, channel, series_id)
    count = max(1, min(count, MAX_TOPICS_PER_CALL))
    model = _model(llm)
    try:
        candidates, rejected, searches = episode_ideas(db, channel, series, count, model=model, suggest=suggest)
    finally:
        _close(model)
    created: list[TopicIdea] = []
    for candidate in candidates:
        title, angle, item = candidate["title"], candidate["angle"], candidate["item"]
        keywords = [str(k)[:60] for k in item.get("keywords") or []][:6]
        topic = TopicIdea(
            channel_id=channel.id, series_id=series.id, cluster_key=f"series-{cluster_key_from_title(title)}"[:300],
            title=title, angle=angle, description=str(item.get("lesson") or "")[:600], keywords=keywords,
            series=series.pillar[:40], status="new", source_urls=[], latest_score=0,
            latest_breakdown={"source": "series", "series": series.name, "searches_used": bool(searches)},
        )
        topic.embedding = candidate.get("vector")
        db.add(topic)
        created.append(topic)
    db.commit()
    for topic in created:
        db.refresh(topic)
    return {"created": created, "rejected": rejected, "searches": len(searches)}


# ---------------------------------------------------------------- the bible in scripts

def lock_cast(payload: dict, cast: list[Character]) -> dict:
    """Make every script character that is a cast member look and sound exactly like the bible says.

    Characters are matched by the cast id the writer echoed, then by name however it was spelled
    ("Ravi bhaiya", "रवि"): see names.match_cast. The bible's name replaces the writer's spelling."""

    from app.modules.series.names import match_cast

    for character in payload.get("characters") or []:
        member = match_cast(str(character.get("name") or ""), cast,
                            character_id=str(character.get("cast_id") or character.get("id") or ""))
        if member is None:
            continue
        spec = cast_spec(member).model_dump()
        for key in ("rig_type", "personality", "appearance_prompt", "voice", "cast_id", "voice_locks", *LOOK_FIELDS):
            if spec.get(key) not in (None, "", {}):
                character[key] = spec[key]
        character["name"] = member.name
        character["locked"] = True
    return payload
