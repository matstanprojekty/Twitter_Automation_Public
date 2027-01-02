"""Read bounded local artifacts through a minimal source provider contract."""

import ntpath
import os
import stat
from pathlib import Path
from typing import Protocol

from .validation import NON_TEXT, DependencyUnavailable, ResearchError, string


class SourceProvider(Protocol):
    def read(self, reference: str, byte_limit: int, field: str) -> bytes:
        """Return at most byte_limit original bytes or raise a safe ResearchError."""


def local_parts(reference: object, suffix: str, field: str) -> list[str]:
    name = string(reference, field, 240)
    parts = name.split("/")
    if "\\" in name or ":" in name or len(parts) > 12 or any(
        not part or part.startswith(".") or len(part) > 100 or ntpath.isreserved(part)
        or any(ord(char) < 32 for char in part)
        for part in parts
    ) or Path(parts[-1]).suffix.lower() != suffix:
        raise ResearchError(f"{field}: niedozwolona ścieżka lokalna")
    return parts


def plain_stat(path: Path, field: str) -> os.stat_result:
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise ResearchError(f"{field}: przekierowanie ścieżki")
    return info


def local_directory(path: Path, field: str) -> None:
    if not stat.S_ISDIR(plain_stat(path, field).st_mode):
        raise ResearchError(f"{field}: wymagany katalog lokalny")


def ensure_directory(path: Path, field: str) -> Path:
    try:
        local_directory(path, field)
    except FileNotFoundError:
        try:
            path.mkdir()
        except FileExistsError:
            local_directory(path, field)
    return path


def local_workspace(workspace: Path, *, create: bool = False) -> Path:
    workspace = Path(os.path.abspath(workspace))
    if workspace.anchor.startswith("\\\\"):
        raise ResearchError("workspace: wymagany katalog na lokalnym dysku")
    check = ensure_directory if create else local_directory
    for parent in (*reversed(workspace.parents), workspace):
        check(parent, "workspace")
    return workspace


def read_local(root: Path, reference: str, suffix: str, byte_limit: int, field: str) -> bytes:
    parts = local_parts(reference, suffix, field)
    try:
        local_directory(root, field)
        directory = root
        for part in parts[:-1]:
            directory = directory / part
            local_directory(directory, field)
        path = directory / parts[-1]
        info = plain_stat(path, field)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ResearchError(f"{field}: wymagany zwykły plik lokalny z jednym dowiązaniem")
        if info.st_size > byte_limit:
            raise ResearchError(f"{field}: przekroczony limit bajtów")
        with path.open("rb") as stream:
            opened = os.fstat(stream.fileno())
            if not os.path.samestat(info, opened) or opened.st_nlink != 1:
                raise ResearchError(f"{field}: plik zmienił się przed odczytem")
            data = stream.read(byte_limit + 1)
            after = os.fstat(stream.fileno())
        if len(data) > byte_limit:
            raise ResearchError(f"{field}: przekroczony limit bajtów")
        if (len(data), opened.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ResearchError(f"{field}: plik zmienił się podczas odczytu")
        return data
    except PermissionError:
        raise DependencyUnavailable(f"{field}: brak dostępu do pliku lokalnego") from None
    except OSError:
        raise ResearchError(f"{field}: nie można odczytać lokalnego pliku") from None


def decode_text(data: bytes, field: str) -> str:
    try:
        content = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ResearchError(f"{field}: nieprawidłowe kodowanie UTF-8") from None
    if NON_TEXT.search(content) or content.startswith("\ufeff"):
        raise ResearchError(f"{field}: wymagany tekst bez BOM i niedozwolonych znaków")
    return content


class LocalSourceProvider:
    def __init__(self, input_root: Path) -> None:
        self.input_root = input_root

    def read(self, reference: str, byte_limit: int, field: str) -> bytes:
        return read_local(self.input_root, reference, ".txt", byte_limit, field)
