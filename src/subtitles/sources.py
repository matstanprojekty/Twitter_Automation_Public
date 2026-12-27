"""Verify local inputs and derive sample and frame counts from the same WAV bytes."""

import io
import stat
import wave
from hashlib import sha256
from pathlib import Path
from struct import unpack_from

from ..research.package import read_object, require_match, run_identity
from ..research.providers import local_directory, local_parts, plain_stat, read_local
from ..research.validation import ResearchError, items, record
from ..script.package import INDEX as SCRIPT_INDEX, validate_package as validate_script
from ..video.manifest import ProductionError, load_manifest as load_video_manifest
from .manifest import MAX_SCENES, MAX_SCENE_MS, integer, narration, provenance

MAX_WAV_BYTES = 64 * 1024 * 1024
TOTAL_WAV_BYTES = 512 * 1024 * 1024
PCM_FORMAT = 0x0001
EXTENSIBLE_FORMAT = 0xFFFE
PCM_SUBFORMAT = bytes.fromhex("01000000 0000 1000 8000 00aa00389b71")


def audio_locale(value: object) -> object:
    if isinstance(value, str):
        lowered = value.lower()
        return "pl-pl" if lowered == "pl" else lowered
    return value


def indexed_audio(input_root: Path, manifest: dict) -> dict | None:
    name = manifest["audio_index"]
    if name is None:
        return None
    index, digest = read_object(input_root, name, "audio_index")
    keys = "schema_version scenes"
    if "run_id" in index:
        keys += " run_id"
        run_identity(index["run_id"])
    if "project" in index:
        keys += " project"
        project = record(index["project"], "audio_index.project", "id title language")
        require_match(project["id"], manifest["project_id"], "audio_index.project.id")
        require_match(audio_locale(project["language"]), manifest["language"].lower(), "audio_index.project.language")
        # Audio and subtitle working titles may differ.
        if not isinstance(project["title"], str) or not project["title"].strip():
            raise ResearchError("audio_index.project.title: wymagany tytuł")
    record(index, "audio_index", keys)
    integer(index["schema_version"], "audio_index.schema_version", 1, 1)
    entries = items(index["scenes"], "audio_index.scenes", 1, MAX_SCENES)
    require_match(len(entries), len(manifest["scenes"]), "audio_index.scenes")
    for position, (entry, scene) in enumerate(zip(entries, manifest["scenes"], strict=True)):
        field = f"audio_index.scenes[{position}]"
        record(entry, field, "id audio")
        require_match(entry["id"], scene["id"], f"{field}.id")
        indexed = entry["audio"]
        keys = "path"
        if isinstance(indexed, dict):
            keys += "".join(f" {key}" for key in ("provenance", "sha256") if key in indexed)
        record(indexed, f"{field}.audio", keys)
        expected = {key: scene["audio"][key] for key in indexed}
        require_match(indexed, expected, f"{field}.audio")
    return {"path": name, "sha256": digest}


def local_image(input_root: Path, reference: object, field: str) -> Path:
    parts = local_parts(reference, ".png", field)
    directory = input_root
    for part in parts[:-1]:
        directory /= part
        local_directory(directory, field)
    path = directory / parts[-1]
    info = plain_stat(path, field)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ResearchError(f"{field}: wymagany zwykły plik lokalny z jednym dowiązaniem")
    return path


def video_reference(input_root: Path, manifest: dict, timeline: list[dict]) -> dict | None:
    name = manifest["video_manifest"]
    if name is None:
        return None
    video, digest = read_object(input_root, name, "video_manifest")
    record(video, "video_manifest", "schema_version project_id title language video scenes")
    record(video["video"], "video_manifest.video", "width height fps")
    entries = items(video["scenes"], "video_manifest.scenes", 1, MAX_SCENES)
    require_match(len(entries), len(manifest["scenes"]), "video_manifest.scenes")
    image_paths = []
    for position, (entry, scene) in enumerate(zip(entries, manifest["scenes"], strict=True)):
        field = f"video_manifest.scenes[{position}]"
        record(entry, field, "id image audio")
        image = record(entry["image"], f"{field}.image", "path provenance")
        require_match(entry["audio"], {key: scene["audio"][key] for key in ("path", "provenance")}, f"{field}.audio")
        provenance(image["provenance"], f"{field}.image.provenance")
        try:
            image_paths.append(local_image(input_root, image["path"], f"{field}.image.path"))
        except OSError:
            raise ResearchError(f"{field}.image.path: nie można bezpiecznie odczytać pliku") from None

    # Media checks the preflighted input on disk. Pin the bytes across both readers.
    try:
        media = load_video_manifest(input_root, name)
    except (ProductionError, OSError, ValueError):
        raise ResearchError("video_manifest: manifest odrzucony przez Media Production Engine") from None
    _, current = read_object(input_root, name, "video_manifest")
    require_match(current, digest, "video_manifest.sha256")

    require_match(media.title, video["title"], "video_manifest.title")
    require_match(media.project_id, manifest["project_id"], "video_manifest.project_id")
    require_match(audio_locale(media.language), manifest["language"].lower(), "video_manifest.language")
    require_match(len(media.scenes), len(timeline), "video_manifest.scenes")
    for position, (entry, image_path, media_scene, scene, timing) in enumerate(
        zip(entries, image_paths, media.scenes, manifest["scenes"], timeline, strict=True)
    ):
        field = f"video_manifest.scenes[{position}]"
        require_match(media_scene.scene_id, scene["id"], f"{field}.id")
        if media_scene.image != image_path:
            raise ResearchError(f"{field}.image.path: niespójna ścieżka")
        require_match(media_scene.image_provenance, entry["image"]["provenance"], f"{field}.image.provenance")
        if media_scene.audio != input_root / scene["audio"]["path"]:
            raise ResearchError(f"{field}.audio.path: niespójna ścieżka")
        require_match(media_scene.audio_provenance, scene["audio"]["provenance"], f"{field}.audio.provenance")
        require_match(media_scene.frames, timing["frame_count"], f"{field}.frames")
    return {"path": name, "sha256": digest}


def script_reference(workspace: Path, manifest: dict) -> dict | None:
    run_id = manifest["provenance"]["script_run_id"]
    if run_id is None:
        return None
    name = f"output/script/{run_id}/{SCRIPT_INDEX}"
    _, digest = read_object(workspace, name, "script_index")
    package = validate_script(workspace, run_id)
    _, current = read_object(workspace, name, "script_index")
    require_match(current, digest, "script_index.sha256")
    script = package["manifest"]
    require_match(package["research_provenance"]["project_id"], manifest["project_id"], "script.project_id")
    for key in ("language", "title"):
        require_match(script[key], manifest[key], f"script.{key}")
    expected_purpose = "production" if manifest["purpose"] == "draft" else manifest["purpose"]
    require_match(script["purpose"], expected_purpose, "script.purpose")
    require_match(
        [(scene["id"], narration(scene["narration"], "script.narration")) for scene in script["scenes"]],
        [(scene["id"], narration(scene["narration"], "narration")) for scene in manifest["scenes"]],
        "script.scenes",
    )
    return {
        "run_id": run_id, "path": name, "sha256": digest,
        "review_status": package["review_status"], "handoff_status": package["handoff_status"],
    }


def pcm_alignment(data: bytes, start: int, size: int) -> int:
    format_tag, channels, rate, byte_rate, alignment, bits = unpack_from("<HHIIHH", data, start)
    if bits not in (8, 16, 24, 32) or alignment != channels * (bits // 8) or byte_rate != rate * alignment:
        raise wave.Error("Invalid PCM frame layout")
    if format_tag == PCM_FORMAT:
        return alignment
    if format_tag != EXTENSIBLE_FORMAT or size < 40:
        raise wave.Error("Unsupported PCM format or truncated extension")
    extension_size, valid_bits = unpack_from("<HH", data, start + 16)
    if extension_size < 22 or size != 18 + extension_size:
        raise wave.Error("Invalid extensible PCM size")
    if not 1 <= valid_bits <= bits or data[start + 24:start + 40] != PCM_SUBFORMAT:
        raise wave.Error("Invalid extensible PCM bit depth or subtype")
    return alignment


def pcm_chunks(data: bytes) -> tuple[int, int]:
    if len(data) < 12 or int.from_bytes(data[4:8], "little") + 8 != len(data):
        raise wave.Error("RIFF size")
    offset = 12
    sizes = {}
    for _ in range(4096):
        if len(data) - offset < 8:
            break
        kind, size = unpack_from("<4sI", data, offset)
        start = offset + 8
        end = start + size
        if end > len(data):
            raise wave.Error("Truncated RIFF chunk")
        # The standard library's WAV writer may omit padding on the final chunk.
        offset = min(end + (size % 2), len(data))
        if kind == b"fmt ":
            if kind in sizes or size < 16:
                raise wave.Error("Invalid PCM format chunk")
            sizes[kind] = pcm_alignment(data, start, size)
        elif kind == b"data":
            if kind in sizes:
                raise wave.Error("Duplicate PCM data chunk")
            sizes[kind] = size
    if offset != len(data) or not sizes.get(b"fmt ") or not sizes.get(b"data"):
        raise wave.Error("Incomplete or oversized RIFF chunk table")
    return sizes[b"fmt "], sizes[b"data"]


def wav_metadata(data: bytes, field: str) -> tuple[int, int]:
    try:
        alignment, data_size = pcm_chunks(data)
        with wave.open(io.BytesIO(data), "rb") as audio:
            samples = audio.getnframes()
            rate = audio.getframerate()
            channels = audio.getnchannels()
            width = audio.getsampwidth()
            if (
                not samples or not 1 <= rate <= 384_000 or channels not in (1, 2)
                or alignment != channels * width or data_size != samples * alignment
            ):
                raise wave.Error("PCM parameters")
            audio.setpos(samples - 1)
            if len(audio.readframes(1)) != channels * width:
                raise wave.Error("Incomplete PCM data")
    except (wave.Error, EOFError, ValueError):
        raise ResearchError(f"{field}: wymagany kompletny i niepusty WAV PCM mono lub stereo") from None
    if samples * 1000 > MAX_SCENE_MS * rate:
        raise ResearchError(f"{field}: przekroczony limit czasu WAV")
    return samples, rate


def tracks(input_root: Path, references: list[dict]):
    return track_measurements(
        references, lambda name, limit, field: read_local(input_root, name, ".wav", limit, field),
    )


def track_measurements(references: list[dict], read_wav):
    """Derive timing from the exact WAV bytes that passed the hash check."""
    total = 0
    for position, reference in enumerate(references):
        field = f"scenes[{position}].audio"
        limit = min(MAX_WAV_BYTES, TOTAL_WAV_BYTES - total)
        data = read_wav(reference["path"], limit, field)
        if len(data) > limit:
            raise ResearchError(f"{field}: przekroczony limit wielkości WAV")
        total += len(data)
        if sha256(data).hexdigest() != reference["sha256"]:
            raise ResearchError(f"{field}: niezgodna suma SHA-256 WAV")
        yield wav_metadata(data, field)
        del data
