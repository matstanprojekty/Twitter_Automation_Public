"""Technical acceptance of complete local WAV tracks."""

import math
import wave
from pathlib import Path

from ..media_process import MediaToolUnavailable, probe_document
from ..video.manifest import SAMPLE_RATE, ProductionError
from ..video.render import run_tool
from .processing import TARGET_LUFS, measure

MIN_DURATION = 0.4  # Integrated loudness uses 400 ms windows.
LUFS_TOLERANCE = 1.0
MAX_PEAK_DBTP = -1.0


def probe_seconds(value: object) -> float | None:
    if type(value) not in (str, float, int):
        return None
    try:
        seconds = float(value)
    except (ValueError, OverflowError):
        return None
    return seconds if math.isfinite(seconds) else None


def wav_probe_checks(container: dict, stream: dict, duration: float) -> list[bool | None]:
    checks = []
    for data, key, expected in (
        (container, "format_name", "wav"), (stream, "codec_type", "audio"),
        (stream, "codec_name", "pcm_s16le"), (stream, "bits_per_sample", 16), (stream, "channels", 1),
    ):
        value = data.get(key)
        checks.append(value == expected if type(value) is type(expected) and value != "" else None)
    rate = stream.get("sample_rate")
    has_rate = type(rate) is int or (
        isinstance(rate, str) and rate.isascii() and rate.isdecimal() and len(rate) <= 12
    )
    checks.append(int(rate) == SAMPLE_RATE if has_rate else None)
    for data in (stream, container):
        seconds = probe_seconds(data.get("duration"))
        checks.append(math.isclose(seconds, duration, abs_tol=1 / SAMPLE_RATE) if seconds is not None else None)
    return checks


def pcm_duration(path: Path) -> float:
    if not path.is_file() or path.is_symlink() or path.resolve() != path:
        raise ProductionError(f"Brak zwykłego pliku WAV: {path.name}")
    try:
        with wave.open(str(path), "rb") as stream:
            frames = stream.getnframes()
            duration = frames / stream.getframerate()
            if duration < MIN_DURATION:
                raise ProductionError(f"Pusty lub zbyt krótki WAV (minimum {MIN_DURATION} s): {path.name}")
            stream.setpos(frames - 1)
            if len(stream.readframes(1)) != stream.getsampwidth() * stream.getnchannels():
                raise ProductionError(f"Niekompletny WAV: {path.name}")
            return duration
    except (wave.Error, EOFError, ZeroDivisionError) as exc:
        raise ProductionError(f"Niepoprawny plik PCM WAV: {path.name}") from exc


def check_signal(measurements: dict[str, float], path: Path) -> None:
    if not all(math.isfinite(value) for value in measurements.values()):
        raise ProductionError(f"Cisza lub brak mierzalnego sygnału: {path.name}")


def verify(ffmpeg: str, ffprobe: str, path: Path, diagnostics: dict, *, restricted_env: bool = False) -> None:
    duration = pcm_duration(path)
    response = run_tool(ffprobe, [
        "-v", "error", "-protocol_whitelist", "file", "-f", "wav", "-show_format", "-show_streams",
        "-of", "json", str(path),
    ], path.parent, timeout=30, restricted_env=restricted_env)
    probe = probe_document(response)
    streams = probe["streams"]
    container = probe["format"]
    stream = streams[0] if len(streams) == 1 else {}
    format_name = container.get("format_name")
    checks = wav_probe_checks(container, stream, duration)
    if isinstance(format_name, str) and format_name:
        checks.append(len(streams) == 1)
    if None not in checks:
        diagnostics["probe"] = {"format": container, "stream": stream}
        diagnostics["duration_seconds"] = duration
    if False in checks:
        raise ProductionError(f"Wymagany WAV PCM 16-bit, 48 kHz, mono z poprawnym czasem: {path.name}")
    if None in checks:
        raise MediaToolUnavailable("response")

    # Measuring the final file decodes its entire audio stream with -xerror.
    measurements = measure(ffmpeg, path, restricted_env=restricted_env)
    check_signal(measurements, path)
    loudness, peak = measurements["input_i"], measurements["input_tp"]
    diagnostics.update(decoded=True, integrated_lufs=loudness, true_peak_dbtp=peak)
    if abs(loudness - TARGET_LUFS) > LUFS_TOLERANCE:
        raise ProductionError(f"Głośność {loudness} LUFS poza zakresem: {path.name}")
    if peak > MAX_PEAK_DBTP:
        raise ProductionError(f"Szczyt {peak} dBTP przekracza {MAX_PEAK_DBTP} dBTP: {path.name}")
