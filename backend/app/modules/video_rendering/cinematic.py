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
import re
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
    style_text: str = ""  # a template's own art style (style == "template")
    avoid: str = ""  # what the template says never to draw

    @property
    def style_words(self) -> str:
        return self.style_text or STYLES.get(self.style, self.style)

    @property
    def text(self) -> str:
        return f"{self.style_words}, {self.palette}, {self.lighting}"

    def as_dict(self) -> dict:
        out = {"style": self.style, "palette": self.palette, "lighting": self.lighting, "seed": self.seed}
        if self.style_text:
            out["style_text"] = self.style_text
        return out


@dataclass
class ShotPlan:
    kind: str
    move: str
    start: float  # fraction of the scene
    end: float
    subjects: list[str] = field(default_factory=list)  # character ids in the picture
    speaker: str = ""
    line: str = ""
    moment: str = ""  # what this shot shows, in plain English (set by english_moments)
    alone: bool = False  # exactly one person in the picture (see one_person_each)


def choose_bible(seed_text: str, recent: list[dict], *, locked: dict | None = None, avoid: int = 4,
                 template_spec: dict | None = None) -> VisualBible:
    """A look for this video that the last `avoid` videos did not use (a series keeps its locked look).

    With a template, the art style is the template's and only palette and light vary (inside the
    template's own lists). Without one (old scripts), a style is picked from the global pool."""

    if template_spec:
        from app.modules.templates.director import choose_look

        look = choose_look(template_spec, seed_text, recent, locked=locked, avoid=avoid)
        return VisualBible("template", look["palette"], look["lighting"], look["seed"], style_text=look["style_text"],
                           avoid=str(((template_spec.get("look") or {}).get("avoid")) or ""))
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


# "…, 2D vector style", "in Pixar-like 3D style", "cartoon illustration": the video's own look decides the
# drawing style, so a character's description keeps only what the character looks like.
_STYLE_WORDS = re.compile(
    r"[,;]?\s*(?:in\s+)?(?:an?\s+)?(?:[\w-]+\s+){0,3}(?:art\s+)?(?:style|illustration|vector art|render(?:ing)?)\b\.?",
    re.IGNORECASE)


def strip_style(text: str) -> str:
    return re.sub(r"\s{2,}", " ", _STYLE_WORDS.sub("", text)).strip(" ,;.")


def character_description(spec) -> str:
    """Words for a character's look, from the script (the writer's appearance text wins)."""

    if (spec.appearance_prompt or "").strip():
        base = strip_style(spec.appearance_prompt) or spec.appearance_prompt.strip()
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
            "One view of the whole character exactly as described (a vehicle or creature stays one), three-quarter "
            f"front angle, friendly expression, all of it visible, plain light grey studio background, even lighting. Style: {bible.style_words}."
            + (f" Avoid: {bible.avoid}." if bible.avoid else ""))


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


def one_person_each(scenes: list, plans: dict[int, list[ShotPlan]], cast: dict) -> None:
    """Plans pictures with one person each, taking turns through a scene. The picture model on this Mac draws one
    person well; of several it draws one twice or swaps their faces. Whoever speaks is shown while speaking."""

    for index, shots in plans.items():
        scene = scenes[index]
        present = list(dict.fromkeys(cid for shot in shots for cid in shot.subjects))
        # Somebody in disguise is the same cast member twice ("monk" and "Hanuman"): the scene shows the one who speaks,
        # else the one with the cast member's own name, so the two never stand side by side.
        speaking = {line.speaker for line in scene.lines}
        for cid in list(present):
            twins = [c for c in present if c in cast and cid in cast and cast[c].cast_id and cast[c].cast_id == cast[cid].cast_id]
            if len(twins) > 1:
                keep = next((c for c in twins if c in speaking), twins[-1])
                present = [c for c in present if c == keep or c not in twins]
        if not present:
            continue
        shown: dict[str, int] = dict.fromkeys(present, 0)
        for shot in shots:
            if shot.kind == "detail":
                continue
            who = shot.speaker if shot.speaker in shown else min(present, key=lambda c: (shown[c], present.index(c)))
            shown[who] += 1
            shot.subjects, shot.alone = [who], True
            if shot.kind == "over_shoulder":
                shot.kind = "medium"  # looking past one person at another needs two


# The picture model follows the first words most: each shot kind opens with how big the subject is and
# where it sits, so cuts inside one scene look like different camera set-ups, not the same picture again.
FRAMING = {
    "establishing": "Extreme wide establishing shot. The whole place fills the frame; {who} small in the lower third",
    "wide": "Wide shot. {who} seen whole and small in the frame, lots of the surroundings visible",
    "medium": "Medium shot. {who} from the waist up, filling the middle of the frame",
    "close": "Extreme close-up. The face of {who} fills most of the frame, strong clear expression, background softly blurred",
    "over_shoulder": "Over-the-shoulder shot from behind {who}: the back of the head and one shoulder blurred in the foreground, looking at what they see",
    "low_angle": "Worm's-eye low-angle shot looking up at {who}, towering over the camera against the sky",
    "action": "Dynamic action shot, tilted camera, motion blur. {who} in the middle of the movement",
    "detail": "Macro detail shot of the key object or hands in this moment, no face in frame, shallow depth of field",
}
_SENTENCE_END = re.compile(r"(?<=[.!?।])\s+")


def _latin(text: str) -> bool:
    letters = [ch for ch in text if ch.isalpha()]
    return bool(letters) and sum(ch.isascii() for ch in letters) / len(letters) > 0.8


def english_moments(llm, scene, shots: list[ShotPlan], names: dict[str, str], *, on_usage=None) -> int:
    """Fill each shot's `moment` with a short English description of what it shows, from the narration spoken
    over it. A narration line in another script must never reach the picture model as a quote: it gets drawn
    as made-up lettering. One cheap text call per scene; returns how many shots got a moment."""

    if llm is None or not shots:
        return 0
    lines = [shot_moment(scene, shot) for shot in shots]
    if all(_latin(line) for line in lines if line):
        return 0  # already English: used as it is
    cast = ", ".join(f"{cid} = {name}" for cid, name in names.items())
    asked = "\n".join(f"{i + 1}. [{shot.kind}]{_only(shot, names)} {line}" for i, (shot, line) in enumerate(zip(shots, lines)))
    prompt = (f"Characters: {cast}.\nScene: {(scene.action_description or scene.visual_prompt or '')[:300]}\n"
              f"For each numbered shot, write one short English sentence (max 25 words) describing only what the "
              f"camera sees at that moment, using the characters' names in Latin letters. No dialogue, no quotes.\n"
              f"{asked}\nReply with JSON only: {{\"moments\": [\"...\", ...]}} with exactly {len(shots)} items.")
    try:
        from app.integrations.llm import extract_json

        reply = llm.complete("You turn narration into short visual descriptions for an illustrator.", prompt,
                             temperature=0.3)
        if on_usage is not None:
            on_usage(reply)
        moments = (extract_json(reply.text) or {}).get("moments") or []
    except Exception:  # without moments, non-English lines are simply left out of the prompts
        return 0
    filled = 0
    for shot, moment in zip(shots, moments):
        if isinstance(moment, str) and moment.strip() and _latin(moment):
            shot.moment = moment.strip()[:200]
            filled += 1
    return filled


def _only(shot: ShotPlan, names: dict[str, str]) -> str:
    if not shot.alone:
        return ""
    who = names.get(shot.subjects[0], shot.subjects[0])
    return f" [only {who} is in the picture: describe only {who}'s pose and expression, name nobody else]"


def _names_others(text: str, shot: ShotPlan, names: dict[str, str]) -> bool:
    """Whether the words name somebody who is not in this picture (the picture model would draw them too)."""

    own = {w for cid in shot.subjects for w in names.get(cid, cid).casefold().split()}
    others = {w for cid, name in names.items() if cid not in shot.subjects for w in name.casefold().split()} - own
    return any(re.search(rf"\b{re.escape(word)}\b", text.casefold()) for word in others)


def shot_moment(scene, shot: ShotPlan) -> str:
    """The narration spoken over this shot (by its position in the scene), so each shot shows its own instant."""

    if shot.moment:
        return shot.moment
    if shot.line and shot.speaker:
        return shot.line.strip()
    sentences = [x.strip() for x in _SENTENCE_END.split((scene.narration or "").strip()) if x.strip()]
    if not sentences:
        return ""
    mid = (shot.start + shot.end) / 2
    return sentences[min(len(sentences) - 1, int(mid * len(sentences)))]


def prompt_names(cast: dict) -> dict[str, str]:
    """Names a picture model can read. In another script a name means nothing to it, and beside the same name in
    Latin letters it reads as one more person, so such a character goes by its id ("bal_krishna" -> "Bal Krishna")."""

    def by_id(cid: str) -> str:
        return re.sub(r"^(char|character)[\s_-]+(?=\D)", "", cid).replace("_", " ").replace("-", " ").strip().title()

    return {cid: spec.name if _latin(spec.name) else by_id(cid) for cid, spec in cast.items()}


# A series cast member's look opens with the name in Hindi and ends with the drawing rig's colour codes.
_RIG_COLOURS = re.compile(r"[;,]?\s*outfit #\w+(?:,\s*skin #\w+)?(?:,\s*[\w ]+)?\s*$", re.IGNORECASE)
_OTHER_SCRIPT = re.compile(r"[^\x00-\u024F\u2010-\u2027]+(?:\s+[^\x00-\u024F\u2010-\u2027]+)*\s*,?\s*")


def look(spec) -> str:
    """A character's look alone (no personality), short enough to repeat in every shot."""

    text = character_description(spec).split("; personality:")[0]
    readable = _OTHER_SCRIPT.sub("", _RIG_COLOURS.sub("", text)).strip(" ,;")
    return (readable or text)[:200]


def _once_each(shot: ShotPlan, names: dict[str, str], referenced: list[str]) -> str:
    """Which reference picture is whom, and that nobody is drawn twice."""

    if shot.kind == "detail" or not shot.subjects or not referenced:
        return ""
    who = " and ".join(f"{names.get(cid, cid)} is the character in reference picture {n}" for n, cid in enumerate(referenced, 1))
    return f"{who}; {'each' if len(referenced) > 1 else 'this character'} appears only once in the picture"


def shot_prompt(scene, shot: ShotPlan, bible: VisualBible, names: dict[str, str], place: str,
                looks: dict[str, str] | None = None, referenced: list[str] | None = None) -> str:
    """`referenced`: the character ids whose reference pictures go with this prompt, in that order."""

    who = " and ".join(names.get(cid, cid) for cid in shot.subjects) or "the scene"
    action = (scene.action_description or scene.visual_prompt or "").strip()
    moment = shot_moment(scene, shot)
    if moment and not _latin(moment):
        moment = ""  # quoted Hindi (or any non-Latin script) is drawn as fake lettering: leave it out
    if shot.alone:
        action = ""  # it tells of the whole scene, with everybody in it
        if _names_others(moment, shot, names):
            moment = ""
    # Every shot restates each character's look: a name alone carries nothing, and the video's palette and
    # light would otherwise recolour them (a red car turning pink under a sunset palette).
    described = "; ".join(f"{names.get(cid, cid)} is {looks[cid]}" for cid in shot.subjects if (looks or {}).get(cid))
    parts = [FRAMING.get(shot.kind, FRAMING["medium"]).format(who=who),
             described,
             _once_each(shot, names, referenced or []),
             f"Place: {place}" if place else "",
             f"Scene: {action}" if action else "",
             f"This exact moment: {moment[:180]}" if moment else ""]
    if shot.alone:
        parts.insert(1, f"{who} is alone: exactly one person in the whole picture, nobody in the background")
    if not shot.subjects and shot.kind != "detail":
        parts.append("No people in frame")
    if bible.avoid:
        parts.append(f"Avoid: {bible.avoid}")
    parts.append(f"Style: {bible.style_words}. The place and light use {bible.palette} and {bible.lighting}; "
                 "the characters keep exactly the colours of their reference pictures")
    parts.append("Original characters drawn exactly like the reference pictures, vertical 9:16 cinematic composition")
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
