"""Generate and validate the on-disk Subtitle Package v1."""

import json
import re
from collections.abc import Callable
from hashlib import sha256
from html import escape
from pathlib import Path

from ..research.package import (
    MAX_ARTIFACT_BYTES as MAX_SOURCE_INDEX_BYTES, read_object, require_identity, require_match, run_identity,
)
from ..research.providers import local_workspace, read_local
from ..research.validation import ResearchError, record
from ..script import package as script_package
from ..video.manifest import FPS
from .manifest import MAX_MANIFEST_BYTES, VERSION, load_manifest
from .sources import indexed_audio, script_reference, track_measurements, tracks, video_reference
from .timing import build_timeline

INDEX = "subtitle-package.json"
ARTIFACTS = ("subtitles.srt", "subtitles.vtt", "subtitle-index.json", "technical-report.json", "review.json")
REVIEW_STATUS = "pending_manual_review"
MAX_ARTIFACT_BYTES = 8 * 1024 * 1024
SRT_ESCAPES = str.maketrans({"{": "&#123;", "}": "&#125;", "\\": "&#92;"})


def timestamp(milliseconds: int, separator: str) -> str:
    seconds, ms = divmod(milliseconds, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}{separator}{ms:03}"


def render_subtitles(cues: list[dict], *, vtt: bool) -> bytes:
    separator = "." if vtt else ","
    blocks = ["WEBVTT"] if vtt else []
    for cue in cues:
        start = timestamp(cue["start_ms"], separator)
        end = timestamp(cue["end_ms"], separator)
        lines = [escape(line, quote=False) for line in cue["lines"]]
        if not vtt:
            # Some SRT readers also understand ASS override tags and escapes.
            lines = [line.translate(SRT_ESCAPES) for line in lines]
        blocks.append("\n".join([str(cue["number"]), f"{start} --> {end}", *lines]))
    return ("\n\n".join(blocks) + "\n\n").encode("utf-8")


def json_bytes(data: dict) -> bytes:
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def verify_source_digests(workspace: Path, sources: dict) -> None:
    """Recheck direct input bytes and the live Script dependency before use."""
    input_root = workspace / "input"
    for kind in ("manifest", "audio_index", "video_manifest"):
        reference = sources[kind]
        if reference is None:
            continue
        limit = MAX_MANIFEST_BYTES if kind == "manifest" else MAX_SOURCE_INDEX_BYTES
        data = read_local(input_root, reference["path"], ".json", limit, kind)
        require_match(sha256(data).hexdigest(), reference["sha256"], f"{kind}.sha256")
    for _ in tracks(input_root, sources["audio"]):
        pass
    script = sources["script"]
    if script is not None:
        script_package.validate_package(workspace, script["run_id"])
        data = read_local(workspace, script["path"], ".json", MAX_SOURCE_INDEX_BYTES, "script")
        require_match(sha256(data).hexdigest(), script["sha256"], "script.sha256")


def build_package(workspace: Path, manifest_name: str, run_id: str) -> dict[str, bytes]:
    run_identity(run_id)
    input_root = workspace / "input"
    manifest, digest = load_manifest(input_root, manifest_name)
    script = script_reference(workspace, manifest)
    audio_index = indexed_audio(input_root, manifest)
    audio = [{"id": scene["id"], **scene["audio"]} for scene in manifest["scenes"]]
    scenes, cues, warnings = build_timeline(manifest, tracks(input_root, audio))
    video_manifest = video_reference(input_root, manifest, scenes)
    sources = {
        "manifest": {"path": manifest_name, "sha256": digest},
        "audio_index": audio_index, "video_manifest": video_manifest, "script": script, "audio": audio,
    }
    if video_manifest is not None:
        # Media opens the WAVs independently and compares frame counts, not sample bytes.
        verify_source_digests(workspace, sources)
    return package_files(run_id, manifest, sources, scenes, cues, warnings)


def package_files(run_id: str, manifest: dict, sources: dict, scenes: list[dict],
                  cues: list[dict], warnings: list[dict]) -> dict[str, bytes]:
    identity = {"schema_version": VERSION, "run_id": run_id}
    video_manifest, script = sources["video_manifest"], sources["script"]
    last_scene = scenes[-1]
    limitations = ["speech_not_verified", "rendered_film_not_checked"]
    if video_manifest is None:
        limitations.append("target_video_timeline_unconfirmed")
    if manifest["timing_mode"] == "estimated":
        limitations.append("estimated_cue_timing")
    if manifest["purpose"] == "demonstration":
        limitations.append("demonstration_only")
    if manifest["provenance"]["kind"] == "test_fixture":
        limitations.append("synthetic_fixture")
    handoff = script["handoff_status"] if script else "blocked_pending_subtitle_review"
    state = {
        "purpose": manifest["purpose"], "timing_mode": manifest["timing_mode"],
        "review_status": REVIEW_STATUS, "handoff_status": handoff,
    }
    files = {
        "subtitles.srt": render_subtitles(cues, vtt=False),
        "subtitles.vtt": render_subtitles(cues, vtt=True),
        "subtitle-index.json": json_bytes({**identity, "timing_mode": manifest["timing_mode"], "cues": cues}),
        "technical-report.json": json_bytes({
            **identity, **state, "status": "passed", "fps": FPS,
            "timeline_status": "matched_video_manifest" if video_manifest else "calculated_from_audio",
            "total_frames": last_scene["start_frame"] + last_scene["frame_count"],
            "scenes": scenes, "cue_count": len(cues), "readability": manifest["readability"],
            "warnings": warnings, "limitations": limitations,
            "speech_match_status": "unverified",
        }),
        "review.json": json_bytes({
            **identity, **state, "status": REVIEW_STATUS, "package": INDEX,
            "checks": ["speech_and_text", "cue_timing", "reading_speed", "line_breaks", "target_cut", "usage_rights"],
        }),
    }
    files[INDEX] = json_bytes({
        **identity, **state,
        **{key: manifest[key] for key in ("project_id", "title", "language", "provenance")},
        "technical_status": "passed",
        "sources": sources,
        "artifacts": {name: sha256(content).hexdigest() for name, content in files.items()},
    })
    if any(len(content) > MAX_ARTIFACT_BYTES for content in files.values()):
        raise ResearchError("subtitle_package: przekroczony limit wielkości artefaktu")
    return files


def verify_artifact_digests(index: dict, artifacts: dict[str, bytes], run_id: str) -> None:
    """Check local artifact integrity even before the source WAVs can be read."""
    require_identity(index, {"schema_version": VERSION, "run_id": run_id}, INDEX)
    require_match(index.get("artifacts"), {
        name: sha256(artifacts[name]).hexdigest() for name in ARTIFACTS
    }, "subtitle_package.artifacts")


def local_timeline(run_id: str, manifest: dict, manifest_reference: dict, index: dict,
                   artifacts: dict[str, bytes], read_wav: Callable[[str, int, str], bytes]) -> dict:
    """Rebuild the local evidence from the Subtitle Manifest and hash-checked PCM.

    External digests are treated as recorded claims. The caller must separately
    verify them and their source contracts before reporting full package validity.
    """
    sources = {"manifest": manifest_reference}
    recorded = record(index.get("sources"), "sources", "manifest audio_index video_manifest script audio")
    script_id = manifest["provenance"]["script_run_id"]
    script_path = f"output/script/{script_id}/{script_package.INDEX}" if script_id else None
    for kind, path in (("audio_index", manifest["audio_index"]), ("video_manifest", manifest["video_manifest"]),
                       ("script", script_path)):
        if path is None:
            sources[kind] = None
            continue
        reference = recorded[kind]
        digest = reference.get("sha256") if isinstance(reference, dict) else None
        if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise ResearchError(f"{kind}.sha256: invalid recorded digest")
        if kind == "script":
            sources[kind] = {
                "run_id": script_id, "path": path, "sha256": digest,
                "review_status": script_package.REVIEW_STATUS, "handoff_status": script_package.HANDOFF_STATUS,
            }
        else:
            sources[kind] = {"path": path, "sha256": digest}
    sources["audio"] = [{"id": scene["id"], **scene["audio"]} for scene in manifest["scenes"]]
    require_match(recorded, sources, "subtitle_package.sources")
    scenes, cues, warnings = build_timeline(manifest, track_measurements(sources["audio"], read_wav))
    expected = package_files(run_id, manifest, sources, scenes, cues, warnings)
    for name, content in expected.items():
        if artifacts[name] != content:
            raise ResearchError(f"{name}: inconsistent subtitle artifact")
    report = json.loads(expected["technical-report.json"])
    return {key: report[key] for key in ("fps", "total_frames", "scenes", "warnings")}


def validate_directory(workspace: Path, directory: Path, run_id: str, *, planned: dict | None = None) -> dict:
    directory = local_workspace(directory)
    index, _ = read_object(directory, INDEX, INDEX, MAX_ARTIFACT_BYTES)
    sources = index.get("sources")
    reference = sources.get("manifest") if isinstance(sources, dict) else None
    name = reference.get("path") if isinstance(reference, dict) else None
    if not isinstance(name, str):
        raise ResearchError("subtitle_package.sources.manifest: wymagana ścieżka lokalna")
    expected = build_package(workspace, name, run_id)
    if planned is not None and expected != planned:
        raise ResearchError("subtitle_package: źródła zmieniły się podczas przygotowania pakietu")
    for filename, expected_bytes in expected.items():
        actual = read_local(directory, filename, Path(filename).suffix, MAX_ARTIFACT_BYTES, filename)
        if actual != expected_bytes:
            raise ResearchError(f"{filename}: zmodyfikowany lub niespójny artefakt")
    return json.loads(expected[INDEX])


def validate_package(workspace: Path, run_id: str) -> dict:
    """Recheck the stored bytes against the current sources and Subtitle Package v1."""
    run_identity(run_id)
    try:
        workspace = local_workspace(workspace)
        package = validate_directory(workspace, workspace / "output" / "subtitles" / run_id, run_id)
        verify_source_digests(workspace, package["sources"])
        return package
    except OSError:
        raise ResearchError("subtitle_package: nie można bezpiecznie odczytać artefaktów") from None
