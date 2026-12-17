from PIL import Image

from app.modules.video_rendering.engines import toon_rig
from app.modules.video_rendering.lipsync import LipFrame, speech_lipsync, word_visemes
from app.schemas.script import CharacterSpec


def test_words_become_mouth_shapes():
    assert word_visemes("पापा") == ["closed", "wide", "closed", "wide"]
    assert word_visemes("बोटू")[:2] == ["closed", "round"]
    assert "smile" in word_visemes("दादाजी") and "teeth" in word_visemes("वार्म")


def test_only_the_speaker_moves_their_mouth_and_lips_close_on_m():
    fps = 10
    base = [LipFrame(0.8, "wide")] * 20  # loud speech for two seconds
    segments = [{"speaker": "mummy", "start": 0.0, "end": 0.9}, {"speaker": "bunty", "start": 1.0, "end": 2.0}]
    words = [{"word": "मम्मी", "start": 0.0, "end": 0.9}, {"word": "आआ", "start": 1.0, "end": 2.0}]
    lips = speech_lipsync(base, segments, words, fps)
    assert {lip.speaker for lip in lips[:9]} == {"mummy"} and {lip.speaker for lip in lips[10:]} == {"bunty"}
    assert lips[1].viseme == "closed" and lips[1].openness == 0.0  # "म": lips together even while loud
    assert lips[15].viseme == "wide" and lips[15].openness > 0.5


def test_silence_between_lines_closes_every_mouth():
    lips = speech_lipsync([LipFrame(0.8, "wide")] * 10, [{"speaker": "a", "start": 0.0, "end": 0.3}], [], 10)
    assert lips[8].speaker is None and lips[8].viseme == "closed"


def test_each_mouth_shape_draws_differently():
    spec = CharacterSpec(id="m", name="Mummy", rig_type="human")
    seen = set()
    for viseme in ("closed", "round", "smile", "wide", "teeth"):
        stage = Image.new("RGB", (540, 960), (240, 240, 240))
        toon_rig.draw_toon(stage, 270, 600, 1.6, spec, "idle", "neutral", "right", 0.0, True, 0.8, viseme=viseme)
        seen.add(stage.tobytes())
    assert len(seen) == 5
