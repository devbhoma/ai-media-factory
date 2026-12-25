import subprocess
from copy import deepcopy
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_session
from app.core.time import iso
from app.models import APIUsage, Episode, TopicIdea
from app.modules.channels.service import current_channel
from app.modules.script_generation.service import approve_script, generate_script, update_script
from app.modules.trend_research.fixtures import FixtureCollector
from app.modules.trend_research.service import open_snapshot, run_snapshot
from app.modules.video_rendering.probe import probe_duration, probe_media
from app.modules.video_rendering import service as render_service
from app.modules.video_rendering.service import approve_for_upload, begin_render, execute_render


def test_approved_script_renders_a_short_with_audio_and_edited_captions(db, tmp_path, monkeypatch):
    ffmpeg = get_settings().resolved_ffmpeg
    if not Path(ffmpeg).exists():
        import shutil

        if not shutil.which(ffmpeg):
            return
    channel = current_channel(db)
    settings = get_settings()
    music = tmp_path / "short-bed.wav"
    subprocess.run(
        [ffmpeg, "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=0.5", str(music)],
        check=True,
    )
    monkeypatch.setattr(settings, "music_bed_path", str(music))
    snapshot = open_snapshot(db, channel.id)
    run_snapshot(db, snapshot.id, collectors=[FixtureCollector()], llm=None)
    topic = db.scalars(select(TopicIdea).where(TopicIdea.title.ilike("%robot%"))).one()
    topic.status = "accepted"
    db.commit()
    script = generate_script(db, topic.id, llm=None, video_type="image_based")
    payload = deepcopy(script.payload)
    final_line = "On Monday, the office had to work without its robot."
    payload["scenes"][-1]["narration"] = final_line
    update_script(db, script.id, payload)
    approve_script(db, script.id, facts_acknowledged=True)

    from app.modules.image_generation.service import PlaceholderImages

    class StandInPictures(PlaceholderImages):
        """Offline pictures standing in for a real image provider (picture formats refuse text-card providers)."""
        name = "stand-in"
        real = True

    monkeypatch.setattr(render_service, "image_provider_for", lambda channel, on_wait=None: StandInPictures())
    episode = begin_render(db, script.id)
    assert episode.render_progress["phase"] == "queued"
    execute_render(str(episode.id), "stale-attempt")
    assert db.get(Episode, episode.id, populate_existing=True).render_progress["phase"] == "queued"
    observed = []
    select_provider = render_service.image_provider_for
    synthesize = render_service.synthesize

    def get_progress():
        with get_session() as progress_db:
            return progress_db.get(Episode, episode.id).render_progress

    def observe_voice(*args, **kwargs):
        observed.append(get_progress())
        return synthesize(*args, **kwargs)

    def observe_provider(channel, *, on_wait):
        provider = select_provider(channel, on_wait=on_wait)
        generate = provider.generate

        def observe_image(*args, **kwargs):
            observed.append(get_progress())
            on_wait(20)
            observed.append(get_progress())
            return generate(*args, **kwargs)

        provider.generate = observe_image
        return provider

    monkeypatch.setattr(render_service, "synthesize", observe_voice)
    monkeypatch.setattr(render_service, "image_provider_for", observe_provider)
    execute_render(str(episode.id), iso(episode.render_started_at))
    db.expire_all()
    episode = db.get(Episode, episode.id)
    assert episode.state == "qc_passed", episode.qc_report or episode.error
    assert episode.render_progress["phase"] == "ready"
    assert observed[0]["phase"] == "narration"
    assert observed[0]["completed"] == 0
    assert observed[0]["total"] == len(payload["scenes"])
    assert any(progress["activity"] == "illustrating" for progress in observed)
    assert any(progress["activity"] == "provider_wait" and progress["provider_retry_at"] for progress in observed)
    assert Path(episode.video_path).stat().st_size > 1000
    assert Path(episode.caption_path).read_text(encoding="utf-8").strip().endswith(final_line)
    assert Path(episode.audio_path).stat().st_size > 1000
    probe = probe_media(settings.resolved_ffprobe, ffmpeg, Path(episode.video_path))
    narration_seconds = probe_duration(settings.resolved_ffprobe, Path(episode.audio_path))
    assert probe.video_duration == pytest.approx(narration_seconds, abs=1 / 30)
    assert probe.audio_duration == pytest.approx(narration_seconds, abs=1 / 30)
    assert Path(episode.thumbnail_path).stat().st_size > 1000
    assert db.scalars(select(APIUsage).where(APIUsage.episode_id == episode.id)).first() is not None
    approved = approve_for_upload(db, episode.id)
    assert approved.state == "approved_for_upload"


def test_cinematic_format_makes_a_new_picture_every_few_seconds(db, monkeypatch):
    import shutil

    if not shutil.which(get_settings().resolved_ffmpeg) and not Path(get_settings().resolved_ffmpeg).exists():
        return
    channel = current_channel(db)
    snapshot = open_snapshot(db, channel.id)
    run_snapshot(db, snapshot.id, collectors=[FixtureCollector()], llm=None)
    topic = db.scalars(select(TopicIdea).where(TopicIdea.title.ilike("%robot%"))).one()
    topic.status = "accepted"
    db.commit()
    script = generate_script(db, topic.id, llm=None, video_type="image_to_video")
    approve_script(db, script.id, facts_acknowledged=True)

    from app.modules.image_generation.service import PlaceholderImages

    calls = []

    class Recording(PlaceholderImages):
        name = "stand-in"
        real = True
        supports_references = True

        def generate(self, prompt, out_path, size=(1080, 1920), references=None, seed=None):
            calls.append({"prompt": prompt, "refs": [str(r) for r in references or []], "seed": seed})
            return super().generate(prompt, out_path, size)

    monkeypatch.setattr(render_service, "image_provider_for", lambda channel, on_wait=None: Recording())
    episode = begin_render(db, script.id)
    execute_render(str(episode.id), iso(episode.render_started_at))
    db.expire_all()
    episode = db.get(Episode, episode.id)
    assert episode.state == "qc_passed", episode.qc_report or episode.error
    report = episode.qc_report
    scenes = len(script.payload["scenes"])
    seconds = probe_duration(get_settings().resolved_ffprobe, Path(episode.audio_path))
    assert report["cinematic"]["shots"] >= max(scenes, int(seconds / 3.2))  # about one picture per 2.5 s
    assert report["visual_bible"]["style"] and report["music"]["choice"].startswith("episode:")
    shot_calls = [c for c in calls if "Character design reference" not in c["prompt"]]
    assert len(shot_calls) == report["cinematic"]["pictures"]
    assert len({c["seed"] for c in shot_calls}) == len(shot_calls)  # every shot is its own picture
    assert any(c["refs"] for c in shot_calls[1:])  # later shots keep the place (and characters) by reference


def test_cinematic_shot_that_fails_its_check_is_redrawn_within_the_cap(db, monkeypatch):
    import shutil

    from app.modules.image_generation.service import PlaceholderImages
    from app.modules.video_rendering import picture_check as pc

    if not shutil.which(get_settings().resolved_ffmpeg) and not Path(get_settings().resolved_ffmpeg).exists():
        return
    channel = current_channel(db)
    snapshot = open_snapshot(db, channel.id)
    run_snapshot(db, snapshot.id, collectors=[FixtureCollector()], llm=None)
    topic = db.scalars(select(TopicIdea).where(TopicIdea.title.ilike("%robot%"))).one()
    topic.status = "accepted"
    db.commit()
    script = generate_script(db, topic.id, llm=None, video_type="image_to_video")
    approve_script(db, script.id, facts_acknowledged=True)
    seeds = []

    class Recording(PlaceholderImages):
        name = "stand-in"
        real = True
        supports_references = True

        def generate(self, prompt, out_path, size=(1080, 1920), references=None, seed=None):
            if "Character design reference" not in prompt:
                seeds.append(seed)
            return super().generate(prompt, out_path, size)

    checks = []

    def fake_check(llm, jpeg, expected, *, min_score):
        checks.append(expected)
        first = len(checks) == 1  # only the very first shot fails
        return pc.PictureCheck(score=30 if first else 90, passed=not first, problems=["character cut in half"] if first else [])

    monkeypatch.setattr(render_service, "image_provider_for", lambda channel, on_wait=None: Recording())
    monkeypatch.setattr(pc, "checker", lambda settings: object())
    monkeypatch.setattr(pc, "check_frame", fake_check)
    episode = begin_render(db, script.id)
    execute_render(str(episode.id), iso(episode.render_started_at))
    db.expire_all()
    episode = db.get(Episode, episode.id)
    report = episode.qc_report
    assert episode.state == "qc_passed", report or episode.error
    assert report["cinematic"]["redrawn"] == 1
    assert len(seeds) == report["cinematic"]["pictures"] + 1 and seeds[0] != seeds[1]
    assert report["shot_checks"][0]["redrawn"] == 1 and report["shot_checks"][0]["passed"]
    assert report["cinematic"]["shot_checks"]["checked"] == report["cinematic"]["pictures"]


def test_checked_on_this_mac_all_shots_are_drawn_first_and_only_a_better_redraw_replaces_one(db, monkeypatch):
    import shutil

    from app.modules.image_generation.service import PlaceholderImages
    from app.modules.video_rendering import picture_check as pc

    if not shutil.which(get_settings().resolved_ffmpeg) and not Path(get_settings().resolved_ffmpeg).exists():
        return
    channel = current_channel(db)
    snapshot = open_snapshot(db, channel.id)
    run_snapshot(db, snapshot.id, collectors=[FixtureCollector()], llm=None)
    topic = db.scalars(select(TopicIdea).where(TopicIdea.title.ilike("%robot%"))).one()
    topic.status = "accepted"
    db.commit()
    script = generate_script(db, topic.id, llm=None, video_type="image_to_video")
    approve_script(db, script.id, facts_acknowledged=True)
    log = []

    class Recording(PlaceholderImages):
        name = "stand-in"
        real = True
        supports_references = True

        def generate(self, prompt, out_path, size=(1080, 1920), references=None, seed=None):
            if "Character design reference" not in prompt:
                log.append("draw")
            return super().generate(prompt, out_path, size)

    scores = {0: 10, 1: 40}  # the first two shots fail; everything else is fine
    checked = []

    def judge(llm, jpeg, characters, place):
        log.append("check")
        n = len(checked)
        first_round = log.count("draw") if not checked else judge.first
        judge.first = first_round
        checked.append(n)
        if n < first_round:
            score = scores.get(n, 100)
        else:  # redraws: shot 0 comes out right at once, shot 1 never gets better
            score = 100 if n == first_round else 20
        return pc.PictureCheck(score=score, passed=score >= 70)

    monkeypatch.setattr(render_service, "image_provider_for", lambda channel, on_wait=None: Recording())
    monkeypatch.setattr(pc, "checker", lambda settings: None)
    monkeypatch.setattr(pc, "local_checker", lambda settings: object())
    monkeypatch.setattr(pc, "check_shot_locally", judge)
    episode = begin_render(db, script.id)
    execute_render(str(episode.id), iso(episode.render_started_at))
    db.expire_all()
    episode = db.get(Episode, episode.id)
    report = episode.qc_report
    assert episode.state == "qc_passed", report or episode.error
    total = report["cinematic"]["pictures"]
    assert log[:2 * total] == ["draw"] * total + ["check"] * total  # one model at a time
    assert log[2 * total:] == ["draw", "draw", "check", "check", "draw", "check"]
    first, second = report["shot_checks"][:2]
    assert first["score"] == 100 and first["redrawn"] == 1 and second["score"] == 40 and second["redrawn"] == 2
    assert len(report["shot_checks"]) == total and report["cinematic"]["redrawn"] == 3
    assert not list(get_settings().storage_path.glob("images/*/*-try.png"))
