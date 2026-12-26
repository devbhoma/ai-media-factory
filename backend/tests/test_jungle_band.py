"""The jungle band: song sheets become notes, sound and pictures, and a song goes through the portal like any video."""

from pathlib import Path

import numpy as np
import pytest

from app.core.config import get_settings
from app.core.errors import AppError
from app.models import Series
from app.modules.channels.service import current_channel
from app.modules.content_library.backfill import backfill_stories
from app.modules.publishing.audience import declared_made_for_kids
from app.modules.video_rendering import block_world, jungle_band
from app.modules.video_rendering import service as rendering
from app.modules.video_rendering.jungle_band import episode as portal
from app.modules.video_rendering.jungle_band import concert, song, sound

needs_chrome = pytest.mark.skipif(not any(Path(p).is_file() for p in block_world.CHROME), reason="needs Chrome")
SMALL = {"bpm": 160, "tunes": {"a": "0 - 2 4 7 - 4 2"},
         "parts": [{"bars": 1, "join": "peacock", "tune": "a", "by": ["flute"]}, {"bars": 1, "do": "finale"}]}


def _sheet(*parts, **change):
    return {**SMALL, "parts": [*parts, {"bars": 1, "do": "finale"}], **change}


def test_every_song_sheet_is_complete():
    assert "band_aaya" in song.names()
    for name in song.names():
        made = song.load(name)
        assert 20 <= made.seconds <= 60 and made.mix in sound.MIXES and made.end < made.seconds
        views = made.views
        assert views[0][0] == 0 and views[-1][1] == pytest.approx(made.seconds, abs=.001)
        assert all(a[1] == pytest.approx(b[0]) for a, b in zip(views, views[1:]))  # no hole between two pictures
        for friend, instrument in song.PLAYS.items():  # nobody plays before arriving
            if made.score[instrument] and friend in made.enters:
                assert made.score[instrument][0][0] >= made.enters[friend]


def test_every_concert_is_complete():
    for name in concert.names():
        made = concert.load(name)
        assert made.parts[0][0] == made.parts[-1][0] == "song"  # no waiting at the start, a calm end
        assert all(50 <= part.seconds <= 90 for kind, part in made.parts if kind == "song")
        assert all(5 <= part.seconds <= 11 for kind, part in made.parts if kind == "link")
        lines = made.chapters().splitlines()
        assert lines[0].startswith("0:00 ") and len(lines) == len(made.songs) >= 3


def test_every_view_has_a_camera_on_both_stages():
    songs = [song.load(name, long=long) for name in song.names() for long in (False, True)]
    for made in songs:
        for size in ((1080, 1920), (1920, 1080)):
            assert all(len(shot) in (4, 6) for shot in song.plan(made, width=size[0], height=size[1])["shots"])


def test_a_new_speed_keeps_the_beat():
    made = song.arrange("fast", _sheet({"bars": 1, "join": "elephant"}, {"bars": 1, "join": "monkey", "bpm": 80}, bpm=160))
    assert made.tempo == [[0, 0, pytest.approx(160 / 60)], [1.5, 4, pytest.approx(80 / 60)]] and made.seconds == pytest.approx(1.5 + 3 + 3)
    assert len(made.beats) == 12 and made.beats[5] - made.beats[4] == pytest.approx(.75)


def test_three_beats_in_a_bar():
    made = song.arrange("waltz", {"bpm": 60, "beats": 3, "start": ["peacock"], "tunes": {"a": "0 - 4 - 7 -"}, "parts": [{"bars": 1, "tune": "a", "by": ["flute"]}, {"bars": 1, "do": "finale", "soft": True}]})
    assert made.seconds == 6 and made.soft and not made.score["cymbal"]


def test_when_the_music_stops_nobody_plays():
    made = song.load("ruko_nacho")
    assert len(made.freezes) == 3
    for start, end, _ in made.freezes:
        for instrument in song.PLAYS.values():
            assert not [note for note in made.score[instrument] if start - .01 <= note[0] < end - .01]


def test_who_sleeps_or_dances_does_not_play():
    made = song.load("so_ja_chanda")
    assert set(made.sleeps) == set(song.PLAYS) and not [note for note in made.score["tuba"] if note[0] >= made.sleeps["bear"]]
    for start, end, _, friends in song.load("ruko_nacho").dances:
        for friend in friends:
            assert not [note for note in song.load("ruko_nacho").score[song.PLAYS[friend]] if start <= note[0] < end - .01]


def test_dance_part_has_only_claps_and_stamps():
    made = song.load("band_aaya")
    (start, end, _), = made.steps
    for instrument in ("tabla", "xylo", "tuba", "flute"):
        assert not [note for note in made.score[instrument] if start <= note[0] < end]
    assert made.score["clap"] and {note[1] for note in made.score["dholak"] if start <= note[0] < end} == {"S"}


@pytest.mark.parametrize("sheet", [
    _sheet({"bars": 1, "join": "lion"}), _sheet({"bars": 1}), _sheet({"bars": 0, "join": "monkey"}),
    _sheet({"bars": 1, "join": "monkey", "tune": "a", "by": ["flute"]}),       # the peacock is not there
    _sheet({"bars": 2, "join": "peacock", "tune": "a", "by": ["flute"]}),      # the tune is too short
    _sheet({"bars": 1, "join": "peacock", "tune": "b", "by": ["flute"]}), _sheet({"bars": 1, "join": "monkey", "colour": "red"}),
    _sheet({"bars": 1, "join": "monkey", "dance": ["bear"]}), _sheet({"bars": 1, "join": "monkey", "stop": 1}), _sheet({"bars": 1, "join": "monkey", "sleep": "rabbit"}),
    _sheet({"bars": 1, "join": "monkey", "view": "roof"}), _sheet({"bars": 1, "join": "monkey", "sound": "bang"}), _sheet({"bars": 1, "join": "monkey"}, rhythm="lori"),
    _sheet({"bars": 1, "join": "monkey"}, place="moon"), _sheet({"bars": 1, "join": "monkey"}, bpm=300), {**SMALL, "parts": SMALL["parts"][:1]},
])
def test_a_wrong_sheet_is_refused(sheet):
    with pytest.raises(song.SongError):
        song.arrange("wrong", sheet)


def test_every_mix_plays_the_same_song_at_the_same_loudness(tmp_path):
    made = song.arrange("small", {**SMALL, "tunes": {"a": "0 - 2 4 7 - 4 2"}, "parts": [{"bars": 1, "join": "elephant"}, {"bars": 1, "join": "rabbit", "tune": "a"}, *SMALL["parts"]]})
    ffmpeg, seen = get_settings().resolved_ffmpeg, set()
    for name in sound.MIXES:
        out = sound.write(ffmpeg, made, name, tmp_path / f"{name}.wav")
        measured = sound.measure(ffmpeg, out)
        assert abs(measured["loudness"] - sound.LOUDNESS) < .8 and measured["peak"] < -1
        seen.add(out.read_bytes())
    assert len(seen) == len(sound.MIXES) and not list(tmp_path.glob("*.raw.wav"))


def test_the_flute_is_in_tune():
    made = song.arrange("note", {"bpm": 60, "tunes": {"a": "7 - - - 7 - - -"}, "parts": [{"bars": 1, "join": "peacock", "tune": "a", "by": ["flute"]}, {"bars": 1, "do": "finale"}]})
    for name, mix in sound.MIXES.items():
        line = sound.Player(made, mix).flute(made.score["flute"][:2])[int(.3 * sound.RATE):int(1.7 * sound.RATE)]
        peak = np.argmax(np.abs(np.fft.rfft(line * np.hanning(len(line))))) * sound.RATE / len(line)
        assert abs(1200 * np.log2(peak / sound.hz(62 + 12 + 7))) < 25, name


def test_the_second_flute_stays_in_the_scale():
    for note in range(-3, 15):
        low = sound._below(note)
        assert 2 <= note - low <= 7 and low % 12 in (0, 2, 4, 7, 9)


@needs_chrome
def test_a_song_goes_through_the_portal(db, tmp_path, monkeypatch):
    monkeypatch.setattr(song, "names", lambda: ["small"])
    monkeypatch.setattr(portal, "load", lambda name: song.arrange(name, SMALL))
    make = jungle_band.make
    monkeypatch.setattr(jungle_band, "make", lambda *a, **k: make(*a, **{**k, "size": (270, 480), "preset": "ultrafast"}))
    channel = current_channel(db)
    show = Series(channel_id=channel.id, name=portal.SHOW, status="paused", audience="बच्चे 2-6 साल")
    db.add(show)
    db.commit()
    made = portal.add_song(db, channel, show, "small", "mitti")
    assert made.state == "script_approved" and declared_made_for_kids(db, channel, made)[0] is True
    with pytest.raises(AppError):
        portal.add_song(db, channel, show, "small")
    started = rendering.begin_render(db, made.script_id)
    rendering.execute_render(str(started.id))
    db.expire_all()
    done = db.get(type(made), made.id)
    assert done.state == "qc_passed", done.error
    assert done.qc_report["music"]["mix"] == "mitti" and abs(done.duration_seconds - 3) < .15
    for path in (done.video_path, done.audio_path, done.thumbnail_path, done.thumbnail_path.replace(".jpg", "-short.jpg")):
        assert Path(path).is_file()
    assert rendering.approve_for_upload(db, done.id).state == "approved_for_upload"


@needs_chrome
def test_a_concert_goes_through_the_portal(db, monkeypatch):
    small = concert.Concert("tiny", "Tiny", [("song", song.arrange("one", SMALL)), ("link", song.arrange("run", {
        "bpm": 160, "scene": "run", "place": "rain", "play": ["xylo"], "parts": [{"bars": 1, "sound": "rain"}, {"bars": 1, "do": "finale", "soft": True}]})),
        ("song", song.arrange("two", {**SMALL, "place": "night"}))])
    monkeypatch.setattr(concert, "load", lambda name: small)
    make = concert.make
    monkeypatch.setattr(concert, "make", lambda *a, **k: make(*a, **{**k, "size": (320, 180), "preset": "ultrafast"}))
    channel = current_channel(db)
    show = Series(channel_id=channel.id, name=portal.SHOW, status="paused", audience="बच्चे 2-6 साल")
    db.add(show)
    db.commit()
    made = portal.add_concert(db, channel, show, "tiny")
    assert made.format == "long" and declared_made_for_kids(db, channel, made)[0] is True
    assert backfill_stories(db, channel) == 1  # a blank story added later must not hide the audience
    db.expire_all()
    assert declared_made_for_kids(db, channel, made)[0] is True
    rendering.execute_render(str(rendering.begin_render(db, made.script_id).id))
    db.expire_all()
    done = db.get(type(made), made.id)
    assert done.state == "qc_passed", done.error
    assert abs(done.duration_seconds - 9) < .15 and done.qc_report["music"]["songs"] == ["one", "two"]
