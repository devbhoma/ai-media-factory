"""2D drawing for story entities: vehicles (with riders), landmarks, objects and effects.

Every entity is drawn from a few shapes in a local coordinate frame (u along its length, v up from the
ground), then moved, flipped and rotated by its action (drive, jump, crash, fly, float, stuck...).
Effects such as fire, smoke, splashes and debris can be attached to a vehicle and follow it.
Used by the 2D puppet engine (on its stage canvas) and by the 3D engine (in screen space).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

from PIL import ImageDraw

from app.modules.image_generation.service import load_font
from app.modules.video_types.entities import ENTITY_BY_KIND, VEHICLE_KINDS, entity_group
from app.modules.video_types.semantics import color_to_rgb
from app.schemas.script import PropBeat

INK = (24, 26, 32)
RGB = tuple[int, int, int]

# Vehicles with a cabin window the rider is seen through (drawn between the back and front passes).
CLOSED_VEHICLES = {"car", "truck", "bus", "train", "helicopter", "rocket"}
NO_VISIBLE_RIDER = {"airplane"}  # the cockpit is too small to show a recognisable pilot
# Rider window centre (u, v) and window height in local units, per vehicle.
RIDER_WINDOWS: dict[str, tuple[float, float, float]] = {
    "car": (-0.08, -0.62, 0.30),
    "truck": (0.56, -0.83, 0.32),
    "bus": (0.80, -0.66, 0.30),
    "train": (0.52, -0.80, 0.26),
    "airplane": (0.70, -0.42, 0.18),
    "helicopter": (0.22, -0.58, 0.30),
    "rocket": (0.0, -1.18, 0.30),
    # Open vehicles: seat position (rider drawn on top of the vehicle)
    "motorcycle": (-0.06, -0.62, 0.34),
    "bicycle": (-0.10, -0.66, 0.34),
    "tractor": (-0.30, -0.92, 0.36),
    "boat": (-0.10, -0.62, 0.34),
}

RiderDrawer = Callable[[str, float, float, float, str], None]


def _rgb(hex_value: str, fallback: RGB) -> RGB:
    return color_to_rgb(hex_value, fallback) if hex_value else fallback


def _shade(c: RGB, f: float) -> RGB:
    return tuple(max(0, min(255, int(v * f))) for v in c)  # type: ignore[return-value]


def _ease(p: float) -> float:
    p = max(0.0, min(1.0, p))
    return p * p * (3 - 2 * p)


@dataclass
class EntityPose:
    x: float  # pixels
    y: float  # pixels (ground contact)
    angle: float  # radians, positive = nose up
    direction: int  # +1 facing right, -1 facing left
    unit: float  # pixels per local unit (half the vehicle length)
    travelled: float  # pixels travelled (wheel rotation)
    visible: bool = True


class Pen:
    """Maps local (u, v) coordinates to the canvas with flip, rotation and scale."""

    def __init__(self, draw: ImageDraw.ImageDraw, pose: EntityPose):
        self.d = draw
        self.p = pose
        a = pose.angle * pose.direction
        self.cos, self.sin = math.cos(a), math.sin(a)

    def pt(self, u: float, v: float) -> tuple[float, float]:
        uu = u * self.p.direction * self.p.unit
        vv = v * self.p.unit
        # positive angle lifts the nose: rotate counter-clockwise on screen for a right-facing entity
        x = self.p.x + uu * self.cos + vv * self.sin
        y = self.p.y - uu * self.sin + vv * self.cos
        return x, y

    def poly(self, pts: list[tuple[float, float]], fill: RGB | None, outline: RGB | None = INK, width: int = 0) -> None:
        w = width or max(2, int(self.p.unit * 0.025))
        self.d.polygon([self.pt(u, v) for u, v in pts], fill=fill, outline=outline, width=w)

    def circle(self, u: float, v: float, r: float, fill: RGB | None, outline: RGB | None = INK, width: int = 0) -> None:
        x, y = self.pt(u, v)
        rr = r * self.p.unit
        w = width or max(2, int(self.p.unit * 0.025))
        self.d.ellipse((x - rr, y - rr, x + rr, y + rr), fill=fill, outline=outline, width=w)

    def line(self, pts: list[tuple[float, float]], fill: RGB, width: float) -> None:
        self.d.line([self.pt(u, v) for u, v in pts], fill=fill, width=max(2, int(width * self.p.unit)))

    def rect(self, u1: float, v1: float, u2: float, v2: float, fill: RGB | None, outline: RGB | None = INK) -> None:
        self.poly([(u1, v1), (u2, v1), (u2, v2), (u1, v2)], fill, outline)

    def wheel(self, u: float, v: float, r: float, spin: float, hub: RGB = (203, 213, 225)) -> None:
        self.circle(u, v, r, (31, 35, 43))
        self.circle(u, v, r * 0.48, hub)
        for k in range(3):
            ang = spin + k * math.pi / 3
            du, dv = math.cos(ang) * r * 0.46, math.sin(ang) * r * 0.46
            self.line([(u - du, v - dv), (u + du, v + dv)], (71, 85, 105), 0.025)


# ---------------------------------------------------------------------------
# Motion
# ---------------------------------------------------------------------------

def entity_unit(kind: str, sw: int, sh: int, scale: float) -> float:
    base = min(sw, sh)
    group = entity_group(kind)
    if group == "vehicle":
        return base * 0.20 * scale
    if group == "structure":
        return base * 0.16 * scale
    if group == "effect":
        return base * 0.10 * scale
    return base * 0.07 * scale


def entity_pose(prop: PropBeat, sw: int, sh: int, pct: float, t: float) -> EntityPose:
    unit = entity_unit(prop.kind, sw, sh, prop.scale)
    if pct < prop.trigger_at_pct:
        return EntityPose(prop.from_x * sw, prop.from_y * sh, 0.0, 1, unit, 0.0, visible=prop.kind in VEHICLE_KINDS)
    span = max(0.05, 1.0 - prop.trigger_at_pct)
    p = max(0.0, min(1.0, (pct - prop.trigger_at_pct) / span))
    direction = 1 if prop.to_x >= prop.from_x else -1
    fx, fy, tx, ty = prop.from_x * sw, prop.from_y * sh, prop.to_x * sw, prop.to_y * sh
    action = prop.action
    angle = 0.0

    if action == "drive":
        q = p
        x, y = fx + (tx - fx) * q, fy + (ty - fy) * q
        y += -abs(math.sin(t * 17.0)) * unit * 0.03
        angle = math.sin(t * 9.0) * 0.02
    elif action == "stuck":
        x = fx + math.sin(t * 38.0) * unit * 0.025
        y = fy + p * unit * 0.06
        angle = math.sin(t * 7.5) * 0.06
    elif action == "jump":
        x = fx + (tx - fx) * p
        air = 0.0
        if 0.18 < p < 0.86:
            air = math.sin(math.pi * (p - 0.18) / 0.68)
        y = fy + (ty - fy) * p - air * sh * 0.20
        angle = 0.22 * math.cos(math.pi * max(0.0, min(1.0, (p - 0.18) / 0.68))) if air else 0.0
    elif action == "crash":
        q = min(1.0, p / 0.5)
        x = fx + (tx - fx) * (0.75 * q + (0.25 * _ease((p - 0.5) / 0.5) if p > 0.5 else 0.0))
        if p <= 0.5:
            y = fy
            angle = math.sin(t * 11.0) * 0.03
        else:
            r = (p - 0.5) / 0.5
            y = fy - math.sin(math.pi * min(1.0, r * 1.3)) * sh * 0.10
            angle = math.pi * _ease(min(1.0, r * 1.25))  # tumbles onto its roof
    elif action == "fly":
        e = _ease(p)
        x, y = fx + (tx - fx) * e, fy + (ty - fy) * e + math.sin(t * 3.0) * unit * 0.05
        angle = 0.08 if ty < fy else -0.04
        if prop.kind == "rocket":
            angle = 0.0
    elif action == "float":
        x = fx + (tx - fx) * _ease(p)
        y = fy + math.sin(t * 3.2) * unit * 0.04
        angle = math.sin(t * 2.4) * 0.06
    elif action == "fall":
        x = fx
        y = fy - (1.0 - _ease(p)) * sh * 0.25
        angle = (1.0 - p) * 0.6
    elif action == "spin":
        x, y = fx, fy
        angle = t * 4.0
    else:
        e = _ease(p)
        x, y = fx + (tx - fx) * e, fy + (ty - fy) * e

    travelled = abs(x - fx) + (t * unit * 6.0 if action == "stuck" else 0.0)
    return EntityPose(x, y, angle, direction, unit, travelled)


# ---------------------------------------------------------------------------
# Vehicles
# ---------------------------------------------------------------------------

def _glass(night: bool = False) -> RGB:
    return (120, 170, 205)


def _vehicle_back(pen: Pen, kind: str, body: RGB) -> None:
    """Body shell and window glass, drawn before the rider so the rider shows through the window."""
    glass = _glass()
    dark = _shade(body, 0.68)
    if kind == "car":
        pen.poly([(-0.46, -0.44), (0.38, -0.44), (0.16, -0.80), (-0.36, -0.80)], glass, None)
    elif kind == "truck":
        pen.poly([(0.16, -0.60), (0.98, -0.60), (0.98, -0.68), (0.90, -0.68), (0.80, -1.02), (0.28, -1.02), (0.24, -0.68), (0.16, -0.68)], body)
        pen.poly([(0.30, -0.68), (0.86, -0.68), (0.78, -0.98), (0.34, -0.98)], glass, None)
    elif kind == "bus":
        pen.poly([(-1.0, -0.18), (1.0, -0.18), (1.0, -0.94), (-0.96, -0.94), (-1.0, -0.88)], body)
        for wx in (-0.86, -0.56, -0.26, 0.04, 0.34):
            pen.rect(wx, -0.50, wx + 0.24, -0.80, glass)
        pen.rect(0.64, -0.46, 0.96, -0.86, glass, None)
    elif kind == "train":
        pen.rect(0.32, -0.62, 0.76, -0.98, dark)
        pen.rect(0.38, -0.66, 0.70, -0.94, glass, None)
    elif kind == "helicopter":
        pen.circle(0.22, -0.58, 0.34, glass, None)
    elif kind == "rocket":
        pen.poly([(-0.24, -0.20), (0.24, -0.20), (0.24, -1.50), (0.0, -1.95), (-0.24, -1.50)], body)
        pen.circle(0.0, -1.18, 0.20, glass, None)


def _vehicle_front(pen: Pen, kind: str, body: RGB, accent: RGB, t: float, moving: bool) -> None:
    dark = _shade(body, 0.68)
    spin = -pen.p.travelled / max(1.0, pen.p.unit * 0.22)
    if kind == "car":
        pen.poly([(-0.98, -0.12), (0.98, -0.12), (1.0, -0.40), (0.62, -0.46), (-0.60, -0.46), (-0.98, -0.42)], body)
        pen.line([(-0.46, -0.44), (-0.36, -0.80), (0.16, -0.80), (0.38, -0.44)], dark, 0.07)
        pen.line([(-0.06, -0.80), (-0.06, -0.46)], dark, 0.05)
        pen.line([(-0.9, -0.30), (0.9, -0.30)], _shade(body, 1.18), 0.03)
        pen.circle(0.95, -0.32, 0.05, (254, 240, 138))
        pen.circle(-0.95, -0.32, 0.04, (239, 68, 68))
        pen.wheel(-0.60, -0.20, 0.20, spin)
        pen.wheel(0.60, -0.20, 0.20, spin)
    elif kind == "truck":
        pen.rect(-0.98, -0.40, 0.98, -0.60, dark)  # chassis
        pen.rect(-0.98, -0.60, 0.16, -0.82, body)  # bed
        pen.line([(-0.92, -0.82), (0.10, -0.82)], _shade(body, 1.2), 0.04)
        pen.rect(0.16, -0.30, 0.98, -0.70, body)  # lower cab (hides the seated driver's legs)
        pen.line([(0.30, -0.68), (0.34, -0.99), (0.78, -0.99), (0.86, -0.68)], dark, 0.06)
        pen.line([(0.56, -0.70), (0.56, -0.40)], dark, 0.025)
        pen.rect(0.20, -1.04, 0.86, -1.08, (51, 65, 85))  # roof light bar
        for lx in (0.32, 0.50, 0.68):
            pen.circle(lx, -1.10, 0.035, (254, 240, 138))
        pen.circle(0.95, -0.52, 0.05, (254, 240, 138))
        pen.line([(-0.30, -0.82), (-0.30, -1.02)], (71, 85, 105), 0.04)  # exhaust stack
        pen.wheel(-0.62, -0.30, 0.30, spin)
        pen.wheel(0.62, -0.30, 0.30, spin)
    elif kind == "bus":
        pen.rect(-1.0, -0.14, 1.0, -0.47, body)
        pen.line([(0.64, -0.46), (0.64, -0.86), (0.96, -0.86), (0.96, -0.46)], dark, 0.04)
        pen.line([(-0.98, -0.36), (0.98, -0.36)], _shade(body, 0.8), 0.04)
        pen.circle(0.97, -0.28, 0.04, (254, 240, 138))
        pen.wheel(-0.62, -0.18, 0.18, spin)
        pen.wheel(0.62, -0.18, 0.18, spin)
    elif kind == "train":
        pen.rect(-1.0, -0.22, -0.06, -0.86, _shade(body, 0.85))  # carriage
        for wx in (-0.88, -0.58, -0.30):
            pen.rect(wx, -0.52, wx + 0.20, -0.74, _glass())
        pen.rect(0.0, -0.22, 0.32, -0.62, body)  # boiler
        pen.circle(0.32, -0.42, 0.20, dark)
        pen.rect(0.06, -0.62, 0.16, -0.86, (51, 65, 85))  # chimney
        pen.line([(0.36, -0.66), (0.36, -0.94), (0.70, -0.94), (0.70, -0.66)], dark, 0.05)
        pen.rect(0.32, -0.22, 0.76, -0.66, body)
        pen.line([(-1.04, -0.26), (0.80, -0.26)], (51, 65, 85), 0.04)
        for wx in (-0.80, -0.30, 0.12, 0.56):
            pen.wheel(wx, -0.14, 0.14, spin)
    elif kind == "airplane":
        pen.poly([(-1.0, -0.40), (-0.70, -0.32), (0.70, -0.30), (0.92, -0.40), (0.70, -0.54), (-0.70, -0.52), (-1.0, -0.86), (-1.04, -0.50)], body)
        pen.poly([(-0.10, -0.40), (0.24, -0.40), (-0.22, 0.10), (-0.38, 0.10)], _shade(body, 0.85))  # wing
        for wx in (-0.50, -0.30, -0.10, 0.10, 0.30):
            pen.circle(wx, -0.44, 0.04, _glass())
        pen.poly([(0.62, -0.50), (0.86, -0.42), (0.70, -0.52)], _glass())
        pen.line([(0.60, -0.50), (0.78, -0.42)], dark, 0.03)
        pen.poly([(-0.92, -0.58), (-0.70, -0.56), (-0.98, -0.88)], accent)
    elif kind == "helicopter":
        pen.poly([(-1.0, -0.62), (-0.10, -0.54), (-0.10, -0.66), (-1.0, -0.70)], body)  # tail boom
        pen.circle(-0.98, -0.70, 0.10, accent)
        pen.circle(0.22, -0.58, 0.36, None, body, width=max(3, int(pen.p.unit * 0.06)))
        pen.poly([(-0.14, -0.40), (0.50, -0.30), (0.58, -0.50), (-0.14, -0.46)], body)
        pen.line([(0.22, -0.94), (0.22, -1.04)], (51, 65, 85), 0.05)
        blade = math.cos(t * 30.0) * 1.05
        pen.line([(0.22 - blade, -1.06), (0.22 + blade, -1.06)], (51, 65, 85), 0.05)
        pen.line([(-0.30, -0.16), (0.62, -0.16)], (51, 65, 85), 0.04)
        pen.line([(-0.10, -0.16), (-0.06, -0.30)], (51, 65, 85), 0.03)
        pen.line([(0.46, -0.16), (0.42, -0.30)], (51, 65, 85), 0.03)
    elif kind == "rocket":
        pen.rect(-0.24, -0.20, 0.24, -0.98, body)
        pen.line([(-0.24, -0.20), (-0.24, -1.50), (0.0, -1.95), (0.24, -1.50), (0.24, -0.20)], _shade(body, 0.7), 0.03)
        pen.circle(0.0, -1.18, 0.20, None, accent, width=max(3, int(pen.p.unit * 0.05)))
        pen.poly([(-0.24, -0.20), (-0.50, -0.02), (-0.24, -0.60)], accent)
        pen.poly([(0.24, -0.20), (0.50, -0.02), (0.24, -0.60)], accent)
        if moving:
            flick = 0.15 * math.sin(t * 40.0)
            pen.poly([(-0.18, -0.18), (0.18, -0.18), (0.0, 0.55 + flick)], (249, 115, 22), None)
            pen.poly([(-0.10, -0.18), (0.10, -0.18), (0.0, 0.32 + flick)], (254, 240, 138), None)
    elif kind == "motorcycle":
        pen.wheel(-0.62, -0.28, 0.28, spin)
        pen.wheel(0.62, -0.28, 0.28, spin)
        pen.poly([(-0.50, -0.46), (0.30, -0.46), (0.46, -0.66), (-0.20, -0.70)], body)
        pen.line([(0.30, -0.46), (0.62, -0.28)], (51, 65, 85), 0.05)
        pen.line([(0.46, -0.66), (0.52, -0.92)], (51, 65, 85), 0.04)
        pen.line([(0.44, -0.92), (0.62, -0.92)], (51, 65, 85), 0.05)
        pen.rect(-0.50, -0.70, -0.06, -0.78, (31, 41, 55))  # seat
        pen.line([(-0.50, -0.40), (-0.90, -0.34)], (148, 163, 184), 0.05)
    elif kind == "bicycle":
        pen.wheel(-0.62, -0.30, 0.30, spin, hub=(226, 232, 240))
        pen.wheel(0.62, -0.30, 0.30, spin, hub=(226, 232, 240))
        pen.line([(-0.62, -0.30), (-0.10, -0.30), (0.40, -0.74), (-0.22, -0.74), (-0.62, -0.30)], body, 0.05)
        pen.line([(-0.10, -0.30), (-0.22, -0.74)], body, 0.05)
        pen.line([(0.62, -0.30), (0.40, -0.74), (0.44, -0.92)], body, 0.05)
        pen.line([(0.36, -0.92), (0.54, -0.92)], (51, 65, 85), 0.05)
        pen.rect(-0.32, -0.76, -0.08, -0.82, (31, 41, 55))
    elif kind == "tractor":
        pen.rect(-0.10, -0.36, 0.92, -0.66, body)  # hood
        pen.rect(0.60, -0.66, 0.70, -0.86, (51, 65, 85))
        pen.line([(-0.62, -0.66), (-0.62, -1.20), (0.0, -1.20), (0.0, -0.66)], dark, 0.05)
        pen.rect(-0.70, -1.20, 0.08, -1.26, body)
        pen.rect(-0.62, -0.36, 0.0, -0.66, dark)
        pen.wheel(-0.52, -0.40, 0.40, spin, hub=(250, 204, 21))
        pen.wheel(0.66, -0.20, 0.20, spin, hub=(250, 204, 21))
    elif kind == "boat":
        pen.poly([(-1.0, -0.40), (1.0, -0.40), (0.74, -0.06), (-0.84, -0.06)], body)
        pen.line([(-0.98, -0.30), (0.92, -0.30)], _shade(body, 1.3), 0.04)
        pen.rect(-0.40, -0.40, 0.24, -0.70, (241, 245, 249))
        pen.rect(-0.30, -0.50, 0.12, -0.64, _glass())
        pen.line([(0.36, -0.40), (0.36, -1.40)], (120, 85, 50), 0.04)
        pen.poly([(0.40, -1.36), (0.40, -0.50), (0.94, -0.50)], (248, 250, 252))
        for i in range(4):
            wx = -1.1 + i * 0.6 + math.sin(t * 3.0 + i) * 0.05
            pen.line([(wx, 0.0), (wx + 0.25, -0.06), (wx + 0.5, 0.0)], (147, 197, 253), 0.04)


def _rider_anchor(pen: Pen, kind: str) -> tuple[float, float, float]:
    u, v, win_h = RIDER_WINDOWS.get(kind, (0.0, -0.6, 0.3))
    x, y = pen.pt(u, v)
    head_r = win_h * pen.p.unit * 0.5
    unit = head_r / 0.54
    # Character head centre sits at y - 0.62*unit in the seated pose.
    return x, y + 0.62 * unit, unit


def draw_vehicle(
    draw: ImageDraw.ImageDraw,
    prop: PropBeat,
    pose: EntityPose,
    t: float,
    rider: RiderDrawer | None,
) -> None:
    body = _rgb(prop.color, _rgb(ENTITY_BY_KIND[prop.kind].color, (220, 38, 38)))
    accent = (250, 204, 21) if sum(body) < 500 else (37, 99, 235)
    pen = Pen(draw, pose)
    moving = prop.action not in {"none"}
    # Ground shadow (not for things in the air)
    if prop.kind not in {"airplane", "helicopter"} and not (prop.kind == "rocket" and prop.action == "fly"):
        sx, sy = pose.x, pose.y + pose.unit * 0.02
        draw.ellipse((sx - pose.unit * 0.95, sy - pose.unit * 0.06, sx + pose.unit * 0.95, sy + pose.unit * 0.06), fill=(30, 30, 36))
    upright = abs(pose.angle) < 0.8
    _vehicle_back(pen, prop.kind, body)
    if rider and prop.rider and upright and prop.kind in CLOSED_VEHICLES:
        rx, ry, runit = _rider_anchor(pen, prop.kind)
        rider(prop.rider, rx, ry, runit, "right" if pose.direction > 0 else "left")
    _vehicle_front(pen, prop.kind, body, accent, t, moving)
    if rider and prop.rider and upright and prop.kind not in CLOSED_VEHICLES | NO_VISIBLE_RIDER:
        rx, ry, runit = _rider_anchor(pen, prop.kind)
        rider(prop.rider, rx, ry, runit, "right" if pose.direction > 0 else "left")
    # Speed lines behind a fast vehicle
    if prop.action in {"drive", "fly"} and prop.kind != "rocket":
        for i in range(3):
            lu = -1.15 - i * 0.12
            lv = -0.3 - i * 0.22
            pen.line([(lu, lv), (lu - 0.45 - 0.1 * math.sin(t * 20 + i), lv)], (226, 232, 240), 0.025)


# ---------------------------------------------------------------------------
# Structures, objects, effects
# ---------------------------------------------------------------------------

def _draw_structure(draw: ImageDraw.ImageDraw, prop: PropBeat, pose: EntityPose, t: float) -> None:
    pen = Pen(draw, EntityPose(pose.x, pose.y, 0.0, 1, pose.unit, 0.0))
    color = _rgb(prop.color, (120, 120, 120))
    if prop.kind == "finish_flag":
        pen.rect(-0.95, 0.0, -0.88, -1.9, (226, 232, 240))
        pen.rect(0.88, 0.0, 0.95, -1.9, (226, 232, 240))
        cells = 12
        for i in range(cells):
            for row in range(2):
                u1 = -0.88 + i * (1.76 / cells)
                wave = math.sin(t * 5.0 + i * 0.7) * 0.03
                v1 = -1.86 + row * 0.16 + wave
                fill = (17, 24, 39) if (i + row) % 2 == 0 else (248, 250, 252)
                pen.rect(u1, v1, u1 + 1.76 / cells, v1 + 0.16, fill, None)
        pen.line([(-0.88, -1.86), (0.88, -1.86)], INK, 0.02)
        pen.line([(-1.0, 0.0), (1.0, 0.0)], (248, 250, 252), 0.05)
    elif prop.kind == "ramp":
        pen.poly([(-0.8, 0.0), (0.6, 0.0), (0.6, -0.62)], color)
        pen.line([(-0.6, -0.04), (0.5, -0.5)], _shade(color, 1.25), 0.03)
    elif prop.kind == "house":
        pen.rect(-0.7, 0.0, 0.7, -0.9, (254, 243, 199))
        pen.poly([(-0.86, -0.88), (0.0, -1.5), (0.86, -0.88)], color)
        pen.rect(-0.16, 0.0, 0.16, -0.46, (120, 85, 50))
        pen.rect(0.30, -0.44, 0.56, -0.70, _glass())
    elif prop.kind == "bridge":
        pen.rect(-1.4, -0.42, 1.4, -0.54, color)
        for i in range(-3, 4):
            pen.line([(i * 0.4, -0.54), (i * 0.4, -0.84)], _shade(color, 0.8), 0.03)
        pen.line([(-1.4, -0.84), (1.4, -0.84)], _shade(color, 0.8), 0.04)
    elif prop.kind == "tent":
        pen.poly([(-0.8, 0.0), (0.0, -1.0), (0.8, 0.0)], color)
        pen.poly([(-0.16, 0.0), (0.0, -0.5), (0.16, 0.0)], _shade(color, 0.5))
    elif prop.kind == "ladder":
        pen.line([(-0.2, 0.0), (-0.2, -1.8)], color, 0.05)
        pen.line([(0.2, 0.0), (0.2, -1.8)], color, 0.05)
        for i in range(1, 9):
            pen.line([(-0.2, -i * 0.2), (0.2, -i * 0.2)], color, 0.04)


def _draw_object(draw: ImageDraw.ImageDraw, prop: PropBeat, pose: EntityPose, t: float) -> None:
    pen = Pen(draw, pose)
    color = _rgb(prop.color, (148, 163, 184))
    k = prop.kind
    if k == "trophy":
        glow = 1.0 + 0.12 * math.sin(t * 6.0)
        pen.circle(0.0, -1.0, 0.9 * glow, (254, 249, 195), None)
        pen.poly([(-0.55, -1.6), (0.55, -1.6), (0.32, -0.9), (-0.32, -0.9)], color)
        pen.circle(-0.62, -1.38, 0.18, None, color, width=max(3, int(pose.unit * 0.12)))
        pen.circle(0.62, -1.38, 0.18, None, color, width=max(3, int(pose.unit * 0.12)))
        pen.rect(-0.10, -0.9, 0.10, -0.5, color)
        pen.rect(-0.45, -0.5, 0.45, 0.0, (120, 85, 50))
        pen.circle(0.0, -1.32, 0.14, (255, 255, 255), None)
    elif k == "rock":
        pen.poly([(-1.0, 0.0), (-0.8, -0.6), (-0.2, -0.9), (0.5, -0.8), (0.95, -0.3), (1.0, 0.0)], color)
        pen.line([(-0.3, -0.5), (0.2, -0.3)], _shade(color, 0.7), 0.04)
    elif k == "sword":
        pen.poly([(-0.06, -0.4), (0.06, -0.4), (0.04, -1.8), (0.0, -2.0), (-0.04, -1.8)], (226, 232, 240))
        pen.rect(-0.35, -0.34, 0.35, -0.44, (180, 140, 50))
        pen.rect(-0.07, 0.0, 0.07, -0.34, (120, 85, 50))
    elif k == "shield":
        pen.poly([(-0.6, -1.3), (0.6, -1.3), (0.55, -0.6), (0.0, 0.0), (-0.55, -0.6)], color)
        pen.line([(0.0, -1.2), (0.0, -0.2)], (250, 204, 21), 0.08)
    elif k == "crown":
        pen.poly([(-0.6, 0.0), (0.6, 0.0), (0.7, -0.8), (0.35, -0.4), (0.0, -0.9), (-0.35, -0.4), (-0.7, -0.8)], color)
        for u in (-0.3, 0.0, 0.3):
            pen.circle(u, -0.18, 0.08, (220, 38, 38))
    elif k == "treasure_chest":
        pulse = 0.08 * math.sin(t * 6.0)
        pen.circle(0.0, -0.9, 0.9 + pulse, (254, 243, 199), None)
        pen.rect(-0.8, 0.0, 0.8, -0.7, color)
        pen.poly([(-0.8, -0.7), (0.8, -0.7), (0.7, -1.1), (-0.7, -1.1)], _shade(color, 1.15))
        pen.rect(-0.12, -0.5, 0.12, -0.82, (250, 204, 21))
    elif k == "map":
        pen.poly([(-0.9, -0.1), (0.9, -0.2), (0.85, -1.2), (-0.85, -1.1)], color)
        pen.line([(-0.6, -0.4), (-0.2, -0.7), (0.2, -0.5), (0.5, -0.9)], (180, 83, 9), 0.04)
        pen.line([(0.42, -0.98), (0.6, -0.80)], (220, 38, 38), 0.06)
        pen.line([(0.6, -0.98), (0.42, -0.80)], (220, 38, 38), 0.06)
    elif k == "camera":
        pen.rect(-0.7, -0.1, 0.7, -0.9, color)
        pen.circle(0.0, -0.5, 0.3, (30, 41, 59))
        pen.circle(0.0, -0.5, 0.16, (125, 211, 252))
        pen.rect(0.3, -0.9, 0.6, -1.05, (71, 85, 105))
    elif k == "guitar":
        pen.circle(-0.4, -0.5, 0.45, color)
        pen.circle(0.1, -0.6, 0.32, color)
        pen.circle(-0.3, -0.52, 0.12, (30, 30, 30))
        pen.line([(0.1, -0.6), (1.3, -1.0)], (120, 85, 50), 0.12)
    elif k == "kite":
        bob = math.sin(t * 2.5) * 0.2
        pen.poly([(0.0, -2.6 + bob), (0.5, -2.0 + bob), (0.0, -1.3 + bob), (-0.5, -2.0 + bob)], color)
        pen.line([(0.0, -1.3 + bob), (-0.6, 0.0)], (100, 100, 100), 0.02)
        pen.line([(0.0, -1.3 + bob), (0.2, -1.0 + bob), (-0.1, -0.8 + bob)], (250, 204, 21), 0.04)
    elif k == "balloon":
        bob = math.sin(t * 2.0) * 0.12
        pen.poly([(0.0, -1.0 + bob), (-0.06, -0.92 + bob), (0.06, -0.92 + bob)], color)
        pen.circle(0.0, -1.45 + bob, 0.45, color)
        pen.circle(-0.14, -1.6 + bob, 0.1, (255, 255, 255), None)
        pen.line([(0.0, -0.92 + bob), (0.05, 0.0)], (100, 100, 100), 0.02)
    elif k == "torch":
        pen.rect(-0.08, 0.0, 0.08, -1.0, (120, 85, 50))
        _flame(pen, 0.0, -1.0, 0.5, t)
    elif k == "wheel":
        pen.wheel(0.0, -0.7, 0.7, -t * 4.0)
    else:  # custom_object: a clear, labelled object so an unknown story item is never silently dropped
        pen.rect(-0.8, 0.0, 0.8, -1.2, color)
        pen.line([(-0.8, -0.6), (0.8, -0.6)], _shade(color, 0.75), 0.04)
        label = (prop.label or "").strip()
        if label:
            font = load_font(max(18, int(pose.unit * 0.42)), label)
            box = draw.textbbox((0, 0), label, font=font)
            tw, th = box[2] - box[0], box[3] - box[1]
            cx, cy = pen.pt(0.0, -1.55)
            draw.rounded_rectangle((cx - tw / 2 - 12, cy - th / 2 - 8, cx + tw / 2 + 12, cy + th / 2 + 10), radius=10, fill=(255, 255, 255), outline=INK, width=3)
            draw.text((cx - tw / 2, cy - th / 2 - box[1]), label, font=font, fill=INK)


def _flame(pen: Pen, u: float, v: float, size: float, t: float) -> None:
    for i, (col, s) in enumerate((((220, 38, 38), 1.0), ((249, 115, 22), 0.75), ((253, 224, 71), 0.45))):
        f = 1.0 + 0.18 * math.sin(t * 22.0 + i * 1.7)
        h = size * s * f
        w = size * s * 0.55
        pen.poly(
            [(u - w, v), (u - w * 0.6, v - h * 0.55), (u - w * 0.1, v - h * 0.75), (u, v - h * 1.25),
             (u + w * 0.3, v - h * 0.7), (u + w * 0.7, v - h * 0.5), (u + w, v)],
            col, None,
        )


def _attach_offset(effect: str, vehicle_kind: str) -> tuple[float, float]:
    """Where on a vehicle an effect comes from, in the vehicle's local units."""
    if effect == "fire":
        return (0.55, -0.62) if vehicle_kind in {"car", "truck", "bus", "tractor"} else (0.0, -0.6)
    if effect == "smoke":
        if vehicle_kind == "truck":
            return (-0.30, -1.04)
        if vehicle_kind == "train":
            return (0.11, -0.90)
        if vehicle_kind == "rocket":
            return (0.0, 0.3)
        return (-1.0, -0.32)
    if effect == "splash":
        return (-0.62, -0.05)
    return (0.0, -0.45)


def _draw_effect(
    draw: ImageDraw.ImageDraw,
    prop: PropBeat,
    pose: EntityPose,
    pct: float,
    t: float,
    host: tuple[PropBeat, EntityPose] | None,
) -> None:
    color = _rgb(prop.color, (120, 120, 120))
    if host is not None:
        hprop, hpose = host
        hpen = Pen(draw, hpose)
        ou, ov = _attach_offset(prop.kind, hprop.kind)
        x, y = hpen.pt(ou, ov)
        direction = hpose.direction
        unit = hpose.unit * 0.55
    else:
        x, y, direction, unit = pose.x, pose.y, 1, pose.unit
    if pct < prop.trigger_at_pct:
        return
    local = (pct - prop.trigger_at_pct) / max(0.05, 1.0 - prop.trigger_at_pct)
    pen = Pen(draw, EntityPose(x, y, 0.0, direction, unit, 0.0))
    k = prop.kind
    if k == "fire":
        _flame(pen, 0.0, 0.0, 0.9, t)
        _flame(pen, 0.45, 0.05, 0.55, t + 0.4)
        _flame(pen, -0.40, 0.05, 0.5, t + 0.9)
    elif k == "smoke":
        for i in range(7):
            age = ((t * 0.9 + i / 7.0) % 1.0)
            r = 0.18 + age * 0.55
            u = -age * 1.6
            v = -age * 1.4 + math.sin(t * 3 + i) * 0.08
            shade = int(90 + age * 90)
            pen.circle(u, v, r, (shade, shade, shade + 6), None)
    elif k == "splash":
        if sum(color) < 260:  # black mud on dark ground: lift it so the spray reads
            color = (96, 72, 48)
        for i in range(12):
            age = ((t * 1.6 + i / 12.0) % 1.0)
            side = -1.0 if i % 2 == 0 else 0.6
            u = side * age * (0.8 + (i % 3) * 0.3)
            v = -math.sin(age * math.pi) * (0.9 + (i % 4) * 0.25)
            r = 0.10 + (i % 3) * 0.05
            pen.circle(u, v, r * (1.0 - age * 0.5), color, _shade(color, 1.6), width=2)
    elif k == "debris":
        rng = [((i * 37) % 11) / 11.0 for i in range(14)]
        for i in range(14):
            ang = rng[i] * math.pi + math.pi  # upward hemisphere
            speed = 1.2 + rng[(i + 3) % 14] * 1.6
            u = math.cos(ang) * speed * local * 1.4
            v = math.sin(ang) * speed * local * 1.6 + 2.2 * local * local
            sz = 0.08 + rng[(i + 5) % 14] * 0.12
            rot = t * 6 + i
            pts = [(u + math.cos(rot + a) * sz, v + math.sin(rot + a) * sz) for a in (0, 2.1, 4.0)]
            pen.poly(pts, color if i % 3 else (71, 85, 105), None)
    elif k == "explosion":
        grow = min(1.0, local * 2.5)
        fade = max(0.0, 1.0 - max(0.0, local - 0.4) / 0.6)
        if fade <= 0:
            return
        for ring, col in ((1.0, (220, 38, 38)), (0.75, (249, 115, 22)), (0.5, (253, 224, 71))):
            r = (0.4 + 1.6 * grow) * ring * (0.5 + 0.5 * fade)
            pts = []
            for j in range(16):
                a = j * math.pi / 8 + t * 0.6
                rr = r * (1.0 if j % 2 == 0 else 0.62)
                pts.append((math.cos(a) * rr, -0.8 + math.sin(a) * rr))
            pen.poly(pts, col, None)
    elif k == "lightning":
        if int(t * 6) % 5 not in (0, 1):
            return
        pts = [(0.0, 0.0), (-0.3, 1.1), (0.15, 1.2), (-0.25, 2.6), (0.35, 1.0), (-0.05, 0.9), (0.25, 0.0)]
        pen.poly(pts, (253, 224, 71), (254, 249, 195))


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------

def is_entity_prop(prop: PropBeat) -> bool:
    return prop.kind in ENTITY_BY_KIND or prop.kind == "custom_object"


def rider_ids(props: list[PropBeat]) -> set[str]:
    return {p.rider for p in props if p.rider and p.kind in VEHICLE_KINDS}


def draw_entities_behind(draw: ImageDraw.ImageDraw, props: list[PropBeat], sw: int, sh: int, pct: float, t: float) -> None:
    """Landmarks (finish line, ramp, house...) sit behind the characters."""
    for prop in props:
        if entity_group(prop.kind) == "structure":
            _draw_structure(draw, prop, entity_pose(prop, sw, sh, pct, t), t)


def draw_entities_front(
    draw: ImageDraw.ImageDraw,
    props: list[PropBeat],
    sw: int,
    sh: int,
    pct: float,
    t: float,
    rider: RiderDrawer | None = None,
) -> None:
    """Vehicles (with riders), then objects, then effects that may follow a vehicle."""
    poses: dict[str, tuple[PropBeat, EntityPose]] = {}
    for prop in props:
        if not is_entity_prop(prop) or entity_group(prop.kind) == "structure":
            continue
        pose = entity_pose(prop, sw, sh, pct, t)
        if prop.entity_id:
            poses[prop.entity_id] = (prop, pose)
    vehicles = [p for p in props if p.kind in VEHICLE_KINDS]
    objects = [p for p in props if is_entity_prop(p) and entity_group(p.kind) == "object" or p.kind == "custom_object"]
    effects = [p for p in props if entity_group(p.kind) == "effect" and p.kind in ENTITY_BY_KIND]
    # Smoke and splashes sit behind the vehicle body; fire, debris and explosions in front.
    for prop in effects:
        if prop.kind in {"smoke", "splash"}:
            _draw_effect(draw, prop, entity_pose(prop, sw, sh, pct, t), pct, t, poses.get(prop.attach_to or ""))
    for prop in sorted(vehicles, key=lambda p: p.from_y):
        pose = poses.get(prop.entity_id or "", (prop, entity_pose(prop, sw, sh, pct, t)))[1]
        draw_vehicle(draw, prop, pose, t, rider)
    for prop in objects:
        if pct >= prop.trigger_at_pct:
            _draw_object(draw, prop, entity_pose(prop, sw, sh, pct, t), t)
    for prop in effects:
        if prop.kind not in {"smoke", "splash"}:
            _draw_effect(draw, prop, entity_pose(prop, sw, sh, pct, t), pct, t, poses.get(prop.attach_to or ""))
