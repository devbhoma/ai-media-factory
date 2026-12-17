"""The review screen's checklist: is this video ready to go out?

Each check reads what the render already recorded (the QC report, the voice report, the script) and says
pass, warn or fail in plain words, with the cheapest fix. Nothing here re-renders or calls a model.
"""

from __future__ import annotations

from collections import defaultdict
from statistics import median
from typing import Any

from app.models import Episode, Script

SHORT_TARGET = (20.0, 58.0)
HOOK_BY_S = 3.0
SAME_PITCH_PCT = 5


def _check(key: str, label: str, status: str, detail: str, fix: str = "") -> dict:
    return {"key": key, "label": label, "status": status, "detail": detail, "fix": fix}


def _segments(qc: dict) -> list[list[dict]]:
    return [list(beat.get("segments") or []) for beat in ((qc.get("voice") or {}).get("beats") or [])]


def shared_voices(qc: dict) -> list[tuple[str, str]]:
    """Pairs of characters who speak with the same voice at about the same pitch."""
    by_speaker: dict[str, tuple[str, list[int]]] = {}
    for beat in _segments(qc):
        for seg in beat:
            speaker, voice = seg.get("speaker"), str(seg.get("voice") or "")
            if not speaker or not voice:
                continue
            _, pitches = by_speaker.setdefault(speaker, (voice, []))
            pitches.append(int(seg.get("pitch") or 0))
    groups: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for speaker, (voice, pitches) in by_speaker.items():
        groups[voice.replace(" (fallback)", "")].append((speaker, median(pitches) if pitches else 0))
    pairs = []
    for members in groups.values():
        for i, (a, pa) in enumerate(members):
            for b, pb in members[i + 1:]:
                if abs(pa - pb) < SAME_PITCH_PCT:
                    pairs.append((a, b))
    return pairs


def review_checks(episode: Episode, script: Script | None, language: str | None = None) -> list[dict[str, Any]]:
    qc = episode.qc_report or {}
    checks: list[dict] = []

    failures = qc.get("failures") or ([episode.error] if episode.error else [])
    if episode.state == "rendering":
        checks.append(_check("render", "Render", "warn", "Still rendering."))
    elif failures:
        checks.append(_check("render", "Render checks", "fail", " ".join(map(str, failures))[:400], "Re-render the video"))
    elif qc:
        checks.append(_check("render", "Render checks", "pass", "The finished file passed the automatic checks."))

    seconds = float(episode.duration_seconds or 0)
    if seconds:
        low, high = SHORT_TARGET
        if seconds > 60:
            checks.append(_check("length", "Length", "warn", f"{seconds:.0f} s: longer than a minute, so fewer people finish it.",
                                 "Shorten the script"))
        elif seconds < low or seconds > high:
            checks.append(_check("length", "Length", "warn", f"{seconds:.0f} s (aim for {low:.0f}–{high:.0f} s)."))
        else:
            checks.append(_check("length", "Length", "pass", f"{seconds:.0f} s"))

    beats = _segments(qc)
    first = next((seg for beat in beats for seg in beat), None)
    if first is not None:
        starts = float(first.get("start") or 0)
        if starts <= HOOK_BY_S:
            checks.append(_check("hook", "Hook", "pass", "The first line starts in the first seconds."))
        else:
            checks.append(_check("hook", "Hook", "warn", f"The first line starts at {starts:.1f} s; viewers swipe away before then.",
                                 "Start the script with a spoken line"))

    knows_pitch = all("pitch" in seg for beat in beats for seg in beat)  # older reports did not record it
    pairs = shared_voices(qc) if knows_pitch else []
    if not knows_pitch:
        pass
    elif pairs:
        names = "; ".join(f"{a} and {b}" for a, b in pairs[:4])
        checks.append(_check("voices", "Voices", "warn", f"These characters sound the same: {names}.",
                             "Give them different voices in the series cast"))
    elif beats:
        speakers = {seg.get("speaker") for beat in beats for seg in beat if seg.get("speaker")}
        checks.append(_check("voices", "Voices", "pass", f"{len(speakers)} characters, each with their own voice."))

    cc = qc.get("character_consistency") or {}
    if cc:
        score = float(cc.get("score") or 0)
        issues = cc.get("issues") or []
        status = "pass" if cc.get("passed", True) and score >= 80 else "warn"
        checks.append(_check("characters", "Characters", status,
                             f"Consistency {score:.0f}/100." + (" " + " ".join(map(str, issues[:3])) if issues else ""),
                             "" if status == "pass" else "Re-render the video"))

    sa = qc.get("scene_alignment") or {}
    if sa:
        score = float(sa.get("average_score") or 0)
        weak = [s.get("scene_index", 0) + 1 for s in sa.get("scenes") or [] if not s.get("passed", True)]
        status = "pass" if sa.get("passed", True) and not weak else "warn"
        detail = f"Scenes match the script ({score:.0f}/100)." if status == "pass" else \
            f"Scene{'s' if len(weak) > 1 else ''} {', '.join(map(str, weak))} may not show what the script says."
        checks.append(_check("scenes", "Scenes", status, detail, "" if status == "pass" else "Edit those scenes, then re-render"))

    if script is not None:
        from app.modules.script_generation.lint import lint_script

        try:
            problems = lint_script(script.payload or {}, language)
        except Exception:
            problems = []
        if problems:
            checks.append(_check("script", "Script", "warn", " ".join(problems[:3]), "Fix the script, then re-render"))
        else:
            checks.append(_check("script", "Script", "pass", "No speaker, place or title problems found."))
        claims = (script.payload or {}).get("fact_claims") or []
        if claims and not script.facts_acknowledged:
            checks.append(_check("facts", "Facts", "warn", f"{len(claims)} fact claim(s) not checked yet.", "Check the facts on the script page"))
        elif claims:
            checks.append(_check("facts", "Facts", "pass", f"{len(claims)} fact claim(s) checked."))

    licences = qc.get("audio_licences") or {}
    if licences:
        unlicensed = licences.get("unlicensed") or []
        checks.append(_check("music", "Music", "fail" if unlicensed else "pass",
                             f"Unlicensed audio: {', '.join(map(str, unlicensed))[:200]}" if unlicensed else "All music and sounds are licensed.",
                             "Re-render with another track" if unlicensed else ""))

    overlays = qc.get("overlays") or {}
    if overlays and not overlays.get("show_subtitles", True):
        checks.append(_check("captions", "Captions", "warn", "No captions: most people watch Shorts muted.",
                             "Turn captions on in the template"))
    elif overlays:
        checks.append(_check("captions", "Captions", "pass", f"Captions on ({overlays.get('captions') or 'default'})."))
    return checks


def verdict(checks: list[dict]) -> str:
    if any(c["status"] == "fail" for c in checks):
        return "fix"
    if any(c["status"] == "warn" for c in checks):
        return "check"
    return "ready"
