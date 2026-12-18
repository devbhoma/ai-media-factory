from app.modules.video_rendering.encoder import h264_args
from app.modules.video_rendering.captions import FPS, SAMPLE_RATE, BeatTiming


def scene_filter(frames: int, motion: str) -> str:
    progress = f"(1-cos(PI*on/{max(frames - 1, 1)}))/2"
    zoom = {
        "zoom_in": f"1+0.14*{progress}",
        "zoom_out": f"1.14-0.14*{progress}",
        "pan_left": "1.14",
    }.get(motion, "1")
    x = f"(iw-iw/zoom)*(1-{progress})" if motion == "pan_left" else "(iw-iw/zoom)/2"
    # All motion uses a portrait canvas. Caption overlays are applied after this filter.
    return (
        "scale=1400:2488:force_original_aspect_ratio=increase,crop=1400:2488,"
        f"zoompan=z='{zoom}':x='{x}':y='(ih-ih/zoom)/2':d={frames}:s=1080x1920:fps={FPS},"
        "setsar=1"
    )


def scene_command(
    ffmpeg: str, image: str, out: str, frames: int, motion: str, caption: str | None,
) -> list[str]:
    command = [ffmpeg, "-y", "-i", image]
    motion_filter = scene_filter(frames, motion)
    if caption:
        command.extend([
            "-i", caption,
            "-filter_complex_threads", "1",
            "-filter_complex", f"[0:v]{motion_filter}[picture];[picture][1:v]overlay[v]",
            "-map", "[v]",
        ])
    else:
        command.extend(["-vf", motion_filter])
    command.extend([
        "-frames:v", str(frames), *h264_args(ffmpeg), "-pix_fmt", "yuv420p", "-an", out,
    ])
    return command


def concat_command(ffmpeg: str, manifest: str, out: str) -> list[str]:
    return [ffmpeg, "-y", "-f", "concat", "-i", manifest, "-c:v", "copy", out]


def narration_command(ffmpeg: str, clips: list[str], timeline: list[BeatTiming], out: str) -> list[str]:
    command = [ffmpeg, "-y"]
    filters = []
    tracks = []
    for index, (clip, beat) in enumerate(zip(clips, timeline, strict=True)):
        command.extend(["-i", clip])
        samples = beat.frames * (SAMPLE_RATE // FPS)
        label = f"[voice{index}]"
        filters.append(
            f"[{index}:a]aresample={SAMPLE_RATE},aformat=sample_fmts=s16:channel_layouts=mono,"
            f"apad=whole_len={samples},atrim=end_sample={samples}{label}"
        )
        tracks.append(label)
    filters.append(f"{''.join(tracks)}concat=n={len(tracks)}:v=0:a=1[out]")
    command.extend(["-filter_complex", ";".join(filters), "-map", "[out]", "-c:a", "pcm_s16le", out])
    return command


def audio_command(
    ffmpeg: str,
    video: str,
    voice: str,
    out: str,
    bed: str | None,
    frames: int,
    sfx_tracks: list[tuple[str, int, float]] | None = None,
) -> list[str]:
    command = [ffmpeg, "-y", "-i", video, "-i", voice]
    next_idx = 2
    filters: list[str] = []
    mix_inputs: list[str] = []

    if bed:
        command.extend(["-stream_loop", "-1", "-i", bed])
        bed_idx = next_idx
        next_idx += 1
        filters.append(
            f"[1:a]asplit=2[voice][side];[{bed_idx}:a]volume=0.16[bed];"
            "[bed][side]sidechaincompress=threshold=0.025:ratio=6:attack=25:release=250[ducked]"
        )
        mix_inputs.extend(["[voice]", "[ducked]"])
    else:
        mix_inputs.append("[1:a]")

    for sfx_i, (path, delay_ms, volume) in enumerate(sfx_tracks or []):
        command.extend(["-i", path])
        idx = next_idx
        next_idx += 1
        label = f"[sfx{sfx_i}]"
        filters.append(
            f"[{idx}:a]aresample={SAMPLE_RATE},aformat=sample_fmts=s16:channel_layouts=mono,"
            f"volume={volume:.2f},adelay={max(0, int(delay_ms))}:all=1{label}"
        )
        mix_inputs.append(label)

    samples = frames * (SAMPLE_RATE // FPS)
    if len(mix_inputs) > 1:
        filters.append(f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:duration=first:normalize=0[mix]")
        tail_in = "[mix]"
    else:
        tail_in = mix_inputs[0]

    # -14 LUFS: what YouTube plays Shorts at. It turns louder videos down but never quieter ones up.
    # Peaks at -2 dB: AAC encoding overshoots the limiter by about a decibel.
    # A gentle compressor first evens out shouted lines, so loudnorm can reach the target
    # instead of stopping short to keep the loudest peak under the ceiling.
    filters.append(
        f"{tail_in}acompressor=threshold=0.125:ratio=3:attack=5:release=120:makeup=1,"
        f"loudnorm=I=-14:TP=-2:LRA=11,aresample={SAMPLE_RATE},"
        f"apad=whole_len={samples},atrim=end_sample={samples},asetpts=N/SR/TB[a]"
    )
    command.extend([
        "-filter_complex", ";".join(filters), "-map", "0:v:0", "-map", "[a]", "-c:v", "copy",
        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out,
    ])
    return command
