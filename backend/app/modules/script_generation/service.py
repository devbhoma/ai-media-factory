import json
import logging
import uuid
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import func, select, update

from app.api.serialize import draft_run_out, episode_out
from app.core.config import ensure_storage, get_settings
from app.core.errors import AppError
from app.modules.script_generation.repair import validate_with_repair
from app.core.time import ist_day_start, utcnow
from app.integrations.llm import extract_json, llm_cost, maybe_llm
from app.models import AIRecommendation, Channel, Character, Episode, Script, ScriptDraftRun, Story, TopicIdea
from app.modules.channels.service import channel_profile, current_channel, narration_language
from app.modules.costs.service import record_usage
from app.modules.video_types import default_render_config, get_pipeline_spec
from app.modules.video_types.story_planner import plan_story_assets
from app.realtime import EventType, build_event, publish_event
from app.schemas.script import NarrationLanguage, ScriptPayload
from app.modules.script_generation.lint import lint_script
from app.modules.work.context import checkpoint, progress as work_progress
from app.textutil import BLOCKLIST, contains_devanagari, foreign_letters

logger = logging.getLogger(__name__)

SCRIPT_SYSTEM_BASE = (
    "Write an original, complete, engaging story-driven YouTube Short in the requested language and return one JSON object. "
    "NEVER copy or replicate any reference video's characters, cliffs, props, or scenes — invent 100% original characters, "
    "original topic-matched environments, and an original narrative tailored strictly to the topic. "
    "Structure the story with story_arc {introduction, development, climax, conclusion}. "
    "For Hindi write everyday Devanagari, including speakable forms of numbers and technical terms. "
    "For English use plain spoken English. Follow the supplied audience, visual style, video type, and voice style. "
    "Open with an intriguing story hook within two seconds, build rising action with character interactions, deliver a clear climax, and end with a satisfying resolution. "
    "Aim for 6 to 9 scenes totaling 28 to 48 seconds at a natural speaking pace, unless the brief gives another duration range (never above 58 seconds for a Short). "
    "Define original characters in characters: [{id, name, role, rig_type, costume, outfit_color, accent, skin_color, hair_style, hair_color, accessory, personality, appearance_prompt}]. "
    "appearance_prompt is one concrete English sentence that lets an artist draw this character from scratch and "
    "tells it apart from any other: species or age, build, face (shape, eyes, skin tone), hair, clothing with colours, "
    "and one distinctive detail. Every character in the story looks clearly different from the others. "
    "Pick rig_type accurately from: human, child, elder, doctor, scientist, detective, gamer, stylized_hero, robot, alien, bear, rabbit, bird, owl, lion, tiger, elephant, fox, deer, frog, monkey, cat, dog. "
    "Pick costume from: casual, doctor_coat, lab_coat, detective_coat, uniform, cape, apron, armor, scarf_outfit, none. "
    "ALL color fields (skin_color, outfit_color, accent, hair_color) MUST be #RRGGBB hex colors (e.g. '#8B5A2B', '#F8FAFC', '#2563EB') — accent is a HEX COLOR, never a language name! "
    "Define original topic-matched environments in stage_backgrounds: [{id, theme, time_of_day, weather, description, prompt, elements}] "
    "using themes from: modern_room, forest, forest_clinic, clinic, hospital, park, garden, river, beach, kitchen, library, market, city_street, classroom, office, space_station, underwater, mountain_valley, desert, village, laboratory, cafe, stage, swamp, race_track, road, stadium, harbor, airport "
    "(pick the theme that matches the description; never a different place). "
    "time_of_day exactly one of: morning, day, sunset, night; weather exactly one of: clear, clouds, rain, snow, windy, stars, bubbles, sparks "
    "(describe fog, mud, dust or storms in description and prompt instead). "
    "Every scene must strictly align visuals with its spoken narration: include EVERY character mentioned in that scene's narration/action inside actors, "
    "ground standing/walking/sitting actors on the floor plane (y between 0.68 and 0.75, NEVER 0.5), face interacting characters toward each other, "
    "and include ONLY story-relevant props actually described in the scene (never unrelated decorative props). "
    "Every scene must include: narration (full spoken narration including any spoken dialogue so voiceover matches animation), duration_seconds, "
    "story_beat (intro|inciting|rising|climax|resolution), setting_description, action_description, camera_angle (wide|medium|close_up|low_angle|over_shoulder|orbit), "
    "dialogue_speaker (character id or narrator), background_id, visual_role (image|graphic|punch_in), "
    "visual_prompt (original artwork description with NO text/subtitles/watermarks), motion (zoom_in|zoom_out|pan_left|snap), "
    "transition_in (cut|fade|whip_pan|zoom_punch), on_screen_text (empty string unless explicitly needed), "
    "actors: [{character_id, x, y, target_x, target_y, scale, facing, pose (idle|walk|run|sit|climb|jump|hop|wave|point|throw|think|talk|celebrate|fall|carry|work|hug|examine|write|hand_over|kneel|reach|lie_down|fly), "
    "expression (neutral|happy|laughing|shocked|angry|skeptical|sad|proud|excited|confused|determined), talking, dialogue, interact_with}], "
    "props: [{kind, label, entity_id, action, color, rider, attach_to, from_x, from_y, to_x, to_y, trigger_at_pct}] where kind is one of "
    "small items (stethoscope|prescription|carrot|medicine|bandage|bird_injured|nest|clipboard|apple|food|bag|key|umbrella|book|phone|cup|ball|box|laptop|pencil|lightbulb|heart|exclamation|star|coin|flower|gift|arrow), "
    "vehicles (car|truck|bus|motorcycle|bicycle|train|airplane|helicopter|boat|rocket|tractor), "
    "landmarks (finish_flag|ramp|house|bridge|tent|ladder), objects (trophy|rock|sword|shield|crown|treasure_chest|map|camera|guitar|kite|balloon|torch|wheel), "
    "effects (fire|smoke|explosion|splash|debris|lightning), or custom_object with a short label for anything else; "
    "action is one of none|drive|fly|jump|crash|stuck|float|burn|rise|burst|flash|pulse|wave|fall|spin; rider is the character_id driving or riding a vehicle; "
    "attach_to is the entity_id an effect comes from (flames from the truck's hood -> attach_to the truck). "
    "EVERY vehicle, landmark, object and effect a scene's narration, action_description or visual_prompt mentions MUST be in that scene's props — "
    "the renderer draws only what is listed, so a story about a truck with no truck prop renders without a truck. "
    "Declare recurring things once in story_entities: [{id, kind, label, color (#RRGGBB)}] and reuse the same entity_id and color in every scene they appear in. "
    "and sfx: [{cue, at_pct, volume}]. "
    "Keep character names, species, outfits, colors, and environments 100% consistent across all scenes. "
    "Include voice {tone, speed, emotion}, music_mood, title, description, tags, thumbnail_concept, cta, "
    "duration_target_seconds, and fact_claims (empty list for pure fiction)."
)


def _script_system_for(video_type: str) -> str:
    spec = get_pipeline_spec(video_type)
    guidance = {
        "2d_animated": (
            "VIDEO TYPE: FULL 2D ANIMATED STORY. Prioritize continuous character action (walking, running, sitting, gesturing, interacting), "
            "expressive facial changes, animated environmental movement, and dynamic camera framing across scenes."
        ),
        "cartoon": (
            "VIDEO TYPE: CARTOON-STYLE ANIMATION. Prioritize comedic timing, exaggerated poses (jump, shock, laugh, celebrate, throw), "
            "witty character exchanges, energetic props (lightbulb, exclamation, star), and snappy whip_pan / zoom_punch transitions."
        ),
        "3d_animated": (
            "VIDEO TYPE: FULL 3D ANIMATED STORY. Block scenes with rich 3D depth, foreground/midground/background composition, "
            "dramatic lighting, orbiting or dollying camera_angle (orbit, low_angle, wide, close_up), and volumetric character movement."
        ),
        "image_to_video": (
            "VIDEO TYPE: IMAGE-TO-VIDEO ANIMATION. Write vivid, cinematic visual_prompt keyframes describing environment depth, "
            "lighting, weather/particles, and clear subject motion so each scene animates smoothly from start to end."
        ),
        "motion_graphics": (
            "VIDEO TYPE: MOTION GRAPHICS. Structure beats around clear visual metaphors, structured takeaways, crisp pacing, "
            "and concise visual callouts."
        ),
        "image_based": (
            "VIDEO TYPE: BASIC IMAGE-BASED STORY. Write rich, cohesive visual_prompt art directions with recurring character outfits "
            "and settings for smooth illustrated storytelling."
        ),
        "storybook": (
            "VIDEO TYPE: STORYBOOK. The cast is animated over a painted background of each place. Prioritize clear "
            "character action and dialogue between the cast, few places with rich descriptions (each stage_background's "
            "description and prompt become the painting: describe the place, its colours and its details), and "
            "expressive poses."
        ),
        "block_world": (
            "VIDEO TYPE: BLOCK WORLD, a 3D world of blocks drawn from a fixed library. In every stage_background also set place, exactly one of: "
            "village, playground, night (haunted castle), lava, snow, candy, desert (temple), space (the moon). In every scene also set "
            "effects: [{kind, who (character id), at_pct (0 to 0.95)}], at most two per scene, kind exactly one of: magic_block (a magic block that "
            "shakes and bursts), fire, wind, lightning (in that character's hands), grow (becomes a giant), shrink (becomes tiny), normal_size, "
            "samosa (appears in the hand), shake (the ground), burst, dust, hearts, confetti. Growing and shrinking last until normal_size. When a "
            "line or action says that something magical happens, that scene MUST have its effect. Things people hold or see are props of kind ball, "
            "sword, treasure_chest, rocket, gift, coin, map, crown, apple, key, box, balloon, star or trophy; attach_to is the id of the character "
            "who holds it. Put 2 to 4 actors in a scene, everybody who speaks or is spoken to, each with the pose and expression of that moment. "
            "Use the show's own cast only."
        ),
        "hybrid": (
            "VIDEO TYPE: HYBRID MULTI-ENGINE. Mix 2D animated character interaction beats, cinematic illustrated hero reveals, "
            "and crisp motion-graphic beats where each fits the story moment best."
        ),
    }.get(spec["video_type"], "")
    return f"{SCRIPT_SYSTEM_BASE}\n\n{guidance}"


SCRIPT_SYSTEM = SCRIPT_SYSTEM_BASE

VOICE_PERFORMANCE_GUIDANCE = (
    "VOICE PERFORMANCE: give every scene lines: [{speaker, text, emotion, intensity, pace}] that together say exactly "
    "the scene's narration, in order (narration must equal the lines' text joined with spaces). speaker is 'narrator' or "
    "a character id; when a character speaks, put only their spoken words in that line (no 'she said'). Use real "
    "dialogue between characters wherever the story has an exchange, and keep narration for description. "
    "emotion is one word such as neutral, happy, excited, curious, surprised, scared, sad, angry, calm, whisper, "
    "mysterious, serious, determined, laughing; intensity is 0.0 to 1.0; pace is slow, normal or fast "
    "(fast for action and climax, slow for sad or suspenseful moments). Give every character a voice "
    "{gender (female|male|neutral), age (child|young|adult|elder)} that matches who they are."
)


def _format_choice(db, channel, requested: str | None, *, explicit, configured, sources: dict, series: str, title: str, seed: str) -> dict:
    """Which video format this script uses, and why (shown in the UI and used by analytics)."""

    from app.modules.video_types import RENDERABLE_VIDEO_TYPES
    from app.modules.video_types.chooser import choose_video_type

    if requested in RENDERABLE_VIDEO_TYPES:
        if explicit:
            return {"video_type": requested, "basis": "request", "reason": "Chosen for this draft"}
        if configured:
            source = sources.get("production_style") or {}
            return {"video_type": requested, "basis": source.get("kind", "config"),
                    "reason": f"Set by {source.get('name', 'the format settings')}"}
        return {"video_type": requested, "basis": "channel", "reason": "Channel default format"}
    return choose_video_type(db, channel, series=series, title=title, seed=seed)


# How specific each settings level is (lower wins): a topic's own format beats a channel template,
# a series template beats a category preference (docs/video-templates-ux-flow.md section 3).
_LEVEL_RANK = {"request": 0, "story": 1, "topic": 2, "series": 3, "category": 4, "template": 5, "channel": 5,
               "channel_format": 6}


def _setting_beats_template(sources: dict, configured_type: str | None, template_level: str) -> bool:
    """True when a format set on a more specific level than the template's should win."""

    if not configured_type:
        return False
    kind = (sources.get("production_style") or {}).get("kind", "channel")
    if kind == "template":
        return False  # the format came from the template itself
    return _LEVEL_RANK.get(kind, 5) < _LEVEL_RANK.get(template_level, 5)


def _pattern_detail(kind: str, payload: dict) -> str:
    """The concrete evidence behind a recommendation, so the model sees the winning hook itself."""

    if kind == "hook" and (payload.get("hooks") or payload.get("hook")):
        hooks = [str(item)[:200] for item in (payload.get("hooks") or [payload["hook"]])][:3]
        quoted = " | ".join(f'"{item}"' for item in hooks)
        return f" Best-retained opening lines (copy their rhythm and tension, not their words): {quoted}"
    if kind == "structure" and payload.get("beats"):
        return " Winning beat order: " + " → ".join(str(b) for b in payload["beats"][:8])
    if kind == "topic_seed" and payload.get("keywords"):
        return " Audience keywords: " + ", ".join(str(k) for k in payload["keywords"][:6])
    return ""


def pattern_brief(db, channel_id: uuid.UUID) -> str:
    lines = []
    for kind in ("structure", "hook", "topic_seed"):
        recommendation = db.scalars(
            select(AIRecommendation)
            .where(
                AIRecommendation.channel_id == channel_id,
                AIRecommendation.kind == kind,
            )
            .order_by(AIRecommendation.created_at.desc())
        ).first()
        if recommendation:
            lines.append(f"{kind}: {recommendation.summary}{_pattern_detail(kind, recommendation.payload or {})}")
    if not lines:
        return "No performance pattern yet. Invent a fresh angle."
    return "Borrow the pattern, never the previous title.\n" + "\n".join(lines)


def draft_topic(db, channel_id: uuid.UUID, topic_id: uuid.UUID, *, lock: bool = False) -> TopicIdea:
    topic = db.get(TopicIdea, topic_id, with_for_update=lock, populate_existing=lock)
    if topic is None or topic.channel_id != channel_id:
        raise AppError("Topic not found", 404)
    if topic.status != "accepted":
        raise AppError("Accept the topic before writing a script", 409)
    active = db.scalars(
        select(Script.id).where(
            Script.topic_id == topic.id,
            Script.status.in_(("draft", "approved")),
        )
    ).first()
    if active:
        raise AppError("This topic already has an active script", 409)
    return topic


def draft_story(db, channel_id: uuid.UUID, topic_id: uuid.UUID, story_id: uuid.UUID, *, lock: bool = False,
                replaces: uuid.UUID | None = None) -> tuple[TopicIdea, Story]:
    topic = db.get(TopicIdea, topic_id, with_for_update=lock, populate_existing=lock)
    if topic is None or topic.channel_id != channel_id:
        raise AppError("Topic not found", 404)
    if topic.status not in ("accepted", "scripted"):
        raise AppError("Accept the topic before writing a script", 409)
    story = db.get(Story, story_id, populate_existing=lock)
    if story is None or story.channel_id != channel_id or story.topic_id != topic.id:
        raise AppError("Story not found", 404)
    if story.status != "approved":
        raise AppError("Approve the story before writing its script", 409)
    active = db.scalars(
        select(Script.id).where(Script.story_id == story.id, Script.status.in_(("draft", "approved")),
                                *([Script.id != replaces] if replaces else []))
    ).first()
    if active:
        raise AppError("This story already has an active script", 409)
    return topic, story


def draft_target(db, channel_id, topic_id, story_id=None, *, lock: bool = False, replaces=None) -> tuple[TopicIdea, Story | None]:
    if story_id is not None:
        return draft_story(db, channel_id, topic_id, story_id, lock=lock, replaces=replaces)
    return draft_topic(db, channel_id, topic_id, lock=lock), None


def _story_brief(story: Story) -> dict:
    return {
        "title": story.title,
        "summary": story.summary,
        "concept": story.concept,
        "opening_hook": story.hook,
        "characters": story.characters or [],
        "setting": story.setting,
        "progression": story.progression or [],
        "conflict": story.conflict,
        "climax": story.climax,
        "ending": story.ending,
        "content_nature": story.content_nature,
        "estimated_duration_s": story.estimated_duration_s,
    }


def _rewrite_brief(db, story: Story, replaces: uuid.UUID | None, guidance: str, auto: bool = False) -> dict:
    brief = _story_brief(story)
    old = db.get(Script, replaces) if replaces else None
    if old is not None:
        brief["rewrite"] = {
            "task": "Write this story again with clearly different lines. The owner's wish comes first.",
            "owner_wish": guidance, "lines_not_to_repeat": (old.narration or "")[:1200],
        } if not auto else {
            "task": "The first script of this story was too weak. Write it again: a clear want, one plan or misunderstanding, "
                    "a surprise, and a last line that is a real joke or, in a devotional story, the lesson.",
            "problems_to_fix": guidance, "lines_not_to_repeat": (old.narration or "")[:1200],
        }
    return brief


def generate_script(
    db,
    topic_id: uuid.UUID,
    llm="auto",
    *,
    draft_run_id: uuid.UUID | None = None,
    video_type: str | None = None,
    render_config: dict | None = None,
    story_id: uuid.UUID | None = None,
    template_id: uuid.UUID | None = None,
    replaces: uuid.UUID | None = None,
    guidance: str = "",
    auto_rewrite: bool = False,
) -> Script:
    from app.modules.content_config.service import prompt_brief, render_config_for, resolve_config
    from app.modules.templates.service import resolve_template, template_brief

    channel = current_channel(db)
    topic, story = draft_target(db, channel.id, topic_id, story_id, replaces=replaces)
    assert_script_cap(db, channel)
    content_config = resolve_config(db, channel, topic=topic, story=story)["config"]
    if content_config.get("format") == "long":
        raise AppError("Long-form scripts aren't supported by the renderer yet. Switch this topic's format to Shorts.", 422)

    def report(phase: str) -> None:
        checkpoint()
        label, percent = _DRAFT_STEPS.get(phase, (phase, None))
        work_progress(label, percent)
        if draft_run_id is not None:
            _advance_draft(db, draft_run_id, phase=phase)
            db.commit()
            run = db.get(ScriptDraftRun, draft_run_id, populate_existing=True)
            if run is not None:
                publish_event(
                    build_event(
                        EventType.SCRIPT_DRAFT_PROGRESS,
                        channel_id=run.channel_id,
                        entity_type="script_draft",
                        entity_id=run.id,
                        payload=draft_run_out(run),
                    )
                )

    profile = channel_profile(db, channel)
    audience = content_config.get("target_audience") or (profile.audience if profile else "General English-speaking audience")
    language = content_config.get("language") or narration_language(channel)
    configured_type = content_config.get("video_type") if content_config.get("video_type") != "auto" else None
    requested_type = (
        video_type
        or (render_config or {}).get("video_type")
        or configured_type
        or getattr(channel, "default_video_type", "2d_animated")
    )
    subject = story.title if story else topic.title
    sources = resolve_config(db, channel, topic=topic, story=story)["sources"]
    template = resolve_template(db, channel, topic=topic, story=story, explicit_id=template_id)
    explicit_type = video_type or (render_config or {}).get("video_type")
    if template is not None and not explicit_type and not _setting_beats_template(sources, configured_type, template.level):
        format_choice = {"video_type": template.video_type, "basis": "template", "reason": template.reason}
    else:
        format_choice = _format_choice(
            db, channel, requested_type, explicit=explicit_type,
            configured=configured_type, sources=sources,
            series=topic.series or "", title=subject or "", seed=str(story.id if story else topic.id),
        )
    resolved_video_type = format_choice["video_type"]
    content_config = {**content_config, "format_choice": format_choice}
    merged_rc = {**render_config_for(db, channel, content_config), **(render_config or {})}
    resolved_render_config = default_render_config(
        merged_rc,
        video_type=resolved_video_type,
    ).model_dump()
    model = maybe_llm("script.scenes") if llm == "auto" else llm
    two_step = get_settings().script_two_step and model is not None
    writer = (maybe_llm("script.write") if llm == "auto" else model) if two_step else None
    examples = _good_examples(db, topic) if language == "hi" else []
    if model is None:
        from app.modules.script_generation.fallback import build_template_script

        if language == "hi":
            raise AppError("Configure a script model to generate a Hindi draft", 422)
        report("using_template")
        payload = build_template_script(
            subject, topic.series or "what_if", (story.summary if story else topic.angle) or "", audience,
        )
    else:
        try:
            payload = _from_model(
                db, channel.id, topic, audience, model, pattern_brief(db, channel.id),
                language=language,
                visual_style=(template.spec.look.art_style if template else "") or (profile.visual_style if profile else ""),
                voice_style=content_config.get("voice_style") or (profile.voice_style if profile else ""),
                video_type=resolved_video_type,
                report=report,
                story=_rewrite_brief(db, story, replaces, guidance, auto_rewrite) if story else None,
                preferences={**prompt_brief(content_config), **({"template": template_brief(template)} if template else {})},
                enhanced=(getattr(channel, "pipeline_version", None) or "v1") == "v2",
                writer=writer,
                made_for_kids=bool(channel.made_for_kids),
                examples=examples,
            )
        finally:
            for client in {id(model): model, id(writer): writer}.values():
                close = getattr(client, "close", None)
                if close and llm == "auto":
                    close()
    if getattr(writer or model, "answered_locally", False):
        content_config = {**content_config, "written_locally": True}  # never produced without a person reading it
    cast = _cast_for(db, topic)
    if cast:
        from app.modules.series.service import lock_cast

        payload = lock_cast(payload, cast)
    parsed = ScriptPayload.model_validate(
        {
            **payload,
            "language": language,
            "video_type": resolved_video_type,
            "render_config": resolved_render_config,
            "template": template.snapshot() if template else None,
        }
    )
    parsed = plan_story_assets(parsed, resolved_video_type)
    if resolved_video_type == "block_world":
        from app.modules.video_rendering.block_world.director import add_missing_effects

        add_missing_effects(parsed)
    report("saving")
    channel = db.get(Channel, channel.id, with_for_update=True, populate_existing=True)
    topic, story = draft_target(db, channel.id, topic_id, story_id, lock=True, replaces=replaces)
    if replaces is not None:
        old = db.get(Script, replaces, with_for_update=True, populate_existing=True)
        if old is None or old.status != "draft":
            raise AppError("The old script changed while the new one was being written, so the old one is kept.", 409)
        old.status, old.updated_at = "rejected", utcnow()
        for row in db.scalars(select(Episode).where(Episode.script_id == old.id)):
            row.state = "rejected"
    assert_script_cap(db, channel)
    if story is None:
        story = _legacy_story(db, channel.id, topic, parsed)
    version = (db.scalar(select(func.count()).select_from(Script).where(Script.story_id == story.id)) or 0) + 1
    script = Script(
        channel_id=channel.id,
        topic_id=topic.id,
        status="draft",
        title=parsed.title,
        narration=parsed.narration,
        payload=parsed.model_dump(),
        video_type=parsed.video_type,
        render_config=(parsed.render_config.model_dump() if parsed.render_config else resolved_render_config),
        facts_acknowledged=False,
        story_id=story.id,
        version=version,
        content_config=content_config,
    )
    db.add(script)
    db.flush()
    _sync_characters(db, channel.id, parsed)
    episode = Episode(
        channel_id=channel.id,
        script_id=script.id,
        topic_id=topic.id,
        state="draft",
        format="short",
        video_type=parsed.video_type,
        render_config=(parsed.render_config.model_dump() if parsed.render_config else resolved_render_config),
    )
    db.add(episode)
    topic.status = "scripted"
    if draft_run_id is not None:
        _advance_draft(db, draft_run_id, status="completed", phase="ready", script_id=script.id)
    db.commit()
    db.refresh(script)
    db.refresh(episode)
    if draft_run_id is not None:
        run = db.get(ScriptDraftRun, draft_run_id, populate_existing=True)
        if run is not None:
            publish_event(
                build_event(
                    EventType.SCRIPT_DRAFT_COMPLETED,
                    channel_id=channel.id,
                    entity_type="script_draft",
                    entity_id=run.id,
                    payload={
                        "run": draft_run_out(run),
                        "script_id": str(script.id),
                        "episode_id": str(episode.id),
                    },
                )
            )
    return script


def _good_examples(db, topic: TopicIdea) -> list[dict]:
    """Two good Shorts of the same comedy show, for the writer to learn from."""

    from app.models import Series
    from app.modules.script_generation.review import good_shorts, lines_of

    series = db.get(Series, topic.series_id) if topic.series_id else None
    if series is None or series.content_nature != "fiction":
        return []
    return [{"title": row.title, "lines": [f"{who}: {text}" for who, text in lines_of(row.payload or {})]}
            for row in good_shorts(db, series.id)]


def _cast_for(db, topic: TopicIdea) -> list:
    """The series cast for this topic, if the topic belongs to a series."""

    if not getattr(topic, "series_id", None):
        return []
    from app.models import Series
    from app.modules.series.service import series_cast

    series = db.get(Series, topic.series_id)
    return series_cast(db, series) if series is not None else []


def _legacy_story(db, channel_id: uuid.UUID, topic: TopicIdea, parsed: ScriptPayload) -> Story:
    """Scripts drafted straight from a topic still get a Story so every script has one."""

    arc = parsed.story_arc
    story = Story(
        channel_id=channel_id,
        topic_id=topic.id,
        status="approved",
        source="legacy",
        title=parsed.title,
        summary=(parsed.description or "")[:1200],
        concept=topic.angle or "",
        hook=parsed.hook,
        characters=[
            {"name": c.name, "kind": "custom", "description": c.appearance_prompt or c.personality or "", "role": c.role}
            for c in parsed.characters
        ],
        setting=arc.introduction if arc else "",
        progression=[scene.narration for scene in parsed.scenes][:8],
        conflict=arc.development if arc else "",
        climax=arc.climax if arc else "",
        ending=parsed.ending,
        estimated_duration_s=parsed.duration_target_seconds,
        content_nature="factual" if parsed.fact_claims else "fiction",
        production_style={}, config_overrides={}, quality_flags=[], score_breakdown={},
        approved_at=utcnow(),
    )
    db.add(story)
    db.flush()
    return story


def _sync_characters(db, channel_id: uuid.UUID, parsed: ScriptPayload) -> None:
    """Persist original story characters into the channel character registry."""
    for spec in parsed.characters:
        slug = f"{spec.id}-{spec.name.lower().replace(' ', '-')}"[:60]
        existing = db.scalars(
            select(Character).where(Character.channel_id == channel_id, Character.slug == slug)
        ).first()
        palette = {
            "outfit_color": spec.outfit_color or spec.color,
            "accent": spec.accent,
            "skin_color": spec.skin_color,
            "hair_style": spec.hair_style,
            "hair_color": spec.hair_color,
            "accessory": spec.accessory,
        }
        if existing is not None and existing.is_cast:
            continue  # the character bible is edited by the owner, never by a script
        if existing is None:
            if db.scalars(select(Character).where(
                Character.channel_id == channel_id, Character.is_cast.is_(True), Character.name == spec.name,
            )).first():
                continue
            db.add(
                Character(
                    channel_id=channel_id,
                    slug=slug,
                    name=spec.name,
                    rig_type=spec.rig_type,
                    palette=palette,
                    appearance_prompt=spec.appearance_prompt,
                    voice_profile=spec.voice.model_dump() if spec.voice else None,
                )
            )
        else:
            if spec.voice:
                existing.voice_profile = spec.voice.model_dump()
            existing.palette = palette
            existing.rig_type = spec.rig_type
            existing.appearance_prompt = spec.appearance_prompt or existing.appearance_prompt
            existing.updated_at = utcnow()


_DRAFT_STEPS = {"using_template": ("Reading the template", 10), "writing": ("Writing the spoken lines", 15),
                "directing": ("Planning the scenes", 45), "checking": ("Checking the script", 75),
                "revising": ("Improving the script", 80), "saving": ("Saving", 95)}


def _advance_draft(db, draft_run_id: uuid.UUID, **values) -> None:
    changed = db.execute(
        update(ScriptDraftRun)
        .where(ScriptDraftRun.id == draft_run_id, ScriptDraftRun.status == "running")
        .values(updated_at=utcnow(), **values)
        .execution_options(synchronize_session=False)
    )
    if changed.rowcount != 1:
        raise AppError("This draft attempt expired. Retry to start a fresh one.", 409)


def update_script(db, script_id: uuid.UUID, payload: dict) -> Script:
    from app.modules.script_generation.review import owner_has_it

    channel = current_channel(db)
    script = _script(db, channel.id, script_id)
    if script.status != "draft":
        raise AppError("Only a draft script can be edited", 409)
    parsed = _validate_draft(payload)
    old_scenes = script.payload.get("scenes") or []
    spoken_lines_changed = [scene.narration for scene in parsed.scenes] != [
        scene.get("narration") for scene in old_scenes
    ]
    if not spoken_lines_changed and any(
        payload.get(field) not in (None, script.payload.get(field), getattr(parsed, field))
        for field in ("hook", "narration", "ending")
    ):
        raise AppError("Edit the spoken lines in the beat sheet to update the narration, hook, or ending", 422)
    parsed.language = parsed.spoken_language
    script.payload = parsed.model_dump()
    script.title = parsed.title
    script.narration = parsed.narration
    script.video_type = parsed.video_type
    if parsed.render_config is not None:
        script.render_config = parsed.render_config.model_dump()
    script.facts_acknowledged = False
    script.updated_at = utcnow()
    owner_has_it(script, "You changed this script. Approve it when it is ready.")
    episode = db.scalars(select(Episode).where(Episode.script_id == script.id)).first()
    if episode is not None:
        episode.video_type = parsed.video_type
        if parsed.render_config is not None:
            episode.render_config = parsed.render_config.model_dump()
    db.commit()
    db.refresh(script)
    return script


def approve_script(db, script_id: uuid.UUID, facts_acknowledged: bool) -> Script:
    channel = current_channel(db)
    script = _script(db, channel.id, script_id)
    if script.status != "draft":
        raise AppError("Only a draft script can be approved", 409)
    parsed = _validate_draft(script.payload)
    parsed.language = parsed.spoken_language
    if parsed.language == "hi" and not all(contains_devanagari(scene.narration) for scene in parsed.scenes):
        raise AppError("Review every Hindi spoken line in Devanagari before approval", 422)
    if parsed.fact_claims and not facts_acknowledged:
        raise AppError("Acknowledge the fact claims before approval")
    script.payload = parsed.model_dump()
    script.narration = parsed.narration
    script.status = "approved"
    script.facts_acknowledged = bool(facts_acknowledged)
    script.updated_at = utcnow()
    episode = _episode_for_script(db, script.id)
    if episode is None:
        episode = Episode(
            channel_id=channel.id,
            script_id=script.id,
            topic_id=script.topic_id,
            state="script_approved",
            format="short",
        )
        db.add(episode)
    elif episode.state == "draft":
        episode.state = "script_approved"
    else:
        raise AppError("This script can no longer be approved", 409)
    _write_script_file(script)
    db.commit()
    db.refresh(script)
    db.refresh(episode)
    _emit_script_status_changed(script, episode)
    return script


def _emit_script_status_changed(script: Script, episode: Episode | None) -> None:
    publish_event(
        build_event(
            EventType.SCRIPT_STATUS_CHANGED,
            channel_id=script.channel_id,
            entity_type="script",
            entity_id=script.id,
            payload={
                "script_id": str(script.id),
                "topic_id": str(script.topic_id),
                "story_id": str(script.story_id) if script.story_id else None,
                "status": script.status,
                "episode_id": str(episode.id) if episode else None,
                "episode_state": episode.state if episode else None,
            },
        )
    )
    if episode is not None:
        publish_event(
            build_event(
                EventType.EPISODE_STATE_CHANGED,
                channel_id=episode.channel_id,
                entity_type="episode",
                entity_id=episode.id,
                payload=episode_out(episode, script.title),
            )
        )


DISCARDABLE_STATES = {"draft", "script_approved", "qc_failed", "qc_passed", "approved_for_upload"}


def reject_script(db, script_id: uuid.UUID) -> Script:
    channel = current_channel(db)
    script = _script(db, channel.id, script_id)
    if script.status not in {"draft", "approved"}:
        raise AppError("This script is already closed", 409)
    episode = _episode_for_script(db, script.id)
    job = None
    if episode is not None:
        from app.models import PublishingJob

        job = db.scalars(select(PublishingJob).where(PublishingJob.episode_id == episode.id)).first()
    # A finished video can still be thrown away until its upload starts: nothing of it is on YouTube yet.
    if episode and episode.state not in DISCARDABLE_STATES:
        raise AppError("This video has already moved past review", 409)
    if job is not None and (job.youtube_video_id or job.status == "uploading"):
        raise AppError("This video is already uploading or on YouTube; remove it there instead", 409)
    script.status = "rejected"
    script.updated_at = utcnow()
    if job is not None:
        job.status = "cancelled"
        job.detail = "Discarded before upload"
    if episode:
        episode.state = "rejected"
    topic = db.get(TopicIdea, script.topic_id)
    others = db.scalars(select(Script.id).where(
        Script.topic_id == script.topic_id, Script.id != script.id, Script.status.in_(("draft", "approved")),
    )).first()
    if topic and topic.status == "scripted" and others is None:
        topic.status = "accepted"
    db.commit()
    db.refresh(script)
    if episode is not None:
        db.refresh(episode)
    _emit_script_status_changed(script, episode)
    return script


def reopen_script(db, script_id: uuid.UUID) -> Script:
    from app.modules.script_generation.review import owner_has_it

    channel = current_channel(db)
    script = _script(db, channel.id, script_id)
    episode = db.scalars(
        select(Episode).where(Episode.script_id == script.id).with_for_update().execution_options(populate_existing=True)
    ).first()
    if script.status != "approved" or episode is None or episode.state not in {"script_approved", "qc_failed", "qc_passed"}:
        raise AppError("Reopen an approved script before approving its video for upload", 409)
    script.status = "draft"
    script.facts_acknowledged = False
    owner_has_it(script, "You sent it back. Change it, then approve it.")
    script.updated_at = utcnow()
    episode.state = "draft"
    episode.error = None
    episode.qc_report = None
    episode.render_progress = None
    episode.duration_seconds = None
    episode.video_path = episode.audio_path = episode.caption_path = episode.thumbnail_path = None
    db.commit()
    db.refresh(script)
    db.refresh(episode)
    _emit_script_status_changed(script, episode)
    return script


def _validate_draft(payload: dict) -> ScriptPayload:
    try:
        return ScriptPayload.model_validate(payload)
    except ValidationError as exc:
        raise AppError(_validation_message(exc), 422) from exc


def _validation_message(exc: ValidationError) -> str:
    errors = exc.errors(include_url=False, include_input=False, include_context=False)
    messages = [error["msg"].removeprefix("Value error, ") for error in errors]
    return " ".join(dict.fromkeys(messages))


def _normalize_model_script(
    payload: dict, topic: str, series: str, audience: str, language: NarrationLanguage
) -> dict:
    raw_scenes = payload.get("scenes") or payload.get("beats") or []
    scenes = []
    for scene in raw_scenes:
        if not isinstance(scene, dict):
            continue
        duration = scene.get("duration_seconds", scene.get("duration", scene.get("seconds", 2.8)))
        try:
            duration = float(duration)
        except (TypeError, ValueError):
            duration = 2.8
        headline = str(scene.get("on_screen_text") or scene.get("headline") or scene.get("text") or "")
        visual_prompt = str(scene.get("visual_prompt") or scene.get("image_prompt") or "").strip()
        line = str(scene.get("narration") or scene.get("spoken") or scene.get("line") or "").strip()
        role = "image" if not scenes else _role(scene, visual_prompt)
        if role == "image" and len(visual_prompt) < 8:
            visual_prompt = (
                f"Vertical illustration for this story about {topic}. "
                f"Show the action from this beat: {line} "
                "Use a clear subject and composition, with no written text or logos."
            )
        scenes.append(
            {
                "visual_prompt": visual_prompt,
                "narration": line,
                "duration_seconds": duration,
                "on_screen_text": headline.strip()[:60],
                "visual_role": role,
                "motion": scene.get("motion") if scene.get("motion") in {"zoom_in", "zoom_out", "pan_left", "snap"} else "zoom_in",
                "engine": scene.get("engine") or "auto",
                "story_beat": scene.get("story_beat"),
                "setting_description": str(scene.get("setting_description") or "")[:320],
                "action_description": str(scene.get("action_description") or "")[:320],
                "camera_angle": scene.get("camera_angle") or "medium",
                "dialogue_speaker": scene.get("dialogue_speaker"),
                "music_mood": str(scene.get("music_mood") or "")[:40],
                "background_id": scene.get("background_id"),
                "actors": scene.get("actors") if isinstance(scene.get("actors"), list) else [],
                "props": scene.get("props") if isinstance(scene.get("props"), list) else [],
                "camera": scene.get("camera") if isinstance(scene.get("camera"), dict) else None,
                "transition_in": scene.get("transition_in") or "cut",
                "sfx": scene.get("sfx") if isinstance(scene.get("sfx"), list) else [],
                "lines": scene.get("lines") if isinstance(scene.get("lines"), list) else [],
            }
        )
    narration = " ".join(scene["narration"] for scene in scenes)
    voice = payload.get("voice") if isinstance(payload.get("voice"), dict) else {}
    payload.update(
        {
            "topic": payload.get("topic") or topic,
            "series": payload.get("series") or series,
            "audience": payload.get("audience") or audience,
            "language": language,
            "format": "short",
            "generator": "llm",
            "scenes": scenes,
            "duration_target_seconds": min(58, max(15, int(payload.get("duration_target_seconds") or 34))),
            "voice": {
                "tone": str(voice.get("tone") or "conversational"),
                "speed": str(voice.get("speed") or "natural"),
                "emotion": str(voice.get("emotion") or "curious"),
            },
            "cta": str(payload.get("cta") or ("अगली कहानी के लिए जुड़ें।" if language == "hi" else "Follow for the next story.")),
            "title": str(payload.get("title") or topic)[:100],
            "description": str(payload.get("description") or narration)[:2000],
            "tags": payload.get("tags") or ["facts"],
            "thumbnail_concept": str(payload.get("thumbnail_concept") or "One clear illustration of the first action"),
            "fact_claims": payload.get("fact_claims") or [],
        }
    )
    return payload


def _role(scene: dict, visual_prompt: str) -> str:
    role = str(scene.get("visual_role") or scene.get("role") or "").strip().lower().replace("-", "_")
    if role in {"image", "graphic", "punch_in"}:
        return role
    return "image" if len(visual_prompt) >= 8 else "graphic"


def _from_model(
    db, channel_id, topic: TopicIdea, audience: str, model, patterns: str, *,
    language: NarrationLanguage, visual_style: str, voice_style: str, video_type: str = "2d_animated", report,
    story: dict | None = None, preferences: dict | None = None, enhanced: bool = False, writer=None,
    made_for_kids: bool = False, examples: list[dict] | None = None,
) -> dict:
    from app.modules.script_generation.writer import DIRECTOR_RULE, merge_written, write_lines

    banned = ", ".join(BLOCKLIST[:12])
    system_prompt = _script_system_for(video_type)
    if enhanced or writer is not None:
        system_prompt += "\n\n" + VOICE_PERFORMANCE_GUIDANCE
    if story:
        system_prompt += (
            "\n\nSTORY BRIEF: Script exactly the supplied story brief. Keep its title idea, opening hook, cast, setting, "
            "beats, conflict, climax and ending. Every character in characters must come from the brief, with matching "
            "appearance, clothing, colours, proportions and personality in every scene. Do not add unrelated characters, "
            "props or reused assets. Follow production_preferences for duration, narration, music, sound effects and subtitles."
        )
    user = json.dumps(
        {
            "topic": topic.title,
            "story": story,
            "production_preferences": preferences or {},
            "angle": topic.angle,
            "source_urls": topic.source_urls or [],
            "series": topic.series,
            "video_type": video_type,
            "pipeline_spec": get_pipeline_spec(video_type),
            "audience": audience,
            "language": "Hindi (Devanagari)" if language == "hi" else "English",
            "visual_style": visual_style,
            "voice_style": voice_style,
            "patterns": patterns,
            "banned_terms": banned,
            "format": "short",
            "generator": "llm",
        },
        ensure_ascii=False,
    )
    written = None
    if writer is not None:
        written = write_lines(db, channel_id, topic, writer, {
            "topic": topic.title, "story": story, "angle": topic.angle, "audience": audience,
            "language": "Hindi (Devanagari)" if language == "hi" else "English", "voice_style": voice_style,
            "production_preferences": preferences or {}, "patterns": patterns, "banned_terms": banned,
            "made_for_kids": made_for_kids, "opening_rule": _opening_rule(db, channel_id),
            **({"good_examples": examples, "free_plot": bool((topic.automation or {}).get("slot"))} if examples else {}),
        }, language=language, video_type=video_type, report=report)
        system_prompt += "\n\n" + DIRECTOR_RULE
        brief = json.loads(user)
        if examples and (topic.automation or {}).get("slot") and brief.get("story"):  # the lines may tell it differently
            from app.modules.script_generation.writer import IDEA_FIELDS

            brief["story"] = {key: value for key, value in brief["story"].items() if key in IDEA_FIELDS}
        user = json.dumps({**brief, "written_script": written}, ensure_ascii=False)
    last_error = "The model did not return a valid script"
    result = None
    linted, linted_count = None, 0
    for _attempt in range(3):
        prompt = user if result is None else user + f"\n\nThe previous JSON failed validation: {last_error}. Return corrected JSON."
        report(("directing" if written is not None else "writing") if result is None else "revising")
        result = model.complete(system_prompt, prompt)
        record_usage(
            db,
            channel_id=channel_id,
            provider=getattr(result, "provider", "openai"),
            operation="script",
            units=result.input_tokens + result.output_tokens,
            estimated_cost_usd=llm_cost(result.input_tokens, result.output_tokens, getattr(result, "provider", None), result.model),
            detail={"model": result.model, "topic_id": str(topic.id), "step": "direct" if written else "single"},
        )
        report("checking")
        try:
            payload = extract_json(result.text)
            if isinstance(payload, list) and payload:
                payload = payload[0]
            if not isinstance(payload, dict):
                raise ValueError("Expected a script object")
            if written is not None:
                try:
                    payload = merge_written(payload, written)
                except ValueError as exc:
                    last_error = str(exc)
                    continue
            payload = _normalize_model_script(payload, topic.title, topic.series or "what_if", audience, language)
            parsed, repairs = validate_with_repair(ScriptPayload, payload)
            if repairs:
                logger.info("Repaired %d script fields from the writing model: %s", len(repairs), "; ".join(repairs[:12]))
        except ValidationError as exc:
            last_error = _validation_message(exc)
            continue
        except (TypeError, ValueError, OverflowError) as exc:
            logger.warning("Unusable script data from the writing model (%s: %s); reply began: %.160r",
                           type(exc).__name__, exc, result.text)
            last_error = "The writing model returned unusable script data."
            continue
        hindi_lines = [contains_devanagari(scene.narration) for scene in parsed.scenes]
        stray = "".join(foreign_letters(text) for scene in parsed.scenes
                        for text in (scene.narration, scene.on_screen_text, *(line.text for line in scene.lines)))
        if language == "hi" and not all(hindi_lines):
            last_error = "Write every spoken beat in Hindi using Devanagari."
        elif language == "hi" and stray:
            # A word in another script (Urdu "طرف" in a Hindi line) breaks captions and the voice
            last_error = f"Write Hindi only in Devanagari; replace the words written in another script ({stray[:20]})."
        elif language == "en" and all(hindi_lines):
            last_error = "Write the spoken beats in English."
        else:
            problems = lint_script(parsed, language)
            if problems and linted is None:
                # One more pass to fix them; if the second draft is worse, the first one is kept.
                linted, linted_count = parsed, len(problems)
                last_error = "Fix these script problems: " + " ".join(problems[:6])
                continue
            if linted is not None and len(problems) > linted_count:
                return linted.model_dump()
            return parsed.model_dump()
    if linted is not None:
        return linted.model_dump()
    raise AppError(f"Script generation failed: {last_error}")


def assert_script_cap(db, channel, *, reserve_pending: bool = False) -> None:
    start = ist_day_start()
    count = db.scalar(select(func.count()).select_from(Script).where(
        Script.channel_id == channel.id, Script.created_at >= start,
    ))
    if reserve_pending:
        count += db.scalar(select(func.count()).select_from(ScriptDraftRun).where(
            ScriptDraftRun.channel_id == channel.id, ScriptDraftRun.status.in_(("queued", "running")),
        ))
    if count >= channel.daily_script_cap:
        raise AppError(
            f"Daily script cap of {channel.daily_script_cap} is reached",
            429,
        )


def _write_script_file(script: Script) -> None:
    root = ensure_storage()
    path = root / "scripts" / f"{script.id}.json"
    path.write_text(json.dumps(script.payload, indent=2), encoding="utf-8")


def _script(db, channel_id, script_id) -> Script:
    script = db.get(Script, script_id)
    if script is None or script.channel_id != channel_id:
        raise AppError("Script not found", 404)
    return script


def _episode_for_script(db, script_id) -> Episode | None:
    return db.scalars(select(Episode).where(Episode.script_id == script_id)).first()


def script_file(script_id: uuid.UUID) -> Path:
    return get_settings().storage_path / "scripts" / f"{script_id}.json"


def _opening_rule(db, channel_id) -> str:
    """From this channel's retention curves: how short the first scene must be. Never blocks writing."""

    try:
        from app.modules.analytics.dropoff import channel_drop_off, opening_rule

        return opening_rule(channel_drop_off(db, channel_id))
    except Exception:
        logger.warning("Opening rule unavailable", exc_info=True)
        return ""
