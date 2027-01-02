"""Bounded snapshots of the explicit dependency graph."""

import json
import os
import stat
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path

from ..audio.manifest import finite_number
from ..research.manifest import check_depth, no_duplicate_members, reject_non_integer
from ..research.providers import decode_text, local_directory, local_parts, plain_stat, read_local
from ..research.validation import DependencyUnavailable, ResearchError
from ..subtitles.sources import MAX_WAV_BYTES

MIB = 1024 * 1024
LIMITS = {".json": 8 * MIB, ".txt": MIB, ".srt": 8 * MIB, ".vtt": 8 * MIB,
          ".png": 32 * MIB, ".wav": MAX_WAV_BYTES, ".mp4": 512 * MIB}
MAX_TOTAL_BYTES = 2 * 1024 * MIB
MAX_DEPENDENCIES = 2048


class UnstableInputs(ResearchError):
    """The audit could not establish a stable snapshot."""


class DependencyAccessDenied(ResearchError):
    """The OS denied reading a dependency, so its content is unknown."""


def parse_json(data: bytes, field: str, *, floats: bool = False) -> dict:
    content = decode_text(data, field)
    check_depth(content)
    try:
        value = json.loads(
            content, object_pairs_hook=no_duplicate_members, parse_constant=reject_non_integer,
            parse_float=finite_number if floats else reject_non_integer,
        )
    except (ValueError, RecursionError):
        raise ResearchError(f"{field}: invalid JSON") from None
    if not isinstance(value, dict):
        raise ResearchError(f"{field}: expected a JSON object")
    return value


def file_path(workspace: Path, name: str, suffix: str) -> Path:
    parts = local_parts(name, suffix, "artifact")
    directory = workspace
    for part in parts[:-1]:
        directory /= part
        local_directory(directory, "artifact")
    return directory / parts[-1]


def file_signature(info: os.stat_result) -> tuple:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_nlink


def film_digest(workspace: Path, name: str, limit: int) -> tuple[Path, str, int]:
    path = file_path(workspace, name, ".mp4")
    before = plain_stat(path, "film")
    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or not 0 < before.st_size <= limit:
        raise ResearchError("film: expected a bounded regular MP4 file")
    digest = sha256()
    size = 0
    with path.open("rb") as stream:
        if file_signature(os.fstat(stream.fileno())) != file_signature(before):
            raise UnstableInputs("film changed before hashing")
        while block := stream.read(MIB):
            size += len(block)
            if size > limit:
                raise UnstableInputs("film changed during hashing")
            digest.update(block)
        after = os.fstat(stream.fileno())
    if (size != before.st_size or file_signature(after) != file_signature(before)
            or file_signature(plain_stat(path, "film")) != file_signature(before)):
        raise UnstableInputs("film changed during hashing")
    return path, digest.hexdigest(), size


class Evidence:
    def __init__(self, workspace: Path):
        self.workspace = workspace
        self.files: dict[str, str | None] = {}
        self.access_denied: set[str] = set()
        self.approvals: dict[str, list[str] | None] = {}
        self.provenance_checks: set[tuple[Callable[[Path, str], object], str]] = set()
        self.total_bytes = 0

    def _measure(self, name: str, suffix: str, limit: int) -> tuple[bytes | Path, str, int]:
        if suffix == ".mp4":
            return film_digest(self.workspace, name, limit)
        path = file_path(self.workspace, name, suffix)
        before = plain_stat(path, "artifact")
        try:
            data = read_local(self.workspace, name, suffix, limit, "artifact")
        finally:
            try:
                after = plain_stat(path, "artifact")
            except (OSError, ResearchError):
                raise UnstableInputs("QA dependency changed during reading") from None
            if file_signature(before) != file_signature(after):
                raise UnstableInputs("QA dependency changed during reading")
        return data, sha256(data).hexdigest(), len(data)

    def read(self, name: str, suffix: str) -> bytes | Path:
        local_parts(name, suffix, "artifact")
        new = name not in self.files
        if new and len(self.files) >= MAX_DEPENDENCIES:
            raise UnstableInputs("QA dependency count exceeds the run limit")
        limit = LIMITS[suffix]
        try:
            content, digest, size = self._measure(name, suffix, limit)
        except UnstableInputs:
            raise
        except (ResearchError, OSError) as exc:
            # read_local suppresses OS exception details in its public diagnostic.
            denied = isinstance(exc, (DependencyUnavailable, PermissionError)) or (
                isinstance(exc, ResearchError) and exc.__suppress_context__
                and isinstance(exc.__context__, PermissionError)
            )
            if not new and (self.files[name] is not None or denied != (name in self.access_denied)):
                raise UnstableInputs("QA dependency became unreadable") from None
            self.files[name] = None
            if denied:
                self.access_denied.add(name)
                raise DependencyAccessDenied("The OS denied access to a QA dependency.") from None
            raise ResearchError("QA dependency is missing, unreadable or oversized") from None
        if not new and self.files[name] != digest:
            raise UnstableInputs("QA dependency changed")
        if new:
            self.total_bytes += size
            if self.total_bytes > MAX_TOTAL_BYTES:
                raise UnstableInputs("QA dependencies exceed the total byte limit")
            self.files[name] = digest
        return content

    def json(self, name: str, *, floats: bool = False) -> dict:
        return parse_json(self.read(name, ".json"), "artifact", floats=floats)

    def _approval_names(self, run_id: str) -> list[str] | None:
        directory = self.workspace / "review" / run_id / "approvals"
        try:
            local_directory(directory, "approvals")
        except FileNotFoundError:
            return None
        names = []
        for position, path in enumerate(directory.iterdir()):
            if position >= 256:
                raise ResearchError("too many research approval directory entries")
            if path.suffix == ".json":
                local_parts(path.name, ".json", "approval")
                names.append(path.name)
        return sorted(names)

    def research_approvals(self, run_id: str) -> None:
        names = self._approval_names(run_id)
        if run_id in self.approvals and self.approvals[run_id] != names:
            raise UnstableInputs("research approval records changed")
        self.approvals[run_id] = names
        for name in names or ():
            self.read(f"review/{run_id}/approvals/{name}", ".json")

    def verify(self) -> None:
        for name, digest in self.files.items():
            try:
                self.read(name, Path(name).suffix.lower())
            except UnstableInputs:
                raise
            except ResearchError:
                if digest is not None:
                    raise UnstableInputs("QA dependency became unreadable") from None
        for run_id, names in self.approvals.items():
            try:
                current = self._approval_names(run_id)
            except (OSError, ResearchError):
                raise UnstableInputs("research approval directory became unreadable") from None
            if current != names:
                raise UnstableInputs("research approval records changed")
        for validate, run_id in self.provenance_checks:
            try:
                validate(self.workspace, run_id)
            except (DependencyUnavailable, OSError):
                raise DependencyUnavailable("AI provenance could not be checked during QA") from None
            except ResearchError:
                raise UnstableInputs("AI provenance changed during QA") from None
