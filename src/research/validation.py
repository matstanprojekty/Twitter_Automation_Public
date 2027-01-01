"""Strict, bounded validation shared by the Research Engine contracts."""

import re
from datetime import date

from ..video.manifest import ProductionError


class ResearchError(ProductionError):
    """A safe diagnostic. Messages contain schema locations and fixed descriptions."""


class DependencyUnavailable(ResearchError):
    """Live evidence could not be inspected due to a local access or availability error."""


LOCALES = ("pl-PL", "en-US", "en-GB")
NON_TEXT = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]")


def record(value: object, field: str, keys: str) -> dict:
    if not isinstance(value, dict) or value.keys() != set(keys.split()):
        raise ResearchError(f"{field}: niezgodny zestaw pól obiektu")
    return value


def items(value: object, field: str, minimum: int, maximum: int) -> list:
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise ResearchError(f"{field}: wymagana lista od {minimum} do {maximum} pozycji")
    return value


def string(value: object, field: str, maximum: int) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= maximum:
        raise ResearchError(f"{field}: wymagany tekst od 1 do {maximum} znaków")
    if not value.strip() or NON_TEXT.search(value):
        raise ResearchError(f"{field}: tekst pusty lub zawierający niedozwolone znaki")
    return value


def strings(value: object, field: str, minimum: int, maximum: int, length: int) -> None:
    for index, entry in enumerate(items(value, field, minimum, maximum)):
        string(entry, f"{field}[{index}]", length)


def identifier(value: object, field: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", string(value, field, 64)):
        raise ResearchError(f"{field}: niedozwolony identyfikator")
    return value


def unique(values, field: str) -> None:
    seen = set()
    for value in values:
        folded = value.casefold()
        if folded in seen:
            raise ResearchError(f"{field}: powtórzona wartość")
        seen.add(folded)


def choice(value: object, field: str, options: tuple[str, ...]) -> None:
    if not isinstance(value, str) or value not in options:
        raise ResearchError(f"{field}: niedozwolona wartość")


def iso_date(value: object, field: str) -> None:
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", string(value, field, 10)):
        try:
            date.fromisoformat(value)
            return
        except ValueError:
            pass
    raise ResearchError(f"{field}: wymagana data kalendarzowa RRRR-MM-DD")


def human_review(value: object, field: str, *, claim: bool = False) -> None:
    if value is None:
        return
    keys = "reviewer date rationale"
    if claim:
        keys += " verdict"
    review = record(value, field, keys)
    string(review["reviewer"], f"{field}.reviewer", 160)
    iso_date(review["date"], f"{field}.date")
    string(review["rationale"], f"{field}.rationale", 2000)
    if claim:
        choice(review["verdict"], f"{field}.verdict", ("verified", "refuted", "inconclusive"))
