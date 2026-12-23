"""Source metadata, integrity, and snapshots."""

import re
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit

from ..video.manifest import LANGUAGE_TAG
from .providers import SourceProvider, decode_text, local_parts
from .validation import ResearchError, choice, human_review, identifier, iso_date, record, string

SOURCE_BYTES = 1024 * 1024
TOTAL_SOURCE_BYTES = 8 * SOURCE_BYTES


def validate_url(value: object, field: str) -> None:
    url = string(value, field, 2048)
    try:
        parts = urlsplit(url)
        if (
            parts.scheme in {"http", "https"} and parts.hostname and parts.username is None
            and (parts.port is None or 1 <= parts.port <= 65535)
            and not any(char in url for char in "?#\\")
            and not any(char.isspace() for char in url)
        ):
            return
    except ValueError:
        pass
    raise ResearchError(f"{field}: wymagany HTTP(S) bez poświadczeń, parametrów i fragmentu")


def validate_source(value: object, field: str) -> dict:
    source = record(value, field, (
        "source_id title author source_type language url published_on acquired_on "
        "local_path sha256 rights provenance metadata_review"
    ))
    identifier(source["source_id"], f"{field}.source_id")
    string(source["title"], f"{field}.title", 240)
    if source["author"] is not None:
        string(source["author"], f"{field}.author", 240)
    choice(source["source_type"], f"{field}.source_type", (
        "article", "documentation", "book", "standard", "notes", "other",
    ))
    language = string(source["language"], f"{field}.language", 35)
    if not LANGUAGE_TAG.fullmatch(language):
        raise ResearchError(f"{field}.language: nieprawidłowy znacznik języka")
    if source["url"] is not None:
        validate_url(source["url"], f"{field}.url")
    if source["published_on"] is not None:
        iso_date(source["published_on"], f"{field}.published_on")
    iso_date(source["acquired_on"], f"{field}.acquired_on")
    local_parts(source["local_path"], ".txt", f"{field}.local_path")
    digest = string(source["sha256"], f"{field}.sha256", 64)
    if not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ResearchError(f"{field}.sha256: wymagana suma SHA-256 w małym zapisie szesnastkowym")
    if source["rights"] is not None:
        string(source["rights"], f"{field}.rights", 1000)
    provenance = record(source["provenance"], f"{field}.provenance", "kind description")
    choice(provenance["kind"], f"{field}.provenance.kind", ("user_supplied", "demonstration"))
    string(provenance["description"], f"{field}.provenance.description", 1000)
    human_review(source["metadata_review"], f"{field}.metadata_review")
    return source


def snapshot_sources(
    sources: list[dict], provider: SourceProvider, destination: Path,
) -> tuple[list[dict], dict[str, str], int]:
    registry = []
    texts = {}
    total = 0
    for index, source in enumerate(sources):
        field = f"sources[{index}]"
        limit = min(SOURCE_BYTES, TOTAL_SOURCE_BYTES - total)
        data = provider.read(source["local_path"], limit, field)
        if len(data) > limit:
            raise ResearchError(f"{field}: przekroczony limit bajtów")
        if not data:
            raise ResearchError(f"{field}: pusty plik źródłowy")
        if sha256(data).hexdigest() != source["sha256"]:
            raise ResearchError(f"{field}.sha256: niezgodna suma kontrolna")
        source_id = source["source_id"]
        texts[source_id] = decode_text(data, field)
        total += len(data)
        snapshot = f"snapshots/source-{source_id}.txt"
        with (destination / snapshot).open("xb") as stream:
            stream.write(data)
        metadata = {key: value for key, value in source.items() if key != "local_path"}
        registry.append({
            **metadata,
            "snapshot": snapshot,
            "bytes": len(data),
            "metadata_status": "reviewed" if source["metadata_review"] else "declared",
        })
    return registry, texts, total
