"""Make the preview pictures of the built-in video templates (the Templates gallery shows them).

Each preview is drawn the way the template's engine draws a video, so the gallery shows what you get:
  toon_on_plate    a place painted in the template's place style, toon characters, its captions/callouts
  cinematic        one picture in the template's art style, palette and light
  motion_graphics  a frame of the motion graphics engine
Pictures come from the local FLUX model (image_provider "local"), so making all of them takes a few minutes.

    cd backend && ../.venv/bin/python -m scripts.make_template_previews [slug ...] [--force]

Writes app/modules/templates/builtin/previews/<slug>.jpg (432x768, 9:16). Commit the pictures.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

from app.core.config import get_settings
from app.modules.image_generation.storybook import background_prompt
from app.modules.templates.service import builtin as builtin_template, load_builtins
from app.modules.templates.spec import TemplateSpec
from app.modules.video_rendering import word_captions
from app.modules.video_rendering.captions import BeatTiming
from app.modules.video_rendering.engines import toon_rig
from app.schemas.script import CharacterSpec, Scene, StageBackground

OUT = Path(__file__).resolve().parents[1] / "app" / "modules" / "templates" / "builtin" / "previews"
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
    "cutaway_3d": {"subject": "a cross-section of a city water tank on a rooftop showing water flowing through pipes into a building, tiny figures checking a valve"},
    "kids_3d_adventure": {"subject": "two cheerful kid explorers with backpacks discovering a glowing cave of crystals, a small curious robot friend beside them"},
    "object_hero": {"subject": "a friendly smiling ceiling fan character with big eyes and little arms, helping a sweaty family on a hot day in a living room"},
    "line_meme_comedy": {"subject": "a simple hand-drawn office worker staring at a giant pile of paperwork with a deadpan face, a tiny cat on the desk"},
    "cinematic_realistic": {"subject": "a lone fisherman pulling a wooden boat onto a misty river bank at dawn, temple steps in the background"},
    "anime_style": {"subject": "a schoolgirl on a bicycle racing down a hill road towards a coastal town under a huge summer sky"},
    "clay_paper": {"subject": "a little clay farmer watering paper-cut sunflowers in a tiny garden, layered paper hills behind"},
    "motion_explainer": {"caption": "हर दिन 2 लीटर", "active": 2, "callout": "2 L"},
}


def _paint(prompt: str, out: Path, seed: int) -> Image.Image:
    from app.modules.image_generation.local import LocalImages

    LocalImages(get_settings()).generate(prompt, out, (576, 1024), seed=seed)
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


def toon_preview(slug: str, spec, sample: dict, work: Path) -> Image.Image:
    look = {"palette": spec.look.palettes[0] if spec.look.palettes else "", "lighting": spec.look.lighting[0] if spec.look.lighting else ""}
    frame = _paint(background_prompt(sample["place"], style=spec.places.style or None, look=look), work / "place.png", seed=23)
    heads = tuple(spec.characters.grammar.heads or ("bean", "round", "pill"))
    for (pose, expression, facing), character, x in zip(sample["poses"], sample["cast"], (0.3, 0.7)):
        toon_rig.draw_toon(frame, W * x, H * 0.58, 1.85, character, pose, expression, facing, 0.35, True, 0.5, heads=heads)
    _captions(frame, spec, sample, work)
    return frame


def cinematic_preview(slug: str, spec, sample: dict, work: Path) -> Image.Image:
    prompt = " ".join(part for part in (
        f"{spec.look.art_style}.",
        f"Colours: {spec.look.palettes[0]}." if spec.look.palettes else "",
        f"Light: {spec.look.lighting[0]}." if spec.look.lighting else "",
        f"{sample['subject']}.",
        "Vertical 9:16 frame, the main subject large and clear.",
        f"Avoid: {spec.look.avoid}." if spec.look.avoid else "",
    ) if part)
    frame = _paint(prompt, work / "shot.png", seed=11)
    _captions(frame, spec, sample, work)
    return frame


def motion_preview(slug: str, spec, sample: dict, work: Path) -> Image.Image:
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


def make(slug: str, force: bool = False) -> Path | None:
    out = OUT / f"{slug}.jpg"
    if out.is_file() and not force:
        return None
    builtin = builtin_template(slug)
    if builtin is None:
        raise SystemExit(f"No built-in template {slug!r}")
    spec = TemplateSpec.model_validate(builtin["spec"])
    engine = builtin["engine"]
    sample = SAMPLES.get(slug, {"subject": builtin.get("description", slug)})
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        if engine == "toon_on_plate":
            frame = toon_preview(slug, spec, sample, work)
        elif engine == "motion_graphics":
            frame = motion_preview(slug, spec, sample, work)
        else:
            frame = cinematic_preview(slug, spec, sample, work)
    OUT.mkdir(parents=True, exist_ok=True)
    frame.resize(THUMB, Image.Resampling.LANCZOS).save(out, "JPEG", quality=86, optimize=True)
    return out


def main(argv: list[str]) -> None:
    force = "--force" in argv
    slugs = [a for a in argv if not a.startswith("--")] or sorted(item["slug"] for item in load_builtins())
    for slug in slugs:
        made = make(slug, force)
        print(f"{slug}: {made or 'kept (use --force to remake)'}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
