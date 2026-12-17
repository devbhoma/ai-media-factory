"""Burned-in word captions and callouts for templates (text.captions: word_pop | karaoke | beat_pill).

Hindi needs real text shaping (conjuncts, the reordered i-matra, nukta). Pillow here has no raqm and the
bundled libass does not shape Devanagari, but FFmpeg's drawtext does (HarfBuzz). So each word is drawn
once by drawtext as a transparent sprite (white and highlighted), and the frames are composited here:
short phrases, the spoken word popping in colour and scale, and callout labels on a coloured box.
OpenType fonts only: Apple's AAT Devanagari fonts (Kohinoor, Sangam) are not shaped by HarfBuzz.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw

from app.modules.video_rendering.captions import FPS, BeatTiming, word_chunks

DEVANAGARI_FONTS = (
    "/System/Library/Fonts/Supplemental/DevanagariMT.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
    "/usr/share/fonts/noto/NotoSansDevanagari-Bold.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansDevanagari-Bold.ttf",
)
LATIN_FONTS = (
    "/System/Library/Fonts/Supplemental/Arial Black.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)
_DEVA = re.compile(r"[ऀ-ॿ]")
WHITE = (255, 255, 255)
HIGHLIGHT = (255, 214, 10)
INK = (16, 14, 20)
CALLOUT = (230, 57, 70)


def _first(paths) -> str | None:
    return next((p for p in paths if Path(p).is_file()), None)


def bold_face(path: str, folder: Path) -> str:
    """The Bold face of a font collection (.ttc) as its own font file (drawtext can't pick a face); else `path`."""
    import struct

    from PIL import ImageFont

    if not path.lower().endswith(".ttc"):
        return path
    data = Path(path).read_bytes()
    if data[:4] != b"ttcf":
        return path
    count = struct.unpack(">I", data[8:12])[0]
    index = None
    for i in range(count):
        try:
            if "bold" in ImageFont.truetype(path, 20, index=i).getname()[1].lower():
                index = i
                break
        except OSError:
            continue
    if index is None:
        return path
    out = folder / f"{Path(path).stem}-{index}.ttf"
    if out.is_file():
        return str(out)
    start = struct.unpack(">I", data[12 + 4 * index:16 + 4 * index])[0]
    version, tables = data[start:start + 4], struct.unpack(">H", data[start + 4:start + 6])[0]
    records = [struct.unpack(">4sIII", data[start + 12 + 16 * k:start + 28 + 16 * k]) for k in range(tables)]
    header = bytearray(data[start:start + 12])
    body = bytearray()
    directory = bytearray()
    offset = 12 + 16 * tables
    for tag, checksum, table_offset, length in records:
        directory += struct.pack(">4sIII", tag, checksum, offset + len(body), length)
        body += data[table_offset:table_offset + length]
        body += b"\0" * (-len(body) % 4)
    folder.mkdir(parents=True, exist_ok=True)
    out.write_bytes(bytes(header) + bytes(directory) + bytes(body))
    del version
    return str(out)


def caption_fonts(override: str = "") -> dict[str, str] | None:
    """{"deva": font, "latin": font} for captions, or None when no shaping-safe font is installed."""
    deva = override if override and Path(override).is_file() else _first(DEVANAGARI_FONTS)
    latin = _first(LATIN_FONTS) or deva
    if not deva and not latin:
        return None
    return {"deva": deva or latin, "latin": latin or deva}


@dataclass(frozen=True)
class _Job:
    text: str
    colour: tuple[int, int, int]
    size: int
    border: int


def _hex(rgb) -> str:
    return "0x%02X%02X%02X" % tuple(rgb)


def render_sprites(ffmpeg: str, jobs: list[_Job], fonts: dict[str, str], work: Path, batch: int = 24) -> dict[_Job, Image.Image]:
    """Each job's text drawn by FFmpeg drawtext (HarfBuzz shaping) as a tight RGBA sprite."""
    out: dict[_Job, Image.Image] = {}
    folder = work / "caption-text"
    folder.mkdir(parents=True, exist_ok=True)
    fonts = {key: bold_face(font, folder) for key, font in fonts.items()}
    unique = list(dict.fromkeys(jobs))
    for b in range(0, len(unique), batch):
        group = unique[b:b + batch]
        row_h = max(int(j.size * 2.4) for j in group)
        width = min(3000, max(int(len(j.text) * j.size * 0.8 + j.size * 2) for j in group))
        filters = []
        for i, job in enumerate(group):
            text_file = folder / f"t{b + i}.txt"
            text_file.write_text(job.text, encoding="utf-8")
            font = fonts["deva"] if _DEVA.search(job.text) else fonts["latin"]
            filters.append(
                f"drawtext=fontfile='{font}':textfile='{text_file}':expansion=none:fontsize={job.size}"
                f":fontcolor={_hex(job.colour)}:borderw={job.border}:bordercolor={_hex(INK)}"
                f":shadowx={max(1, job.size // 24)}:shadowy={max(2, job.size // 18)}:shadowcolor=black@0.55"
                f":x={job.size // 2}:y={i * row_h + job.size // 2}"
            )
        sheet = folder / f"sheet{b}.png"
        command = [ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=black@0.0:s={width}x{row_h * len(group)},format=rgba",
                   "-vf", ",".join(filters), "-frames:v", "1", "-pix_fmt", "rgba", str(sheet)]
        done = subprocess.run(command, capture_output=True, text=True, timeout=120, check=False)
        if done.returncode != 0:
            raise RuntimeError("Drawing caption text failed: " + (done.stderr or "")[-400:])
        image = Image.open(sheet).convert("RGBA")
        for i, job in enumerate(group):
            row = image.crop((0, i * row_h, width, (i + 1) * row_h))
            box = row.getchannel("A").getbbox()
            out[job] = row.crop(box) if box else Image.new("RGBA", (1, 1))
    return out


@dataclass
class CaptionPlan:
    chunks: list[list[dict]]
    callouts: list[tuple[float, float, str]]
    size: int
    y: float
    mode: str


def plan_captions(beat_words, timeline: list[BeatTiming], *, width: int, height: int, mode: str = "word_pop",
                  position: str = "bottom", callouts: list[tuple[float, float, str]] | None = None) -> CaptionPlan:
    return CaptionPlan(
        chunks=word_chunks(beat_words, timeline),
        callouts=[c for c in (callouts or []) if c[2].strip() and c[1] - c[0] >= 0.4],
        size=int(round(min(width, height) * (0.085 if height > width else 0.064))),
        y={"bottom": 0.76, "middle": 0.52, "top": 0.2}.get(position, 0.76),
        mode=mode,
    )


CALLOUT_MAX_CHARS = 60  # longer labels are cut; up to this they shrink to fit the frame

def _jobs(plan: CaptionPlan) -> list[_Job]:
    border = max(4, plan.size // 8)
    jobs = []
    for chunk in plan.chunks:
        for word in chunk:
            jobs.append(_Job(word["word"], WHITE, plan.size, border))
            jobs.append(_Job(word["word"], HIGHLIGHT, plan.size, border))
    for _s, _e, text in plan.callouts:
        jobs.append(_Job(text.strip()[:CALLOUT_MAX_CHARS], WHITE, int(plan.size * 1.05), max(2, plan.size // 30)))
    return jobs


def _ease_out_back(x: float) -> float:
    c = 1.70158
    x = max(0.0, min(1.0, x)) - 1
    return 1 + (c + 1) * x ** 3 + c * x ** 2


class CaptionPainter:
    """Composites the plan onto frames; phrase images are cached per (phrase, active word, pop step)."""

    def __init__(self, plan: CaptionPlan, sprites: dict[_Job, Image.Image], width: int, height: int):
        self.plan, self.sprites, self.w, self.h = plan, sprites, width, height
        self.border = max(4, plan.size // 8)
        self.cache: dict[tuple, Image.Image] = {}
        self.callout_cache: dict[str, Image.Image] = {}
        self.events = []  # (start, end, chunk index, word index)
        for c, chunk in enumerate(plan.chunks):
            end_all = chunk[-1]["end"] + 0.12
            for i, word in enumerate(chunk):
                end = chunk[i + 1]["start"] if i + 1 < len(chunk) else end_all
                if end > word["start"]:
                    self.events.append((word["start"], end, c, i))
        self._cursor = 0

    def _sprite(self, text: str, colour) -> Image.Image:
        return self.sprites[_Job(text, colour, self.plan.size, self.border)]

    def _phrase(self, c: int, active: int, pop: float) -> Image.Image:
        key = (c, active, round(pop, 2))
        if key in self.cache:
            return self.cache[key]
        chunk = self.plan.chunks[c]
        gap = int(self.plan.size * 0.28)
        parts = []
        for i, word in enumerate(chunk):
            hl = i == active and self.plan.mode in {"word_pop", "karaoke", "beat_pill"}
            sprite = self._sprite(word["word"], HIGHLIGHT if hl else WHITE)
            if hl and self.plan.mode in {"word_pop", "beat_pill"} and abs(pop - 1.0) > 0.01:
                sprite = sprite.resize((max(1, int(sprite.width * pop)), max(1, int(sprite.height * pop))), Image.Resampling.BICUBIC)
            parts.append(sprite)
        width = sum(p.width for p in parts) + gap * (len(parts) - 1)
        height = max(p.height for p in parts)
        max_w = int(self.w * 0.92)
        line = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        x = 0
        for p in parts:
            line.paste(p, (x, (height - p.height) // 2), p)
            x += p.width + gap
        if width > max_w:
            line = line.resize((max_w, max(1, int(height * max_w / width))), Image.Resampling.LANCZOS)
        if self.plan.mode == "beat_pill":
            pad = self.plan.size // 3
            pill = Image.new("RGBA", (line.width + 2 * pad, line.height + pad), (0, 0, 0, 0))
            ImageDraw.Draw(pill).rounded_rectangle((0, 0, pill.width - 1, pill.height - 1), radius=pill.height // 2, fill=(16, 14, 20, 170))
            pill.paste(line, (pad, pad // 2), line)
            line = pill
        if len(self.cache) > 400:
            self.cache.clear()
        self.cache[key] = line
        return line

    def _callout(self, text: str) -> Image.Image:
        if text not in self.callout_cache:
            size = int(self.plan.size * 1.05)
            sprite = self.sprites[_Job(text.strip()[:CALLOUT_MAX_CHARS], WHITE, size, max(2, self.plan.size // 30))]
            pad = size // 3
            box = Image.new("RGBA", (sprite.width + 2 * pad, sprite.height + pad), (0, 0, 0, 0))
            d = ImageDraw.Draw(box)
            d.rounded_rectangle((0, 0, box.width - 1, box.height - 1), radius=size // 4, fill=(*CALLOUT, 255),
                                outline=(*INK, 255), width=max(3, size // 18))
            box.paste(sprite, (pad, pad // 2), sprite)
            box = box.rotate(3, resample=Image.Resampling.BICUBIC, expand=True)
            max_w = int(self.w * 0.9)  # a long label shrinks to fit instead of running off both edges
            if box.width > max_w:
                box = box.resize((max_w, max(1, int(box.height * max_w / box.width))), Image.Resampling.LANCZOS)
            self.callout_cache[text] = box
        return self.callout_cache[text]

    def paint(self, frame: Image.Image, t: float) -> None:
        for start, end, text in self.plan.callouts:
            if start <= t < end:
                age, left = t - start, end - t
                scale = _ease_out_back(age / 0.28) if age < 0.28 else 1.0
                alpha = min(1.0, age / 0.12, left / 0.18)
                box = self._callout(text)
                if scale < 0.999:
                    box = box.resize((max(1, int(box.width * scale)), max(1, int(box.height * scale))), Image.Resampling.BICUBIC)
                if alpha < 0.999:
                    box = box.copy()
                    box.putalpha(box.getchannel("A").point(lambda a, k=alpha: int(a * k)))
                # Callouts keep clear of the captions: high up for bottom/middle captions, above top captions
                # (the bottom of a frame is where large characters stand)
                y = int(self.h * (0.22 if self.plan.y > 0.4 else 0.085))
                frame.paste(box, (self.w // 2 - box.width // 2, y - box.height // 2), box)
        event = None
        for k in range(len(self.events)):
            start, end, c, i = self.events[k]
            if start <= t < end:
                event = self.events[k]
                break
        if event is None:
            return
        start, _end, c, i = event
        age = t - start
        pop = 1.0
        if self.plan.mode in {"word_pop", "beat_pill"}:
            pop = 1.22 - 0.22 * min(1.0, age / 0.12)
        line = self._phrase(c, i, round(pop / 0.02) * 0.02)
        if i == 0 and self.plan.mode == "word_pop" and age < 0.1:  # the phrase pops in
            s = 0.75 + 0.25 * (age / 0.1)
            line = line.resize((max(1, int(line.width * s)), max(1, int(line.height * s))), Image.Resampling.BILINEAR)
        cy = int(self.h * self.plan.y)
        frame.paste(line, (self.w // 2 - line.width // 2, cy - line.height // 2), line)


def burn(ffmpeg: str, work: Path, picture: Path, plan: CaptionPlan, fonts: dict[str, str], width: int, height: int,
         codec: list[str]) -> Path:
    """The picture with captions and callouts drawn on every frame (re-encoded once)."""
    sprites = render_sprites(ffmpeg, _jobs(plan), fonts, work)
    painter = CaptionPainter(plan, sprites, width, height)
    out = work / "picture-captioned.mp4"
    frame_bytes = width * height * 3
    reader = subprocess.Popen([ffmpeg, "-v", "error", "-i", str(picture), "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    writer = subprocess.Popen([ffmpeg, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}",
                               "-r", str(FPS), "-i", "pipe:0", *codec, "-pix_fmt", "yuv420p", "-an", str(out)],
                              stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        n = 0
        while True:
            raw = reader.stdout.read(frame_bytes)
            if len(raw) < frame_bytes:
                break
            frame = Image.frombytes("RGB", (width, height), raw)
            painter.paint(frame, n / FPS)
            writer.stdin.write(frame.tobytes())
            n += 1
        writer.stdin.close()
        err = writer.stderr.read().decode(errors="replace") if writer.stderr else ""
        if writer.wait(timeout=600) != 0 or n == 0:
            raise RuntimeError("Burning captions failed: " + (err[-400:] or "no frames"))
    finally:
        for proc in (reader, writer):
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    return out
