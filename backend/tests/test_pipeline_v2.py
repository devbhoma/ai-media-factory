import os
import shutil
import time
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.storage_guard import storage_status
from app.core.time import iso
from app.models import Episode, SceneRender, TopicIdea
from app.modules.channels.service import current_channel
from app.modules.script_generation.service import approve_script, generate_script, update_script
from app.modules.trend_research.fixtures import FixtureCollector
from app.modules.trend_research.service import open_snapshot, run_snapshot
from app.modules.video_rendering.audio_library import canonical_mood, episode_mood, pick_music
from app.modules.video_rendering.cache import ArtifactCache, prune_storage, stable_hash
from app.modules.video_rendering.captions import BeatTiming, build_word_srt
from app.modules.video_rendering.service import begin_render, execute_render
from app.modules.voice_generation.alignment import estimate_words
from app.modules.voice_generation.casting import NARRATOR, cast_voices, infer_age, infer_gender
from app.modules.voice_generation.direction import line_prosody, normalize_emotion
from app.modules.voice_generation.performance import plan_episode_voice
from app.modules.voice_generation.service import Prosody, azure_ssml
from app.schemas.script import CharacterSpec, ScriptPayload


def _settings(**overrides):
    base = get_settings()
    values = {name: getattr(base, name) for name in type(base).model_fields}
    values.update(overrides)
    return type(base).model_construct(**values)


# --- storage guard ---------------------------------------------------------------------------------

def test_storage_guard_blocks_unmounted_drive_and_low_space(tmp_path):
    missing = storage_status(_settings(storage_root=str(tmp_path / "s"), storage_volume=str(tmp_path / "not-a-mount")))
    assert not missing.ok and "not mounted" in missing.message
    full = storage_status(_settings(storage_root=str(tmp_path), storage_volume="", min_free_storage_gb=10**9))
    assert not full.ok and "GB free" in full.message
    fine = storage_status(_settings(storage_root=str(tmp_path / "new" / "dir"), storage_volume="", min_free_storage_gb=0))
    assert fine.ok and fine.free_gb is not None


# --- cache -----------------------------------------------------------------------------------------

def test_artifact_cache_round_trip_and_pruning(tmp_path):
    cache = ArtifactCache(tmp_path)
    source = tmp_path / "a.wav"
    source.write_bytes(b"RIFFdata")
    key = stable_hash("voice", "hello", {"rate": 5})
    assert not cache.fetch("voice", key, ".wav", tmp_path / "out.wav")
    cache.store("voice", key, ".wav", source)
    assert cache.fetch("voice", key, ".wav", tmp_path / "out.wav")
    assert (tmp_path / "out.wav").read_bytes() == b"RIFFdata"
    assert stable_hash("voice", "hello", {"rate": 5}) == key != stable_hash("voice", "hello", {"rate": 6})
    assert not ArtifactCache(tmp_path, enabled=False).fetch("voice", key, ".wav", tmp_path / "x.wav")

    stale_work = tmp_path / "work" / "old-episode"
    stale_work.mkdir(parents=True)
    (stale_work / "clip.mp4").write_bytes(b"x" * 10)
    old = time.time() - 40 * 86400
    os.utime(cache.path_for("voice", key, ".wav"), (old, old))
    os.utime(stale_work, (old, old))
    result = prune_storage(tmp_path, cache_max_age_days=21, work_max_age_hours=24)
    assert result["removed_files"] == 1 and result["removed_work_dirs"] == 1
    assert not cache.path_for("voice", key, ".wav").exists()


# --- casting & direction ---------------------------------------------------------------------------

def _char(cid, name, **kw):
    return CharacterSpec.model_validate({"id": cid, "name": name, **kw})


def test_casting_gives_distinct_fitting_voices():
    maya = _char("maya", "Maya", personality="a brave girl who loves maps")
    ravi = _char("ravi", "Ravi", appearance_prompt="a tall man with a beard, he is a pilot")
    dadi = _char("dadi", "Dadi", rig_type="elder", voice={"gender": "female"})
    bot = _char("bot", "Bolt", rig_type="robot")
    assert infer_gender(maya) == "female" and infer_age(maya) == "child"
    assert infer_gender(ravi) == "male" and infer_age(ravi) == "adult"
    assert infer_age(dadi) == "elder"
    settings = get_settings()
    cast = cast_voices([maya, ravi, dadi, bot], {"maya", "ravi", "dadi", "bot"}, provider="kokoro", language="en", settings=settings)
    assert cast[NARRATOR].voice_name == "af_heart"
    assert cast["ravi"].voice_name.startswith(("am_", "bm_"))
    assert cast["maya"].pitch_pct > 0  # child voices sit higher
    voices = [cast[c].voice_name for c in ("maya", "ravi", "dadi")]
    assert len(set(voices)) == 3 and cast[NARRATOR].voice_name not in voices
    hindi = cast_voices([ravi], {"ravi"}, provider="azure", language="hi", settings=settings)
    assert hindi["ravi"].voice_name == "hi-IN-MadhurNeural"
    # A character's explicit voice wins when it fits the provider.
    pinned = _char("x", "X", voice={"voice_id": "en-US-TonyNeural"})
    assert cast_voices([pinned], {"x"}, provider="azure", language="en", settings=settings)["x"].voice_name == "en-US-TonyNeural"


def test_emotion_direction_and_azure_ssml():
    assert normalize_emotion("Fear") == "scared"
    assert normalize_emotion("very excited!") == "excited"
    assert normalize_emotion("glorp") == "neutral"
    sad = line_prosody(emotion="sad", intensity=0.9, pace="slow", story_beat="resolution", is_narrator=False, base_rate_pct=6)
    hype = line_prosody(emotion="excited", intensity=1.0, pace="fast", story_beat="climax", is_narrator=False, base_rate_pct=6)
    assert sad.rate_pct < 0 < hype.rate_pct <= 30 and sad.style == "sad" and hype.style == "excited"
    ssml = azure_ssml("Run & hide!", "en-US-GuyNeural", "+12%", Prosody(12, 5, "terrified", 1.4))
    root = ElementTree.fromstring(ssml)
    ns = {"s": "http://www.w3.org/2001/10/synthesis", "m": "https://www.w3.org/2001/mstts"}
    express = root.find("s:voice/m:express-as", ns)
    assert express.get("style") == "terrified" and express.get("styledegree") == "1.40"
    prosody = express.find("s:prosody", ns)
    assert prosody.get("rate") == "+12%" and prosody.get("pitch") == "+5%" and prosody.text == "Run & hide!"


# --- voice planning --------------------------------------------------------------------------------

def _payload_with_dialogue() -> dict:
    from app.modules.script_generation.fallback import build_template_script

    payload = build_template_script("What if maps could talk", "what_if", "A map that talks", "Curious viewers")
    payload["characters"] = [
        {"id": "maya", "name": "Maya", "personality": "a curious girl", "voice": {"gender": "female", "age": "child"}},
        {"id": "atlas", "name": "Atlas", "personality": "an old talking map, he is grumpy", "rig_type": "elder"},
    ]
    payload["scenes"][1]["narration"] = "Maya unfolds the map. Where is the treasure? Not telling!"
    payload["scenes"][1]["lines"] = [
        {"speaker": "narrator", "text": "Maya unfolds the map."},
        {"speaker": "maya", "text": "Where is the treasure?", "emotion": "excited", "intensity": 0.8},
        {"speaker": "atlas", "text": "Not telling!", "emotion": "angry", "pace": "fast"},
    ]
    return payload


def test_voice_plan_uses_lines_only_while_they_match_narration():
    payload = ScriptPayload.model_validate(_payload_with_dialogue())
    settings = get_settings()
    plans = plan_episode_voice(payload, provider="kokoro", language="en", settings=settings)
    beat = plans[1]
    assert beat.source == "lines" and [line.speaker for line in beat.lines] == ["narrator", "maya", "atlas"]
    assert len({line.voice_name for line in beat.lines}) == 3
    assert beat.lines[1].prosody.style == "excited" and beat.lines[2].prosody.style == "angry"
    assert all(plan.source == "narration" for i, plan in enumerate(plans) if i != 1)

    edited = _payload_with_dialogue()
    edited["scenes"][1]["narration"] = "Maya reads the map out loud to everyone."
    plans = plan_episode_voice(ScriptPayload.model_validate(edited), provider="kokoro", language="en", settings=settings)
    assert plans[1].source == "narration" and plans[1].lines[0].text == "Maya reads the map out loud to everyone."
    faster = plan_episode_voice(ScriptPayload.model_validate(edited), provider="kokoro", language="en", settings=settings, extra_rate_pct=8)
    assert faster[0].lines[0].prosody.rate_pct == plans[0].lines[0].prosody.rate_pct + 8


def test_word_captions_chunk_on_punctuation_and_size():
    words = estimate_words("One two three four five six. Seven", 0.0, 3.5)
    assert words[0]["start"] == 0.0 and words[-1]["end"] == pytest.approx(3.5)
    srt = build_word_srt([words], [BeatTiming(30, 120, 3.5)], max_words=4)
    cues = [block.splitlines()[2] for block in srt.strip().split("\n\n")]
    assert cues == ["One two three four", "five six.", "Seven"]
    assert srt.startswith("1\n00:00:01,000 -->")


def test_music_library_picks_by_mood_deterministically(tmp_path):
    (tmp_path / "music" / "mysterious").mkdir(parents=True)
    for name in ("a.mp3", "b.mp3", "c.wav"):
        (tmp_path / "music" / "mysterious" / name).write_bytes(b"x")
    assert canonical_mood("Tense suspense") == "mysterious" and canonical_mood("auto") is None
    first, how = pick_music(tmp_path, "mysterious", "episode-1", None)
    assert how == "mood:mysterious" and first == pick_music(tmp_path, "mysterious", "episode-1", None)[0]
    bed = tmp_path / "bed.mp3"
    assert pick_music(tmp_path, "epic", "episode-1", bed) == (bed, "default_bed")
    payload = SimpleNamespace(music_mood="", scenes=[SimpleNamespace(music_mood="dramatic"), SimpleNamespace(music_mood="epic")])
    assert episode_mood(payload) == "epic"


# --- end-to-end enhanced render ---------------------------------------------------------------------

def test_enhanced_render_voices_dialogue_and_reuses_cache(db, tmp_path, monkeypatch):
    ffmpeg = get_settings().resolved_ffmpeg
    if not (Path(ffmpeg).exists() or shutil.which(ffmpeg)):
        pytest.skip("ffmpeg is not installed")
    channel = current_channel(db)
    channel.pipeline_version = "v2"
    db.commit()
    snapshot = open_snapshot(db, channel.id)
    run_snapshot(db, snapshot.id, collectors=[FixtureCollector()], llm=None)
    topic = db.scalars(select(TopicIdea).where(TopicIdea.title.ilike("%robot%"))).one()
    topic.status = "accepted"
    db.commit()
    script = generate_script(db, topic.id, llm=None, video_type="2d_animated")
    payload = deepcopy(script.payload)
    cast = [c["id"] for c in payload["characters"]][:2]
    payload["scenes"][1]["narration"] = "They stare at the robot. Is it working? Not yet!"
    payload["scenes"][1]["lines"] = [
        {"speaker": "narrator", "text": "They stare at the robot."},
        {"speaker": cast[0], "text": "Is it working?", "emotion": "curious"},
        {"speaker": cast[-1], "text": "Not yet!", "emotion": "excited", "pace": "fast"},
    ]
    update_script(db, script.id, payload)
    approve_script(db, script.id, facts_acknowledged=True)

    def render() -> Episode:
        episode = begin_render(db, script.id)
        execute_render(str(episode.id), iso(episode.render_started_at))
        db.expire_all()
        return db.get(Episode, episode.id)

    episode = render()
    assert episode.state == "qc_passed", episode.qc_report or episode.error
    voice = episode.qc_report["voice"]
    assert voice["pipeline"] == "v2"
    assert voice["beats"][1]["source"] == "lines"
    assert [s["speaker"] for s in voice["beats"][1]["segments"]] == ["narrator", cast[0], cast[-1]]
    srt = Path(episode.caption_path).read_text(encoding="utf-8")
    assert srt.count("-->") > len(payload["scenes"])  # word-chunked captions, not one block per beat
    assert all(row.input_hash for row in db.scalars(select(SceneRender).where(SceneRender.episode_id == episode.id)))

    episode = render()
    assert episode.state == "qc_passed", episode.qc_report or episode.error
    cache = episode.qc_report["cache"]
    assert cache["voice_lines_reused"] >= len(payload["scenes"]) + 2
    assert cache["scene_clips_reused"] == len(payload["scenes"])
