"""Reproduce the two NAS vs. SAN subtitle examples with synthetic silent WAVs."""

import argparse
import sys
import wave
from pathlib import Path
from uuid import uuid4

from ..research.providers import ensure_directory, local_workspace
from ..research.report import write_json
from ..research.validation import ResearchError
from .engine import produce
from .manifest import load_manifest

TEMPLATES = Path(__file__).resolve().parents[2] / "templates" / "subtitles"
SAMPLE_RATE = 16_000
SAMPLES = 96_321


def run_demo(workspace: Path, variant: str) -> Path:
    if variant not in ("pl", "en"):
        raise ResearchError("demo: wymagany wariant pl lub en")
    try:
        workspace = local_workspace(workspace, create=True)
        input_root = ensure_directory(workspace / "input", "input")
        demo_root = ensure_directory(input_root / "nas-san-subtitle-demo", "demo")
        directory = demo_root / uuid4().hex
        directory.mkdir()
        name = f"nas-san-{variant}.json"
        manifest, _ = load_manifest(TEMPLATES, name)
        if manifest["purpose"] != "demonstration" or manifest["provenance"]["kind"] != "test_fixture":
            raise ResearchError("demo: wymagany jawnie oznaczony manifest testowy")
        for scene in manifest["scenes"]:
            filename = f"scene-{scene['id']}.wav"
            path = directory / filename
            with path.open("xb") as stream, wave.open(stream, "wb") as track:
                track.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
                track.writeframes(bytes(SAMPLES * 2))
            scene["audio"]["path"] = path.relative_to(input_root).as_posix()
        index_path = directory / "video-audio.json"
        write_json(index_path, {
            "schema_version": 1,
            "run_id": directory.name,
            "project": {
                "id": manifest["project_id"], "title": manifest["title"], "language": manifest["language"],
            },
            "scenes": [
                {"id": scene["id"], "audio": {key: scene["audio"][key] for key in ("path", "provenance")}}
                for scene in manifest["scenes"]
            ],
        })
        manifest["audio_index"] = index_path.relative_to(input_root).as_posix()
        path = directory / name
        write_json(path, manifest)
        return produce(workspace, path.relative_to(input_root).as_posix())
    except OSError:
        raise ResearchError("demo: nie można bezpiecznie przygotować danych") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Uruchom pokaz napisów NAS vs. SAN na syntetycznych danych.")
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    parser.add_argument("variant", choices=("pl", "en", "both"), default="both", nargs="?")
    args = parser.parse_args(argv)
    try:
        for variant in ("pl", "en") if args.variant == "both" else (args.variant,):
            print(run_demo(args.workspace, variant), flush=True)
    except ResearchError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
