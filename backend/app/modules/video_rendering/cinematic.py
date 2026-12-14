"""Cinematic format: every video gets its own look, its own characters and a new picture every 2-3 seconds.

Before: one picture per 5-7 s scene with a slow drift, or hand-drawn puppets shared by every video.
Now, per episode:
  1. a visual bible (art style, palette, lighting), chosen to differ from the last videos;
  2. a reference picture per character (a design sheet on a plain background), new for every video
     unless the character is a locked series cast member with its own reference;
  3. per scene, shots planned from how long the narration runs (one picture per ~2.5 s, no fixed count),
     each with a shot size, who is in it, what they do and a camera move;
  4. each shot's picture made with the characters' (and the scene's first shot's) pictures as references,
     so faces, clothes and the place stay the same through the scene;
  5. each picture brought to life with a smooth camera move.
"""

from __future__ import annotations

import math
import subprocess
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from app.modules.video_rendering.encoder import h264_args
from app.modules.video_rendering.overlays import apply_overlays

STYLES = {
    "animated_3d": "polished 3D animated feature film style, soft global illumination, expressive stylised characters, rich materials",
    "watercolor": "hand-painted watercolor animation style, soft edges, lush painted backgrounds, gentle textures",
    "semi_real": "semi-realistic cinematic digital painting, dramatic lighting, detailed textures, painterly brushwork",
    "photoreal": "photorealistic cinematic film still, natural skin texture, 35mm lens, shallow depth of field",
    "flat_2d": "clean modern 2D vector animation style, bold flat colours, crisp shapes, minimal shading",
    "clay": "stop-motion clay animation look, handmade clay textures, miniature set, soft studio light",
    "gouache": "gouache picture-book illustration, textured brush strokes, warm hand-made feel",
    "cel_2d": "cel-shaded 2D animation style, clean line art, vivid colours, painted skies",
    "papercut": "layered paper-cut craft style, soft shadows between paper layers, tactile textures",
    "comic": "bold comic-book style, inked outlines, halftone shading, dynamic colours",
    "low_poly": "stylised low-poly 3D style, faceted shapes, soft pastel lighting",
}
PALETTES = (
    "warm sunset oranges with teal shadows", "cool blues and mint greens", "soft pastel spring colours",
    "rich jewel tones", "golden-hour ambers", "moonlit indigo and silver", "earthy greens and browns",
    "neon magenta and cyan night", "sandy desert creams and terracotta", "crisp winter whites and blues",
)
LIGHTING = (
    "soft morning light", "golden hour backlight", "overcast diffuse light", "dramatic rim light",
    "warm lamplight", "dappled sunlight through leaves", "cool moonlight", "bright midday sun",
)
SHOT_WORDS = {
    "establishing": "wide establishing shot showing the whole place",
    "wide": "wide shot",
    "medium": "medium shot from the waist up",
    "close": "close-up on the face, clear expression",
    "over_shoulder": "over-the-shoulder shot",
    "low_angle": "dramatic low-angle shot",
    "action": "dynamic action shot with motion",
    "detail": "detail close-up of the important object or hands",
}
MOVES = ("push_in", "pull_out", "pan_left", "pan_right", "tilt_up", "drift")
TARGET_SHOT_S = 2.5


@dataclass
class VisualBible:
    style: str
    palette: str
    lighting: str
    seed: int

    @property
    def text(self) -> str:
        return f"{STYLES[self.style]}, {self.palette}, {self.lighting}"

    def as_dict(self) -> dict:
        return {"style": self.style, "palette": self.palette, "lighting": self.lighting, "seed": self.seed}


@dataclass
class ShotPlan:
    kind: str
    move: str
    start: float  # fraction of the scene
    end: float
    subjects: list[str] = field(default_factory=list)  # character ids in the picture
    speaker: str = ""
    line: str = ""


def choose_bible(seed_text: str, recent: list[dict], *, locked: dict | None = None, avoid: int = 4) -> VisualBible:
    """A look for this video that the last `avoid` videos did not use (a series keeps its locked look)."""

    seed = zlib.crc32(seed_text.encode())
    if locked and locked.get("style") in STYLES:
        return VisualBible(locked["style"], locked.get("palette") or PALETTES[0], locked.get("lighting") or LIGHTING[0], seed)
    recent = recent[:avoid]
    used_styles = {item.get("style") for item in recent}
    used_palettes = {item.get("palette") for item in recent}
    styles = [s for s in STYLES if s not in used_styles] or list(STYLES)
    palettes = [p for p in PALETTES if p not in used_palettes] or list(PALETTES)
    return VisualBible(styles[seed % len(styles)], palettes[(seed // 7) % len(palettes)],
                       LIGHTING[(seed // 13) % len(LIGHTING)], seed)


SPECIES = {"human": "person", "gamer": "young gamer", "scientist": "scientist", "stylized_hero": "hero",
           "doctor": "doctor", "crowd": "person", "stick_bean": "person"}


_COLOURS = {"red": (220, 38, 38), "orange": (234, 128, 30), "yellow": (234, 200, 40), "green": (40, 160, 70),
            "teal": (20, 150, 150), "blue": (37, 99, 235), "purple": (130, 60, 200), "pink": (236, 110, 170),
            "brown": (130, 80, 40), "black": (25, 25, 30), "grey": (128, 128, 128), "white": (245, 245, 245),
            "beige": (220, 200, 160)}


def _colour_word(value: str | None) -> str:
    """'#2563EB' -> 'blue': picture models understand colour names, not hex codes."""

    text = (value or "").strip()
    if not text.startswith("#") or len(text) != 7:
        return text
    try:
        rgb = tuple(int(text[i:i + 2], 16) for i in (1, 3, 5))
    except ValueError:
        return ""
    return min(_COLOURS, key=lambda name: sum((a - b) ** 2 for a, b in zip(_COLOURS[name], rgb)))


def character_description(spec) -> str:
    """Words for a character's look, from the script (the writer's appearance text wins)."""

    if (spec.appearance_prompt or "").strip():
        base = spec.appearance_prompt.strip()
    else:
        kind = SPECIES.get(spec.rig_type, spec.rig_type.replace("_", " "))
        bits = [kind]
        if spec.hair_style and spec.hair_style != "none":
            bits.append(f"{_colour_word(spec.hair_color)} {spec.hair_style.replace('_', ' ')} hair".strip())
        if spec.costume and spec.costume != "none":
            bits.append(f"wearing a {_colour_word(spec.outfit_color)} {spec.costume.replace('_', ' ')}".replace("  ", " "))
        if spec.accessory and spec.accessory != "none":
            bits.append(f"with a {spec.accessory.replace('_', ' ')}")
        base = ", ".join(bits)
    if spec.personality:
        base += f"; personality: {spec.personality}"
    return base


def sheet_prompt(spec, bible: VisualBible) -> str:
    return (f"Character design reference of one original character: {character_description(spec)}. "
            "Single full-body view, standing, three-quarter front angle, neutral friendly expression, whole body "
            f"visible head to feet, plain light grey studio background, even lighting. Style: {STYLES[bible.style]}.")


def _speaker_timeline(scene) -> list[tuple[float, float, str, str]]:
    """(start, end, speaker, text) as scene fractions, by each line's share of the words."""

    lines = [line for line in scene.lines if line.text.strip()]
    if not lines:
        return [(0.0, 1.0, "", scene.narration)]
    weights = [max(1, len(line.text.split())) for line in lines]
    total, cursor, out = sum(weights), 0.0, []
    for line, weight in zip(lines, weights):
        share = weight / total
        out.append((cursor, cursor + share, line.speaker, line.text))
        cursor += share
    return out


def plan_scene_shots(scene, seconds: float, *, scene_index: int, cast_ids: list[str], opening: bool = False) -> list[ShotPlan]:
    """One shot per ~2.5 s of this scene's narration (at least one), sizes and moves varied, speakers followed."""

    count = max(1, math.ceil(seconds / TARGET_SHOT_S - 0.25))
    present = [a.character_id for a in scene.actors if a.character_id in cast_ids] or cast_ids[:2]
    timeline = _speaker_timeline(scene)
    beat = (scene.story_beat or "").lower()
    if opening:
        sizes = ["close", "medium", "action", "wide"]
    elif beat in {"climax", "rising"}:
        sizes = ["action", "close", "low_angle", "medium", "detail"]
    elif beat == "resolution":
        sizes = ["medium", "close", "wide"]
    else:
        sizes = ["establishing", "medium", "close", "over_shoulder", "detail"]
    shots = []
    for i in range(count):
        start, end = i / count, (i + 1) / count
        mid = (start + end) / 2
        speaker, text = next(((sp, tx) for a, b, sp, tx in timeline if a <= mid < b), ("", timeline[-1][3]))
        kind = sizes[i % len(sizes)]
        if kind in {"close", "over_shoulder"} and speaker in present:
            subjects = [speaker]
        elif kind == "detail":
            subjects = []
        else:
            subjects = list(present)
        move = MOVES[(scene_index * 3 + i) % len(MOVES)]
        if kind == "close":
            move = "push_in"
        shots.append(ShotPlan(kind, move, start, end, subjects, speaker if speaker in cast_ids else "", text))
    return shots


def shot_prompt(scene, shot: ShotPlan, bible: VisualBible, names: dict[str, str], place: str) -> str:
    who = ", ".join(names.get(cid, cid) for cid in shot.subjects)
    action = (scene.action_description or scene.visual_prompt or scene.narration).strip()
    parts = [f"{SHOT_WORDS.get(shot.kind, 'medium shot')}, vertical 9:16 frame",
             f"in {place}" if place else "",
             f"showing {who}" if who else "no people in frame",
             f"Action: {action}"]
    if shot.speaker and shot.line:
        parts.append(f"{names.get(shot.speaker, shot.speaker)} is speaking with an expression that fits: \"{shot.line[:140]}\"")
    parts.append(f"Style: {bible.text}")
    parts.append("Original characters, consistent with the references, cinematic composition")
    return ". ".join(p for p in parts if p) + "."


def _camera_box(move: str, t: float, w: int, h: int, zoom: float = 1.14) -> tuple[float, float, float, float]:
    """The crop box (left, top, right, bottom) of the source at time t (0..1) for a camera move."""

    e = 0.5 - 0.5 * math.cos(math.pi * max(0.0, min(1.0, t)))
    if move == "push_in":
        z = 1.0 + (zoom - 1.0) * e
    elif move == "pull_out":
        z = zoom - (zoom - 1.0) * e
    else:
        z = zoom
    cw, ch = w / z, h / z
    span_x, span_y = w - cw, h - ch
    cx, cy = span_x / 2, span_y / 2
    if move == "pan_left":
        cx = span_x * (1 - e)
    elif move == "pan_right":
        cx = span_x * e
    elif move == "tilt_up":
        cy = span_y * (1 - e)
    elif move == "drift":
        cx, cy = span_x * (0.3 + 0.4 * e), span_y * (0.6 - 0.2 * e)
    return cx, cy, cx + cw, cy + ch


def render_shots(ffmpeg: str, out_path: Path, pictures: list[tuple[Path, ShotPlan]], frames: int, config, *,
                 subtitle: str = "", title_text: str = "", episode_start_s: float = 0.0, on_screen_text: str = "") -> None:
    """Encode the scene: each shot's picture with its camera move, hard cuts between shots, exact frame count."""

    w, h, fps = config.width, config.height, config.fps
    command = [ffmpeg, "-y", "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
               "-r", str(fps), "-i", "pipe:0", "-frames:v", str(frames),
               *h264_args(ffmpeg, config.ffmpeg_preset, config.ffmpeg_crf), "-pix_fmt", "yuv420p", "-an", str(out_path)]
    proc = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        bounds = [round(plan.start * frames) for _, plan in pictures] + [frames]
        for index, (picture, plan) in enumerate(pictures):
            source = Image.open(picture).convert("RGB")
            if source.size != (w, h):
                source = source.resize((w, h), Image.Resampling.LANCZOS)
            big = source.resize((w * 2, h * 2), Image.Resampling.BICUBIC)  # crop from 2x: smooth sub-pixel moves
            first, last = bounds[index], bounds[index + 1]
            for f in range(first, last):
                t = (f - first) / max(1, last - first - 1)
                box = tuple(v * 2 for v in _camera_box(plan.move, t, w, h))
                frame = big.resize((w, h), Image.Resampling.BILINEAR, box=box)
                apply_overlays(frame, config=config, subtitle_text=subtitle, title_text=title_text,
                               on_screen_text=on_screen_text, elapsed_episode_s=episode_start_s + f / fps,
                               scene_pct=f / max(1, frames - 1))
                proc.stdin.write(frame.tobytes())
        proc.stdin.close()
        stderr = proc.stderr.read().decode(errors="replace") if proc.stderr else ""
        if proc.wait(timeout=300) != 0:
            raise RuntimeError(stderr[-600:] or "cinematic encode failed")
    finally:
        if proc.poll() is None:
            proc.kill()
