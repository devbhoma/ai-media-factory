from dataclasses import dataclass

from app.textutil import find_blocklist, find_kids_unsafe, text_similarity


@dataclass
class Probe:
    duration: float
    width: int
    height: int
    has_audio: bool
    mean_volume_db: float | None
    video_duration: float | None = None
    audio_duration: float | None = None


def evaluate_qc(
    probe: Probe,
    captions: str,
    narration: str,
    recent_narrations: list[str],
    texts_to_scan: list[str],
    *,
    timeline_seconds: float | None = None,
    expected_width: int = 1080,
    expected_height: int = 1920,
    min_duration: float = 20.0,
    max_duration: float = 60.0,
    extra_terms: list[str] | tuple[str, ...] = (),
    made_for_kids: bool = False,
) -> dict:
    failures: list[str] = []
    if probe.duration < min_duration or probe.duration > max_duration:
        failures.append(f"Duration must be between {int(min_duration)} and {int(max_duration)} seconds.")
    if probe.width != expected_width or probe.height != expected_height:
        failures.append(f"Resolution must be {expected_width}x{expected_height}.")
    if not probe.has_audio:
        failures.append("Audio track is missing.")
    elif probe.mean_volume_db is not None and probe.mean_volume_db < -45:
        failures.append("Audio is too quiet.")
    if not captions.strip():
        failures.append("Captions are empty.")
    if timeline_seconds is not None and (
        probe.video_duration is None
        or probe.audio_duration is None
        or abs(probe.video_duration - timeline_seconds) > 0.05
        or abs(probe.audio_duration - timeline_seconds) > 0.05
    ):
        failures.append("Video and audio must match the full narration timeline.")
    scanned = "\n".join(texts_to_scan)
    for name in find_blocklist(scanned, extra_terms):
        failures.append(f"Copyrighted or franchise term found: {name}.")
    if made_for_kids:
        for term in find_kids_unsafe(scanned):
            failures.append(f"Not suitable for a made-for-kids channel: {term}.")
    for previous in recent_narrations:
        if text_similarity(narration, previous) >= 0.72:
            failures.append("Narration is too similar to a recent script.")
            break
    return {"passed": not failures, "failures": failures}
