"""Research Manifest v1 loading and structural/referential validation."""

import json
from pathlib import Path

from .claims import validate_claim
from .providers import decode_text, read_local
from .sources import validate_source
from .validation import LOCALES, ResearchError, choice, identifier, items, record, string, strings, unique

MAX_MANIFEST_BYTES = 256 * 1024
MAX_JSON_DEPTH = 8


def no_duplicate_members(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ResearchError("manifest: powtórzona nazwa pola JSON")
    return result


def reject_non_integer(value: str) -> None:
    raise ResearchError("manifest: niedozwolona liczba JSON")


def check_depth(text: str) -> None:
    depth = 0
    quoted = escaped = False
    for char in text:
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char in "[{":
            depth += 1
            if depth > MAX_JSON_DEPTH:
                raise ResearchError("manifest: przekroczona głębokość JSON")
        elif char in "]}":
            depth -= 1


def load_manifest(input_root: Path, manifest_name: str) -> dict:
    data = read_local(input_root, manifest_name, ".json", MAX_MANIFEST_BYTES, "manifest")
    text = decode_text(data, "manifest")
    check_depth(text)
    try:
        value = json.loads(
            text,
            object_pairs_hook=no_duplicate_members,
            parse_constant=reject_non_integer,
            parse_float=reject_non_integer,
        )
    except (ValueError, RecursionError):
        raise ResearchError("manifest: nieprawidłowy lub zbyt złożony JSON") from None
    return validate_manifest(value)


def validate_manifest(value: object) -> dict:
    manifest = record(value, "manifest", (
        "schema_version project_id topic educational_goal audience target_languages "
        "research_questions scope sources claims reporting"
    ))
    version = manifest["schema_version"]
    if type(version) is not int or version != 1:
        raise ResearchError("schema_version: wymagana wersja całkowita 1")
    identifier(manifest["project_id"], "project_id")
    for field in ("topic", "educational_goal", "audience"):
        string(manifest[field], field, 1000)
    languages = items(manifest["target_languages"], "target_languages", 1, len(LOCALES))
    for language in languages:
        choice(language, "target_languages", LOCALES)
    unique(languages, "target_languages")

    questions = items(manifest["research_questions"], "research_questions", 1, 32)
    for index, question in enumerate(questions):
        field = f"research_questions[{index}]"
        record(question, field, "question_id text")
        identifier(question["question_id"], f"{field}.question_id")
        string(question["text"], f"{field}.text", 1000)
    unique((question["question_id"] for question in questions), "research_questions")
    question_ids = {question["question_id"] for question in questions}
    scope = record(manifest["scope"], "scope", "include exclude")
    strings(scope["include"], "scope.include", 1, 32, 500)
    strings(scope["exclude"], "scope.exclude", 0, 32, 500)
    reporting = record(manifest["reporting"], "reporting", "language requirements")
    choice(reporting["language"], "reporting.language", LOCALES)
    strings(reporting["requirements"], "reporting.requirements", 0, 16, 500)

    sources = items(manifest["sources"], "sources", 0, 32)
    for index, source in enumerate(sources):
        validate_source(source, f"sources[{index}]")
    unique((source["source_id"] for source in sources), "sources")
    source_ids = {source["source_id"] for source in sources}
    claims = items(manifest["claims"], "claims", 0, 128)
    for index, claim in enumerate(claims):
        validate_claim(claim, f"claims[{index}]", question_ids, source_ids)
    unique((claim["claim_id"] for claim in claims), "claims")
    return manifest
