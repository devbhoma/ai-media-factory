import math
import struct
import wave
from pathlib import Path

from PIL import Image

from app.core.config import get_settings
from app.modules.video_rendering.engines import (
    build_stage_background,
    render_3d_scene,
    render_image_to_video_scene,
    render_motion_graphic_scene,
    render_puppet_scene,
)
from app.modules.video_rendering.lipsync import analyze_wav_lipsync
from app.modules.video_rendering.overlays import apply_overlays
from app.modules.video_rendering.probe import probe_duration
from app.modules.video_rendering.sfx import resolve_sfx_path
from app.modules.video_types import (
    PIPELINE_SPECS,
    RenderConfig,
    get_pipeline_spec,
    resolve_scene_engine,
    resolve_video_type,
)
from app.modules.video_types.story_planner import plan_story_assets, validate_character_consistency
from app.schemas.script import ActorBeat, CharacterSpec, PropBeat, Scene, ScriptPayload, StageBackground, VoiceDirection
from tests.conftest import login


def _write_test_wav(path: Path, duration_s: float = 1.0, rate: int = 16000) -> Path:
    n = int(duration_s * rate)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        frames = bytearray()
        for i in range(n):
            t = i / rate
            # Alternating speech bursts and silence
            amp = 18000 if (int(t * 4) % 2 == 0) else 80
            val = int(amp * math.sin(2 * math.pi * 240 * t))
            frames.extend(struct.pack("<h", max(-32767, min(32767, val))))
        wf.writeframes(bytes(frames))
    return path


def test_video_type_and_dedicated_pipeline_routing():
    assert resolve_video_type("auto", series="ai_comedy", title="The Monkey Who Outsmarted Everyone") == "cartoon"
    assert resolve_video_type("auto", series="future", title="A Robot Colony on Mars") == "3d_animated"
    assert resolve_video_type("auto", series="puzzles", title="Find the Different Emoji") == "motion_graphics"
    assert resolve_video_type("auto", series="mystery", title="The Secret Village That Disappeared") == "image_to_video"
    assert resolve_video_type("image_based", series="ai_comedy", title="Anything") == "image_based"

    assert resolve_scene_engine("2d_animated", "auto", "image") == "2d_puppet"
    assert resolve_scene_engine("cartoon", "auto", "image") == "cartoon_2d"
    assert resolve_scene_engine("3d_animated", "auto", "image") == "3d_scene"
    assert resolve_scene_engine("image_to_video", "auto", "image") == "image_to_video"
    assert resolve_scene_engine("motion_graphics", "auto", "image") == "motion_graphic"
    assert resolve_scene_engine("image_based", "auto", "image") == "image_ken_burns"
    assert resolve_scene_engine("hybrid", "auto", "punch_in") == "image_to_video"

    for vtype in ("image_based", "image_to_video", "2d_animated", "3d_animated", "cartoon", "motion_graphics", "hybrid"):
        spec = get_pipeline_spec(vtype)
        assert spec["video_type"] == vtype
        assert vtype in PIPELINE_SPECS


def test_render_config_overlays_off_by_default_and_aspect_sync():
    cfg = RenderConfig()
    assert cfg.show_subtitles is False
    assert cfg.show_title is False
    assert cfg.show_on_screen_text is False
    assert cfg.caption_style == "none"

    wide = RenderConfig(aspect_ratio="16:9")
    assert (wide.width, wide.height) == (1920, 1080)
    square = RenderConfig(aspect_ratio="1:1")
    assert (square.width, square.height) == (1080, 1080)

    # Confirm apply_overlays leaves frames untouched when all flags are False
    frame = Image.new("RGB", (360, 640), (40, 80, 120))
    raw_before = frame.tobytes()
    apply_overlays(frame, config=cfg, subtitle_text="Hello world", title_text="My Title", on_screen_text="Callout")
    assert frame.tobytes() == raw_before

    # Confirm enabling subtitles explicitly draws onto the frame
    cfg_sub = RenderConfig(show_subtitles=True)
    apply_overlays(frame, config=cfg_sub, subtitle_text="Hello world")
    assert frame.tobytes() != raw_before


def test_original_story_planner_and_character_consistency():
    base = ScriptPayload(
        topic="A Robot Who Opened a Chai Cafe in a Rainy City",
        audience="General audience",
        format="short",
        video_type="2d_animated",
        duration_target_seconds=28,
        scenes=[
            Scene(narration="On a rainy evening, a tiny robot opened a cozy chai stall on Main Street.", duration_seconds=6.0),
            Scene(narration="A tired student walked in and couldn't believe who was pouring tea.", duration_seconds=6.0),
            Scene(narration="Suddenly the power flickered and the espresso machine sparked!", duration_seconds=6.0),
            Scene(narration="The robot used its glowing core to warm the kettle and saved the night.", duration_seconds=6.0),
        ],
        voice=VoiceDirection(tone="warm", speed="natural", emotion="curious"),
        cta="Subscribe for more original stories.",
        title="The Little Robot's Rainy Chai Cafe",
        description="An original animated story about a resourceful robot running a cozy street cafe.",
        tags=["animation", "story"],
        thumbnail_concept="Warm glowing cafe in the rain with a friendly robot pouring tea",
        series="what_if",
    )
    planned = plan_story_assets(base, "2d_animated")
    assert planned.story_arc is not None and planned.story_arc.introduction
    assert len(planned.characters) >= 2
    assert len(planned.stage_backgrounds) >= 1
    # Must NEVER default to the reference cliff_climb background for a cafe story!
    assert all(bg.theme != "cliff_climb" for bg in planned.stage_backgrounds)
    assert all(len(scene.actors) >= 1 for scene in planned.scenes)
    report = validate_character_consistency(planned, "2d_animated")
    assert report["passed"] is True
    assert report["score"] >= 95.0


def test_video_types_endpoint_and_pre_draft_video_type_selection(client):
    headers = login(client)
    res = client.get("/api/video-types", headers=headers)
    assert res.status_code == 200
    body = res.json()
    ids = {item["id"] for item in body["video_types"]}
    assert {"auto", "image_based", "image_to_video", "2d_animated", "3d_animated", "cartoon", "motion_graphics", "hybrid"} <= ids
    assert "3d_animated" in body["pipelines"]
    assert body["default_render_config"]["show_subtitles"] is False

    # Add a custom topic (auto-accepted) and draft a script with 3d_animated chosen BEFORE drafting!
    created_topic = client.post(
        "/api/topics",
        headers=headers,
        json={"title": "Exploring an Underwater Crystal City", "series": "future", "angle": "Original 3D adventure"},
    )
    assert created_topic.status_code == 201
    topic_id = created_topic.json()["id"]
    accepted = client.post(f"/api/topics/{topic_id}/accept", headers=headers)
    assert accepted.status_code == 200

    drafted = client.post(
        f"/api/topics/{topic_id}/scripts",
        headers=headers,
        json={
            "video_type": "3d_animated",
            "render_config": {
                "video_type": "3d_animated",
                "aspect_ratio": "16:9",
                "show_subtitles": False,
                "show_title": True,
                "show_on_screen_text": False,
            },
        },
    )
    assert drafted.status_code == 200
    script_data = drafted.json()
    assert script_data["video_type"] == "3d_animated"
    assert script_data["payload"]["video_type"] == "3d_animated"
    assert script_data["payload"]["render_config"]["aspect_ratio"] == "16:9"
    assert script_data["payload"]["render_config"]["show_subtitles"] is False
    assert script_data["payload"]["render_config"]["show_title"] is True
    assert len(script_data["payload"]["characters"]) >= 2
    assert script_data["payload"]["stage_backgrounds"][0]["theme"] == "underwater"

    # Characters should also be persisted to the channel character registry
    chars = client.get("/api/characters", headers=headers)
    assert chars.status_code == 200
    assert len(chars.json()) >= 2


def test_lipsync_and_all_dedicated_animation_engines(tmp_path: Path):
    settings = get_settings()
    sfx_path = resolve_sfx_path(tmp_path, "whoosh")
    assert sfx_path.is_file() and sfx_path.stat().st_size > 1000

    wav = _write_test_wav(tmp_path / "speech.wav", duration_s=1.0)
    lips = analyze_wav_lipsync(wav, frames=15, fps=15)
    assert len(lips) == 15
    assert any(lf.viseme in {"mid", "wide", "round"} for lf in lips)
    assert any(lf.viseme == "closed" for lf in lips)

    cfg = RenderConfig(width=360, height=640, fps=15, quality_preset="draft")
    bg_spec = StageBackground(id="forest_1", theme="forest", time_of_day="day", weather="clouds")
    bg = build_stage_background(cfg.width, cfg.height, bg_spec)
    cast = {
        "lead": CharacterSpec(id="lead", name="Maya", rig_type="human", outfit_color="#2563EB", accent="#F59E0B", hair_style="bob"),
        "comp": CharacterSpec(id="comp", name="Bittu", rig_type="robot", outfit_color="#0F766E", accent="#FB7185", hair_style="antenna"),
    }
    scene = Scene(
        narration="Maya walked through the forest with Bittu right beside her.",
        duration_seconds=2.0,
        on_screen_text="",
        visual_role="image",
        camera_angle="orbit",
        transition_in="fade",
        actors=[
            ActorBeat(character_id="lead", x=0.30, target_x=0.45, y=0.72, pose="walk", expression="excited", talking=True),
            ActorBeat(character_id="comp", x=0.70, target_x=0.62, y=0.72, facing="left", pose="wave", expression="happy", talking=False),
        ],
        props=[PropBeat(kind="lightbulb", from_x=0.38, from_y=0.52, to_x=0.52, to_y=0.46)],
    )

    # 1. Full 2D Articulated Engine
    out_2d = tmp_path / "scene_2d.mp4"
    render_puppet_scene(
        ffmpeg=settings.resolved_ffmpeg, out_path=out_2d, scene=scene, scene_index=0,
        frames=15, config=cfg, cast=cast, stage_bg=bg, bg_spec=bg_spec, voice_path=wav,
    )
    assert out_2d.is_file() and probe_duration(settings.resolved_ffprobe, out_2d) > 0.8

    # 2. Cartoon 2D Engine
    out_cartoon = tmp_path / "scene_cartoon.mp4"
    render_puppet_scene(
        ffmpeg=settings.resolved_ffmpeg, out_path=out_cartoon, scene=scene, scene_index=0,
        frames=15, config=cfg, cast=cast, stage_bg=bg, bg_spec=bg_spec, voice_path=wav, cartoon_mode=True,
    )
    assert out_cartoon.is_file() and probe_duration(settings.resolved_ffprobe, out_cartoon) > 0.8

    # 3. Full 3D Stylized Engine
    out_3d = tmp_path / "scene_3d.mp4"
    render_3d_scene(
        ffmpeg=settings.resolved_ffmpeg, out_path=out_3d, scene=scene, scene_index=0,
        frames=15, config=cfg, cast=cast, bg_spec=bg_spec, voice_path=wav,
    )
    assert out_3d.is_file() and probe_duration(settings.resolved_ffprobe, out_3d) > 0.8

    # 4. Image-to-Video 2.5D Engine
    src_img = tmp_path / "keyframe.png"
    bg.save(src_img, format="PNG")
    out_i2v = tmp_path / "scene_i2v.mp4"
    render_image_to_video_scene(
        ffmpeg=settings.resolved_ffmpeg, out_path=out_i2v, source_image=src_img,
        scene=scene, scene_index=0, frames=15, config=cfg, bg_spec=bg_spec,
    )
    assert out_i2v.is_file() and probe_duration(settings.resolved_ffprobe, out_i2v) > 0.8

    # 5. Motion Graphics Engine
    out_mg = tmp_path / "scene_mg.mp4"
    render_motion_graphic_scene(
        ffmpeg=settings.resolved_ffmpeg, out_path=out_mg, scene=scene, frames=15, config=cfg,
    )
    assert out_mg.is_file() and probe_duration(settings.resolved_ffprobe, out_mg) > 0.8


def test_story_alignment_reconciliation_bear_doctor_and_rabbit():
    """Verify architectural fix for disconnected species, colors, floating actors, missing cast, and clinic setting."""
    from app.modules.video_rendering.scene_validator import repair_scene_for_regeneration, validate_scene_spec
    from app.modules.video_types.scene_director import build_story_blueprint

    # Reproduce the exact disconnected LLM output seen in production 91330c23
    raw = ScriptPayload.model_validate(
        {
            "topic": "When Animals Become Doctors",
            "audience": "General audience",
            "language": "hi",
            "format": "short",
            "video_type": "2d_animated",
            "series": "ai_comedy",
            "title": "जानवरों का अजीब अस्पताल",
            "description": "जंगल में खुला जानवरों का अनोखा अस्पताल जहाँ डॉक्टर भालू खरगोश का इलाज करते हैं।",
            "tags": ["animals", "doctor"],
            "thumbnail_concept": "Bear doctor examining rabbit patient",
            "cta": "अगली मजेदार कहानी के लिए जुड़ें!",
            "duration_target_seconds": 30,
            "voice": {"tone": "warm", "speed": "natural", "emotion": "happy"},
            "characters": [
                {
                    "id": "char_bear",
                    "name": "डॉक्टर भालू",
                    "role": "Chief Doctor",
                    "rig_type": "scientist",  # wrong rig!
                    "skin_color": "brown",  # named color!
                    "outfit_color": "white",  # named color!
                    "accent": "Calm Hindi",  # non-color string!
                    "accessory": "glasses",
                    "appearance_prompt": "A friendly brown bear wearing a white doctor coat and round glasses",
                },
                {
                    "id": "char_rabbit",
                    "name": "मरीज खरगोश",
                    "role": "Patient",
                    "rig_type": "cat",  # wrong rig!
                    "skin_color": "white",
                    "outfit_color": "blue",
                    "accent": "Energetic Hindi",
                    "accessory": "none",
                    "appearance_prompt": "A small white rabbit wearing a blue scarf, looking worried",
                },
            ],
            "stage_backgrounds": [
                {
                    "id": "bg_clinic",
                    "theme": "laboratory",  # wrong sci-fi lab theme!
                    "time_of_day": "day",
                    "weather": "clear",
                    "prompt": "A cozy animal clinic inside a big tree trunk, medical shelves, warm lighting",
                    "description": "जंगल के बीचों-बीच बना हुआ पशु अस्पताल।",
                    "elements": ["desk", "shelf", "plant"],
                }
            ],
            "scenes": [
                {
                    "narration": "जब जंगल में जानवरों ने खुद का अस्पताल खोला, तो डॉक्टर भालू कुर्सी पर बैठे थे।",
                    "action_description": "डॉक्टर भालू अपनी कुर्सी पर बैठकर इंतज़ार कर रहा है।",
                    "visual_prompt": "A brown bear doctor sitting behind a wooden desk in a tree clinic, smiling",
                    "duration_seconds": 6.0,
                    "background_id": "bg_clinic",
                    "actors": [{"character_id": "char_bear", "x": 0.5, "y": 0.5, "pose": "sit", "expression": "happy"}],
                    "props": [{"kind": "cup", "from_x": 0.4, "from_y": 0.5, "to_x": 0.4, "to_y": 0.5}],
                },
                {
                    "narration": "अरे देखिए, पहला मरीज खरगोश कूदते हुए कमरे में आ पहुँचा है!",
                    "action_description": "खरगोश कूदते हुए कमरे में आता है।",
                    "visual_prompt": "A worried white rabbit hopping into the clinic room",
                    "duration_seconds": 6.0,
                    "background_id": "bg_clinic",
                    "actors": [{"character_id": "char_rabbit", "x": 0.2, "y": 0.5, "pose": "walk", "expression": "sad"}],
                    "props": [{"kind": "spark", "from_x": 0.36, "from_y": 0.56, "to_x": 0.6, "to_y": 0.48}],
                },
                {
                    "narration": "डॉक्टर भालू ने स्टेथोस्कोप निकाला और खरगोश की धड़कन सुनने लगे।",
                    "action_description": "डॉक्टर भालू खरगोश की जाँच करता है।",
                    "visual_prompt": "A bear doctor using a stethoscope on a nervous rabbit patient",
                    "duration_seconds": 6.0,
                    "background_id": "bg_clinic",
                    "actors": [
                        {"character_id": "char_bear", "x": 0.6, "y": 0.5, "pose": "work", "expression": "determined"},
                        {"character_id": "char_rabbit", "x": 0.4, "y": 0.5, "pose": "sit", "expression": "shocked"},
                    ],
                },
                {
                    "narration": "डॉक्टर भालू ने पर्ची पर गाजर का नुस्खा लिखा और खरगोश को दे दिया!",
                    "action_description": "डॉक्टर भालू पर्ची पर लिखता है और खरगोश को देता है।",
                    "visual_prompt": "A bear doctor holding a prescription paper with a drawing of a carrot for the rabbit",
                    "duration_seconds": 6.0,
                    "background_id": "bg_clinic",
                    "actors": [{"character_id": "char_bear", "x": 0.5, "y": 0.5, "pose": "talk", "expression": "laughing"}],
                },
                {
                    "narration": "इलाज सुनकर खरगोश गाजर लेकर खुशी से नाचने लगा और डॉक्टर भालू मुस्कुराने लगे!",
                    "action_description": "खरगोश खुशी से नाचता है और डॉक्टर भालू मुस्कुराता है।",
                    "visual_prompt": "A happy rabbit jumping with joy holding a carrot, bear doctor smiling",
                    "duration_seconds": 6.0,
                    "background_id": "bg_clinic",
                    "actors": [{"character_id": "char_rabbit", "x": 0.5, "y": 0.5, "pose": "celebrate", "expression": "happy"}],
                    "props": [{"kind": "spark", "from_x": 0.36, "from_y": 0.56, "to_x": 0.6, "to_y": 0.48}],
                },
            ],
        }
    )

    # 1. Validator MUST catch the disconnects BEFORE repair!
    pre_s4 = validate_scene_spec(raw, 3, "2d_animated")
    assert pre_s4["passed"] is False
    assert any("खरगोश" in issue or "missing" in issue.lower() for issue in pre_s4["issues"])
    assert any("floats" in issue.lower() for issue in pre_s4["issues"])

    pre_s2 = validate_scene_spec(raw, 1, "2d_animated")
    assert pre_s2["passed"] is False
    assert any("spark" in issue.lower() for issue in pre_s2["issues"])

    # 2. Targeted repair regenerates the failing scene cleanly
    repaired_once, _ = repair_scene_for_regeneration(raw, 3, "2d_animated")
    assert validate_scene_spec(repaired_once, 3, "2d_animated")["passed"] is True

    # 3. Full story blueprint reconciliation fixes ALL 5 scenes & character profiles
    fixed, blueprint = build_story_blueprint(raw, "2d_animated")
    assert len(blueprint) == 5

    bear = next(c for c in fixed.characters if c.id == "char_bear")
    rabbit = next(c for c in fixed.characters if c.id == "char_rabbit")
    assert bear.rig_type == "bear"
    assert bear.costume == "doctor_coat"
    assert bear.skin_color == "#8B5A2B"
    assert bear.outfit_color == "#F8FAFC"
    assert bear.accent.startswith("#") and len(bear.accent) == 7

    assert rabbit.rig_type == "rabbit"
    assert rabbit.skin_color == "#F8FAFC"
    assert rabbit.outfit_color == "#2563EB"
    assert rabbit.accessory == "scarf"

    assert fixed.stage_backgrounds[0].theme == "forest_clinic"

    # Scene 2: rabbit hops, NO random spark prop!
    assert fixed.scenes[1].actors[0].pose == "hop"
    assert all(p.kind != "spark" for p in fixed.scenes[1].props)

    # Scene 3: doctor examines rabbit with stethoscope
    assert any(a.pose == "examine" for a in fixed.scenes[2].actors)
    assert any(p.kind == "stethoscope" for p in fixed.scenes[2].props)

    # Scene 4: BOTH bear AND rabbit present, prescription/carrot prop mapped, grounded on floor
    assert {a.character_id for a in fixed.scenes[3].actors} == {"char_bear", "char_rabbit"}
    assert any(p.kind in {"prescription", "carrot"} for p in fixed.scenes[3].props)
    assert all(0.65 <= a.y <= 0.78 for a in fixed.scenes[3].actors)

    # Scene 5: BOTH rabbit AND bear present, carrot prop mapped, NO random spark
    assert {a.character_id for a in fixed.scenes[4].actors} == {"char_rabbit", "char_bear"}
    assert any(p.kind == "carrot" for p in fixed.scenes[4].props)
    assert all(p.kind != "spark" for p in fixed.scenes[4].props)

    # Every single scene now passes alignment QC!
    for i in range(len(fixed.scenes)):
        res = validate_scene_spec(fixed, i, "2d_animated")
        assert res["passed"] is True, f"Scene {i+1} failed: {res['issues']}"
    assert validate_character_consistency(fixed, "2d_animated")["passed"] is True


def test_story_alignment_boy_forest_injured_bird_and_clip_validation(tmp_path: Path):
    """Verify dynamic story-driven alignment for 'a boy walking through a forest and discovering an injured bird'."""
    from app.modules.video_rendering.scene_validator import validate_rendered_scene_clip, validate_scene_spec
    from app.modules.video_types.scene_director import build_story_blueprint

    settings = get_settings()
    story = ScriptPayload.model_validate(
        {
            "topic": "A boy walking through a forest discovers an injured bird",
            "audience": "Family audience",
            "language": "en",
            "format": "short",
            "video_type": "2d_animated",
            "series": "heartwarming",
            "title": "The Boy and the Little Forest Bird",
            "description": "A kind boy walks through a sunlit forest, discovers an injured bird, bandages its wing, and helps it fly again.",
            "tags": ["story", "forest", "kindness"],
            "thumbnail_concept": "Boy kneeling kindly beside a small blue bird in a sunlit forest",
            "cta": "Follow for more heartwarming animated stories!",
            "duration_target_seconds": 24,
            "voice": {"tone": "warm", "speed": "natural", "emotion": "gentle"},
            "characters": [
                {
                    "id": "boy",
                    "name": "Aarav",
                    "role": "Young Boy",
                    "rig_type": "child",
                    "skin_color": "#E5B28A",
                    "outfit_color": "green",
                    "accent": "yellow",
                    "accessory": "backpack",
                    "appearance_prompt": "A kind young boy in a green shirt with a yellow backpack",
                },
                {
                    "id": "bird",
                    "name": "Pip",
                    "role": "Little Bird",
                    "rig_type": "bird",
                    "skin_color": "sky blue",
                    "outfit_color": "sky blue",
                    "accent": "orange",
                    "appearance_prompt": "A small sky blue forest bird",
                },
            ],
            "scenes": [
                {
                    "narration": "Aarav walked quietly along the sunlit forest path.",
                    "action_description": "Aarav walks through the green forest.",
                    "visual_prompt": "Boy walking along a sunlit forest trail",
                    "duration_seconds": 6.0,
                },
                {
                    "narration": "Suddenly he spotted an injured bird resting near a tree.",
                    "action_description": "Aarav notices Pip the injured bird on the forest floor.",
                    "visual_prompt": "Boy discovers an injured blue bird on the forest ground",
                    "duration_seconds": 6.0,
                },
                {
                    "narration": "He knelt down gently and wrapped a tiny bandage around the bird's wing.",
                    "action_description": "Aarav kneels carefully beside Pip with a bandage.",
                    "visual_prompt": "Boy kneeling gently to bandage the little bird",
                    "duration_seconds": 6.0,
                },
                {
                    "narration": "Soon the happy bird flew up into the sky while Aarav cheered!",
                    "action_description": "Pip flies joyfully as Aarav celebrates in the forest.",
                    "visual_prompt": "Blue bird flying happily while boy celebrates in forest",
                    "duration_seconds": 6.0,
                },
            ],
        }
    )

    fixed, blueprint = build_story_blueprint(story, "2d_animated")
    assert fixed.stage_backgrounds[0].theme == "forest"
    assert len(blueprint) == 4
    for i in range(4):
        assert validate_scene_spec(fixed, i, "2d_animated")["passed"] is True

    # Render scene 1 & verify post-render clip validation (duration sync + real motion + non-blank)
    cfg = RenderConfig(width=360, height=640, fps=15, quality_preset="draft")
    bg_spec = fixed.stage_backgrounds[0]
    bg = build_stage_background(cfg.width, cfg.height, bg_spec)
    cast = {c.id: c for c in fixed.characters}
    clip = tmp_path / "boy_forest.mp4"
    render_puppet_scene(
        ffmpeg=settings.resolved_ffmpeg,
        out_path=clip,
        scene=fixed.scenes[0],
        scene_index=0,
        frames=30,
        config=cfg,
        cast=cast,
        stage_bg=bg,
        bg_spec=bg_spec,
    )
    clip_qc = validate_rendered_scene_clip(
        settings.resolved_ffmpeg, settings.resolved_ffprobe, clip, expected_frames=30, fps=15,
    )
    assert clip_qc["passed"] is True, f"Clip QC failed: {clip_qc}"
    assert clip_qc["motion_delta"] > 0.35

