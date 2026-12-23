"""Command-line entry point and local graphic handoff."""

import argparse
import json
import sys
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from ..video.engine import workspace_directory
from ..video.manifest import ProductionError
from .manifest import load_manifest
from .theme import THEMES


def produce(workspace: Path, manifest_path: Path) -> Path:
    manifest = load_manifest(manifest_path)
    try:
        from .render import render
    except ModuleNotFoundError as exc:
        if exc.name != "PIL":
            raise
        raise ProductionError("Renderer wymaga Pillow. Zobacz docs/GRAPHIC_PRODUCTION_ENGINE.md.") from exc

    workspace = workspace.resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    input_root = workspace_directory(workspace, "input")
    graphics = workspace_directory(input_root, "graphics")
    run_id = uuid4().hex
    output = graphics / run_id
    theme = THEMES[manifest["theme"]]
    images = []
    files = []
    for board in manifest["boards"]:
        filename = f"{board['id']}.png"
        with BytesIO() as stream:
            try:
                render(board, theme, stream)
            except OSError as exc:
                raise ProductionError(f"Nie udało się wyrenderować {filename}: {exc}") from exc
            files.append((filename, stream.getvalue()))
        images.append({
            "id": board["id"],
            "title": board["title"],
            "image": {
                "path": f"graphics/{run_id}/{filename}",
                "provenance": {
                    "source": "Opracowanie własne na podstawie: "
                    + ", ".join(source["url"] for source in board["sources"]),
                    "rights": "Opracowanie autorskie; do akceptacji przez właściciela projektu.",
                },
            },
            "sources": board["sources"],
        })

    index = output / "video-images.json"
    payload = {"schema_version": 1, "run_id": run_id, "images": images}
    if "language" in manifest:
        payload["language"] = manifest["language"]
    index_json = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    files.append((index.name, index_json.encode("utf-8")))

    try:
        output.mkdir()
    except FileExistsError as exc:
        raise ProductionError(f"Zajęta ścieżka przebiegu: {run_id}") from exc
    created = []
    try:
        for filename, png in files:
            path = output / filename
            with path.open("xb") as stream:
                created.append(path)
                stream.write(png)
    except BaseException:
        for path in created:
            path.unlink()
        output.rmdir()
        raise
    return index


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Wygeneruj lokalne plansze edukacyjne PNG.")
    parser.add_argument("manifest", type=Path, help="Ścieżka lokalnego manifestu grafik JSON")
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    args = parser.parse_args(argv)
    try:
        index = produce(args.workspace, args.manifest)
    except (OSError, ProductionError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(index)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
