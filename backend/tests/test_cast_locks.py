"""Series cast S1: cast members are recognised however the script spells them, and keep one voice."""

from app.core.config import get_settings
from app.models import Character
from app.modules.channels.service import current_channel
from app.modules.series import service
from app.modules.series.names import core_name, match_cast, skeleton
from app.modules.voice_generation.casting import cast_voices, new_voice_locks
from app.schemas.script import CharacterSpec


def _member(db, channel, name, **data):
    return service.create_cast_member(db, channel, {"name": name, "kind": "human", "rig_type": "human", **data})


def test_names_reduce_to_the_same_core_and_skeleton():
    assert core_name("Ravi bhaiya") == "ravi" and core_name("Meera Didi!") == "meera" and core_name("रवि भैया") == "रवि"
    assert skeleton("Ravi") == skeleton("रवि") == "rv"
    assert skeleton("Chiku") == skeleton("चीकू")
    assert skeleton("Kavya") == skeleton("काव्या")
    assert skeleton("Bhola") == skeleton("भोला")


def test_match_cast_handles_variants_and_refuses_ambiguity(db):
    channel = current_channel(db)
    ravi = _member(db, channel, "Ravi")
    meera = _member(db, channel, "Meera", name_variants=["Mira"])
    cast = [ravi, meera]
    assert match_cast("ravi", cast) is ravi
    assert match_cast("Ravi bhaiya", cast) is ravi
    assert match_cast("रवि", cast) is ravi
    assert match_cast("Ravi Kumar", cast) is ravi
    assert match_cast("Mira", cast) is meera
    assert match_cast("Guest", cast) is None
    assert match_cast("anything", cast, character_id=str(meera.id)) is meera
    rohan = _member(db, channel, "Rohan")
    roshan = _member(db, channel, "Roshni")
    # A name that only loosely resembles cast members is not locked by guesswork.
    assert match_cast("Ronny", [rohan, roshan]) is None


def test_lock_cast_matches_spelling_variants_and_carries_the_voice_lock(db):
    channel = current_channel(db)
    ravi = _member(db, channel, "Ravi", look={"outfit_color": "#DC2626"})
    ravi = service.update_cast_member(db, channel, ravi.id, {"voice_locks": {"kokoro:hi": {"voice": "hm_psi", "pitch": 3}}})
    payload = {"characters": [{"id": "c1", "name": "रवि भैया", "rig_type": "cat", "outfit_color": "#000000"}]}
    locked = service.lock_cast(payload, [ravi])["characters"][0]
    assert locked["name"] == "Ravi" and locked["locked"] and locked["outfit_color"] == "#DC2626"
    assert locked["cast_id"] == str(ravi.id)
    assert locked["voice_locks"]["kokoro:hi"]["voice"] == "hm_psi"


def test_locked_voice_wins_and_nobody_else_gets_it():
    settings = get_settings()
    ravi = CharacterSpec(id="ravi", name="Ravi", rig_type="human", cast_id="x1",
                         voice={"gender": "male", "age": "adult"},
                         voice_locks={"kokoro:hi": {"voice": "hm_psi", "pitch": 2}})
    guest = CharacterSpec(id="g", name="Arjun", rig_type="human", voice={"gender": "male", "age": "adult"})
    # The guest comes first, so without the lock it would take the first free male voice.
    cast = cast_voices([guest, ravi], {"ravi", "g"}, provider="kokoro", language="hi", settings=settings)
    assert cast["ravi"].voice_name == "hm_psi" and cast["ravi"].pitch_pct == 2
    assert cast["g"].voice_name != "hm_psi"


def test_a_lock_for_another_provider_is_not_used_and_a_new_one_is_proposed():
    settings = get_settings()
    ravi = CharacterSpec(id="ravi", name="Ravi", rig_type="human", cast_id="x1",
                         voice={"gender": "male", "age": "adult"},
                         voice_locks={"hindi:hi": {"voice": "hi-IN-MadhurNeural"}})
    cast = cast_voices([ravi], {"ravi"}, provider="kokoro", language="hi", settings=settings)
    assert cast["ravi"].voice_name.startswith("hm_")
    fresh = new_voice_locks([ravi], cast, provider="kokoro", language="hi")
    assert fresh == {"x1": {"voice": cast["ravi"].voice_name, "pitch": cast["ravi"].pitch_pct, "style": "", "rate": 0}}
    # Not a cast member: nothing to lock.
    guest = CharacterSpec(id="g", name="Arjun", rig_type="human")
    assert new_voice_locks([guest], cast_voices([guest], {"g"}, provider="kokoro", language="hi", settings=settings),
                           provider="kokoro", language="hi") == {}


def test_children_sound_like_children():
    from app.modules.voice_generation.direction import line_prosody

    settings = get_settings()
    tinku = CharacterSpec(id="tinku", name="Tinku", rig_type="child", cast_id="t1",
                          voice={"gender": "male", "age": "child"},
                          voice_locks={"kokoro:hi": {"voice": "hm_psi", "pitch": 20, "rate": 10}})
    pinky = CharacterSpec(id="pinky", name="Pinky", rig_type="child", voice={"gender": "female", "age": "child"})
    papa = CharacterSpec(id="papa", name="Papa", rig_type="human", voice={"gender": "male", "age": "adult"})
    cast = cast_voices([tinku, pinky, papa], {"tinku", "pinky", "papa"}, provider="kokoro", language="hi",
                       settings=settings)
    # A locked child keeps the full +20% pitch and their own faster pace; an unlocked child still sounds young.
    assert (cast["tinku"].pitch_pct, cast["tinku"].rate_pct) == (20, 10)
    assert cast["pinky"].pitch_pct >= 14 and cast["pinky"].rate_pct > 0
    assert cast["papa"].rate_pct == 0
    line = line_prosody(emotion="happy", intensity=1.0, pace="", story_beat=None, is_narrator=False,
                        base_rate_pct=0, pitch_offset_pct=cast["tinku"].pitch_pct)
    assert line.pitch_pct == 20  # never past the limit, however excited


def test_owner_voice_lock_keeps_a_child_pitch_and_rate(db):
    channel = current_channel(db)
    kid = service.create_cast_member(db, channel, {
        "name": "टिंकू", "kind": "person", "rig_type": "child",
        "voice_locks": {"kokoro:hi": {"voice": "hm_psi", "pitch": 20, "rate": 10}}})
    assert kid.voice_locks["kokoro:hi"]["pitch"] == 20 and kid.voice_locks["kokoro:hi"]["rate"] == 10


def test_first_render_locks_cast_voices(db):
    from app.modules.video_rendering.service import refresh_cast_voice_locks, remember_cast_voices
    from app.modules.voice_generation.casting import CastVoice

    channel = current_channel(db)
    ravi = _member(db, channel, "Ravi")

    class Parsed:
        characters = [CharacterSpec(id="ravi", name="Ravi", rig_type="human", cast_id=str(ravi.id))]

    named = remember_cast_voices(db, channel.id, Parsed(), {"ravi": CastVoice("ravi", "hm_omega", 4, "")},
                                 provider="kokoro", language="hi")
    assert named == ["Ravi"]
    db.refresh(ravi)
    assert ravi.voice_locks["kokoro:hi"]["voice"] == "hm_omega" and ravi.voice_locks["kokoro:hi"]["pitch"] == 4
    # A second render keeps the first lock, and the script's stale copy is refreshed from the bible.
    assert remember_cast_voices(db, channel.id, Parsed(), {"ravi": CastVoice("ravi", "hm_psi", 0, "")},
                                provider="kokoro", language="hi") == []
    parsed = Parsed()
    refresh_cast_voice_locks(db, channel.id, parsed)
    assert parsed.characters[0].voice_locks["kokoro:hi"]["voice"] == "hm_omega"
    assert db.get(Character, ravi.id).voice_locks["kokoro:hi"]["voice"] == "hm_omega"
