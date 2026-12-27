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
    try:
        streams = probe["streams"]
        container = probe["format"]
        stream = streams[0]
        probe_duration = float(stream["duration"])
        container_duration = float(container["duration"])
        valid = (
            len(streams) == 1
            and container["format_name"] == "wav"
            and stream["codec_type"] == "audio"
            and stream["codec_name"] == "pcm_s16le"
            and stream["bits_per_sample"] == 16
            and int(stream["sample_rate"]) == SAMPLE_RATE
            and stream["channels"] == 1
            and math.isclose(probe_duration, duration, abs_tol=1 / SAMPLE_RATE)
            and math.isclose(container_duration, duration, abs_tol=1 / SAMPLE_RATE)
        )
    except (KeyError, IndexError, TypeError, ValueError):
        raise MediaToolUnavailable("response") from None
    diagnostics["probe"] = {"format": container, "stream": stream}
    diagnostics["duration_seconds"] = duration
    if not valid:
        raise ProductionError(f"Wymagany WAV PCM 16-bit, 48 kHz, mono z poprawnym czasem: {path.name}")

    # Measuring the final file decodes its entire audio stream with -xerror.
    measurements = measure(ffmpeg, path, restricted_env=restricted_env)
    check_signal(measurements, path)
    loudness, peak = measurements["input_i"], measurements["input_tp"]
    diagnostics.update(decoded=True, integrated_lufs=loudness, true_peak_dbtp=peak)
    if abs(loudness - TARGET_LUFS) > LUFS_TOLERANCE:
        raise ProductionError(f"Głośność {loudness} LUFS poza zakresem: {path.name}")
    if peak > MAX_PEAK_DBTP:
        raise ProductionError(f"Szczyt {peak} dBTP przekracza {MAX_PEAK_DBTP} dBTP: {path.name}")
