"""Local FFmpeg conversion and loudness measurements."""

import json
import re
import subprocess
from pathlib import Path

from ..media_process import MediaToolUnavailable, exit_error, launch_error, multimedia_env, multimedia_restricted
from ..video.manifest import SAMPLE_RATE

TARGET_LUFS = -23
TARGET_PEAK_DBTP = -2
LOUDNESS_FILTER = f"loudnorm=I={TARGET_LUFS}:TP={TARGET_PEAK_DBTP}:LRA=7"
MONO_48K = f"aformat=sample_rates={SAMPLE_RATE}:channel_layouts=mono"


def ffmpeg_audio(
    ffmpeg: str, source: Path, arguments: list[str], *, input_format: str = "wav",
    restricted_env: bool = False,
) -> str:
    restricted_env = restricted_env or multimedia_restricted()
    try:
        result = subprocess.run(
            [
                ffmpeg, "-nostdin", "-hide_banner", "-nostats", "-xerror", "-v", "info",
                "-n", "-err_detect", "explode", "-protocol_whitelist", "file",
                "-f", input_format, "-i", str(source), "-map", "0:a:0", *arguments,
            ],
            cwd=source.parent,
            stdin=subprocess.DEVNULL,
            env=multimedia_env(restricted=restricted_env),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        detail = None if restricted_env else f"FFmpeg ({source.name}): {exc}"
        raise launch_error(exc, detail) from None
    if result.returncode:
        detail = None if restricted_env else (
            f"FFmpeg ({source.name}), kod {result.returncode}: {result.stderr.strip()}"
        )
        raise exit_error(result.stderr, detail)
    return result.stderr


def measure(ffmpeg: str, source: Path, *, restricted_env: bool = False) -> dict[str, float]:
    restricted_env = restricted_env or multimedia_restricted()
    log = ffmpeg_audio(
        ffmpeg, source, ["-af", f"{MONO_48K},{LOUDNESS_FILTER}:print_format=json", "-f", "null", "-"],
        restricted_env=restricted_env,
    )
    match = re.search(r'\{\s*"input_i".*?\}', log, re.DOTALL)
    if match is None:
        detail = None if restricted_env else f"FFmpeg nie zmierzył głośności: {source.name}"
        raise MediaToolUnavailable("response", detail)
    try:
        data = json.loads(match[0])
        return {
            key: float(data[key])
            for key in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")
        }
    except (KeyError, TypeError, ValueError):
        detail = None if restricted_env else f"Niepoprawny pomiar FFmpeg: {source.name}"
        raise MediaToolUnavailable("response", detail) from None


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
