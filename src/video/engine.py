"""Local Media Production Engine CLI and run lifecycle."""

import argparse
import json
import sys
from pathlib import Path
from uuid import uuid4

from .manifest import FPS, HEIGHT, SAMPLE_RATE, WIDTH, ProductionError, load_manifest
from .render import output_errors, probe_film, render_film, tool_path


def write_json(path: Path, data: dict) -> None:
    with path.open("x", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=True, indent=2)
        file.write("\n")


def workspace_directory(workspace: Path, name: str) -> Path:
    directory = workspace / name
    if directory.resolve() != directory:
        raise ProductionError(f"Katalog workspace jest przekierowany: {directory}")
    directory.mkdir(exist_ok=True)
    return directory


def produce(workspace: Path, manifest_name: str) -> Path:
    workspace = workspace.resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    processing = workspace_directory(workspace, "processing")
    run_id = uuid4().hex
    work = processing / run_id
    work.mkdir()

    report = {
        "schema_version": 1,
        "run_id": run_id,
        "manifest": manifest_name,
        "status": "failed",
        "expected": {
            "container": "mp4", "video_codec": "h264", "audio_codec": "aac",
            "width": WIDTH, "height": HEIGHT, "fps": FPS,
            "sample_rate": SAMPLE_RATE, "audio_channels": 2,
        },
        "probe": None,
        "errors": [],
    }
    stage = "manifest"
    try:
        input_root = workspace_directory(workspace, "input")
        manifest = load_manifest(input_root, manifest_name)
        report["project"] = {
            "id": manifest.project_id, "title": manifest.title, "language": manifest.language,
        }
        report["scenes"] = [
            {
                "id": scene.scene_id,
                "frames": scene.frames,
                "image": {
                    "path": scene.image.relative_to(input_root).as_posix(),
                    "provenance": scene.image_provenance,
                },
                "audio": {
                    "path": scene.audio.relative_to(input_root).as_posix(),
                    "provenance": scene.audio_provenance,
                },
            }
            for scene in manifest.scenes
        ]
        frames = sum(scene.frames for scene in manifest.scenes)
        report["expected"].update(frames=frames, duration_seconds=frames / FPS)

        stage = "render"
        ffmpeg, ffprobe = tool_path("ffmpeg"), tool_path("ffprobe")
        staged_output = work / "output"
        staged_output.mkdir()
        film = staged_output / "film.mp4"
        render_film(ffmpeg, manifest, film, working_directory=work)

        stage = "probe"
        report["probe"] = probe_film(ffprobe, film)
        report["errors"] = output_errors(report["probe"], frames)
        if report["errors"]:
            raise ProductionError("; ".join(report["errors"]))

        stage = "handoff"
        output = workspace_directory(workspace, "output") / run_id
        review = workspace_directory(workspace, "review") / run_id
        if output.exists() or review.exists() or output.is_symlink() or review.is_symlink():
            raise ProductionError(f"Zajęta ścieżka przebiegu: {run_id}")
        report["status"] = "passed"
        technical_report = staged_output / "technical-report.json"
        write_json(technical_report, report)
        staged_review = work / "review"
        staged_review.mkdir()
        write_json(staged_review / "review.json", {
            "schema_version": 1,
            "run_id": run_id,
            "status": "pending_manual_review",
            "project": report["project"],
            "film": f"output/{run_id}/film.mp4",
            "technical_report": f"output/{run_id}/technical-report.json",
        })
        for artifact in (film, technical_report):
            if not artifact.is_file():
                raise ProductionError(f"Brak artefaktu do przekazania: {artifact.name}")
        # A stopped process may leave validated output awaiting handoff.
        staged_output.rename(output)
        staged_review.rename(review)
    except (ProductionError, OSError, ValueError) as exc:
        report["status"] = "failed"
        report["failed_stage"] = stage
        if not report["errors"]:
            report["errors"].append(str(exc))
        diagnostic = work / "technical-report.json"
        try:
            write_json(diagnostic, report)
        except OSError as report_error:
            raise ProductionError(f"{exc}. Zapis raportu nie powiódł się: {report_error}") from exc
        raise ProductionError(f"{exc}\nRaport: {diagnostic}") from exc
    return output / "film.mp4"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Uruchom lokalny Media Production Engine.")
    parser.add_argument("manifest", help="Ścieżka JSON względem katalogu workspace/input")
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    args = parser.parse_args(argv)
    try:
        film = produce(args.workspace, args.manifest)
    except (OSError, ProductionError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(film)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
