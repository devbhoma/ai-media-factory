from app.modules.video_rendering.acting import act

LINES = [
    {"speaker": "mummy", "start": 0.0, "end": 1.5, "emotion": "angry"},
    {"speaker": "botu", "start": 2.0, "end": 3.5, "emotion": "deadpan"},
]


def test_the_speaker_acts_the_line():
    assert act("mummy", "idle", "neutral", 0.5, LINES) == act("mummy", "talk", "happy", 0.5, LINES)
    acted = act("mummy", "idle", "neutral", 0.5, LINES)
    assert (acted.pose, acted.expression) == ("point", "angry")
    deadpan = act("botu", "talk", "happy", 2.5, LINES)
    assert deadpan.expression == "neutral" and deadpan.pose == "talk"


def test_listeners_react_once_the_line_lands():
    assert act("bunty", "idle", "happy", 1.0, LINES).expression == "happy"  # still listening
    assert act("bunty", "idle", "happy", 1.8, LINES).expression == "shocked"  # after the shout
    assert act("mummy", "point", "angry", 3.8, LINES).expression == "confused"  # after the deadpan punchline
    assert act("bunty", "idle", "happy", 5.5, LINES).expression == "happy"  # the take wears off


def test_staging_poses_are_kept_and_no_voice_means_no_change():
    assert act("mummy", "sit", "neutral", 0.5, LINES).pose == "sit"
    assert act("mummy", "idle", "neutral", 0.5, None).expression == "neutral"
