"""Dedicated Full 3D Stylized Animation Engine.

Renders genuine 3D perspective scenes on CPU with a 3D camera (orbit, dolly,
pitch), painter's-algorithm depth sorting, directional key + fill lighting,
volumetric 3D shaded characters (walking, running, sitting, waving, talking
with audio-driven lip sync), 3D world geometry matched to the story environment,
cast shadows, and floating 3D particles directly into FFmpeg.
"""

from __future__ import annotations

import math
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

from app.modules.video_rendering.encoder import h264_args
from app.modules.video_rendering.engines.entities_2d import draw_entities_behind, draw_entities_front, rider_ids
from app.modules.video_rendering.lipsync import LipFrame, analyze_wav_lipsync
from app.modules.video_rendering.overlays import apply_overlays
from app.modules.video_types.presets import RenderConfig
from app.modules.video_types.semantics import ANIMAL_RIGS, color_to_rgb
from app.schemas.script import ActorBeat, CharacterSpec, Scene, StageBackground


def _ease(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 0.5 - 0.5 * math.cos(math.pi * t)


def _hex_rgb(value: str, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    return color_to_rgb(value, fallback)


def _shade(rgb: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    return tuple(max(0, min(255, int(c * factor))) for c in rgb)  # type: ignore[return-value]


class Camera3D:
    """Perspective 3D camera with yaw orbit, pitch, and dolly."""

    def __init__(self, width: int, height: int, *, cam_x: float, cam_y: float, cam_z: float, yaw: float, pitch: float, fov: float = 1.15):
        self.w = width
        self.h = height
        self.cx = cam_x
        self.cy = cam_y
        self.cz = cam_z
        self.cyaw = math.cos(-yaw)
        self.syaw = math.sin(-yaw)
        self.cpitch = math.cos(-pitch)
        self.spitch = math.sin(-pitch)
        self.focal = min(width, height) * fov

    def project(self, x: float, y: float, z: float) -> tuple[float, float, float] | None:
        dx, dy, dz = x - self.cx, y - self.cy, z - self.cz
        # Rotate around Y (yaw)
        rx = dx * self.cyaw - dz * self.syaw
        rz = dx * self.syaw + dz * self.cyaw
        # Rotate around X (pitch)
        ry = dy * self.cpitch - rz * self.spitch
        rz2 = dy * self.spitch + rz * self.cpitch
        if rz2 <= 0.45:
            return None
        sx = self.w * 0.5 + (rx / rz2) * self.focal
        sy = self.h * 0.55 - (ry / rz2) * self.focal
        return sx, sy, rz2


def _draw_shaded_sphere(draw: ImageDraw.ImageDraw, sx: float, sy: float, r: float, base: tuple[int, int, int]) -> None:
    if r < 1.5:
        return
    # Base shadow body
    draw.ellipse((sx - r, sy - r, sx + r, sy + r), fill=_shade(base, 0.72))
    # Main lit volume (key light top-left)
    r2 = r * 0.84
    draw.ellipse((sx - r2 - r * 0.08, sy - r2 - r * 0.10, sx + r2 - r * 0.08, sy + r2 - r * 0.10), fill=base)
    # Specular highlight
    r3 = max(2.0, r * 0.34)
    hx, hy = sx - r * 0.30, sy - r * 0.32
    draw.ellipse((hx - r3, hy - r3, hx + r3, hy + r3), fill=_shade(base, 1.32))


def _draw_3d_box(
    draw: ImageDraw.ImageDraw,
    cam: Camera3D,
    x: float,
    y: float,
    z: float,
    bw: float,
    bh: float,
    bd: float,
    color: tuple[int, int, int],
) -> None:
    """Draw a lit extruded 3D prism (front, top, and visible side face)."""
    hx, hz = bw * 0.5, bd * 0.5
    corners = [
        (x - hx, y, z - hz), (x + hx, y, z - hz), (x + hx, y + bh, z - hz), (x - hx, y + bh, z - hz),  # front 0..3
        (x - hx, y, z + hz), (x + hx, y, z + hz), (x + hx, y + bh, z + hz), (x - hx, y + bh, z + hz),  # back 4..7
    ]
    proj = [cam.project(*pt) for pt in corners]
    if any(p is None for p in proj):
        return
    pts = [(p[0], p[1]) for p in proj if p is not None]
    # Top face
    draw.polygon([pts[3], pts[2], pts[6], pts[7]], fill=_shade(color, 1.20))
    # Left or right side depending on camera x
    if cam.cx < x:
        draw.polygon([pts[4], pts[0], pts[3], pts[7]], fill=_shade(color, 0.74))
    else:
        draw.polygon([pts[1], pts[5], pts[6], pts[2]], fill=_shade(color, 0.68))
    # Front lit face
    draw.polygon([pts[0], pts[1], pts[2], pts[3]], fill=color)


def _world_palette(theme: str, tod: str) -> tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]:
    """Return (sky_top, sky_horizon, ground_base, prop_color)."""
    if theme in {"space", "space_station"}:
        return (8, 12, 34), (26, 22, 64), (44, 52, 74), (112, 138, 214)
    if theme in {"underwater", "ocean"}:
        return (10, 58, 108), (34, 146, 182), (168, 152, 112), (226, 102, 118)
    if theme == "swamp":
        night = tod == "night"
        return ((14, 20, 44), (40, 54, 70), (62, 56, 38), (58, 46, 36)) if night else ((96, 130, 120), (170, 186, 150), (92, 84, 56), (70, 58, 42))
    if theme in {"race_track", "road", "airport"}:
        night = tod == "night"
        return ((14, 20, 44), (40, 54, 96), (58, 60, 68), (90, 98, 120)) if night else ((82, 158, 232), (192, 226, 246), (88, 90, 98), (120, 140, 170))
    if theme == "stadium":
        return (16, 22, 48), (44, 58, 102), (52, 150, 74), (90, 98, 126)
    if theme == "harbor":
        return (82, 158, 232), (192, 226, 246), (40, 120, 180), (140, 98, 60)
    if theme == "forest_clinic":
        return (126, 86, 52), (168, 120, 76), (156, 108, 66), (112, 74, 46)
    if theme in {"clinic", "hospital"}:
        return (222, 240, 238), (192, 222, 218), (206, 218, 222), (144, 178, 186)
    if theme in {"forest", "village", "mountain_valley", "park", "garden", "river"}:
        sky = ((20, 28, 56), (52, 68, 112)) if tod == "night" else ((78, 154, 226), (186, 224, 248))
        return sky[0], sky[1], (76, 138, 72), (52, 118, 62)
    if theme in {"desert", "beach"}:
        return (84, 156, 224), (242, 202, 148), (218, 168, 96), (192, 138, 68)
    if theme in {"laboratory", "lab"}:
        return (22, 32, 48), (44, 64, 92), (62, 76, 96), (56, 182, 232)
    if theme in {"modern_room", "room", "classroom", "office", "cafe", "kitchen", "library"}:
        return (206, 202, 194), (176, 170, 162), (146, 112, 82), (124, 92, 68)
    # city_street / default
    if tod == "night" or theme == "city_night":
        return (14, 20, 44), (40, 54, 96), (56, 62, 74), (82, 98, 136)
    return (82, 158, 232), (192, 226, 246), (108, 114, 126), (132, 152, 182)


def _render_3d_environment(
    draw: ImageDraw.ImageDraw,
    cam: Camera3D,
    w: int,
    h: int,
    bg: StageBackground | None,
    t: float,
) -> None:
    theme = bg.theme if bg else "city_street"
    tod = bg.time_of_day if bg else "day"
    sky_top, sky_hor, ground_c, prop_c = _world_palette(theme, tod)

    # 1. Sky gradient
    horizon_y = int(h * 0.56)
    for y in range(0, horizon_y + 4, 6):
        ratio = y / max(1, horizon_y)
        col = tuple(int(sky_top[i] + (sky_hor[i] - sky_top[i]) * ratio) for i in range(3))
        draw.rectangle((0, y, w, y + 6), fill=col)

    # 2. Perspective 3D ground plane + depth grid lines
    draw.rectangle((0, horizon_y, w, h), fill=ground_c)
    grid_c = _shade(ground_c, 0.86)
    for gz in range(2, 18, 2):
        p1 = cam.project(-14, 0, float(gz))
        p2 = cam.project(14, 0, float(gz))
        if p1 and p2:
            draw.line([(p1[0], p1[1]), (p2[0], p2[1])], fill=grid_c, width=2)
    for gx in range(-12, 13, 3):
        p1 = cam.project(float(gx), 0, 1.5)
        p2 = cam.project(float(gx), 0, 18.0)
        if p1 and p2:
            draw.line([(p1[0], p1[1]), (p2[0], p2[1])], fill=grid_c, width=2)

    # 3. 3D World Architecture / Scenery props (sorted back-to-front)
    if theme in {"forest", "village", "mountain_valley"}:
        trees = [(-4.8, 12.5, 2.8), (4.6, 13.0, 3.0), (-3.2, 9.8, 2.4), (3.8, 10.2, 2.6), (-5.5, 7.6, 2.2), (5.2, 7.8, 2.3)]
        for tx, tz, th in sorted(trees, key=lambda item: -item[1]):
            _draw_3d_box(draw, cam, tx, 0.0, tz, 0.45, th * 0.55, 0.45, (112, 74, 46))
            sway = math.sin(t * 2.2 + tx) * 0.14
            crown = cam.project(tx + sway, th * 0.72, tz)
            if crown:
                r = (1.15 / crown[2]) * cam.focal
                _draw_shaded_sphere(draw, crown[0], crown[1], r, prop_c)
    elif theme in {"space", "space_station"}:
        # Orbiting 3D planet & floating holo-pillars
        orb = cam.project(2.8 + math.sin(t * 0.4) * 0.5, 4.2, 13.5)
        if orb:
            _draw_shaded_sphere(draw, orb[0], orb[1], (1.8 / orb[2]) * cam.focal, (124, 102, 204))
        for px, pz in ((-4.2, 10.0), (4.2, 10.0), (-3.6, 7.0), (3.6, 7.0)):
            _draw_3d_box(draw, cam, px, 0.0, pz, 0.7, 3.2, 0.7, (76, 94, 136))
    elif theme in {"underwater", "ocean"}:
        for cx, cz, ch in ((-4.4, 11.0, 2.2), (4.0, 10.5, 2.6), (-2.8, 8.2, 1.5), (3.2, 8.6, 1.8)):
            _draw_3d_box(draw, cam, cx, 0.0, cz, 0.8, ch, 0.8, prop_c)
        for i in range(14):
            bx = -4.0 + (i * 1.17) % 8.0 + math.sin(t * 2.5 + i) * 0.25
            by = ((t * 1.2 + i * 0.7) % 5.2)
            bz = 4.5 + (i % 5) * 1.6
            bp = cam.project(bx, by, bz)
            if bp:
                br = max(3.0, (0.14 / bp[2]) * cam.focal)
                draw.ellipse((bp[0] - br, bp[1] - br, bp[0] + br, bp[1] + br), outline=(210, 245, 255), width=2)
    else:
        # 3D city blocks / room furniture / lab pillars
        blocks = [(-5.0, 13.5, 2.2, 5.2), (5.0, 13.5, 2.2, 5.6), (-2.6, 12.2, 1.8, 4.0), (2.8, 12.4, 1.9, 4.4), (-4.6, 8.8, 1.5, 2.6), (4.6, 9.0, 1.5, 2.8)]
        for bx, bz, bw, bh in sorted(blocks, key=lambda item: -item[1]):
            _draw_3d_box(draw, cam, bx, 0.0, bz, bw, bh, bw, prop_c)

    # 4. 3D floating atmospheric particles
    for i in range(16):
        px = -4.5 + ((i * 1.93 + t * 0.45) % 9.0)
        py = 0.6 + ((i * 0.87 + math.sin(t * 1.6 + i) * 0.4) % 4.0)
        pz = 3.8 + (i % 6) * 1.4
        pp = cam.project(px, py, pz)
        if pp:
            pr = max(2.0, (0.06 / pp[2]) * cam.focal)
            draw.ellipse((pp[0] - pr, pp[1] - pr, pp[0] + pr, pp[1] + pr), fill=(255, 246, 210))


def _draw_3d_character(
    draw: ImageDraw.ImageDraw,
    cam: Camera3D,
    wx: float,
    wz: float,
    scale: float,
    spec: CharacterSpec,
    pose: str,
    expression: str,
    facing: str,
    t: float,
    talking: bool,
    lip: LipFrame,
) -> None:
    """Draw a volumetric shaded 3D animated character with depth-sorted limbs & lip sync."""
    outfit = _hex_rgb(spec.outfit_color or spec.color, (59, 130, 246))
    accent = _hex_rgb(spec.accent, (245, 158, 11))
    skin = _hex_rgb(spec.skin_color, (242, 201, 165))
    hair_c = _hex_rgb(spec.hair_color, (38, 28, 22))
    pants = _shade(outfit, 0.58)
    dir_sign = 1.0 if facing == "right" else -1.0

    # Vertical animation bounce
    y_off = 0.0
    if pose == "walk":
        y_off = abs(math.sin(t * 8.5)) * 0.14
    elif pose == "hop":
        y_off = abs(math.sin(t * 7.0)) * 0.42
    elif pose == "run":
        y_off = abs(math.sin(t * 13.5)) * 0.22
    elif pose == "jump":
        y_off = math.sin(min(1.0, (t * 1.4) % 1.0) * math.pi) * 0.65
    elif pose == "celebrate":
        y_off = abs(math.sin(t * 10.0)) * 0.28
    elif pose in {"sit", "kneel"}:
        y_off = -0.22

    is_animal = spec.rig_type in ANIMAL_RIGS
    torso_col = (248, 250, 252) if spec.costume in {"doctor_coat", "lab_coat"} else (skin if (is_animal and spec.costume in {"casual", "scarf_outfit", "none"}) else outfit)
    if is_animal:
        pants = _shade(skin, 0.80)

    # Cast elliptical ground shadow
    sh_p = cam.project(wx, 0.01, wz)
    if sh_p:
        sr = (0.52 * scale / sh_p[2]) * cam.focal
        draw.ellipse((sh_p[0] - sr, sh_p[1] - sr * 0.34, sh_p[0] + sr, sh_p[1] + sr * 0.34), fill=(26, 32, 42))

    # Build 3D volumetric parts: (x, y, z, radius, color)
    stride = math.sin(t * (13.5 if pose == "run" else 8.5)) * (0.36 if pose == "run" else (0.24 if pose in {"walk", "climb", "hop"} else 0.0))
    wave_arm = math.sin(t * 10.0) * 0.26
    parts: list[tuple[float, float, float, float, tuple[int, int, int]]] = []

    # Legs (three overlapping volumetric segments per leg for continuous 3D limbs)
    for side, s_off in ((-0.18, stride), (0.18, -stride)):
        lx = wx + side * scale
        lz = wz + s_off * scale * 0.50
        foot_y = max(0.14, 0.14 + (abs(s_off) * 0.22 if pose in {"walk", "run", "hop"} else 0.0) + y_off)
        mid_y = (foot_y + 0.72 + y_off) * 0.5
        hip_ly = 0.72 + y_off
        parts.append((lx, foot_y, lz, 0.16 * scale, _shade(skin, 0.85) if is_animal else accent))
        parts.append((lx, mid_y, wz + s_off * 0.30, 0.14 * scale, pants))
        parts.append((lx, hip_ly, wz + s_off * 0.14, 0.15 * scale, pants))

    # Torso capsule (lower + upper spheres)
    parts.append((wx, 0.96 + y_off, wz, 0.36 * scale, torso_col))
    parts.append((wx, 1.32 + y_off, wz, 0.34 * scale, torso_col))

    # Articulated 3D arms
    l_hand_y = 1.10 + y_off + (0.65 if pose == "celebrate" else (0.12 * math.sin(t * 6) if talking else 0.0))
    r_hand_y = 1.10 + y_off + (0.72 + wave_arm * 0.4 if pose in {"wave", "celebrate"} else (0.26 + wave_arm * 0.3 if pose in {"point", "talk", "examine", "hand_over", "write"} else 0.0))
    parts.append((wx - 0.48 * scale, 1.24 + y_off, wz - stride * 0.25, 0.14 * scale, torso_col))
    parts.append((wx - 0.54 * scale, l_hand_y, wz - 0.15 - stride * 0.4, 0.13 * scale, skin))
    parts.append((wx + 0.48 * scale, 1.24 + y_off, wz + stride * 0.25, 0.14 * scale, torso_col))
    parts.append((wx + (0.68 if pose in {"point", "examine", "hand_over"} else 0.54) * scale, r_hand_y, wz - 0.18 + stride * 0.4, 0.13 * scale, skin))

    # Head + Species ears / Hair dome
    head_y = 1.92 + y_off
    head_color = (206, 220, 236) if spec.rig_type == "robot" else ((116, 214, 146) if spec.rig_type == "alien" else skin)
    parts.append((wx, head_y, wz, 0.42 * scale, head_color))
    if spec.rig_type == "bear":
        parts.append((wx - 0.30 * scale, head_y + 0.34 * scale, wz, 0.15 * scale, head_color))
        parts.append((wx + 0.30 * scale, head_y + 0.34 * scale, wz, 0.15 * scale, head_color))
    elif spec.rig_type == "rabbit":
        parts.append((wx - 0.16 * scale, head_y + 0.52 * scale, wz, 0.12 * scale, head_color))
        parts.append((wx - 0.16 * scale, head_y + 0.72 * scale, wz, 0.10 * scale, head_color))
        parts.append((wx + 0.16 * scale, head_y + 0.52 * scale, wz, 0.12 * scale, head_color))
        parts.append((wx + 0.16 * scale, head_y + 0.72 * scale, wz, 0.10 * scale, head_color))
    elif spec.rig_type in {"cat", "fox", "tiger", "dog", "monkey"}:
        parts.append((wx - 0.28 * scale, head_y + 0.36 * scale, wz, 0.14 * scale, head_color))
        parts.append((wx + 0.28 * scale, head_y + 0.36 * scale, wz, 0.14 * scale, head_color))
    elif not is_animal:
        parts.append((wx, head_y + 0.22 * scale, wz + 0.06, 0.38 * scale, accent if spec.hair_style == "cap" else hair_c))

    # Project and sort all 3D volumes back-to-front
    projected: list[tuple[float, float, float, float, tuple[int, int, int]]] = []
    for px, py, pz, pr, pcol in parts:
        p = cam.project(px, py, pz)
        if p:
            projected.append((p[2], p[0], p[1], (pr / p[2]) * cam.focal, pcol))
    projected.sort(key=lambda item: -item[0])

    for _z, sx, sy, sr, col in projected:
        _draw_shaded_sphere(draw, sx, sy, sr, col)

    # 3D Facial features projected on front of head sphere
    face_p = cam.project(wx + dir_sign * 0.10 * scale, head_y, wz - 0.40 * scale)
    if face_p:
        fx, fy, fz = face_p
        fr = (0.42 * scale / fz) * cam.focal
        eye_r = max(3.0, fr * 0.19)
        ink = (18, 22, 28)
        blinking = (t % 3.5) > 3.36
        for eo in (-fr * 0.28, fr * 0.28):
            ex = fx + eo
            ey = fy - fr * 0.10
            if blinking:
                draw.line([(ex - eye_r, ey), (ex + eye_r, ey)], fill=ink, width=max(2, int(fr * 0.06)))
            else:
                draw.ellipse((ex - eye_r, ey - eye_r * 1.1, ex + eye_r, ey + eye_r * 1.1), fill=(255, 255, 255), outline=ink, width=2)
                pr = max(2.0, eye_r * 0.48)
                draw.ellipse((ex - pr + dir_sign * 2, ey - pr, ex + pr + dir_sign * 2, ey + pr), fill=ink)
        # Lip-synced 3D mouth
        my = fy + fr * 0.30
        if talking and lip.viseme != "closed":
            mh = fr * (0.22 if lip.viseme == "wide" else (0.14 if lip.viseme in {"mid", "round"} else 0.07))
            mw = fr * (0.26 if lip.viseme != "round" else 0.16)
            draw.ellipse((fx - mw, my - mh, fx + mw, my + mh), fill=(52, 20, 26), outline=ink, width=2)
        elif expression in {"happy", "laughing", "proud", "excited"}:
            draw.arc((fx - fr * 0.26, my - fr * 0.12, fx + fr * 0.26, my + fr * 0.18), 15, 165, fill=ink, width=max(2, int(fr * 0.07)))
        else:
            draw.arc((fx - fr * 0.20, my - fr * 0.06, fx + fr * 0.20, my + fr * 0.14), 20, 160, fill=ink, width=max(2, int(fr * 0.06)))


def render_3d_scene(
    *,
    ffmpeg: str,
    out_path: Path,
    scene: Scene,
    scene_index: int,
    frames: int,
    config: RenderConfig,
    cast: dict[str, CharacterSpec],
    bg_spec: StageBackground | None = None,
    voice_path: Path | str | None = None,
    title_text: str = "",
    episode_start_s: float = 0.0,
) -> None:
    """Render one genuine 3D perspective animated beat directly into H.264."""
    w, h, fps = config.width, config.height, config.fps
    lips = analyze_wav_lipsync(voice_path, frames, fps)
    actors = scene.actors or [
        ActorBeat(
            character_id=next(iter(cast.keys()), "lead"),
            x=0.38,
            target_x=0.52,
            y=0.72,
            pose="walk",
            expression="excited",
            talking=True,
        )
    ]

    riders = rider_ids(scene.props)

    # Orbit / dolly camera path driven by camera_angle
    angle = scene.camera_angle
    yaw_start = -0.22 if angle == "orbit" else (-0.10 if scene_index % 2 == 0 else 0.10)
    yaw_end = 0.22 if angle == "orbit" else (0.12 if scene_index % 2 == 0 else -0.12)
    z_start = -2.2 if angle == "wide" else (-1.2 if angle == "close_up" else -1.8)
    z_end = -1.6 if angle == "wide" else (-0.6 if angle == "close_up" else -1.1)
    cam_y = 1.45 if angle == "low_angle" else 2.25
    pitch = 0.04 if angle == "low_angle" else -0.10

    command = [
        ffmpeg, "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{w}x{h}", "-r", str(fps), "-i", "pipe:0",
        "-frames:v", str(frames),
        *h264_args(ffmpeg, config.ffmpeg_preset, config.ffmpeg_crf),
        "-pix_fmt", "yuv420p", "-an", str(out_path),
    ]
    proc = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        for f in range(frames):
            pct = f / max(frames - 1, 1)
            eased = _ease(pct)
            t = f / max(1, fps)
            lip = lips[min(f, len(lips) - 1)]

            yaw = yaw_start + (yaw_end - yaw_start) * eased
            cam_z = z_start + (z_end - z_start) * eased
            cam_x = math.sin(yaw) * 1.9
            cam = Camera3D(w, h, cam_x=cam_x, cam_y=cam_y, cam_z=cam_z, yaw=yaw, pitch=pitch)

            frame = Image.new("RGB", (w, h), (18, 24, 38))
            draw = ImageDraw.Draw(frame)

            # 1. 3D world & perspective environment
            _render_3d_environment(draw, cam, w, h, bg_spec, t + scene_index * 1.9)

            # 2. 3D animated characters sorted back-to-front by world Z
            actor_world = []
            for idx, actor in enumerate(actors):
                ax = actor.x + ((actor.target_x - actor.x) * eased if actor.target_x is not None else 0.0)
                wx = (ax - 0.5) * 4.4
                wz = 4.6 + (idx * 0.75) + (0.4 - actor.y) * 1.8
                actor_world.append((wz, wx, actor))

            # Story landmarks stand behind the cast; vehicles, objects and effects come in front.
            draw_entities_behind(draw, scene.props, w, h, pct, t)
            for wz, wx, actor in sorted(actor_world, key=lambda item: -item[0]):
                if actor.character_id in riders:
                    continue
                spec = cast.get(actor.character_id) or CharacterSpec(id=actor.character_id, name=actor.character_id, rig_type="stylized_hero")
                _draw_3d_character(
                    draw, cam, wx, wz, actor.scale, spec,
                    actor.pose, actor.expression, actor.facing, t, actor.talking, lip,
                )

            def draw_rider(cid: str, rx: float, ry: float, runit: float, facing: str, _lip=lip, _t=t, _draw=draw) -> None:
                from app.modules.video_rendering.engines.puppet_2d import draw_character

                beat = next((a for a in actors if a.character_id == cid), None)
                spec = cast.get(cid) or CharacterSpec(id=cid, name=cid)
                draw_character(
                    _draw, rx, ry, runit / (min(w, h) * 0.115), spec, "sit",
                    beat.expression if beat else "determined", facing, _t, bool(beat and beat.talking), lip=_lip,
                )

            draw_entities_front(draw, scene.props, w, h, pct, t, rider=draw_rider)

            if scene.transition_in == "fade" and f < int(fps * 0.25):
                fade_a = _ease(f / max(1, int(fps * 0.25)))
                frame = Image.blend(Image.new("RGB", (w, h), (10, 12, 18)), frame, fade_a)

            apply_overlays(
                frame,
                config=config,
                subtitle_text=scene.narration,
                title_text=title_text,
                on_screen_text=scene.on_screen_text,
                elapsed_episode_s=episode_start_s + t,
                scene_pct=pct,
            )
            proc.stdin.write(frame.tobytes())
        proc.stdin.close()
        stderr = proc.stderr.read().decode(errors="replace") if proc.stderr else ""
        if proc.wait(timeout=180) != 0:
            raise RuntimeError(stderr[-600:] or "3D animation ffmpeg encode failed")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
