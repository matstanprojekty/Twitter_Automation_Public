"""Load versioned, literal pronunciation rules for a selected language and voice."""

import json
import re
import unicodedata
from pathlib import Path

from ..video.manifest import LANGUAGE_TAG, ProductionError, identifier, local_file, object_value
from .manifest import Manifest


def unique_fields(pairs: list[tuple[str, object]]) -> dict:
    record = {}
    for key, value in pairs:
        if key in record:
            raise ValueError(f"powtórzone pole {key!r}")
        record[key] = value
    return record


def rule_text(value: object, field: str, limit: int) -> str:
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= limit
        or value != value.strip()
        or any(unicodedata.category(char).startswith("C") or (char.isspace() and char != " ")
               for char in value)
        or "[[" in value or "]]" in value
    ):
        raise ProductionError(f"{field}: wymagany tekst bez znaków sterujących i bloków Piper")
    return value


class Pronunciation:
    def __init__(self, replacements: dict[str, str]):
        self.replacements = replacements
        # A combined literal pattern gives longest-first matching without cascading replacements.
        terms = sorted(replacements, key=len, reverse=True)
        self.pattern = (
            re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, terms)) + r")(?!\w)")
            if terms else None
        )

    def apply(self, narration: str) -> tuple[str, int]:
        if self.pattern is None:
            return narration, 0
        return self.pattern.subn(lambda match: self.replacements[match[0]], narration)


def load_dictionary(input_root: Path, manifest: Manifest) -> Pronunciation:
    if manifest.pronunciation_dictionary is None:
        return Pronunciation({})
    name = manifest.pronunciation_dictionary
    path = local_file(input_root, name, ".json")
    try:
        if path.stat().st_size > 256 * 1024:
            raise ValueError("limit rozmiaru słownika to 256 KiB")
        data = object_value(
            json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_fields), name,
        )
    except (ValueError, RecursionError) as exc:
        raise ProductionError(f"Niepoprawny słownik wymowy {name}: {exc}") from exc
    version = data.get("schema_version")
    if set(data) != {"schema_version", "profiles"} or type(version) is not int or version != 1:
        raise ProductionError(f"{name}: wymagana wersja słownika 1 i pole profiles")
    profiles = data["profiles"]
    if not isinstance(profiles, list) or not 1 <= len(profiles) <= 64:
        raise ProductionError(f"{name}.profiles: wymagana lista od 1 do 64 profili")
    scopes = {}
    for index, value in enumerate(profiles):
        field = f"profiles[{index}]"
        profile = object_value(value, field)
        if profile.keys() - {"language", "voice", "rules"}:
            raise ProductionError(f"{field}: nieznane pole profilu")
        language = profile.get("language")
        if not isinstance(language, str) or not LANGUAGE_TAG.fullmatch(language):
            raise ProductionError(f"{field}.language: niepoprawny znacznik języka")
        voice = identifier(profile, "voice", field) if "voice" in profile else None
        scope = (language.lower(), voice)
        if scope in scopes:
            raise ProductionError(f"{field}: powtórzony profil języka i głosu")
        scopes[scope] = read_rules(profile.get("rules"), field, voice)

    locale = manifest.language.lower()
    family = locale.split("-")[0]
    selected = {}
    for voice in (None, manifest.voice):
        for language in dict.fromkeys((family, locale)):
            selected.update(scopes.get((language, voice), {}))
    replacements = {}
    for term, (value, piper_ipa) in selected.items():
        if piper_ipa and manifest.provider != "piper":
            raise ProductionError(f"Reguła IPA dla {term!r} wymaga dostawcy Piper")
        replacements[term] = f"[[ {value} ]]" if piper_ipa else value
    return Pronunciation(replacements)


def read_rules(value: object, profile: str, voice: str | None) -> dict[str, tuple[str, bool]]:
    if not isinstance(value, list) or not 1 <= len(value) <= 256:
        raise ProductionError(f"{profile}.rules: wymagana lista od 1 do 256 reguł")
    rules = {}
    for index, entry in enumerate(value):
        field = f"{profile}.rules[{index}]"
        rule = object_value(entry, field)
        piper_ipa = "piper_ipa" in rule
        key = "piper_ipa" if piper_ipa else "replacement"
        if set(rule) != {"term", key}:
            raise ProductionError(f"{field}: podaj term i dokładnie jedno pole replacement albo piper_ipa")
        term = rule_text(rule["term"], f"{field}.term", 128)
        if term in rules:
            raise ProductionError(f"{field}: powtórzony termin {term!r}")
        replacement = rule_text(rule[key], f"{field}.{key}", 256)
        if piper_ipa and (
            voice is None or any(
                char != " " and unicodedata.category(char)[0] not in {"L", "M"} for char in replacement
            )
        ):
            raise ProductionError(f"{field}.piper_ipa: wymagany profil głosu i zapis fonemów IPA")
        rules[term] = (replacement, piper_ipa)
    return rules
