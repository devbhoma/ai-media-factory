"""Video templates (Phase 1): built-ins, copies and versions, which template a video uses, and pinning."""

import pytest
from sqlalchemy import select

from app.core.errors import AppError
from app.models import ContentTemplate, Series, TemplateRevision, TopicIdea
from app.modules.channels.service import current_channel
from app.modules.script_generation.service import generate_script
from app.modules.templates import service as templates
from app.modules.templates.spec import ENGINE_VIDEO_TYPE, TemplateSpec


def _topic(db, title="Why are railway tracks different widths?") -> TopicIdea:
    channel = current_channel(db)
    from app.textutil import cluster_key_from_title

    topic = TopicIdea(channel_id=channel.id, title=title, angle="An everyday mystery explained", source_urls=[],
                      series="what_if", status="accepted", cluster_key=cluster_key_from_title(title))
    db.add(topic)
    db.commit()
    return topic


def test_every_builtin_loads_with_a_known_engine_and_valid_spec():
    items = templates.load_builtins()
    slugs = {item["slug"] for item in items}
    assert {"toon_explainer", "cutaway_3d", "motion_explainer", "storybook_classic"} <= slugs
    for item in items:
        assert item["engine"] in ENGINE_VIDEO_TYPE
        spec = TemplateSpec.model_validate(item["spec"])
        assert spec.look.art_style and spec.formats.short is not None
        # Originality rule: template text never names an existing show, channel or creator.
        text = str(item).lower()
        assert "pixar" not in text and "ghibli" not in text and "disney" not in text


def test_builtins_sync_per_channel_and_refresh_on_a_new_version(db, monkeypatch):
    channel = current_channel(db)
    created = templates.sync_builtins(db, channel)
    assert created == len(templates.load_builtins())
    assert templates.sync_builtins(db, channel) == 0  # nothing new
    toon = templates.template_by_slug(db, channel, "toon_explainer")
    shipped = templates.builtin("toon_explainer")["version"]
    assert toon.is_builtin and toon.engine == "toon_on_plate" and toon.version == shipped
    assert toon.config["aspect_ratio"] == "9:16" and toon.config["subtitles"] is True

    bumped = [dict(item, version=shipped + 1, spec={**item["spec"], "story": {"guidance": "new"}})
              if item["slug"] == "toon_explainer" else item for item in templates.load_builtins()]
    monkeypatch.setattr(templates, "load_builtins", lambda: tuple(bumped))
    assert templates.sync_builtins(db, channel) == 1
    db.refresh(toon)
    assert toon.version == shipped + 1 and toon.spec["story"]["guidance"] == "new"
    versions = db.scalars(select(TemplateRevision.version).where(TemplateRevision.template_id == toon.id)).all()
    assert sorted(versions) == [shipped, shipped + 1]


def test_builtins_are_read_only_and_copies_keep_versions(db):
    channel = current_channel(db)
    toon = templates.template_by_slug(db, channel, "toon_explainer")
    with pytest.raises(AppError, match="Copy it"):
        templates.update_template(db, channel, toon.id, {"spec": {}})
    templates.update_template(db, channel, toon.id, {"status": "archived"})  # status is allowed
    templates.update_template(db, channel, toon.id, {"status": "active"})

    mine = templates.copy_template(db, channel, toon.id)
    assert not mine.is_builtin and mine.parent_id == toon.id and mine.version == 1 and mine.name.endswith("(my copy)")
    spec = dict(mine.spec)
    spec["look"] = {**spec["look"], "palettes": ["only teal"]}
    mine = templates.update_template(db, channel, mine.id, {"spec": spec})
    assert mine.version == 2 and mine.spec["look"]["palettes"] == ["only teal"]
    engine, old = templates.revision_spec(db, mine, 1)
    assert engine == "toon_on_plate" and old["look"]["palettes"] != ["only teal"]
    same = templates.update_template(db, channel, mine.id, {"spec": mine.spec})
    assert same.version == 2  # saving an unchanged spec is not a new version
    with pytest.raises(AppError, match="Invalid template setting"):
        templates.update_template(db, channel, mine.id, {"spec": {"camera": {"avg_shot_s": 99}}})


def test_resolution_order_and_archived_templates_are_skipped(db):
    channel = current_channel(db)
    topic = _topic(db)
    resolved = templates.resolve_template(db, channel, topic=topic)
    assert resolved.level == "channel_format" and resolved.row.slug == "toon_explainer"

    cutaway = templates.template_by_slug(db, channel, "cutaway_3d")
    motion = templates.template_by_slug(db, channel, "motion_explainer")
    anime = templates.template_by_slug(db, channel, "anime_style")
    channel.default_template_id = cutaway.id
    db.commit()
    assert templates.resolve_template(db, channel, topic=topic).row.id == cutaway.id

    series = Series(channel_id=channel.id, name="Rail Facts", template_id=motion.id, cast_ids=[], seed_keywords=[])
    db.add(series)
    db.commit()
    topic.series_id = series.id
    db.commit()
    resolved = templates.resolve_template(db, channel, topic=topic)
    assert (resolved.level, resolved.row.id) == ("series", motion.id)
    assert resolved.reason == "Series template: Motion-graphics explainer"

    topic.template_id = anime.id
    db.commit()
    assert templates.resolve_template(db, channel, topic=topic).level == "topic"
    assert templates.resolve_template(db, channel, topic=topic, explicit_id=cutaway.id).level == "request"

    templates.update_template(db, channel, anime.id, {"status": "archived"})
    assert templates.resolve_template(db, channel, topic=topic).level == "series"

    # An older preferences-only profile on the topic is not a template: the next level decides.
    profile = ContentTemplate(channel_id=channel.id, name="Old profile", config={"music": "calm"})
    db.add(profile)
    db.commit()
    topic.template_id = profile.id
    db.commit()
    assert templates.resolve_template(db, channel, topic=topic).level == "series"


def test_a_draft_pins_its_template_and_takes_the_templates_format(db):
    channel = current_channel(db)
    topic = _topic(db)
    cutaway = templates.template_by_slug(db, channel, "cutaway_3d")
    topic.template_id = cutaway.id
    db.commit()
    script = generate_script(db, topic.id, llm=None)
    pinned = script.payload["template"]
    assert pinned["slug"] == "cutaway_3d" and pinned["version"] == 1 and pinned["level"] == "topic"
    assert pinned["spec"]["places"]["cutaway_allowed"] is True
    assert script.payload["video_type"] == "image_to_video"
    assert script.content_config["format_choice"]["basis"] == "template"


def test_explicit_format_and_a_topics_own_format_beat_the_channel_template(db):
    channel = current_channel(db)
    topic = _topic(db)
    script = generate_script(db, topic.id, llm=None, video_type="motion_graphics")
    assert script.payload["video_type"] == "motion_graphics"
    assert script.payload["template"]["slug"] == "toon_explainer"  # still pinned for its look rules

    other = _topic(db, "How do bridges carry trains?")
    other.config = {"production_style": "motion_graphics"}
    db.commit()
    script = generate_script(db, other.id, llm=None)
    assert script.payload["video_type"] == "motion_graphics"


def test_templates_api_lists_copies_and_sets_the_default(client=None):
    from fastapi.testclient import TestClient

    from app.main import app
    from tests.conftest import ADMIN_EMAIL, ADMIN_PASSWORD

    client = TestClient(app)
    token = client.post("/api/auth/login", json={"identifier": ADMIN_EMAIL, "password": ADMIN_PASSWORD}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    rows = client.get("/api/templates?kind=template", headers=headers).json()
    toon = next(row for row in rows if row["slug"] == "toon_explainer")
    assert toon["is_builtin"] and toon["is_default"] and toon["video_type"] == "storybook"
    copy = client.post(f"/api/templates/{toon['id']}/copy", json={"name": "My toon"}, headers=headers).json()
    assert copy["name"] == "My toon" and not copy["is_builtin"]
    # Every built-in ships a preview picture; a copy shows the one of the template it came from.
    for row in rows:
        picture = client.get(row["preview_url"], headers=headers)
        assert picture.status_code == 200 and picture.headers["content-type"] == "image/jpeg", row["slug"]
    assert client.get(copy["preview_url"], headers=headers).content == client.get(toon["preview_url"], headers=headers).content
    refused = client.patch(f"/api/templates/{toon['id']}", json={"spec": {}}, headers=headers)
    assert refused.status_code == 409
    chosen = client.put("/api/channel/default-template", json={"template_id": copy["id"]}, headers=headers).json()
    assert chosen["level"] == "channel" and chosen["template"]["id"] == copy["id"]
    resolved = client.get("/api/templates/resolve", headers=headers).json()
    assert resolved["reason"] == "Channel default: My toon"


def test_the_look_stays_inside_the_template_and_avoids_recent_videos():
    from app.modules.templates.director import choose_look

    spec = templates.builtin("toon_explainer")["spec"]
    look = choose_look(spec, "script-1", [])
    assert look["style_text"] == spec["look"]["art_style"]
    assert look["palette"] in spec["look"]["palettes"] and look["lighting"] in spec["look"]["lighting"]
    recent = [{"palette": p} for p in spec["look"]["palettes"][:4]]
    for seed in ("a", "b", "c", "d", "e"):
        assert choose_look(spec, seed, recent)["palette"] not in spec["look"]["palettes"][:4]
    locked = choose_look(spec, "x", [], locked={"palette": "series teal", "lighting": "series dusk"})
    assert (locked["palette"], locked["lighting"]) == ("series teal", "series dusk")


def test_renderer_prompts_use_the_template_style_not_a_random_pool():
    from app.modules.image_generation.storybook import background_prompt
    from app.modules.video_rendering import cinematic
    from app.schemas.script import CharacterSpec, StageBackground

    cut = templates.builtin("cutaway_3d")["spec"]
    for seed in ("s1", "s2", "s3", "s4", "s5", "s6"):
        bible = cinematic.choose_bible(seed, [], template_spec=cut)
        assert bible.style == "template" and bible.style_words == cut["look"]["art_style"]
    spec = CharacterSpec(id="ravi", name="Ravi", rig_type="human")
    sheet = cinematic.sheet_prompt(spec, bible)
    assert cut["look"]["art_style"] in sheet and "Avoid:" in sheet
    old = cinematic.choose_bible("s1", [])  # old scripts without a template keep the global pool
    assert old.style in cinematic.STYLES

    toon = templates.builtin("toon_explainer")["spec"]
    prompt = background_prompt(StageBackground(id="yard", theme="city", description="a railway yard"),
                               style=toon["places"]["style"], look={"palette": "monsoon greys", "lighting": "golden hour"})
    assert prompt.startswith(toon["places"]["style"].rstrip(".")) and "monsoon greys" in prompt
    assert "kids' animated show" not in prompt


def test_series_can_lock_a_template(db):
    from app.modules.series import service as series_service

    channel = current_channel(db)
    cutaway = templates.template_by_slug(db, channel, "cutaway_3d")
    series = series_service.create_series(db, channel, {"name": "How Things Work", "template_id": str(cutaway.id)})
    assert series.template_id == cutaway.id
    profile = ContentTemplate(channel_id=channel.id, name="Old profile", config={})
    db.add(profile)
    db.commit()
    with pytest.raises(AppError, match="video template"):
        series_service.update_series(db, channel, series.id, {"template_id": str(profile.id)})


def test_a_story_can_choose_its_own_template(db):
    from fastapi.testclient import TestClient

    from app.main import app
    from app.modules.stories import service as stories
    from tests.conftest import ADMIN_EMAIL, ADMIN_PASSWORD

    channel = current_channel(db)
    topic = _topic(db, "Why does a pressure cooker whistle?")
    story = stories.create_manual_story(db, topic.id, {"title": "The cooker that sang at night",
                                                       "summary": "A grandmother explains steam to a curious girl."})
    anime = templates.template_by_slug(db, channel, "anime_style")
    profile = ContentTemplate(channel_id=channel.id, name="Old profile", description="", config={"format": "short"})
    db.add(profile)
    db.commit()

    client = TestClient(app)
    token = client.post("/api/auth/login", json={"identifier": ADMIN_EMAIL, "password": ADMIN_PASSWORD}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    out = client.patch(f"/api/stories/{story.id}", json={"template_id": str(anime.id)}, headers=headers).json()
    assert out["template_id"] == str(anime.id)
    # Saving the preferences form keeps the story's template.
    out = client.patch(f"/api/stories/{story.id}", json={"config_overrides": {"format": "short"}}, headers=headers).json()
    assert out["template_id"] == str(anime.id) and out["config_overrides"]["format"] == "short"
    resolved = client.get(f"/api/templates/resolve?story_id={story.id}", headers=headers).json()
    assert resolved["level"] == "story" and resolved["template"]["slug"] == "anime_style"
    refused = client.patch(f"/api/stories/{story.id}", json={"template_id": str(profile.id)}, headers=headers)
    assert refused.status_code == 422
    cleared = client.patch(f"/api/stories/{story.id}", json={"template_id": None}, headers=headers).json()
    assert cleared["template_id"] is None
    client.patch(f"/api/stories/{story.id}", json={"template_id": str(anime.id)}, headers=headers)

    db.expire_all()
    story = db.get(type(story), story.id)
    story.status = "approved"
    db.commit()
    script = generate_script(db, topic.id, llm=None, story_id=story.id)
    assert script.payload["template"]["slug"] == "anime_style" and script.payload["template"]["level"] == "story"


def test_a_copy_can_make_its_own_preview(db, monkeypatch):
    from fastapi.testclient import TestClient
    from PIL import Image

    from app.main import app
    from app.modules.templates import previews
    from tests.conftest import ADMIN_EMAIL, ADMIN_PASSWORD

    drawn = []

    def fake_draw(engine, spec, sample, out, *, provider=None):
        drawn.append((engine, spec.look.art_style, sample))
        out.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (432, 768), (10, 200, 10)).save(out, "JPEG")
        return out

    monkeypatch.setattr(previews, "draw_preview", fake_draw)
    monkeypatch.setattr("app.modules.image_generation.service.image_provider_for", lambda channel, **_: object())
    client = TestClient(app)
    token = client.post("/api/auth/login", json={"identifier": ADMIN_EMAIL, "password": ADMIN_PASSWORD}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    rows = client.get("/api/templates?kind=template", headers=headers).json()
    toon = next(row for row in rows if row["slug"] == "toon_explainer")
    assert client.post(f"/api/templates/{toon['id']}/preview", headers=headers).status_code == 409  # built-ins ship theirs
    copy = client.post(f"/api/templates/{toon['id']}/copy", json={"name": "Night toon"}, headers=headers).json()
    assert not copy["own_preview"] and not copy["preview_current"]

    spec = {**copy["spec"], "look": {**copy["spec"]["look"], "art_style": "flat toon, night colours"}}
    client.patch(f"/api/templates/{copy['id']}", json={"spec": spec}, headers=headers)
    made = client.post(f"/api/templates/{copy['id']}/preview", headers=headers).json()
    assert made["own_preview"] and made["preview_current"]
    assert drawn[-1][0] == "toon_on_plate" and drawn[-1][1] == "flat toon, night colours"
    assert "cast" in drawn[-1][2]  # the toon sample of the built-in it came from
    picture = client.get(made["preview_url"], headers=headers).content
    assert picture != client.get(toon["preview_url"], headers=headers).content

    spec["look"]["art_style"] = "flat toon, dawn colours"
    client.patch(f"/api/templates/{copy['id']}", json={"spec": spec}, headers=headers)
    stale = client.get(f"/api/templates/{copy['id']}", headers=headers).json()
    assert stale["own_preview"] and not stale["preview_current"]  # the look changed after the picture


def test_a_palette_never_names_a_city_so_ancient_stories_get_no_neon_signs():
    from app.modules.templates.director import choose_look

    spec = templates.builtin("anime_style")["spec"]
    looks = {choose_look(spec, str(n), [])["palette"] for n in range(40)}
    looks.add(choose_look(spec, "x", [], locked={"palette": "night city neon"})["palette"])
    assert not any("city" in p or "neon" in p for p in looks) and len(looks) == 3
    recent = [{"palette": "night city neon"}]
    assert all("magenta" not in choose_look(spec, str(n), recent)["palette"] for n in range(40))
