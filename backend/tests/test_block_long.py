"""Long block-world stories: the sheets are complete, and a story goes through the portal chapter by chapter."""

import subprocess
from pathlib import Path

import pytest
import yaml

from app.core.config import get_settings
from app.core.errors import AppError
from app.models import Character, Series
from app.modules.channels.service import current_channel
from app.modules.video_rendering import block_world
from app.modules.video_rendering import service as rendering
from app.modules.video_rendering.block_world import director, long
from app.schemas.script import ScriptPayload

needs_chrome = pytest.mark.skipif(not any(Path(p).is_file() for p in block_world.CHROME), reason="needs Chrome")
PEOPLE = {"a": "आशा", "b": "बबलू"}


def _cast(names):
    return {who: {"id": who, "name": name, "role": "friend"} for who, name in names.items()}


def _sheet(**change):
    scene = {"do": ["a talk happy", "b talk happy"], "say": [["a", "happy", "ये पहली बात है।"], ["b", "happy", "और ये दूसरी।"]], "seconds": 5}
    chapter = {"title": "पहला अध्याय", "place": "village", "scenes": [dict(scene) for _ in range(4)]}
    return {"title": "छोटी सी लंबी कहानी", "description": "एक छोटी सी कहानी, दो जगहों पर, सिर्फ़ जाँच के लिए।", "tags": ["कहानी"], "people": PEOPLE,
            "chapters": [chapter, {**chapter, "title": "दूसरा अध्याय", "place": "night", "scenes": [*chapter["scenes"][:3], {**scene, "door": 0.5}]}], **change}


def test_every_story_sheet_is_complete():
    assert {"raja_khatpat_ka_mahal", "aadha_chaand"} <= set(long.names())
    for name in long.names():
        sheet = long.load(name)
        chapters = long.chapters_of(sheet, _cast(sheet["people"]), audience="पूरा परिवार")
        assert len(chapters) >= 5 and len(long.payload_of(name, sheet, chapters, "पूरा परिवार")["title"]) <= 100
        assert {one["payload"]["stage_backgrounds"][0]["place"] for one in chapters} <= set(director.PLACES)
        for number, one in enumerate(chapters):
            for raw, scene in zip(sheet["chapters"][number]["scenes"], one["payload"]["scenes"], strict=True):
                where = f"{one['title']}: {scene['narration']}"
                # The script repairs unknown words by itself; here a repaired word is a typing mistake in the sheet.
                assert [text.split()[1:3] for text in raw["do"]] == [[a["pose"], a["expression"]] for a in scene["actors"]], where
                assert [p[0] for p in raw.get("props", [])] == [p["kind"] for p in scene["props"]], where
                assert [p[2] for p in raw.get("props", [])] == [p["action"] for p in scene["props"]], where
                assert [s[0] for s in raw.get("sfx", [])] == [s["cue"] for s in scene["sfx"]], where
                assert all(p["kind"] in director.THINGS for p in scene["props"]), where


def test_a_half_moon_chapter_opens_on_the_sky():
    from app.modules.video_rendering.captions import build_timeline

    sheet = _sheet()
    sheet["chapters"][0] = {**sheet["chapters"][0], "place": "night", "half_moon": True}
    one, other = long.chapters_of(sheet, _cast(PEOPLE), audience="पूरा परिवार")
    assert one["half_moon"] and not other["half_moon"]
    parsed = ScriptPayload.model_validate(one["payload"])
    plans = long.scene_plans(parsed, one["title"], build_timeline([5.0] * 4, [4.0] * 4), [], None, "x", None, True)
    shots = plans[0]["shots"]
    assert all(plan["half_moon"] for plan in plans) and shots[0]["look"][1] == 25.0 and plans[1]["shots"][0]["look"][1] < 5
    assert all(a["end"] == b["start"] for a, b in zip(shots, shots[1:])) and all(s["end"] - s["start"] >= 0.7 for s in shots[:-1])


def test_a_stranger_in_the_sheet_is_an_error():
    wrong = _sheet()
    wrong["chapters"][0]["scenes"][0] = {"do": ["a talk happy"], "say": [["z", "happy", "मैं कौन हूँ?"]]}
    with pytest.raises(long.StoryError, match="z"):
        long.chapters_of(wrong, _cast(PEOPLE), audience="पूरा परिवार")
    wrong["chapters"][0]["scenes"][0] = {"do": ["a talk happy"], "say": [["b", "happy", "मैं यहाँ नहीं हूँ!"]]}
    with pytest.raises(long.StoryError, match="not in the picture"):
        long.chapters_of(wrong, _cast(PEOPLE), audience="पूरा परिवार")


def test_the_title_and_the_falling_door_are_in_the_plans():
    chapter = long.chapters_of(_sheet(), _cast(PEOPLE), audience="पूरा परिवार")[1]
    parsed = ScriptPayload.model_validate(chapter["payload"])
    plans = long.scene_plans(parsed, chapter["title"], long.build_timeline([5] * 4, [2] * 4), [], None, "x", chapter["door"])
    assert [len(plan["banners"]) for plan in plans] == [1, 0, 0, 0] and plans[0]["width"] > plans[0]["height"]
    assert ["door" in plan for plan in plans] == [False, False, False, True] and plans[3]["door"] == pytest.approx(2.5, abs=0.1)
    assert not any(director.outside(plan) for plan in plans)


def test_chapter_list_is_what_youtube_reads():
    assert long.chapter_list(["क", "ख"], [0, 65.4]) == "0:00 क\n1:05 ख"


@needs_chrome
def test_a_story_goes_through_the_portal(db, monkeypatch, tmp_path):
    (tmp_path / "small.yaml").write_text(yaml.safe_dump(_sheet(), allow_unicode=True), encoding="utf-8")
    monkeypatch.setattr(long, "STORIES", tmp_path)
    monkeypatch.setattr(long, "WIDTH", 320)
    monkeypatch.setattr(long, "HEIGHT", 180)
    monkeypatch.setitem(long.CONFIG, "duration_min_s", 5)
    real = long.build_timeline
    monkeypatch.setattr(long, "build_timeline", lambda planned, speech: real([1.0] * len(planned), speech))

    def voices(db, episode, channel, parsed, work, *_, **__):
        clips = []
        for index in range(len(parsed.scenes)):
            clips.append(str(work / f"voice-{index}.wav"))
            subprocess.run([get_settings().resolved_ffmpeg, "-v", "error", "-f", "lavfi", "-i", "sine=duration=0.8", "-ar", "24000", "-ac", "1", clips[-1]], check=True)
        words = [[{"word": "बात", "start": 0.0, "end": 0.6}] for _ in clips]
        beats = [{"beat": n + 1, "segments": [{"speaker": parsed.scenes[n].lines[0].speaker, "start": 0.0, "end": 0.8}]} for n in range(len(clips))]
        return clips, [0.8] * len(clips), 0.0, {"voices": ["test"], "beats": beats}, words

    monkeypatch.setattr(rendering, "_enhanced_narration", voices)
    channel = current_channel(db)
    show = Series(channel_id=channel.id, name=long.SHOW, status="paused", audience="पूरा परिवार")
    db.add(show)
    with pytest.raises(AppError):  # nobody in the cast yet
        long.add_story(db, channel, show, "small")
    db.add_all([Character(channel_id=channel.id, slug=who, name=name, is_cast=True) for who, name in PEOPLE.items()])
    db.commit()
    made = long.add_story(db, channel, show, "small")
    assert made.format == "long" and made.state == "script_approved"
    rendering.execute_render(str(rendering.begin_render(db, made.script_id).id))
    db.expire_all()
    done = db.get(type(made), made.id)
    assert done.state == "qc_passed", done.error
    chapters = done.qc_report["chapters"]
    assert [one["title"] for one in chapters] == ["पहला अध्याय", "दूसरा अध्याय"] and chapters[1]["start"] == pytest.approx(chapters[0]["seconds"])
    assert abs(done.duration_seconds - sum(one["seconds"] for one in chapters)) < 0.05
    for path in (done.video_path, done.audio_path, done.caption_path, done.thumbnail_path):
        assert Path(path).is_file()
    assert "0:00 पहला अध्याय" in db.get(rendering.Script, done.script_id).payload["description"]
    assert long.add_story(db, channel, show, "small").id == done.id  # again: the same episode, no second one
    monkeypatch.setattr(block_world, "render", lambda *_, **__: pytest.fail("an unchanged scene is not drawn again"))
    rendering.execute_render(str(rendering.begin_render(db, made.script_id).id))
    db.expire_all()
    assert db.get(type(made), made.id).state == "qc_passed"
