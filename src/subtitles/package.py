"""Generate and validate the on-disk Subtitle Package v1."""

import json
from hashlib import sha256
from html import escape
from pathlib import Path

from ..research.package import MAX_ARTIFACT_BYTES as MAX_SOURCE_INDEX_BYTES, read_object, require_match, run_identity
from ..research.providers import local_workspace, read_local
from ..research.validation import ResearchError
from ..video.manifest import FPS
from .manifest import MAX_MANIFEST_BYTES, VERSION, load_manifest
from .sources import indexed_audio, script_reference, tracks, video_reference
from .timing import build_timeline

INDEX = "subtitle-package.json"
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
    """Recheck the direct references recorded in a verified package index."""
    input_root = workspace / "input"
    for kind in ("manifest", "audio_index", "video_manifest", "script"):
        reference = sources[kind]
        if reference is None:
            continue
        root = workspace if kind == "script" else input_root
        limit = MAX_MANIFEST_BYTES if kind == "manifest" else MAX_SOURCE_INDEX_BYTES
        data = read_local(root, reference["path"], ".json", limit, kind)
        require_match(sha256(data).hexdigest(), reference["sha256"], f"{kind}.sha256")
    for _ in tracks(input_root, sources["audio"]):
        pass


def build_package(workspace: Path, manifest_name: str, run_id: str) -> dict[str, bytes]:
    run_identity(run_id)
    identity = {"schema_version": VERSION, "run_id": run_id}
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
