"""Strict input contract for manually authored scripts."""

import re
from pathlib import Path

from ..research.package import read_object, run_identity
from ..research.validation import (
    LOCALES, ResearchError, choice, identifier, items, record, string, strings, unique,
)

VERSION = 1
MAX_MANIFEST_BYTES = 256 * 1024


def version(value: object, field: str) -> None:
    if type(value) is not int or value != VERSION:
        raise ResearchError(f"{field}: nieobsługiwana wersja")


def duration(value: object, field: str) -> None:
    if type(value) is not int or not 1 <= value <= 3600:
        raise ResearchError(f"{field}: wymagany czas od 1 do 3600 sekund")


def estimated_narration_total(scenes: list[dict]) -> int:
    return sum(scene["estimated_narration_seconds"] for scene in scenes)


def validate_manifest(value: object) -> dict:
    manifest = record(value, "script_manifest", (
        "schema_version purpose research title audience educational_goals difficulty language "
        "target_format estimated_duration_seconds style_requirements scenes"
    ))
    version(manifest["schema_version"], "script_manifest.schema_version")
    choice(manifest["purpose"], "purpose", ("production", "demonstration"))
    research = record(manifest["research"], "research", "run_id bundle_sha256")
    run_identity(research["run_id"])
    if not re.fullmatch(r"[a-f0-9]{64}", string(research["bundle_sha256"], "research.bundle_sha256", 64)):
        raise ResearchError("research.bundle_sha256: wymagana suma SHA-256")
    string(manifest["title"], "title", 200)
    string(manifest["audience"], "audience", 1000)
    strings(manifest["educational_goals"], "educational_goals", 1, 16, 500)
    choice(manifest["difficulty"], "difficulty", ("beginner", "intermediate", "advanced"))
    choice(manifest["language"], "language", LOCALES)
    string(manifest["target_format"], "target_format", 100)
    duration(manifest["estimated_duration_seconds"], "estimated_duration_seconds")
    strings(manifest["style_requirements"], "style_requirements", 1, 16, 500)

    scenes = items(manifest["scenes"], "scenes", 1, 64)
    for position, scene in enumerate(scenes, start=1):
        validate_scene(scene, position, manifest["language"])
    unique((scene["id"] for scene in scenes), "scenes.id")
    if not any(scene["kind"] == "factual" for scene in scenes):
        raise ResearchError("scenes: wymagana co najmniej jedna scena faktograficzna")
    if estimated_narration_total(scenes) > manifest["estimated_duration_seconds"]:
        raise ResearchError("estimated_duration_seconds: suma szacowanych czasów narracji przekracza czas materiału")
    return manifest


def validate_scene(value: object, position: int, language: str) -> None:
    field = f"scenes[{position - 1}]"
    keys = "id order title kind narration claim_ids visual_instructions estimated_narration_seconds language"
    if isinstance(value, dict) and "subtitle_notes" in value:
        keys += " subtitle_notes"
    scene = record(value, field, keys)
    identifier(scene["id"], f"{field}.id")
    if type(scene["order"]) is not int or scene["order"] != position:
        raise ResearchError(f"{field}.order: wymagany kolejny numer sceny")
    string(scene["title"], f"{field}.title", 200)
    choice(scene["kind"], f"{field}.kind", ("factual", "organizational"))
    string(scene["narration"], f"{field}.narration", 4000)
    factual = scene["kind"] == "factual"
    claims = items(scene["claim_ids"], f"{field}.claim_ids", int(factual), 32 if factual else 0)
    for claim_id in claims:
        identifier(claim_id, f"{field}.claim_ids")
    unique(claims, f"{field}.claim_ids")
    strings(scene["visual_instructions"], f"{field}.visual_instructions", 1, 16, 500)
    duration(scene["estimated_narration_seconds"], f"{field}.estimated_narration_seconds")
    if scene["language"] != language:
        raise ResearchError(f"{field}.language: wymagany język manifestu")
    if "subtitle_notes" in scene:
        string(scene["subtitle_notes"], f"{field}.subtitle_notes", 1000)


def load_manifest(input_root: Path, name: str) -> dict:
    document, _ = read_object(input_root, name, "script_manifest", MAX_MANIFEST_BYTES)
    return validate_manifest(document)
