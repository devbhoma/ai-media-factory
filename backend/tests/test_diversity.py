"""Diversity: fingerprints, repeats against recent videos, narrator rotation."""

from app.modules.video_rendering import diversity
from app.modules.voice_generation.casting import NARRATOR_POOL, episode_narrator


def _print(**over):
    base = {"series": "", "style": "clay", "palette": "rich jewel tones", "narrator": "hi-IN-SwaraNeural",
            "music": "upbeat-1.m4a", "characters": [{"name": "Meera", "look": "10-year-old girl, curly hair puffs, round glasses, yellow raincoat"}]}
    return {**base, **over}


def test_repeats_are_named():
    current = _print()
    assert diversity.repeats(current, []) == []
    notes = diversity.repeats(current, [_print(characters=[{"name": "Tara", "look": "10-year-old girl, curly hair puffs, round glasses, yellow raincoat"}])])
    assert any("narrator" in n for n in notes) and any("Music" in n for n in notes)
    assert any("Same look" in n for n in notes) and any("Meera looks like Tara" in n for n in notes)
    fresh = _print(style="papercut", narrator="hm_psi", music="calm-x.m4a",
                   characters=[{"name": "Kabir", "look": "elderly fisherman with a white beard and a blue lungi"}])
    assert diversity.repeats(fresh, [_print()]) == []


def test_series_episodes_may_share_cast_and_look():
    series = _print(series="s1")
    notes = diversity.repeats(series, [_print(series="s1", music="other.m4a")])
    assert notes == []


def test_narrator_rotates_and_skips_recent_voices():
    picks = {episode_narrator("hindi", "hi", f"ep-{i}", [], kokoro_ok=True) for i in range(30)}
    assert len(picks) >= 5 and all(p in NARRATOR_POOL["hi"] for p in picks)
    recent = ["hi-IN-SwaraNeural", "hf_alpha"]
    for i in range(20):
        assert episode_narrator("hindi", "hi", f"ep-{i}", recent, kokoro_ok=True)[1] not in recent
    assert all(p[0] == "hindi" for p in (episode_narrator("hindi", "hi", f"e{i}", [], kokoro_ok=False) for i in range(10)))
    assert episode_narrator("azure", "hi", "x", [], kokoro_ok=True) == ("azure", None)
    assert episode_narrator("kokoro", "en", "x", [], kokoro_ok=True)[0] == "kokoro"
