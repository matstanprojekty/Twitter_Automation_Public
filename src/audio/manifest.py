"""Versioned input contract for scene narration."""

import json
import math
from dataclasses import dataclass
from pathlib import Path

from ..video.manifest import LANGUAGE_TAG, ProductionError, identifier, local_file, object_value, required_text


@dataclass(frozen=True)
class Scene:
    scene_id: str
    narration: str


@dataclass(frozen=True)
class Manifest:
    project_id: str
    title: str
    language: str
    provider: str
    voice: str
    parameters: dict
    rights: str
    scenes: tuple[Scene, ...]
    pronunciation_dictionary: str | None = None


def finite_number(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"Niedozwolona liczba JSON: {text}")
    return value


def load_manifest(input_root: Path, manifest_name: str) -> Manifest:
    path = local_file(input_root, manifest_name, ".json")
    try:
        raw = path.read_text(encoding="utf-8-sig")
        data = object_value(
            json.loads(raw, parse_float=finite_number, parse_constant=finite_number), "manifest",
        )
    except (ValueError, RecursionError) as exc:
        raise ProductionError(f"Niepoprawny manifest JSON: {exc}") from exc

    version = data.get("schema_version")
    if type(version) is not int or version != 1:
        raise ProductionError("schema_version: wymagana liczba całkowita 1")
    project_id = identifier(data, "project_id", "manifest")
    title = required_text(data, "title", "manifest")
    language = required_text(data, "language", "manifest")
    if not LANGUAGE_TAG.fullmatch(language):
        raise ProductionError("language: oczekiwano znacznika języka, np. pl lub en-US")

    tts = object_value(data.get("tts"), "tts")
    provider = identifier(tts, "provider", "tts")
    voice = identifier(tts, "voice", "tts")
    parameters = object_value(tts.get("parameters", {}), "tts.parameters")
    rights = required_text(tts, "rights", "tts")
    pronunciation_dictionary = (
        required_text(tts, "pronunciation_dictionary", "tts")
        if "pronunciation_dictionary" in tts else None
    )

    entries = data.get("scenes")
    if not isinstance(entries, list) or not entries:
        raise ProductionError("scenes: wymagana niepusta lista")
    scenes = []
    seen = set()
    for index, value in enumerate(entries):
        field = f"scenes[{index}]"
        entry = object_value(value, field)
        scene_id = identifier(entry, "id", field)
        if scene_id.casefold() in seen:
            raise ProductionError(f"{field}.id: powtórzony identyfikator {scene_id!r}")
        seen.add(scene_id.casefold())
        narration = required_text(entry, "narration", field)
        try:
            narration.encode("utf-8")
        except UnicodeError as exc:
            raise ProductionError(f"{field}.narration: niepoprawny tekst Unicode") from exc
        if "\0" in narration:
            raise ProductionError(f"{field}.narration: niedozwolony znak NUL")
        scenes.append(Scene(scene_id, narration))
    return Manifest(
        project_id, title, language, provider, voice, parameters, rights, tuple(scenes),
        pronunciation_dictionary,
    )
