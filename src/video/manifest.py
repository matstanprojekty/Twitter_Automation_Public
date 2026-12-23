"""Version 1 of the Media Production Engine input contract."""

import json
import ntpath
import re
import wave
from dataclasses import dataclass
from pathlib import Path

WIDTH = 1920
HEIGHT = 1080
FPS = 30
SAMPLE_RATE = 48_000
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
LANGUAGE_TAG = re.compile(r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*")


class ProductionError(Exception):
    """A validation, rendering or workspace error suitable for CLI output."""


@dataclass(frozen=True)
class Scene:
    scene_id: str
    image: Path
    audio: Path
    image_provenance: dict[str, str]
    audio_provenance: dict[str, str]
    frames: int


@dataclass(frozen=True)
class Manifest:
    project_id: str
    title: str
    language: str
    scenes: tuple[Scene, ...]


def local_file(root: Path, value: str, suffix: str) -> Path:
    parts = value.split("/")
    if "\\" in value or ":" in value or any(
        part in {"", ".", ".."} or ntpath.isreserved(part) for part in parts
    ):
        raise ProductionError(f"Niedozwolona ścieżka lokalna: {value!r}")

    path = root.joinpath(*parts).resolve()
    if not path.is_relative_to(root):
        raise ProductionError(f"Ścieżka poza katalogiem wejściowym: {value!r}")
    if path.suffix.lower() != suffix:
        raise ProductionError(f"Oczekiwano pliku {suffix}: {value!r}")
    if not path.is_file():
        raise ProductionError(f"Brak pliku wejściowego: {value!r}")
    return path


def object_value(value: object, field: str) -> dict:
    if not isinstance(value, dict):
        raise ProductionError(f"{field}: wymagany obiekt JSON")
    return value


def required_text(record: dict, key: str, field: str) -> str:
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ProductionError(f"{field}.{key}: wymagany niepusty tekst")
    return value


def identifier(record: dict, key: str, field: str) -> str:
    value = required_text(record, key, field)
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", value):
        raise ProductionError(f"{field}.{key}: niedozwolony identyfikator")
    return value


def asset(value: object, field: str, root: Path, suffix: str) -> tuple[Path, dict]:
    entry = object_value(value, field)
    path = local_file(root, required_text(entry, "path", field), suffix)
    provenance_field = f"{field}.provenance"
    provenance = object_value(entry.get("provenance"), provenance_field)
    return path, {
        key: required_text(provenance, key, provenance_field)
        for key in ("source", "rights")
    }


def audio_frames(path: Path) -> int:
    try:
        with wave.open(str(path), "rb") as audio:
            samples = audio.getnframes()
            rate = audio.getframerate()
            if rate <= 0:
                raise ProductionError(f"Niepoprawna częstotliwość próbkowania WAV: {path.name}")
            if not samples or audio.getnchannels() not in (1, 2):
                raise ProductionError(f"Wymagany niepusty WAV PCM mono lub stereo: {path.name}")
            audio.setpos(samples - 1)
            if len(audio.readframes(1)) != audio.getnchannels() * audio.getsampwidth():
                raise ProductionError(f"Niekompletny plik WAV: {path.name}")
    except (EOFError, wave.Error) as exc:
        raise ProductionError(f"Niepoprawny plik WAV PCM: {path.name}") from exc
    return (samples * FPS + rate - 1) // rate


def load_manifest(input_root: Path, manifest_name: str) -> Manifest:
    path = local_file(input_root, manifest_name, ".json")
    try:
        data = object_value(json.loads(path.read_text(encoding="utf-8-sig")), "manifest")
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise ProductionError(f"Niepoprawny manifest JSON: {exc}") from exc

    version = data.get("schema_version")
    if type(version) is not int or version != 1:
        raise ProductionError("schema_version: wymagana wersja 1 (liczba całkowita)")
    project_id = identifier(data, "project_id", "manifest")
    title = required_text(data, "title", "manifest")
    language = required_text(data, "language", "manifest")
    if not LANGUAGE_TAG.fullmatch(language):
        raise ProductionError("language: oczekiwano znacznika języka, np. pl lub en-US")

    video = object_value(data.get("video"), "video")
    for key, expected in (("width", WIDTH), ("height", HEIGHT), ("fps", FPS)):
        value = video.get(key)
        if type(value) is not int or value != expected:
            raise ProductionError(f"video.{key}: wymagana liczba całkowita {expected}")

    entries = data.get("scenes")
    if not isinstance(entries, list) or not entries:
        raise ProductionError("scenes: wymagana niepusta lista w kolejności montażu")
    scenes = []
    scene_ids = set()
    for index, value in enumerate(entries):
        field = f"scenes[{index}]"
        entry = object_value(value, field)
        scene_id = identifier(entry, "id", field)
        if scene_id in scene_ids:
            raise ProductionError(f"{field}.id: powtórzony identyfikator {scene_id!r}")
        scene_ids.add(scene_id)
        image, image_provenance = asset(entry.get("image"), f"{field}.image", input_root, ".png")
        audio, audio_provenance = asset(entry.get("audio"), f"{field}.audio", input_root, ".wav")
        with image.open("rb") as stream:
            if stream.read(len(PNG_SIGNATURE)) != PNG_SIGNATURE:
                raise ProductionError(f"Niepoprawna sygnatura PNG: {image.name}")
        scenes.append(
            Scene(scene_id, image, audio, image_provenance, audio_provenance, audio_frames(audio))
        )
    return Manifest(project_id, title, language, tuple(scenes))
