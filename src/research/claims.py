"""Claim and exact span validation with independent review status."""

from .validation import ResearchError, human_review, identifier, items, record, string, strings, unique


class ClaimReferenceError(ResearchError):
    """A claim points outside its validated questions, sources or evidence."""


def validate_claim(value: object, field: str, question_ids: set[str], source_ids: set[str]) -> dict:
    claim = record(value, field, (
        "claim_id text question_id source_ids evidence assessment notes discrepancies"
    ))
    identifier(claim["claim_id"], f"{field}.claim_id")
    string(claim["text"], f"{field}.text", 2000)
    question_id = identifier(claim["question_id"], f"{field}.question_id")
    if question_id not in question_ids:
        raise ClaimReferenceError(f"{field}.question_id: pytanie nie istnieje w manifeście")
    linked_sources = items(claim["source_ids"], f"{field}.source_ids", 0, 32)
    for index, value in enumerate(linked_sources):
        name = f"{field}.source_ids[{index}]"
        if identifier(value, name) not in source_ids:
            raise ClaimReferenceError(f"{name}: źródło nie istnieje w manifeście")
    unique(linked_sources, f"{field}.source_ids")

    spans = set()
    for index, value in enumerate(items(claim["evidence"], f"{field}.evidence", 0, 16)):
        name = f"{field}.evidence[{index}]"
        evidence = record(value, name, "source_id start end quote")
        source_id = identifier(evidence["source_id"], f"{name}.source_id")
        if source_id not in linked_sources:
            raise ClaimReferenceError(f"{name}.source_id: źródło nie jest powiązane z twierdzeniem")
        start, end = evidence["start"], evidence["end"]
        if type(start) is not int or type(end) is not int or not 0 <= start < end:
            raise ResearchError(f"{name}: wymagany niepusty zakres liczb całkowitych")
        quote = string(evidence["quote"], f"{name}.quote", 4096)
        if end - start != len(quote):
            raise ClaimReferenceError(f"{name}: długość cytatu nie odpowiada zakresowi")
        span = (source_id, start, end)
        if span in spans:
            raise ClaimReferenceError(f"{name}: powtórzony zakres dowodu")
        spans.add(span)

    strings(claim["notes"], f"{field}.notes", 0, 16, 1000)
    strings(claim["discrepancies"], f"{field}.discrepancies", 0, 16, 1000)
    human_review(claim["assessment"], f"{field}.assessment", claim=True)
    return claim


def resolve_claims(claims: list[dict], texts: dict[str, str]) -> list[dict]:
    registry = []
    for index, claim in enumerate(claims):
        covered = set()
        for number, span in enumerate(claim["evidence"]):
            text = texts[span["source_id"]]
            start, end = span["start"], span["end"]
            field = f"claims[{index}].evidence[{number}]"
            if end > len(text):
                raise ClaimReferenceError(f"{field}: zakres kończy się poza źródłem")
            if text[start:end] != span["quote"]:
                raise ClaimReferenceError(f"{field}: cytat różni się od zapisanego fragmentu")
            covered.add(span["source_id"])
        if not covered:
            status = "missing"
        elif covered != set(claim["source_ids"]):
            status = "partial"
        else:
            status = "available"
        assessment = claim["assessment"]
        if assessment and assessment["verdict"] in {"verified", "refuted"} and status != "available":
            raise ResearchError(f"claims[{index}].assessment: potrzebne są kompletne odniesienia")
        registry.append({
            **claim,
            "evidence_status": status,
            "verification_status": assessment["verdict"] if assessment else "unverified",
        })
    return registry
