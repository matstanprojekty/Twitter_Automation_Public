"""Records for technical diagnostics, manual review and video assembly."""

from pathlib import Path

from ..video.engine import write_json


def write_handoff(
    index: Path, review: Path, report: dict, audio_assets: list[dict],
) -> None:
    run_id = report["run_id"]
    project = report["project"]
    write_json(index, {
        "schema_version": 1,
        "run_id": run_id,
        "project": project,
        "scenes": audio_assets,
    })
    write_json(review, {
        "schema_version": 1,
        "run_id": run_id,
        "status": "pending_manual_review",
        "project": project,
        "technical_report": f"output/{run_id}/technical-report.json",
        "video_audio_index": f"input/audio/{run_id}/video-audio.json",
        "checks": ["Odsłuchaj każdą scenę i sprawdź wymowę, treść oraz prawa do użycia."],
    })
