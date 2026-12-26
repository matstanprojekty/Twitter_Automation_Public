"""Strict Subtitle Manifest v1 and its local source references."""

import re
import unicodedata
from pathlib import Path

from ..research.package import read_object, run_identity
from ..research.providers import local_parts
from ..research.validation import LOCALES, ResearchError, choice, identifier, items, record, string, unique

VERSION = 1
MAX_MANIFEST_BYTES = 512 * 1024
MAX_SCENES = 64
MAX_SCENE_MS = 3_600_000
MAX_CUES = 8192
DEFAULT_READABILITY = {
    "max_line_chars": 42, "max_lines": 2, "min_duration_ms": 1000,
    "max_duration_ms": 7000, "max_chars_per_second": 20,
}


def integer(value: object, field: str, minimum: int, maximum: int) -> None:
    if type(value) is not int or not minimum <= value <= maximum:
        raise ResearchError(f"{field}: wymagana liczba całkowita od {minimum} do {maximum}")


def narration(value: object, field: str) -> str:
    value = string(value, field, 4000)
    if any(unicodedata.category(char) == "Cc" and char not in "\r\n\t" for char in value):
        raise ResearchError(f"{field}: niedozwolony znak sterujący")
    if any(char in value for char in ("\ufeff", "\u061c", "\u200e", "\u200f")) or any(
        "\u202a" <= char <= "\u202e" or "\u2066" <= char <= "\u2069" for char in value
    ):
        raise ResearchError(f"{field}: niedozwolony znacznik tekstu")
    return " ".join(value.split())


def provenance(value: object, field: str) -> dict:
    entry = record(value, field, "source rights")
    for key in ("source", "rights"):
        string(entry[key], f"{field}.{key}", 500)
    return entry


def validate_manifest(value: object) -> dict:
    data = record(value, "subtitle_manifest", (
        "schema_version project_id title language purpose provenance timing_mode readability "
        "audio_index video_manifest scenes"
    ))
    integer(data["schema_version"], "schema_version", VERSION, VERSION)
    identifier(data["project_id"], "project_id")
    string(data["title"], "title", 200)
    choice(data["language"], "language", LOCALES)
    choice(data["purpose"], "purpose", ("demonstration", "draft", "production"))
    origin = record(data["provenance"], "provenance", "kind script_run_id")
    choice(origin["kind"], "provenance.kind", ("operator", "test_fixture", "script_package"))
    if origin["kind"] == "script_package":
        run_identity(origin["script_run_id"])
    elif origin["script_run_id"] is not None:
        raise ResearchError("provenance.script_run_id: wymagane null bez pakietu Script")
    if data["purpose"] == "production" and origin["kind"] != "script_package":
        raise ResearchError("purpose: wymagany pakiet Script dla materiału produkcyjnego")
    if origin["kind"] == "test_fixture" and data["purpose"] != "demonstration":
        raise ResearchError("purpose: dane testowe są wyłącznie demonstracyjne")
    choice(data["timing_mode"], "timing_mode", ("estimated", "manual"))
    limits = record(data["readability"], "readability", " ".join(DEFAULT_READABILITY))
    for key, low, high in (
        ("max_line_chars", 10, 120), ("max_lines", 1, 4), ("min_duration_ms", 1, 30_000),
        ("max_duration_ms", 1, 30_000), ("max_chars_per_second", 1, 100),
    ):
        integer(limits[key], f"readability.{key}", low, high)
    if limits["min_duration_ms"] > limits["max_duration_ms"]:
        raise ResearchError("readability: minimalny czas przekracza maksymalny")
    for key in ("audio_index", "video_manifest"):
        if data[key] is not None:
            local_parts(data[key], ".json", key)

    scenes = items(data["scenes"], "scenes", 1, MAX_SCENES)
    for position, scene in enumerate(scenes):
        field = f"scenes[{position}]"
        keys = "id narration audio"
        if data["timing_mode"] == "manual":
            keys += " cues"
        record(scene, field, keys)
        identifier(scene["id"], f"{field}.id")
        narration(scene["narration"], f"{field}.narration")
        audio = record(scene["audio"], f"{field}.audio", "path sha256 provenance")
        local_parts(audio["path"], ".wav", f"{field}.audio.path")
        if not re.fullmatch(r"[a-f0-9]{64}", string(audio["sha256"], f"{field}.audio.sha256", 64)):
            raise ResearchError(f"{field}.audio.sha256: wymagana suma SHA-256")
        provenance(audio["provenance"], f"{field}.audio.provenance")
        if data["timing_mode"] == "manual":
            for index, cue in enumerate(items(scene["cues"], f"{field}.cues", 1, MAX_CUES)):
                cue_field = f"{field}.cues[{index}]"
                record(cue, cue_field, "start_ms end_ms text")
                integer(cue["start_ms"], f"{cue_field}.start_ms", 0, MAX_SCENE_MS)
                integer(cue["end_ms"], f"{cue_field}.end_ms", 1, MAX_SCENE_MS)
                narration(cue["text"], f"{cue_field}.text")
    unique((scene["id"] for scene in scenes), "scenes.id")
    return data


def load_manifest(input_root: Path, name: str) -> tuple[dict, str]:
    data, digest = read_object(input_root, name, "subtitle_manifest", MAX_MANIFEST_BYTES)
    return validate_manifest(data), digest
