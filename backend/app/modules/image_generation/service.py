import base64
import hashlib
import logging
import time
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

import httpx
from PIL import Image, ImageDraw, ImageFont

from app.core.config import get_settings
from app.core.tenant import ai_settings
from app.integrations.prices import image_price

logger = logging.getLogger(__name__)

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
]
HINDI_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
    "/System/Library/Fonts/Supplemental/Devanagari Sangam MN.ttc",
    "/Library/Fonts/NotoSansDevanagari-Bold.ttf",
]


def load_font(size: int, text: str = "") -> ImageFont.ImageFont:
    configured = get_settings().font_path
    hindi = any("\u0900" <= character <= "\u097F" for character in text)
    candidates = ([configured] if configured else []) + (HINDI_FONT_CANDIDATES if hindi else []) + FONT_CANDIDATES
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return ImageFont.truetype(candidate, size=size)
    return ImageFont.load_default()


def wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_width: int, limit: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        trial = word if not current else f"{current} {word}"
        if draw.textlength(trial, font=font) <= max_width:
            current = trial
        else:
            if current:
                lines.append(current)
            current = word
        if len(lines) >= limit:
            break
    if current and len(lines) < limit:
        lines.append(current)
    if not lines:
        lines = [text[:48]]
    if len(lines) == limit and len(words) > len(" ".join(lines).split()):
        lines[-1] = lines[-1].rstrip(".") + "..."
    return lines


def _palette(prompt: str) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    digest = hashlib.sha256(prompt.encode()).digest()
    background = (24 + digest[0] % 28, 32 + digest[1] % 24, 40 + digest[2] % 20)
    accent = (210 + digest[3] % 30, 92 + digest[4] % 50, 48 + digest[5] % 30)
    return background, accent


def render_placeholder(prompt: str, out_path: Path, size: tuple[int, int] = (1080, 1920)) -> float:
    width, height = size
    background, accent = _palette(prompt)
    image = Image.new("RGB", (width, height), background)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 28, height), fill=accent)
    font = load_font(54 if height > 1000 else 36)
    small = load_font(28 if height > 1000 else 20)
    draw.text((72, 80), "ORIGINAL SCENE", font=small, fill=accent)
    lines = wrap_text(draw, prompt, font, width - 140, 8)
    y = 180
    for line in lines:
        draw.text((72, y), line, font=font, fill=(255, 248, 240))
        y += 68
    out_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(out_path, format="PNG")
    return 0.0


def render_caption_overlay(text: str, out_path: Path) -> None:
    image = Image.new("RGBA", (1080, 1920))
    draw = ImageDraw.Draw(image)
    center_x = 490
    max_width = 760
    size = 56
    font = load_font(size, text)
    lines = wrap_text(draw, text, font, max_width, 2)
    while size > 18 and max(draw.textlength(line, font=font) for line in lines) > max_width:
        size -= 4
        font = load_font(size, text)
        lines = wrap_text(draw, text, font, max_width, 2)
    for index, line in enumerate(lines):
        if draw.textlength(line, font=font) > max_width:
            while draw.textlength(line + "…", font=font) > max_width:
                line = line[:-1]
            lines[index] = line + "…"
    caption = "\n".join(lines)
    left, top, right, bottom = draw.multiline_textbbox((0, 0), caption, font=font, spacing=12)
    x = center_x - (right + left) / 2
    y = 1430 - bottom
    draw.rounded_rectangle(
        (x + left - 30, y + top - 20, x + right + 30, y + bottom + 20),
        radius=25,
        fill=(12, 16, 22, 215),
    )
    draw.multiline_text((x, y), caption, font=font, fill="white", align="center", spacing=12)
    image.save(out_path, format="PNG")


def punch_in(source: Path, out_path: Path) -> None:
    image = Image.open(source).convert("RGB")
    width, height = image.size
    crop_width = max(32, int(width * 0.62))
    crop_height = max(32, int(height * 0.62))
    left = max(0, (width - crop_width) // 2)
    top = max(0, (height - crop_height) // 2)
    cropped = image.crop((left, top, left + crop_width, top + crop_height))
    cover(cropped, (1080, 1920)).save(out_path, format="PNG")


def cover(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    image = image.convert("RGB")
    target_width, target_height = size
    scale = max(target_width / image.width, target_height / image.height)
    resized = image.resize(
        (max(target_width, int(image.width * scale)), max(target_height, int(image.height * scale))),
        Image.Resampling.LANCZOS,
    )
    left = max(0, (resized.width - target_width) // 2)
    top = max(0, (resized.height - target_height) // 2)
    return resized.crop((left, top, left + target_width, top + target_height))


def render_thumbnail(path: Path, hook: str, series: str, background: Path | None = None) -> None:
    if background and background.exists():
        image = cover(Image.open(background), (1280, 720))
    else:
        background_color, _accent = _palette(hook or series)
        image = Image.new("RGB", (1280, 720), background_color)
    draw = ImageDraw.Draw(image)
    accent = (212, 83, 43)
    eyebrow = load_font(28)
    headline = load_font(58, hook)
    label = series.replace("_", " ").upper()
    lines = wrap_text(draw, hook, headline, 1120, 3)
    block_height = 48 + 70 * len(lines)
    top = 720 - block_height - 36
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    overlay_draw = ImageDraw.Draw(overlay)
    overlay_draw.rectangle((36, top, 1244, top + block_height), fill=(18, 22, 28, 186))
    image = Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(image)
    draw.text((64, top + 16), label, font=eyebrow, fill=accent)
    y = top + 52
    for line in lines:
        draw.text((64, y), line, font=headline, fill=(255, 248, 240))
        y += 68
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format="JPEG", quality=90)


class PlaceholderImages:
    """Text cards. Only for formats that don't need pictures; picture formats refuse to render with it."""

    name = "placeholder"
    supports_references = False
    real = False

    def generate(self, prompt: str, out_path: Path, size: tuple[int, int] = (1080, 1920), references=None, seed=None) -> float:
        return render_placeholder(prompt, out_path, size)


class OpenAIImages:
    name = "openai"
    supports_references = True
    real = True

    def __init__(self, api_key: str, base_url: str, model: str, cost: float):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.cost = cost

    def generate(self, prompt: str, out_path: Path, size: tuple[int, int] = (1080, 1920), references=None, seed=None) -> float:
        shape = "1536x1024" if size[0] > size[1] else "1024x1536"
        refs = [Path(r) for r in (references or []) if Path(r).is_file()][:4]
        if refs:
            # Image edits keep the look of the supplied character references.
            files = [("image[]", (ref.name, ref.read_bytes(), "image/png")) for ref in refs]
            response = httpx.post(
                f"{self.base_url}/images/edits",
                headers={"Authorization": f"Bearer {self.api_key}"},
                data={"model": self.model, "prompt": prompt[:1000], "size": shape, "n": "1"},
                files=files,
                timeout=180,
            )
        else:
            response = httpx.post(
                f"{self.base_url}/images/generations",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={"model": self.model, "prompt": prompt[:1000], "size": shape, "n": 1},
                timeout=90,
            )
        response.raise_for_status()
        payload = response.json()
        data = (payload.get("data") or [{}])[0]
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if data.get("b64_json"):
            out_path.write_bytes(base64.b64decode(data["b64_json"]))
        elif data.get("url"):
            image = httpx.get(data["url"], timeout=60)
            image.raise_for_status()
            out_path.write_bytes(image.content)
        else:
            raise RuntimeError("Image API returned no image")
        return self.cost


def _is_image(raw: bytes) -> bool:
    return raw.startswith(b"\xff\xd8") or raw.startswith(b"\x89PNG") or raw.startswith(b"RIFF")


def _fit_and_save(raw: bytes, out_path: Path, size: tuple[int, int], strip_mark: bool = False) -> None:
    from io import BytesIO

    image = Image.open(BytesIO(raw))
    if strip_mark:
        width, height = image.size
        image = image.crop((0, 0, int(width * 0.94), int(height * 0.95)))
    image = cover(image, size)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(out_path, format="PNG")


class IllustratedImages:
    """Real scene art. Gemini's image model is used when the plan allows it.

    This key's image models currently have a zero free-tier quota, so scenes fall
    back to a no-key illustrator instead of the text cards.
    """

    name = "illustrated"
    real = True
    QUOTA_REST_S = 3600
    # api-key fingerprint -> monotonic time until which Gemini images are skipped (no quota on that key).
    _blocked_until: dict[str, float] = {}

    def __init__(self, api_key: str = "", model: str = "", cost: float = 0.0, on_wait=None):
        self.api_key = api_key
        self.model = model or "gemini-2.5-flash-image"
        self.cost = cost
        self.on_wait = on_wait
        self._key_id = hashlib.sha256(api_key.encode()).hexdigest()[:16] if api_key else ""
        self.last_source = ""

    @property
    def gemini_blocked(self) -> bool:
        return bool(self._key_id) and time.monotonic() < self._blocked_until.get(self._key_id, 0.0)

    @property
    def supports_references(self) -> bool:
        """Gemini and the local model take reference pictures; the online illustrator works from text alone."""
        from app.modules.image_generation.local import local_available

        return (bool(self.api_key) and not self.gemini_blocked) or local_available()

    def generate(self, prompt: str, out_path: Path, size: tuple[int, int] = (1080, 1920), references=None, seed=None) -> float:
        styled = (
            "Original illustration, bold shapes, clear action, cinematic color. "
            "No letters, no words, no captions, no watermark, no logo. "
            + " ".join(prompt.split())[:700]
        )
        if self.api_key and not self.gemini_blocked:
            try:
                raw = self._gemini(styled, size, references or [])
                _fit_and_save(raw, out_path, size)
                self.last_source = "gemini"
                return self.cost
            except RuntimeError as exc:
                message = str(exc).lower()
                if "quota" in message or "429" in message:
                    IllustratedImages._blocked_until[self._key_id] = time.monotonic() + self.QUOTA_REST_S
                elif "no picture" in message:
                    # Gemini sometimes answers with nothing, most often for a prompt with reference pictures:
                    # one more try without them, then the other illustrators below, not a failed video.
                    logger.warning("%s; trying again", exc)
                    try:
                        raw = self._gemini(styled, size, [] if references else references or [])
                        _fit_and_save(raw, out_path, size)
                        self.last_source = "gemini"
                        return self.cost
                    except RuntimeError as again:
                        logger.warning("Gemini gave no picture twice, using another illustrator: %s", again)
                else:
                    raise
        from app.modules.image_generation.local import LocalImages, local_available

        if local_available():
            try:
                cost = LocalImages().generate(prompt, out_path, size, references=references, seed=seed)
                self.last_source = "local"
                return cost
            except RuntimeError as exc:
                logger.warning("Local picture failed, using the online illustrator: %s", exc)
        raw = self._pollinations(styled, size, seed)
        _fit_and_save(raw, out_path, size, strip_mark=True)
        self.last_source = "pollinations"
        return 0.0

    def _gemini(self, prompt: str, size: tuple[int, int], references: list) -> bytes:
        aspect = "16:9" if size[0] > size[1] else "9:16"
        parts = []
        for ref in [Path(r) for r in references if Path(r).is_file()][:4]:
            parts.append({"inline_data": {"mime_type": "image/png", "data": base64.b64encode(ref.read_bytes()).decode()}})
        if parts:
            prompt = "Keep every character exactly as in the reference pictures (same design, colours and clothes). " + prompt
        parts.append({"text": prompt})
        response = httpx.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
            headers={"x-goog-api-key": self.api_key},
            json={
                "contents": [{"role": "user", "parts": parts}],
                "generationConfig": {
                    "responseModalities": ["IMAGE"],
                    "imageConfig": {"aspectRatio": aspect},
                },
            },
            timeout=120,
        )
        if response.status_code in (402, 429):  # 402: the prepaid credit is used up
            raise RuntimeError(f"{response.status_code} quota: {response.text[:240]}")
        if response.status_code >= 400:
            raise RuntimeError(f"Gemini image failed ({response.status_code}): {response.text[:240]}")
        body = response.json()
        candidate = (body.get("candidates") or [{}])[0]
        parts = (candidate.get("content") or {}).get("parts") or []
        for part in parts:
            inline = part.get("inlineData") or part.get("inline_data") or {}
            data = inline.get("data")
            if data:
                return base64.b64decode(data)
        # Say why (a safety block, a text-only answer), so the owner knows whether rewording helps.
        reason = candidate.get("finishReason") or (body.get("promptFeedback") or {}).get("blockReason") or "no reason given"
        said = " ".join(str(part.get("text") or "") for part in parts).strip()[:160]
        raise RuntimeError(f"Gemini image model returned no picture ({reason}{': ' + said if said else ''})")

    def _pollinations(self, prompt: str, size: tuple[int, int], seed: int | None = None) -> bytes:
        width, height = (1280, 720) if size[0] > size[1] else (768, 1344)
        url = "https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt)
        last_error = "Illustration service did not return a picture"
        params = {"width": width, "height": height, "nologo": "true", "model": "flux"}
        if seed is not None:
            params["seed"] = int(seed) % 2_147_483_647  # same seed + same words = same picture
        for attempt in range(12):
            response = httpx.get(
                url,
                params=params,
                timeout=120,
                follow_redirects=True,
            )
            raw = response.content
            if _is_image(raw):
                return raw
            wait = 48
            retry_after = response.headers.get("retry-after")
            marker = raw[:240].decode(errors="replace")
            if retry_after and retry_after.isdigit():
                wait = int(retry_after) + 2
            elif "Retry after" in marker:
                digits = "".join(
                    character for character in marker.split("Retry after", 1)[1][:8] if character.isdigit()
                )
                if digits:
                    wait = int(digits) + 2
            last_error = marker
            if attempt == 11:
                break
            wait = min(max(wait, 12), 70)
            if self.on_wait is not None:
                self.on_wait(wait)
            time.sleep(wait)
        raise RuntimeError(f"The free illustration service didn't return a picture after several tries: {last_error[:160]}")


class LocalFirstImages:
    """Draws on this Mac; Gemini only when the local model can't (missing, failed, or too little memory)."""

    name = "local_first"
    real = True
    supports_references = True

    def __init__(self, local, gemini: IllustratedImages | None, settings):
        self.local = local
        self.gemini = gemini
        self.settings = settings
        self.model = f"{local.model}+{gemini.model if gemini else 'none'}"
        self.last_source = ""

    def generate(self, prompt: str, out_path: Path, size: tuple[int, int] = (1080, 1920), references=None, seed=None) -> float:
        from app.modules.image_generation.local import local_available, memory_problem

        problem = "the local picture model is not installed" if not local_available(self.settings) \
            else memory_problem(self.settings)
        if not problem or self.gemini is None:
            try:
                cost = self.local.generate(prompt, out_path, size, references=references, seed=seed)
                self.last_source = "local"
                return cost
            except RuntimeError as exc:
                if self.gemini is None:
                    raise
                problem = str(exc)
        logger.warning("Drawing with Gemini: %s", problem)
        cost = self.gemini.generate(prompt, out_path, size, references=references, seed=seed)
        self.last_source = self.gemini.last_source
        return cost


IMAGE_PROVIDERS = ("illustrated", "local_first", "local", "gemini", "openai", "placeholder")


def picture_source(channel, series=None):
    """The channel, or a stand-in with the show's own picture setting when it has one."""
    override = getattr(series, "image_provider", None) if series is not None else None
    if not override or override == getattr(channel, "image_provider", None):
        return channel
    return SimpleNamespace(id=getattr(channel, "id", None), image_provider=override)


def image_provider_for(channel, *, on_wait=None):
    settings = ai_settings()
    choice = getattr(channel, "image_provider", "placeholder") or "placeholder"
    if choice == "local_first":
        from app.modules.image_generation.local import LocalImages

        gemini = IllustratedImages(
            api_key=settings.gemini_api_key, model=settings.gemini_image_model,
            cost=image_price(settings.gemini_image_model, settings.image_cost_usd), on_wait=on_wait,
        ) if settings.gemini_api_key else None
        return LocalFirstImages(LocalImages(settings), gemini, settings)
    if choice == "local":
        from app.modules.image_generation.local import LocalImages

        return LocalImages(settings)
    if choice == "openai":
        if not settings.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is required for the openai image provider")
        return OpenAIImages(
            settings.openai_api_key,
            settings.openai_base_url,
            settings.openai_image_model,
            settings.image_cost_usd,
        )
    if choice in {"gemini", "illustrated"} or (choice == "placeholder" and settings.gemini_api_key):
        return IllustratedImages(
            api_key=settings.gemini_api_key,
            model=settings.gemini_image_model,
            cost=image_price(settings.gemini_image_model, settings.image_cost_usd),
            on_wait=on_wait,
        )
    return PlaceholderImages()
