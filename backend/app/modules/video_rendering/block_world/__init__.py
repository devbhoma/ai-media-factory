"""Block-world videos: our own 3D world of blocks, drawn by three.js in a hidden Chrome window on this Mac.

`render` takes a plan (characters, actions, camera shots, effects, captions; see web/world.js), serves it to the page from
127.0.0.1, and gets every frame back in order, so the video never drops frames however slow the drawing is.
Nothing leaves the computer and nothing is paid for.
"""

from __future__ import annotations

import json
import queue
import secrets
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from app.modules.video_rendering.encoder import h264_args

WEB = Path(__file__).parent / "web"
CHROME = ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/usr/bin/google-chrome", "/usr/bin/chromium")
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".json": "application/json"}
QUIET_S = 60  # no new frame for this long: the drawing is stuck


class BlockWorldError(RuntimeError):
    pass


def chrome_path() -> str:
    found = next((path for path in CHROME if Path(path).is_file()), "")
    if not found:
        raise BlockWorldError("Block-world videos need Google Chrome on this computer")
    return found


def frames_of(plan: dict, stage: Path = WEB):
    """Yields (frame number, JPEG) in order, then the page's own report as (None, dict).

    `stage` is the folder of the page that draws; three.js always comes from this module's folder."""

    inbox: queue.Queue = queue.Queue(maxsize=8)
    token = secrets.token_urlsafe(12)
    body = json.dumps(plan, ensure_ascii=False).encode()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass

        def _reply(self, status: int, data: bytes = b"", kind: str = "text/plain") -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            name = self.path.removeprefix(f"/{token}/")
            if name == "plan.json":
                return self._reply(200, body, TYPES[".json"])
            folder = next((one for one in (stage, WEB) if name in {p.name for p in one.iterdir()}), None)
            if name == self.path or folder is None:
                return self._reply(404)
            return self._reply(200, (folder / name).read_bytes(), TYPES.get(Path(name).suffix, "text/plain"))

        def do_POST(self):
            name = self.path.removeprefix(f"/{token}/")
            data = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if name == self.path:
                return self._reply(404)
            if name.startswith("frame/"):
                inbox.put((int(name[6:]), data))
            elif name == "done":
                inbox.put((None, json.loads(data)))
            else:
                inbox.put((None, {"error": data.decode(errors="replace")[:1500]}))
            return self._reply(200)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        browser = subprocess.Popen(
            [chrome_path(), "--headless=new", f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
             "--disable-extensions", "--disable-sync", "--disable-background-networking", "--disable-component-update",
             "--disable-background-timer-throttling", "--disable-renderer-backgrounding", "--mute-audio", "--window-size=800,600",
             f"http://127.0.0.1:{server.server_port}/{token}/page.html"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            while True:
                try:
                    number, data = inbox.get(timeout=QUIET_S)
                except queue.Empty as exc:
                    raise BlockWorldError("The block world stopped drawing") from exc
                if number is None and "error" in data:
                    raise BlockWorldError(f"The block world failed: {data['error']}")
                yield number, data
                if number is None:
                    return
        finally:
            browser.terminate()
            try:
                browser.wait(timeout=10)
            except subprocess.TimeoutExpired:
                browser.kill()
                browser.wait()
            server.shutdown()
            server.server_close()


def stills(plan: dict, moments: list[float], *, stage: Path = WEB) -> list:
    """Pictures (PIL) of the plan at these moments, in the order asked for."""

    import io

    from PIL import Image

    last = max(0, round(plan["duration"] * plan["fps"]) - 1)
    wanted = [min(last, max(0, int(at * plan["fps"]))) for at in moments]
    drawn = {number: Image.open(io.BytesIO(data)).convert("RGB")
             for number, data in frames_of({**plan, "only": sorted(set(wanted))}, stage) if number is not None}
    return [drawn[number] for number in wanted]


def render(ffmpeg: str, plan: dict, audio: Path | None, out: Path, *, preset: str = "medium", crf: int | str = 18, stage: Path = WEB) -> dict:
    """Draws the whole plan into a video, with its sound when there is one. Returns the page's report (frames, seconds, gpu)."""

    total = round(plan["duration"] * plan["fps"])
    encoder = subprocess.Popen(
        [ffmpeg, "-y", "-loglevel", "error", "-f", "image2pipe", "-c:v", "mjpeg", "-framerate", str(plan["fps"]), "-i", "pipe:0",
         *(["-i", str(audio), "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "192k"] if audio else ["-an"]), "-vf", "scale=in_range=full:out_range=tv,format=yuv420p", *h264_args(ffmpeg, preset, crf), "-r", str(plan["fps"]),
         "-t", f"{plan['duration']:.3f}", "-movflags", "+faststart", str(out)],
        stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    report: dict = {}
    try:
        expected = 0
        for number, data in frames_of(plan, stage):
            if number is None:
                report = data
                break
            if number != expected:
                raise BlockWorldError(f"Frame {number} came instead of {expected}")
            encoder.stdin.write(data)
            expected += 1
        _, errors = encoder.communicate()
    except BaseException:
        encoder.kill()
        encoder.wait()
        raise
    if encoder.returncode or expected != total:
        raise BlockWorldError(f"Encoding failed ({expected} of {total} frames): {errors.decode(errors='replace')[-400:]}")
    return report
