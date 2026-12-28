"""Environment and failure classification for local multimedia subprocesses."""

import json
import os
import re
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from .video.manifest import ProductionError

_RESTRICT_MULTIMEDIA = ContextVar("restrict_multimedia_environment", default=False)


@contextmanager
def restrict_multimedia_environment() -> Iterator[None]:
    token = _RESTRICT_MULTIMEDIA.set(True)
    try:
        yield
    finally:
        _RESTRICT_MULTIMEDIA.reset(token)


def multimedia_restricted() -> bool:
    return _RESTRICT_MULTIMEDIA.get()


class MediaToolUnavailable(ProductionError):
    """A multimedia check could not establish a result."""

    descriptions = {
        "missing": "A required multimedia executable was not found.",
        "start": "A multimedia process could not start.",
        "timeout": "A multimedia process exceeded its time limit.",
        "indeterminate": "A multimedia process failed without confirming a defect in the input.",
        "response": "A multimedia process did not return usable inspection data.",
    }

    def __init__(self, reason: str, detail: str | None = None):
        self.reason = reason
        super().__init__(detail or self.descriptions[reason])


INPUT_REJECTION = re.compile(
    r"(?:^|\] |: )(?:moov atom not found|invalid data found when processing input|"
    r"invalid pcm packet|invalid nal unit size|packet corrupt|corrupt decoded frame)(?:$|[ .,])",
    re.IGNORECASE | re.MULTILINE,
)


def launch_error(error: OSError | subprocess.TimeoutExpired, detail: str | None = None) -> MediaToolUnavailable:
    if isinstance(error, subprocess.TimeoutExpired):
        reason = "timeout"
    elif isinstance(error, FileNotFoundError):
        reason = "missing"
    else:
        reason = "start"
    return MediaToolUnavailable(reason, detail)


def exit_error(stderr: str, detail: str | None = None) -> ProductionError:
    # Windows can report a negative FFmpeg AVERROR as a large unsigned exit code.
    if INPUT_REJECTION.search(stderr):
        return ProductionError(detail or "A multimedia tool rejected invalid input data.")
    return MediaToolUnavailable("indeterminate", detail)


def probe_document(raw: str, *, allow_partial: bool = False) -> dict:
    try:
        probe = json.loads(raw)
        if isinstance(probe, dict) and (allow_partial or (
            isinstance(probe.get("format"), dict) and isinstance(probe.get("streams"), list)
            and all(isinstance(stream, dict) for stream in probe["streams"])
        )):
            return probe
    except (ValueError, RecursionError):
        pass
    raise MediaToolUnavailable("response")


def multimedia_env(*, restricted: bool = False) -> dict[str, str]:
    if restricted or multimedia_restricted():
        allowed = {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR"}
        return {name: os.environ[name] for name in os.environ if name.upper() in allowed}
    return {
        name: os.environ[name]
        for name in os.environ
        if name.upper() != "ELEVENLABS_API_KEY"
    }
