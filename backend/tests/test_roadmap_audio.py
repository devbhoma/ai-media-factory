"""Roadmap v2, step 3: audio licence registry."""

import json

from app.modules.video_rendering import audio_licences as al


def _touch(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    return path


def test_registry_exact_glob_generated_and_missing(tmp_path):
    song = _touch(tmp_path / "music" / "upbeat" / "sunny.mp3")
    whoosh = _touch(tmp_path / "sfx" / "whoosh" / "w1.wav")
    synth = _touch(tmp_path / "sfx" / "pop.wav")
    stray = _touch(tmp_path / "music" / "calm" / "unknown.mp3")
    (tmp_path / al.FILE_NAME).write_text(json.dumps({
        "music/upbeat/sunny.mp3": {"source": "YouTube Audio Library", "license": "YouTube Audio Library"},
        "sfx/whoosh/*": {"source": "Pixabay", "license": "Pixabay Content License"},
        "music/calm/unknown.mp3": {"source": "?", "license": ""},
    }))
    report = al.audio_report(tmp_path, [song, whoosh, whoosh, synth, stray, None])
    assert [f["file"] for f in report["files"]] == ["music/upbeat/sunny.mp3", "sfx/whoosh/w1.wav", "sfx/pop.wav",
                                                    "music/calm/unknown.mp3"]
    assert report["files"][2]["license"] == "generated"
    assert report["unlicensed"] == ["music/calm/unknown.mp3"]  # an entry with an empty licence doesn't count


def test_library_check_and_template(tmp_path):
    _touch(tmp_path / "music" / "upbeat" / "a.mp3")
    _touch(tmp_path / "music" / "upbeat" / "b.mp3")
    _touch(tmp_path / "sfx" / "ding" / "d.wav")
    _touch(tmp_path / "music" / "notes.txt")
    result = al.library_check(tmp_path)
    assert result["counts"] == {"music/upbeat": 2, "sfx/ding": 1}
    assert len(result["unlicensed"]) == 3
    assert al.add_template_entries(tmp_path, result["unlicensed"]) == 3
    data = json.loads((tmp_path / al.FILE_NAME).read_text())
    assert data["sfx/ding/d.wav"] == {"source": "", "license": "", "url": ""}
    assert len(al.library_check(tmp_path)["unlicensed"]) == 3  # still empty licences


def test_unlicensed_audio_holds_auto_publish(db, tmp_path):
    from app.modules.autopilot.release import hold_reasons
    from app.modules.channels.service import current_channel
    from tests.test_ops import _episode

    channel, episode = _episode(db, tmp_path, state="qc_passed")
    episode.qc_report = {"passed": True, "failures": [], "audio_licences": {"files": [], "unlicensed": ["music/bed.mp3"]}}
    db.commit()
    assert "Music or sound effects without a recorded licence" in hold_reasons(db, current_channel(db), episode)


def test_generated_music_is_deterministic_and_registered(tmp_path, monkeypatch):
    import numpy as np

    from app.modules.video_rendering import music_gen

    mood = music_gen.MOODS[0]
    first = music_gen.render(mood, 0, 3.0)
    assert first.shape == (3 * music_gen.RATE, 2)
    assert np.array_equal(first, music_gen.render(mood, 0, 3.0))
    assert not np.array_equal(first, music_gen.render(mood, 1, 3.0))
    assert np.abs(first).max() > 1000

    def fake_run(cmd, **kwargs):
        open(cmd[-1], "wb").write(b"m4a")

    monkeypatch.setattr(music_gen.subprocess, "run", fake_run)
    written = music_gen.build_library(tmp_path, "ffmpeg", per_mood=1, seconds=1.0)
    assert len(written) == len(music_gen.MOODS)
    assert al.library_check(tmp_path)["unlicensed"] == []
    assert music_gen.build_library(tmp_path, "ffmpeg", per_mood=1, seconds=1.0) == []


def test_each_episode_gets_its_own_track(tmp_path, monkeypatch):
    from app.modules.video_rendering import music_gen

    a = music_gen.episode_variation(music_gen.mood_named("upbeat"), "episode-a")
    b = music_gen.episode_variation(music_gen.mood_named("upbeat"), "episode-b")
    assert a == music_gen.episode_variation(music_gen.mood_named("upbeat"), "episode-a")
    assert (a.root, a.bpm, a.progression) != (b.root, b.bpm, b.progression)
    assert not a.minor and music_gen.episode_variation(music_gen.mood_named("sad"), "x").minor

    monkeypatch.setattr(music_gen.subprocess, "run", lambda cmd, **k: open(cmd[-1], "wb").write(b"m4a"))
    track = music_gen.episode_track(tmp_path, "ffmpeg", "calm", "1234-abcd", 30)
    assert track.name == "calm-1234-abcd.m4a" and track.is_file()
    assert al.library_check(tmp_path)["unlicensed"] == []
