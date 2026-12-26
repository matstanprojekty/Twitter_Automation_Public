"""Deterministic segmentation and frame-based placement of subtitle cues."""

import re
from fractions import Fraction
from math import ceil, floor

from ..research.validation import ResearchError
from ..video.manifest import FPS
from .manifest import MAX_CUES, narration

ABBREVIATIONS = frozenset({
    "np.", "tj.", "tzn.", "itd.", "itp.", "m.in.", "dr.", "prof.",
    "e.g.", "i.e.", "etc.", "vs.", "mr.", "mrs.", "ms.", "fig.", "no.",
    "approx.", "rev.", "vol.", "v.",
})


def sentence_end(word: str) -> bool:
    word = word.rstrip("\"'”’»)]}")
    if word.endswith(("!", "?", "…", "...")):
        return True
    return (
        word.endswith(".") and word.casefold() not in ABBREVIATIONS
        and not re.fullmatch(r"(?:[A-Za-z]\.)+", word)
    )


def wrap(words: list[str], width: int) -> list[str]:
    lines = []
    current = words[0]
    for word in words[1:]:
        if len(current) + 1 + len(word) <= width:
            current += " " + word
        else:
            lines.append(current)
            current = word
    return [*lines, current]


def estimated_segments(text: str, limits: dict) -> list[list[str]]:
    width = limits["max_line_chars"]
    target_chars = limits["max_duration_ms"] * limits["max_chars_per_second"] // 1000
    target_chars = max(width, target_chars)
    segments = []
    lines = []
    length = 0
    previous_word = ""
    sentence_boundary = 0
    words = text.split()
    start = 0
    end = 0
    while end < len(words):
        word = words[end]
        extra = len(word) + bool(lines)
        new_line = not lines or len(lines[-1]) + 1 + len(word) > width
        at_capacity = length + extra > target_chars or (new_line and len(lines) == limits["max_lines"])
        if lines and at_capacity:
            # Use the last sentence boundary inside this fitting window when available.
            cut = sentence_boundary or end
            segments.append(wrap(words[start:cut], width))
            start = end = cut
            lines = []
            length = sentence_boundary = 0
            previous_word = ""
            continue
        if new_line:
            lines.append(word)
        else:
            lines[-1] += " " + word
        length += extra
        end += 1
        if sentence_end(word):
            sentence_boundary = end
        elif word in {'"', "”", "»", "'"} and sentence_end(previous_word):
            sentence_boundary = end
        previous_word = word
    segments.append(lines)
    return segments


def estimated(text: str, limits: dict, first_ms: int, last_ms: int) -> list[tuple[int, int, list[str]]]:
    segments = estimated_segments(text, limits)
    available = last_ms - first_ms
    count = len(segments)
    if available < count:
        raise ResearchError("estimated: za krótki WAV na dodatni czas każdego bloku")
    minimum = min(limits["min_duration_ms"], available // count)
    remaining = available - minimum * count
    lengths = [len(" ".join(lines)) for lines in segments]
    total = sum(lengths)
    consumed = 0
    previous = first_ms
    cues = []
    for position, (lines, length) in enumerate(zip(segments, lengths, strict=True), start=1):
        consumed += length
        slot_end = first_ms + position * minimum + remaining * consumed // total
        cues.append((previous, min(slot_end, previous + limits["max_duration_ms"]), lines))
        previous = slot_end
    return cues


def manual(scene: dict, limits: dict, offset: Fraction, duration: Fraction) -> list[tuple[int, int, list[str]]]:
    cues = []
    cursor = 0
    for candidate in scene["cues"]:
        start, end = candidate["start_ms"], candidate["end_ms"]
        if not cursor <= start < end <= duration:
            raise ResearchError("manual: niepoprawne granice, kolejność lub nakładanie bloków sceny")
        cursor = end
        lines = wrap(narration(candidate["text"], "manual.text").split(), limits["max_line_chars"])
        cues.append((ceil(offset + start), floor(offset + end), lines))
    return cues


def build_timeline(manifest: dict, audio_info) -> tuple[list[dict], list[dict], list[dict]]:
    scenes, cues, warnings = [], [], []
    frames = 0
    limits = manifest["readability"]
    for scene, (samples, rate) in zip(manifest["scenes"], audio_info, strict=True):
        scene_id = scene["id"]
        duration = Fraction(1000 * samples, rate)
        offset = Fraction(1000 * frames, FPS)
        frame_count = ceil(Fraction(samples * FPS, rate))
        first_ms, last_ms = ceil(offset), floor(offset + duration)
        scenes.append({
            "id": scene_id, "samples": samples, "sample_rate_hz": rate,
            "start_frame": frames, "frame_count": frame_count,
            "first_cue_start_ms": first_ms, "last_cue_end_ms": last_ms,
        })
        frames += frame_count
        text = narration(scene["narration"], "narration")
        if manifest["timing_mode"] == "manual":
            scene_cues = manual(scene, limits, offset, duration)
        else:
            scene_cues = estimated(text, limits, first_ms, last_ms)
        if len(cues) + len(scene_cues) > MAX_CUES:
            raise ResearchError("cues: przekroczony limit bloków przebiegu")
        if " ".join(line for _, _, lines in scene_cues for line in lines) != text:
            raise ResearchError("cues: tekst bloków różni się od narracji")
        cursor = max(first_ms, cues[-1]["end_ms"] if cues else 0)
        for start, end, lines in scene_cues:
            if not cursor <= start < end <= last_ms:
                raise ResearchError("cues: niedozwolona kolejność lub granica po zaokrągleniu do milisekund")
            cursor = end
            length = len(" ".join(lines))
            milliseconds = end - start
            number = len(cues) + 1
            cues.append({
                "number": number, "scene_id": scene_id, "start_ms": start, "end_ms": end,
                "lines": lines, "characters": length,
                "estimated_cps_x100": (100_000 * length + milliseconds - 1) // milliseconds,
            })
            for applies, code in (
                (any(len(line) > limits["max_line_chars"] for line in lines), "line_too_long"),
                (len(lines) > limits["max_lines"], "too_many_lines"),
                (milliseconds < limits["min_duration_ms"], "duration_too_short"),
                (milliseconds > limits["max_duration_ms"], "duration_too_long"),
                (length * 1000 > milliseconds * limits["max_chars_per_second"], "reading_speed_too_high"),
            ):
                if applies:
                    warnings.append({"code": code, "scene_id": scene_id, "cue": number})
    return scenes, cues, warnings
