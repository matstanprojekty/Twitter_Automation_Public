"""Content-free technical reports and decisions queued for human review."""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def write_json(path: Path, data: dict, *, replace: bool = False) -> None:
    # One producer owns each run directory. Replacing a record is explicit.
    temporary = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=path.parent,
            prefix=f".{path.name}-", suffix=".tmp", delete=False,
        ) as stream:
            temporary = Path(stream.name)
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        if not replace:
            try:
                path.lstat()
            except FileNotFoundError:
                pass
            else:
                raise FileExistsError("Artefakt przebiegu już istnieje")
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def technical_report(identity: dict, questions: list, sources: list, claims: list, issues: list) -> dict:
    return {
        **identity,
        "status": "passed",
        "source_count": len(sources),
        "source_bytes": sum(source["bytes"] for source in sources),
        "question_count": len(questions),
        "claim_count": len(claims),
        "evidence_count": sum(len(claim["evidence"]) for claim in claims),
        "manual_issue_count": len(issues),
    }


def review_issues(questions: list[dict], sources: list[dict], claims: list[dict]) -> list[dict]:
    issues = []
    covered_questions = {claim["question_id"] for claim in claims}
    for question in questions:
        if question["question_id"] not in covered_questions:
            issues.append({"code": "no_claims", "question_id": question["question_id"]})
    for source in sources:
        if source["metadata_status"] == "declared":
            issues.append({"code": "metadata_review_required", "source_id": source["source_id"]})
        if source["rights"] is None:
            issues.append({"code": "rights_unknown", "source_id": source["source_id"]})
    for claim in claims:
        claim_id = claim["claim_id"]
        if claim["evidence_status"] != "available":
            issues.append({"code": f"evidence_{claim['evidence_status']}", "claim_id": claim_id})
        if claim["verification_status"] in {"unverified", "inconclusive"}:
            issues.append({"code": "assessment_required", "claim_id": claim_id})
        if claim["discrepancies"]:
            issues.append({"code": "declared_discrepancy", "claim_id": claim_id})
    return issues
