"""Preview pictures of video templates (the Templates gallery shows them).

Each preview is drawn the way the template's engine draws a video, so the gallery shows what you get:
  toon_on_plate    a place painted in the template's place style, toon characters, its captions/callouts
  cinematic        one picture in the template's art style, palette and light
  motion_graphics  a frame of the motion graphics engine
Built-ins ship theirs (scripts/make_template_previews.py); a copy can make its own after its look changed.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from PIL import Image

from app.core.config import ensure_storage, get_settings
from app.modules.image_generation.storybook import background_prompt
from app.modules.templates.spec import TemplateSpec
from app.modules.video_rendering import word_captions
from app.modules.video_rendering.captions import BeatTiming
from app.modules.video_rendering.engines import toon_rig
from app.schemas.script import CharacterSpec, Scene, StageBackground

OUT = Path(__file__).with_name("builtin") / "previews"
W, H = 1080, 1920
THUMB = (432, 768)

# What each preview shows: an everyday subject that suits the template (original, no franchise look).
SAMPLES: dict[str, dict] = {
    "toon_explainer": {
        "place": StageBackground(id="kitchen", theme="kitchen", description="a home kitchen with a gas stove, steel utensils on open shelves",
                                 elements=["gas stove", "steel utensils", "window"]),
        "cast": [CharacterSpec(id="pinky", name="Pinky", rig_type="child", outfit_color="pink", hair_style="bob"),
                 CharacterSpec(id="dadi", name="Dadi", rig_type="elder", outfit_color="yellow", hair_style="bun",
                               appearance_prompt="grandmother in a sari")],
        "poses": [("point", "excited", "right"), ("talk", "happy", "left")],
        "caption": "सीटी क्यों बजती है?", "active": 1, "callout": "120°C",
    },
    "storybook_classic": {
        "place": StageBackground(id="village", theme="village", description="a village lane with a big banyan tree",
                                 elements=["banyan tree", "small houses", "bullock cart"]),
        "cast": [CharacterSpec(id="raju", name="Raju", rig_type="child", outfit_color="blue", hair_style="short"),
                 CharacterSpec(id="kaka", name="Kaka", rig_type="elder", outfit_color="white", accent="orange",
                               appearance_prompt="old man with a moustache")],
        "poses": [("wave", "happy", "right"), ("talk", "neutral", "left")],
        "caption": "एक दिन गाँव में", "active": 2,
    },
    "doodle_comedy": {
        "place": StageBackground(id="home", theme="living_room", description="a living room"),
        "cast": [CharacterSpec(id="bunty", name="Bunty", rig_type="child", outfit_color="#60A5FA",
                               appearance_prompt="boy in a blue t-shirt with messy hair"),
                 CharacterSpec(id="mummy", name="Mummy", rig_type="human", outfit_color="#F472B6", hair_style="bun",
                               appearance_prompt="mother in a pink saree with a bun")],
        "poses": [("talk", "shocked", "right"), ("point", "angry", "left")],
        "caption": "होमवर्क? कौन सा होमवर्क?", "active": 2, "callout": "परीक्षा से एक रात पहले",
    },
    "block_world": {
        "cast": [CharacterSpec(id="hero", name="Hero", block={"skin": "#c98e62", "top": "#2f6fd6", "trim": "#f4f7ff", "hair": "#5a2f1c", "style": "swoop",
                                                               "accent": "#ff9d2e", "extras": ["goggles", "scarf"], "legs": "#3b3f55", "shoes": "#7a4a26"}),
                 CharacterSpec(id="maker", name="Maker", block={"skin": "#e0b088", "top": "#ffe08a", "trim": "#ffe08a", "hair": "#12a5a0", "style": "buns",
                                                                 "face": "lashes", "accent": "#ff7a2f", "extras": ["overalls"], "legs": "#ff7a2f", "shoes": "#5a3d8a", "scale": 0.94}),
                 CharacterSpec(id="stone", name="Stone", block={"skin": "#9aa1ad", "top": "#8b929f", "trim": "#7b828f", "hair": "#5fc46a", "extras": ["moss"],
                                                                 "legs": "#7b828f", "shoes": "#5d6370", "scale": 1.5, "wide": 1.45})],
        "poses": [("wave", "proud", "right"), ("celebrate", "laughing", "left"), ("talk", "happy", "left")],
    },
    "cutaway_3d": {"subject": "a cross-section of a city water tank on a rooftop showing water flowing through pipes into a building, tiny figures checking a valve"},
    "kids_3d_adventure": {"subject": "two cheerful kid explorers with backpacks discovering a glowing cave of crystals, a small curious robot friend beside them"},
    "object_hero": {"subject": "a friendly smiling ceiling fan character with big eyes and little arms, helping a sweaty family on a hot day in a living room"},
    "line_meme_comedy": {"subject": "a simple hand-drawn office worker staring at a giant pile of paperwork with a deadpan face, a tiny cat on the desk"},
    "cinematic_realistic": {"subject": "a lone fisherman pulling a wooden boat onto a misty river bank at dawn, temple steps in the background"},
    "anime_style": {"subject": "a schoolgirl on a bicycle racing down a hill road towards a coastal town under a huge summer sky"},
    "clay_paper": {"subject": "a little clay farmer watering paper-cut sunflowers in a tiny garden, layered paper hills behind"},
    "motion_explainer": {"caption": "हर दिन 2 लीटर", "active": 2, "callout": "2 L"},
}


def _paint(prompt: str, out: Path, seed: int, provider=None) -> Image.Image:
    if provider is None:
        from app.modules.image_generation.local import LocalImages

        provider = LocalImages(get_settings())
    provider.generate(prompt, out, (576, 1024), seed=seed)
    return Image.open(out).convert("RGB").resize((W, H), Image.Resampling.LANCZOS)


def _captions(frame: Image.Image, spec, sample: dict, work: Path) -> None:
    mode = spec.text.captions
    callouts = [(0.0, 9.0, sample["callout"])] if sample.get("callout") and spec.text.callouts else []
    if mode == "none" and not callouts:
        return
    words = sample.get("caption", "").split()
    beat = [[{"word": w, "start": i * 0.5, "end": i * 0.5 + 0.45} for i, w in enumerate(words)]] if mode != "none" else [[]]
    plan = word_captions.plan_captions(beat, [BeatTiming(0, 300, 10)], width=W, height=H,
                                       mode=mode if mode != "none" else "word_pop",
                                       position=spec.text.caption_position, callouts=callouts)
    fonts = word_captions.caption_fonts(get_settings().caption_font)
    if not fonts:
        return
    sprites = word_captions.render_sprites(get_settings().resolved_ffmpeg, word_captions._jobs(plan), fonts, work)
    painter = word_captions.CaptionPainter(plan, sprites, W, H)
    painter.paint(frame, sample.get("active", 0) * 0.5 + 0.3)


def toon_preview(spec, sample: dict, work: Path, provider=None) -> Image.Image:
    look = {"palette": spec.look.palettes[0] if spec.look.palettes else "", "lighting": spec.look.lighting[0] if spec.look.lighting else ""}
    if spec.places.source == "flat_stage":  # drawn, not painted
        from app.modules.video_rendering.engines.doodle_stage import doodle_stage

        frame = doodle_stage(sample["place"], W, H, look)
    else:
        frame = _paint(background_prompt(sample["place"], style=spec.places.style or None, look=look), work / "place.png",
                       seed=23, provider=provider)
    heads = tuple(spec.characters.grammar.heads or ("bean", "round", "pill"))
    style = "doodle" if spec.look.line == "doodle" else "toon"
    for (pose, expression, facing), character, x in zip(sample["poses"], sample["cast"], (0.3, 0.7)):
        toon_rig.draw_toon(frame, W * x, H * 0.58, 1.85, character, pose, expression, facing, 0.35, True, 0.5, heads=heads,
                           style=style)
    _captions(frame, spec, sample, work)
    return frame


def cinematic_preview(spec, sample: dict, work: Path, provider=None) -> Image.Image:
    prompt = " ".join(part for part in (
        f"{spec.look.art_style}.",
        f"Colours: {spec.look.palettes[0]}." if spec.look.palettes else "",
        f"Light: {spec.look.lighting[0]}." if spec.look.lighting else "",
        f"{sample['subject']}.",
        "Vertical 9:16 frame, the main subject large and clear.",
        f"Avoid: {spec.look.avoid}." if spec.look.avoid else "",
    ) if part)
    frame = _paint(prompt, work / "shot.png", seed=11, provider=provider)
    _captions(frame, spec, sample, work)
    return frame


def motion_preview(spec, sample: dict, work: Path, provider=None) -> Image.Image:
    from app.modules.video_rendering.engines.motion_graphics import render_motion_graphic_scene
    from app.modules.video_types import default_render_config

    settings = get_settings()
    config = default_render_config(None, video_type="motion_graphics")
    clip = work / "motion.mp4"
    render_motion_graphic_scene(ffmpeg=settings.resolved_ffmpeg, out_path=clip, frames=30, config=config,
                                scene=Scene(narration="Preview frame.", duration_seconds=1.0))
    still = work / "motion.png"
    subprocess.run([settings.resolved_ffmpeg, "-y", "-v", "error", "-ss", "0.8", "-i", str(clip), "-frames:v", "1", str(still)], check=True)
    frame = Image.open(still).convert("RGB").resize((W, H))
    _captions(frame, spec, sample, work)
    return frame


GENERIC = {
    "toon_on_plate": "toon_explainer",
    "motion_graphics": "motion_explainer",
}


def sample_for(slug: str | None, engine: str) -> dict:
    """What a preview shows: the built-in's own sample, else one that suits the engine."""
    if slug and slug in SAMPLES and (engine != "toon_on_plate" or "cast" in SAMPLES[slug]):
        return SAMPLES[slug]
    if engine in GENERIC:
        return SAMPLES[GENERIC[engine]]
    return {"subject": "an everyday scene with two people talking in a sunny street market"}


def block_preview(spec: TemplateSpec, sample: dict, work: Path, provider=None) -> Image.Image:
    from app.modules.video_rendering import block_world
    from app.modules.video_rendering.block_world.director import scene_plan

    cast = {c.id: c for c in sample.get("cast") or SAMPLES["block_world"]["cast"]}
    scene = Scene(narration="block world", duration_seconds=3, actors=[
        {"character_id": cid, "x": 0.2 + n * 0.3, "pose": pose, "expression": face}
        for n, (cid, (pose, face, _)) in enumerate(zip(cast, SAMPLES["block_world"]["poses"]))])
    plan = scene_plan(scene, cast=cast, background=StageBackground(id="p", theme="village", place="village"), frames=60, fps=30, width=W, height=H, headroom=True)
    return block_world.stills(plan, [1.2])[0]


def draw_preview(engine: str, spec: TemplateSpec, sample: dict, out: Path, *, provider=None) -> Path:
    """Draw one preview picture (432x768 JPEG) to `out`."""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        if engine == "toon_on_plate":
            frame = toon_preview(spec, sample, work, provider)
        elif engine == "motion_graphics":
            frame = motion_preview(spec, sample, work, provider)
        elif engine == "block_world":
            frame = block_preview(spec, sample, work, provider)
        else:
            frame = cinematic_preview(spec, sample, work, provider)
    out.parent.mkdir(parents=True, exist_ok=True)
    frame.resize(THUMB, Image.Resampling.LANCZOS).save(out, "JPEG", quality=86, optimize=True)
    return out


def make_for_template(db, channel, row) -> Path:
    """A preview of this template as it is now (its version), with the channel's picture provider."""
    from app.core.errors import AppError
    from app.models import ContentTemplate
    from app.modules.image_generation.service import image_provider_for
    from app.modules.templates.service import is_template

    if not is_template(row):
        raise AppError("Only video templates have previews", 409)
    slug, parent = row.slug, row
    for _ in range(6):  # the built-in this copy came from decides what the preview shows
        if slug or parent is None or parent.parent_id is None:
            break
        parent = db.get(ContentTemplate, parent.parent_id)
        slug = parent.slug if parent is not None else None
    spec = TemplateSpec.model_validate(row.spec)
    provider = None if row.engine == "motion_graphics" else image_provider_for(channel)
    out = ensure_storage() / "template-previews" / f"{row.id}-v{row.version}.jpg"
    draw_preview(row.engine, spec, sample_for(slug, row.engine), out, provider=provider)
    row.preview_path = str(out)
    db.commit()
    return out
