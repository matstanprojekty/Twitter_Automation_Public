"""Render ordered still-image scenes and inspect the resulting MP4."""

import shutil
import subprocess
from fractions import Fraction
from pathlib import Path

from ..media_process import (
    MediaToolUnavailable, exit_error, launch_error, multimedia_env, multimedia_restricted, probe_document,
)
from .manifest import FPS, HEIGHT, SAMPLE_RATE, WIDTH, Manifest


def tool_path(name: str) -> str:
    executable = shutil.which(name)
    if executable is None:
        raise MediaToolUnavailable("missing", f"Brak narzędzia {name} w PATH")
    return executable


def run_tool(
    executable: str, arguments: list[str], cwd: Path, *, timeout: float | None = None,
    restricted_env: bool = False,
) -> str:
    restricted_env = restricted_env or multimedia_restricted()
    try:
        completed = subprocess.run(
            [executable, *arguments],
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            env=multimedia_env(restricted=restricted_env),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        detail = None if restricted_env else f"{Path(executable).name}: przekroczony limit czasu {timeout} s"
        raise launch_error(exc, detail) from None
    except OSError as exc:
        if not restricted_env:
            raise
        raise launch_error(exc) from None
    if completed.returncode:
        detail = None if restricted_env else (
            f"{Path(executable).name}, kod {completed.returncode}: {completed.stderr.strip()}"
        )
        raise exit_error(completed.stderr, detail)
    return completed.stdout


def render_film(
    ffmpeg: str, manifest: Manifest, destination: Path, *, working_directory: Path
) -> None:
    """Render to destination and keep the filter graph in the supplied directory."""
    arguments = ["-hide_banner", "-loglevel", "error", "-nostdin", "-xerror", "-n"]
    filters = []
    for index, scene in enumerate(manifest.scenes):
        arguments.extend([
            "-protocol_whitelist", "file", "-f", "image2", "-pattern_type", "none",
            "-framerate", str(FPS), "-loop", "1", "-c:v", "png", "-i", str(scene.image.absolute()),
            "-protocol_whitelist", "file", "-f", "wav", "-i", str(scene.audio.absolute()),
        ])
        samples = scene.frames * (SAMPLE_RATE // FPS)
        filters.extend([
            f"[{2 * index}:v]trim=end_frame={scene.frames},setpts=PTS-STARTPTS,"
            f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease:"
            f"force_divisible_by=2:reset_sar=1,pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2,"
            f"format=yuv420p[v{index}]",
            f"[{2 * index + 1}:a]aresample={SAMPLE_RATE},"
            f"aformat=channel_layouts=stereo,apad=whole_len={samples},"
            f"atrim=end_sample={samples},asetpts=N/SR/TB[a{index}]",
        ])

    count = len(manifest.scenes)
    inputs = "".join(f"[v{index}][a{index}]" for index in range(count))
    filters.append(f"{inputs}concat=n={count}:v=1:a=1[video][audio]")
    graph = working_directory / "filters.txt"
    graph.write_text(";\n".join(filters), encoding="utf-8")
    arguments.extend([
        "-filter_complex_threads", "1", "-/filter_complex", graph.name,
        "-map", "[video]", "-map", "[audio]", "-r", str(FPS),
        "-c:v", "libx264", "-preset", "fast", "-crf", "20",
        "-c:a", "aac", "-b:a", "192k", "-brand", "mp42", "-movflags", "+faststart",
        "-f", "mp4", str(destination.absolute()),
    ])
    run_tool(ffmpeg, arguments, working_directory, timeout=120 if multimedia_restricted() else None)


def probe_film(ffprobe: str, film: Path) -> dict:
    raw = run_tool(ffprobe, [
        "-v", "error", "-protocol_whitelist", "file", "-show_format", "-show_streams",
        "-of", "json", str(film),
    ], film.parent, timeout=30 if multimedia_restricted() else None)
    probe = probe_document(raw)
    probe.get("format", {}).pop("filename", None)
    return probe


def as_fraction(value: object) -> Fraction | None:
    try:
        return Fraction(str(value))
    except (ValueError, ZeroDivisionError):
        return None


def output_errors(probe: dict, expected_frames: int) -> list[str]:
    container = probe.get("format", {})
    streams = probe.get("streams", [])
    video = [stream for stream in streams if stream.get("codec_type") == "video"]
    audio = [stream for stream in streams if stream.get("codec_type") == "audio"]
    errors = []
    if ("mp4" not in container.get("format_name", "").split(",")
            or container.get("tags", {}).get("major_brand") != "mp42"):
        errors.append("Wymagany kontener MP4 z identyfikatorem mp42")
    if len(streams) != 2 or len(video) != 1 or len(audio) != 1:
        errors.append("Wymagany jeden strumień wideo i jeden strumień audio")
    if len(video) == 1:
        stream = video[0]
        if stream.get("codec_name") != "h264":
            errors.append("Wymagany kodek wideo H.264")
        if (stream.get("width"), stream.get("height")) != (WIDTH, HEIGHT):
            errors.append(f"Wymagana rozdzielczość {WIDTH} × {HEIGHT}")
        rate_fields = ("avg_frame_rate", "r_frame_rate")
        if any(as_fraction(stream.get(field)) != FPS for field in rate_fields):
            errors.append(f"Wymagane {FPS} FPS")
        if as_fraction(stream.get("nb_frames")) != expected_frames:
            errors.append(f"Wymagana liczba klatek: {expected_frames}")
    if len(audio) == 1:
        stream = audio[0]
        if stream.get("codec_name") != "aac":
            errors.append("Wymagany kodek audio AAC")
        if as_fraction(stream.get("sample_rate")) != SAMPLE_RATE or stream.get("channels") != 2:
            errors.append(f"Wymagane audio stereo {SAMPLE_RATE} Hz")
    expected_duration = Fraction(expected_frames, FPS)
    for name, metadata in (("MP4", container), ("audio", audio[0] if len(audio) == 1 else {})):
        duration = as_fraction(metadata.get("duration"))
        if duration is None or duration <= 0 or abs(duration - expected_duration) > Fraction(1, FPS):
            errors.append(f"{name}: czas trwania poza tolerancją jednej klatki")
    return errors
