"""Version 1 of the graphic production manifest."""

import json
import ntpath
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit

from ..video.manifest import HEIGHT, LANGUAGE_TAG, WIDTH, ProductionError, identifier, object_value
from .theme import THEMES


def fields(value: object, field: str, *names: str) -> dict:
    record = object_value(value, field)
    if extra := record.keys() - set(names):
        raise ProductionError(f"{field}: nieznane pola {', '.join(sorted(extra))}")
    return record


def text(record: dict, key: str, field: str, limit: int) -> str:
    value = record.get(key)
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > limit
        or any(unicodedata.category(char) in {"Cc", "Cs"} and char != "\n" for char in value)
    ):
        raise ProductionError(f"{field}.{key}: wymagany tekst (od 1 do {limit} znaków)")
    return value.strip()


def entries(value: object, field: str, minimum: int, maximum: int) -> list:
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise ProductionError(f"{field}: wymagana lista ({minimum}–{maximum} elementów)")
    return value


def descriptions(value: object, field: str, *, is_node: bool = False) -> dict:
    keys = ("id", "title", "description") if is_node else ("title", "description")
    record = fields(value, field, *keys)
    result = {
        "title": text(record, "title", field, 80),
        "description": text(record, "description", field, 320),
    }
    if is_node:
        result["id"] = identifier(record, "id", field)
    return result


def diagram(board: dict, field: str) -> dict:
    nodes = [
        descriptions(value, f"{field}.nodes[{i}]", is_node=True)
        for i, value in enumerate(entries(board.get("nodes"), f"{field}.nodes", 2, 4))
    ]
    ids = [node["id"] for node in nodes]
    if len(set(ids)) != len(ids):
        raise ProductionError(f"{field}.nodes: powtórzony identyfikator węzła")
    pairs = list(zip(ids, ids[1:]))
    connections = {}
    values = entries(board.get("connections"), f"{field}.connections", len(pairs), len(pairs))
    for i, value in enumerate(values):
        name = f"{field}.connections[{i}]"
        record = fields(value, name, "from", "to", "label", "direction")
        route = tuple(identifier(record, key, name) for key in ("from", "to"))
        pair = route if route in pairs else route[::-1]
        if pair not in pairs or pair in connections:
            raise ProductionError(f"{name}: wymagane pojedyncze połączenie sąsiednich węzłów")
        direction = text(record, "direction", name, 13)
        if direction not in ("forward", "bidirectional"):
            raise ProductionError(f"{name}.direction: oczekiwano forward lub bidirectional")
        connections[pair] = {
            "label": text(record, "label", name, 64),
            "left": direction == "bidirectional" or route != pair,
            "right": direction == "bidirectional" or route == pair,
        }
    return {"nodes": nodes, "connections": [connections[pair] for pair in pairs]}


def comparison(board: dict, field: str) -> dict:
    subjects = [
        descriptions(value, f"{field}.subjects[{i}]")
        for i, value in enumerate(entries(board.get("subjects"), f"{field}.subjects", 2, 2))
    ]
    rows = []
    for i, value in enumerate(entries(board.get("rows"), f"{field}.rows", 1, 5)):
        name = f"{field}.rows[{i}]"
        record = fields(value, name, "label", "left", "right")
        rows.append({
            "label": text(record, "label", name, 60),
            "left": text(record, "left", name, 320),
            "right": text(record, "right", name, 320),
        })
    return {"subjects": subjects, "rows": rows}


def sources(record: dict, field: str) -> list[dict]:
    result = []
    for i, value in enumerate(entries(record.get("sources"), f"{field}.sources", 1, 3)):
        name = f"{field}.sources[{i}]"
        entry = fields(value, name, "title", "url")
        url = text(entry, "url", name, 512)
        try:
            parsed = urlsplit(url)
            port = parsed.port
            valid = (
                parsed.scheme == "https"
                and parsed.hostname
                and parsed.username is None
                and (port is None or 1 <= port <= 65535)
                and not any(char.isspace() for char in url)
                and "\\" not in url
            )
        except ValueError:
            valid = False
        if not valid:
            raise ProductionError(f"{name}.url: wymagany poprawny adres HTTPS bez danych logowania")
        result.append({"title": text(entry, "title", name, 80), "url": url})
    return result


def validate(value: object) -> dict:
    data = fields(value, "manifest", "schema_version", "language", "resolution", "branding", "boards")
    version = data.get("schema_version")
    if type(version) is not int or version != 1:
        raise ProductionError("schema_version: wymagana liczba całkowita 1")
    resolution = fields(data.get("resolution"), "resolution", "width", "height")
    for key, expected in (("width", WIDTH), ("height", HEIGHT)):
        if type(resolution.get(key)) is not int or resolution[key] != expected:
            raise ProductionError(f"resolution.{key}: wymagana liczba całkowita {expected}")
    branding = fields(data.get("branding"), "branding", "theme")
    theme = text(branding, "theme", "branding", 32)
    if theme not in THEMES:
        raise ProductionError("branding.theme: dostępny motyw educational-dark")

    boards = []
    ids = set()
    common = ("id", "title", "template", "text", "sources")
    for i, value in enumerate(entries(data.get("boards"), "boards", 1, 12)):
        name = f"boards[{i}]"
        record = object_value(value, name)
        template = text(record, "template", name, 32)
        if template == "technical_diagram":
            fields(record, name, *common, "nodes", "connections")
            content = diagram(record, name)
        elif template == "technology_comparison":
            fields(record, name, *common, "subjects", "rows")
            content = comparison(record, name)
        else:
            raise ProductionError(f"{name}.template: nieznany szablon {template!r}")
        board_id = identifier(record, "id", name)
        if ntpath.isreserved(f"{board_id}.png"):
            raise ProductionError(f"{name}.id: niedozwolona nazwa pliku")
        if board_id.casefold() in ids:
            raise ProductionError(f"{name}.id: powtórzony identyfikator planszy")
        ids.add(board_id.casefold())
        copy = fields(record.get("text"), f"{name}.text", "subtitle", "takeaway")
        boards.append({
            "id": board_id,
            "template": template,
            "title": text(record, "title", name, 120),
            "subtitle": text(copy, "subtitle", f"{name}.text", 240),
            "takeaway": text(copy, "takeaway", f"{name}.text", 280),
            "sources": sources(record, name),
            **content,
        })
    result = {"theme": theme, "boards": boards}
    if "language" in data:
        language = text(data, "language", "manifest", 64)
        if not LANGUAGE_TAG.fullmatch(language):
            raise ProductionError("manifest.language: niepoprawny znacznik języka")
        result["language"] = language
    return result


def unique_fields(pairs: list[tuple]) -> dict:
    record = {}
    for key, value in pairs:
        if key in record:
            raise ProductionError(f"Powtórzone pole JSON: {key!r}")
        record[key] = value
    return record


def load_manifest(path: Path) -> dict:
    with path.open("rb") as stream:
        raw = stream.read(256 * 1024 + 1)
    if len(raw) > 256 * 1024:
        raise ProductionError("Manifest przekracza 256 KiB")
    try:
        return validate(json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_fields))
    except (ValueError, RecursionError) as exc:
        raise ProductionError(f"Niepoprawny manifest JSON: {exc}") from exc
