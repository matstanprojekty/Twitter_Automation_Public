"""Assemble the NAS vs. SAN demonstration using the existing video engine."""

import argparse
import json
import sys
from pathlib import Path
from uuid import uuid4

from ..video.engine import produce as render_video, workspace_directory, write_json
from ..video.manifest import FPS, HEIGHT, WIDTH, ProductionError, identifier, local_file, object_value, required_text

SCENE_IDS = ("nas-architecture", "san-architecture", "nas-vs-san")


def read_index(root: Path, name: str, collection: str) -> tuple[dict, dict]:
    path = local_file(root, name, ".json")
    data = object_value(json.loads(path.read_text(encoding="utf-8-sig")), name)
    if type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        raise ProductionError(f"{name}: wymagana wersja indeksu 1")
    entries = data.get(collection)
    if not isinstance(entries, list):
        raise ProductionError(f"{name}: wymagana lista {collection}")
    assets = {}
    for entry in entries:
        entry = object_value(entry, name)
        scene_id = identifier(entry, "id", name)
        if scene_id in assets:
            raise ProductionError(f"{name}: powtórzona scena {scene_id}")
        assets[scene_id] = entry
    if assets.keys() != set(SCENE_IDS):
        raise ProductionError(f"{name}: indeks musi zawierać trzy sceny NAS vs. SAN")
    return data, assets


def produce(workspace: Path, images_name: str, audio_name: str) -> Path:
    root = workspace_directory(workspace.resolve(), "input")
    graphics_index, images = read_index(root, images_name, "images")
    audio_index, audio = read_index(root, audio_name, "scenes")
    project = object_value(audio_index.get("project"), "project")
    if project.get("id") != "nas-san":
        raise ProductionError("Indeks audio musi pochodzić z projektu nas-san")
    language = required_text(project, "language", "project")
    # The original NAS vs. SAN graphic index predates language metadata.
    graphic_language = required_text({"language": "pl", **graphics_index}, "language", "images")
    aliases = {"pl": "pl-pl"}
    audio_locale, graphic_locale = language.lower(), graphic_language.lower()
    if aliases.get(audio_locale, audio_locale) != aliases.get(graphic_locale, graphic_locale):
        raise ProductionError(f"Niezgodny język plansz ({graphic_language}) i narracji ({language})")
    directory = workspace_directory(root, "nas-san-demo") / uuid4().hex
    directory.mkdir()
    manifest = directory / "video.json"
    write_json(manifest, {
        "schema_version": 1,
        "project_id": project["id"],
        "title": project.get("title"),
        "language": language,
        "video": {"width": WIDTH, "height": HEIGHT, "fps": FPS},
        "scenes": [
            {"id": scene, "image": images[scene].get("image"), "audio": audio[scene].get("audio")}
            for scene in SCENE_IDS
        ],
    })
    return render_video(workspace, manifest.relative_to(root).as_posix())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Wyrenderuj film demonstracyjny NAS vs. SAN.")
    parser.add_argument("images", help="Indeks video-images.json względem workspace/input")
    parser.add_argument("audio", help="Indeks video-audio.json względem workspace/input")
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    args = parser.parse_args(argv)
    try:
        film = produce(args.workspace, args.images, args.audio)
    except (ProductionError, OSError, ValueError, RecursionError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(film)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
