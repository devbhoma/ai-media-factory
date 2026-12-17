"""Video templates: built-ins from YAML, user copies, versions, and which template a video uses.

Built-in templates live in builtin/*.yaml (reviewed in git like code). Each channel gets its own row per
built-in (so topics and series can point at it), refreshed when the YAML's version goes up. Users copy a
template to customise it; every save of a spec adds a revision, and scripts pin (template, version).

Which template a video uses (most specific explicit choice wins):
    this draft > story > topic > series > channel default > derived from the channel's default format
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import ValidationError
from sqlalchemy import select

from app.core.errors import AppError
from app.core.time import utcnow
from app.models import Channel, ContentTemplate, Series, Story, TemplateRevision, TopicIdea
from app.modules.templates.spec import ENGINE_VIDEO_TYPE, TemplateSpec, content_config_of

BUILTIN_DIR = Path(__file__).with_name("builtin")

# The channel's old default format -> the built-in template that replaces it when no default is set.
FORMAT_TO_TEMPLATE = {
    "storybook": "toon_explainer",
    "2d_animated": "toon_explainer",
    "cartoon": "toon_explainer",
    "hybrid": "toon_explainer",
    "auto": "toon_explainer",
    "image_to_video": "kids_3d_adventure",
    "image_based": "kids_3d_adventure",
    "3d_animated": "kids_3d_adventure",
    "motion_graphics": "motion_explainer",
}
DEFAULT_SLUG = "toon_explainer"

LEVEL_LABELS = {
    "request": "Chosen for this draft",
    "story": "Set on this story",
    "topic": "Set on this topic",
    "series": "Series template",
    "channel": "Channel default",
    "channel_format": "Channel default (from its format)",
}


def parse_spec(raw: dict | None) -> TemplateSpec:
    try:
        return TemplateSpec.model_validate(raw or {})
    except ValidationError as exc:
        errors = exc.errors(include_url=False, include_input=False, include_context=False)
        where = ".".join(str(p) for p in errors[0]["loc"]) if errors else ""
        raise AppError(f"Invalid template setting {where}: {errors[0]['msg'] if errors else exc}", 422) from exc


@lru_cache(maxsize=1)
def load_builtins() -> tuple[dict, ...]:
    """The built-in templates from YAML, validated. Raises on a broken file (caught by the tests)."""

    items = []
    for path in sorted(BUILTIN_DIR.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if data.get("engine") not in ENGINE_VIDEO_TYPE:
            raise ValueError(f"{path.name}: unknown engine {data.get('engine')!r}")
        spec = TemplateSpec.model_validate(data.get("spec") or {})
        items.append({**data, "spec": spec.model_dump(mode="json")})
    return tuple(items)


def builtin(slug: str) -> dict | None:
    return next((item for item in load_builtins() if item["slug"] == slug), None)


def is_template(row: ContentTemplate | None) -> bool:
    """A full template (engine + spec), not an older preferences-only profile."""

    return bool(row is not None and row.engine and row.spec is not None)


def _add_revision(db, row: ContentTemplate) -> None:
    exists = db.scalar(select(TemplateRevision.id).where(TemplateRevision.template_id == row.id,
                                                          TemplateRevision.version == row.version))
    if not exists:
        db.add(TemplateRevision(template_id=row.id, version=row.version, engine=row.engine, spec=row.spec))


def sync_builtins(db, channel: Channel, *, commit: bool = True) -> int:
    """Create or refresh this channel's copy of every built-in template. Returns rows created or updated."""

    rows = {row.slug: row for row in db.scalars(select(ContentTemplate).where(
        ContentTemplate.channel_id == channel.id, ContentTemplate.is_builtin.is_(True))).all()}
    taken = set(db.scalars(select(ContentTemplate.name).where(ContentTemplate.channel_id == channel.id)).all())
    changed = 0
    for item in load_builtins():
        row = rows.get(item["slug"])
        if row is not None and row.version >= int(item["version"]):
            continue
        if row is None:
            name = item["name"] if item["name"] not in taken else f"{item['name']} (built-in)"
            row = ContentTemplate(channel_id=channel.id, name=name, slug=item["slug"], is_builtin=True, config={})
            db.add(row)
            taken.add(name)
        row.description = item.get("description", "")
        row.engine = item["engine"]
        row.spec = item["spec"]
        row.version = int(item["version"])
        row.tags = list(item.get("tags") or [])
        row.est_render_s = item.get("est_render_s")
        row.config = content_config_of(row.engine, TemplateSpec.model_validate(row.spec))
        row.status = "active"
        row.updated_at = utcnow()
        db.flush()
        _add_revision(db, row)
        changed += 1
    if changed and commit:
        db.commit()
    elif changed:
        db.flush()
    return changed


def template_by_slug(db, channel: Channel, slug: str) -> ContentTemplate | None:
    sync_builtins(db, channel)
    return db.scalars(select(ContentTemplate).where(ContentTemplate.channel_id == channel.id,
                                                    ContentTemplate.slug == slug)).first()


def get_template(db, channel: Channel, template_id) -> ContentTemplate:
    try:
        key = template_id if isinstance(template_id, uuid.UUID) else uuid.UUID(str(template_id))
    except ValueError as exc:
        raise AppError("Template not found", 404) from exc
    row = db.get(ContentTemplate, key)
    if row is None or row.channel_id != channel.id:
        raise AppError("Template not found", 404)
    return row


def copy_template(db, channel: Channel, template_id, name: str | None = None) -> ContentTemplate:
    """A user's editable copy of any template (built-ins themselves are read-only)."""

    source = get_template(db, channel, template_id)
    base = " ".join((name or f"{source.name} (my copy)").split())[:120]
    taken = set(db.scalars(select(ContentTemplate.name).where(ContentTemplate.channel_id == channel.id)).all())
    final, n = base, 2
    while final in taken:
        final, n = f"{base} {n}"[:120], n + 1
    row = ContentTemplate(channel_id=channel.id, name=final, description=source.description, config=dict(source.config or {}),
                          engine=source.engine, spec=dict(source.spec or {}) if source.spec is not None else None,
                          version=1, is_builtin=False, parent_id=source.id, tags=list(source.tags or []),
                          est_render_s=source.est_render_s, slug=None)
    db.add(row)
    db.flush()
    if is_template(row):
        _add_revision(db, row)
    db.commit()
    db.refresh(row)
    return row


def update_template(db, channel: Channel, template_id, data: dict) -> ContentTemplate:
    row = get_template(db, channel, template_id)
    if row.is_builtin and set(data) - {"status"}:
        raise AppError("Built-in templates can't be edited. Copy it to customise.", 409)
    if "name" in data and data["name"] is not None:
        name = " ".join(str(data["name"]).split())[:120]
        if len(name) < 2:
            raise AppError("Give the template a name", 422)
        clash = db.scalar(select(ContentTemplate.id).where(ContentTemplate.channel_id == channel.id,
                                                           ContentTemplate.name == name))
        if clash and clash != row.id:
            raise AppError("A template with that name already exists", 409)
        row.name = name
    if data.get("description") is not None:
        row.description = str(data["description"])[:1000]
    if "engine" in data and data["engine"] is not None:
        if data["engine"] not in ENGINE_VIDEO_TYPE:
            raise AppError(f"Unknown engine {data['engine']}", 422)
    spec_changed = False
    if data.get("spec") is not None or data.get("engine") is not None:
        engine = data.get("engine") or row.engine or "toon_on_plate"
        spec = parse_spec(data["spec"] if data.get("spec") is not None else row.spec).model_dump(mode="json")
        spec_changed = engine != row.engine or spec != row.spec
        row.engine, row.spec = engine, spec
        row.config = content_config_of(engine, TemplateSpec.model_validate(spec))
    if data.get("status") in {"active", "archived"}:
        row.status = data["status"]
    if spec_changed:
        row.version = (row.version or 0) + 1
        db.flush()
        _add_revision(db, row)
    row.updated_at = utcnow()
    db.commit()
    db.refresh(row)
    return row


def revision_spec(db, row: ContentTemplate, version: int) -> tuple[str, dict]:
    """(engine, spec) of a pinned version; the current one when that version is unknown."""

    rev = db.scalars(select(TemplateRevision).where(TemplateRevision.template_id == row.id,
                                                    TemplateRevision.version == version)).first()
    return (rev.engine, rev.spec) if rev is not None else (row.engine, row.spec)


# ---------------------------------------------------------------- which template a video uses

@dataclass
class ResolvedTemplate:
    row: ContentTemplate
    level: str

    @property
    def reason(self) -> str:
        return f"{LEVEL_LABELS.get(self.level, self.level)}: {self.row.name}"

    @property
    def spec(self) -> TemplateSpec:
        return TemplateSpec.model_validate(self.row.spec or {})

    @property
    def video_type(self) -> str:
        return ENGINE_VIDEO_TYPE.get(self.row.engine or "", "storybook")

    def snapshot(self) -> dict:
        """What a script pins: enough to render the same look later, even if the template changes."""

        return {
            "id": str(self.row.id), "slug": self.row.slug, "name": self.row.name, "version": self.row.version,
            "engine": self.row.engine, "level": self.level, "reason": self.reason,
            "spec": self.spec.model_dump(mode="json"),
        }


def _usable(row: ContentTemplate | None) -> bool:
    return is_template(row) and row.status == "active"


def _row(db, channel: Channel, template_id) -> ContentTemplate | None:
    if not template_id:
        return None
    try:
        row = db.get(ContentTemplate, template_id if isinstance(template_id, uuid.UUID) else uuid.UUID(str(template_id)))
    except ValueError:
        return None
    return row if row is not None and row.channel_id == channel.id else None


def resolve_template(db, channel: Channel, *, topic: TopicIdea | None = None, story: Story | None = None,
                     explicit_id=None, series: Series | None = None) -> ResolvedTemplate | None:
    """The template a video uses and the level that chose it. Archived templates are skipped (next level)."""

    candidates: list[tuple[str, object]] = [("request", explicit_id)]
    if story is not None:
        candidates.append(("story", (story.config_overrides or {}).get("template_id")))
    if topic is not None:
        candidates.append(("topic", topic.template_id))
        if series is None and topic.series_id:
            series = db.get(Series, topic.series_id)
    if series is not None:
        candidates.append(("series", series.template_id))
    candidates.append(("channel", getattr(channel, "default_template_id", None)))
    for level, template_id in candidates:
        row = _row(db, channel, template_id)
        if _usable(row):
            return ResolvedTemplate(row, level)
    slug = FORMAT_TO_TEMPLATE.get(getattr(channel, "default_video_type", "") or "", DEFAULT_SLUG)
    row = template_by_slug(db, channel, slug)
    return ResolvedTemplate(row, "channel_format") if _usable(row) else None


PREVIEW_DIR = BUILTIN_DIR / "previews"


def preview_file(db, row: ContentTemplate | None) -> Path | None:
    """The template's preview picture: its own, else its built-in's, else the template it was copied from."""

    for _ in range(6):
        if row is None:
            return None
        if row.preview_path and Path(row.preview_path).is_file():
            return Path(row.preview_path)
        if row.slug and (PREVIEW_DIR / f"{row.slug}.jpg").is_file():
            return PREVIEW_DIR / f"{row.slug}.jpg"
        row = db.get(ContentTemplate, row.parent_id) if row.parent_id else None
    return None


def template_out(row: ContentTemplate, usage: int = 0, *, default_id=None, performance: dict | None = None) -> dict:
    return {
        "id": str(row.id),
        "name": row.name,
        "description": row.description or "",
        "config": row.config or {},
        "status": row.status,
        "topic_count": usage,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "kind": "template" if is_template(row) else "profile",
        "slug": row.slug,
        "engine": row.engine,
        "video_type": ENGINE_VIDEO_TYPE.get(row.engine or "") if row.engine else None,
        "spec": row.spec,
        "version": row.version,
        "is_builtin": bool(row.is_builtin),
        "parent_id": str(row.parent_id) if row.parent_id else None,
        "tags": row.tags or [],
        "est_render_s": row.est_render_s,
        "is_default": bool(default_id and row.id == default_id),
        "preview_url": f"/api/templates/{row.id}/preview" if is_template(row) else None,
        # A copy's own preview, and whether it shows the current version (else the parent's picture is shown).
        "own_preview": bool(row.preview_path and Path(row.preview_path).is_file()),
        "preview_current": bool(row.is_builtin or (row.preview_path and Path(row.preview_path).is_file()
                                                   and row.preview_path.endswith(f"-v{row.version}.jpg"))),
        # Published results of videos made with this template (None until one is published and measured).
        "performance": performance,
    }


def template_brief(resolved: ResolvedTemplate) -> dict:
    """What the story and script writers need to know about the template, in plain words."""

    spec = resolved.spec
    brief = {
        "name": resolved.row.name,
        "look": spec.look.art_style,
        "character_design": spec.characters.grammar.description,
        "places": spec.places.style,
        "story_patterns": spec.story.patterns,
        "hooks": spec.story.hooks,
        "guidance": spec.story.guidance,
        "narration": "voiceover narration" if spec.audio.narration else "no narration: tell it with pictures, timing and sound",
        "on_screen_callouts": spec.text.callouts,
        "voices": spec.audio.voice_style,
    }
    if spec.places.cutaway_allowed:
        brief["cutaways"] = "cross-section cutaway views are welcome where they explain the idea"
    return {key: value for key, value in brief.items() if value not in ("", [], None)}
