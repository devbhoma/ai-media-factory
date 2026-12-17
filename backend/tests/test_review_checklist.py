from app.models import Episode, Script
from app.modules.video_rendering.review import review_checks, shared_voices, verdict


def _qc(segments, **extra):
    return {"passed": True, "failures": [], "voice": {"beats": [{"segments": segments}]}, **extra}


def _by_key(checks):
    return {c["key"]: c for c in checks}


def test_clean_render_is_ready():
    qc = _qc(
        [{"speaker": "a", "voice": "v1", "pitch": 0, "start": 0.2, "end": 2},
         {"speaker": "b", "voice": "v2", "pitch": 0, "start": 2.3, "end": 4}],
        overlays={"show_subtitles": True, "captions": "word_pop"},
        audio_licences={"unlicensed": []},
    )
    checks = review_checks(Episode(qc_report=qc, duration_seconds=38, state="qc_passed"), None)
    assert verdict(checks) == "ready", checks
    assert _by_key(checks)["voices"]["status"] == "pass"


def test_same_voice_same_pitch_is_flagged_but_a_pitch_shift_is_not():
    same = [{"speaker": "boy", "voice": "swara", "pitch": 2}, {"speaker": "mum", "voice": "swara", "pitch": 0}]
    shifted = [{"speaker": "boy", "voice": "swara", "pitch": 14}, {"speaker": "mum", "voice": "swara", "pitch": 0}]
    assert shared_voices(_qc(same)) == [("boy", "mum")]
    assert shared_voices(_qc(shifted)) == []


def test_failures_late_hook_long_video_and_unchecked_facts():
    qc = _qc([{"speaker": "a", "voice": "v", "start": 4.5, "end": 6}], failures=["Audio is silent"],
             audio_licences={"unlicensed": ["x.mp3"]})
    script = Script(payload={"fact_claims": [{"claim": "c"}]}, facts_acknowledged=False)
    checks = _by_key(review_checks(Episode(qc_report=qc, duration_seconds=75, state="qc_failed"), script))
    assert checks["render"]["status"] == "fail"
    assert checks["music"]["status"] == "fail"
    assert checks["hook"]["status"] == "warn"
    assert checks["length"]["status"] == "warn"
    assert checks["facts"]["status"] == "warn"
    assert verdict(list(checks.values())) == "fix"


def test_review_endpoint(client, db):
    from tests.conftest import login
    from app.modules.channels.service import current_channel

    from app.models import TopicIdea

    channel = current_channel(db)
    topic = TopicIdea(channel_id=channel.id, title="t", cluster_key="t", status="accepted")
    db.add(topic)
    db.flush()
    script = Script(channel_id=channel.id, topic_id=topic.id, title="t", narration="", payload={}, status="approved")
    db.add(script)
    db.flush()
    episode = Episode(channel_id=channel.id, script_id=script.id, topic_id=topic.id, state="qc_passed", duration_seconds=40,
                      qc_report=_qc([{"speaker": "a", "voice": "v", "start": 0.1, "end": 1}]))
    db.add(episode)
    db.commit()
    response = client.get(f"/api/episodes/{episode.id}/review", headers=login(client))
    assert response.status_code == 200, response.text
    assert response.json()["verdict"] in {"ready", "check"}


def test_old_reports_without_pitch_skip_the_voice_check():
    qc = _qc([{"speaker": "a", "voice": "v", "start": 0, "end": 1}, {"speaker": "b", "voice": "v", "start": 1, "end": 2}])
    assert "voices" not in _by_key(review_checks(Episode(qc_report=qc, duration_seconds=30, state="qc_passed"), None))
