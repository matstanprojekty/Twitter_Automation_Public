"""Local FFmpeg conversion and loudness measurements."""

import json
import re
import subprocess
from pathlib import Path

from ..media_process import multimedia_env
from ..video.manifest import SAMPLE_RATE, ProductionError

TARGET_LUFS = -23
TARGET_PEAK_DBTP = -2
LOUDNESS_FILTER = f"loudnorm=I={TARGET_LUFS}:TP={TARGET_PEAK_DBTP}:LRA=7"
MONO_48K = f"aformat=sample_rates={SAMPLE_RATE}:channel_layouts=mono"


def ffmpeg_audio(
    ffmpeg: str, source: Path, arguments: list[str], *, input_format: str = "wav",
) -> str:
    try:
        result = subprocess.run(
            [
                ffmpeg, "-nostdin", "-hide_banner", "-nostats", "-xerror", "-v", "info",
                "-n", "-err_detect", "explode", "-protocol_whitelist", "file",
                "-f", input_format, "-i", str(source), "-map", "0:a:0", *arguments,
            ],
            cwd=source.parent,
            stdin=subprocess.DEVNULL,
            env=multimedia_env(),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ProductionError(f"FFmpeg ({source.name}): {exc}") from exc
    if result.returncode:
        raise ProductionError(f"FFmpeg ({source.name}), kod {result.returncode}: {result.stderr.strip()}")
    return result.stderr


def measure(ffmpeg: str, source: Path) -> dict[str, float]:
    log = ffmpeg_audio(
        ffmpeg, source, ["-af", f"{MONO_48K},{LOUDNESS_FILTER}:print_format=json", "-f", "null", "-"]
    )
    match = re.search(r'\{\s*"input_i".*?\}', log, re.DOTALL)
    if match is None:
        raise ProductionError(f"FFmpeg nie zmierzył głośności: {source.name}")
    try:
        data = json.loads(match[0])
        return {
            key: float(data[key])
            for key in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")
        }
    except (KeyError, TypeError, ValueError) as exc:
        raise ProductionError(f"Niepoprawny pomiar FFmpeg: {source.name}") from exc


def normalize(ffmpeg: str, source: Path, destination: Path, measured: dict[str, float]) -> None:
    settings = (
        f"measured_I={measured['input_i']}:measured_TP={measured['input_tp']}:"
        f"measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}:"
        f"offset={measured['target_offset']}"
    )
    ffmpeg_audio(ffmpeg, source, [
        "-af", f"{MONO_48K},{LOUDNESS_FILTER}:{settings}:linear=true",
        "-ar", str(SAMPLE_RATE), "-ac", "1", "-c:a", "pcm_s16le", "-f", "wav",
        str(destination),
    ])
