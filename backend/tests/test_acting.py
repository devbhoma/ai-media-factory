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


def test_a_scripted_point_comes_down_while_someone_else_talks():
    from app.modules.video_rendering.acting import act

    segs = [{"speaker": "mum", "start": 0.0, "end": 1.5, "emotion": "calm"},
            {"speaker": "mum", "start": 1.6, "end": 2.4, "emotion": "calm"},
            {"speaker": "bunty", "start": 2.8, "end": 4.0, "emotion": "whining"}]
    assert act("mum", "point", "angry", 1.55, segs).pose == "point"  # her own pause: the finger stays up
    assert act("mum", "point", "angry", 2.6, segs).pose == "point"  # just finished: still has the floor
    assert act("mum", "point", "angry", 3.0, segs).pose == "idle"  # Bunty talks: the arm comes down
    assert act("dadaji", "point", "neutral", 3.0, segs).pose == "point"  # silent: the pose is the action


def test_shots_cut_when_a_new_speaker_starts():
    from app.modules.video_rendering.shots import _speech_bounds

    segs = [{"speaker": "a", "start": 0.1, "end": 1.0}, {"speaker": "a", "start": 1.1, "end": 2.0},
            {"speaker": "b", "start": 2.3, "end": 3.0}, {"speaker": "narrator", "start": 3.2, "end": 3.9}]
    assert _speech_bounds(segs, 120, 30) == [(0, 69, "a"), (69, 96, "b"), (96, 120, None)]
