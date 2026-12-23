"""Explicit local recording of an operator's decision about a research claim."""

import argparse
import sys
from datetime import date
from pathlib import Path

from .package import APPROVAL_VERSION, validate_decision, validate_package
from .providers import ensure_directory, local_workspace
from .report import write_json
from .validation import ResearchError, identifier


def record_approval(
    workspace: Path, run_id: str, claim_id: str, *,
    bundle_sha256: str, purpose: str, reviewer: str, decision: str, decision_date: str, rationale: str,
) -> Path:
    identifier(claim_id, "approval.claim_id")
    try:
        workspace = local_workspace(workspace)
        package = validate_package(workspace, run_id)
        claim = next((claim for claim in package.claims if claim["claim_id"] == claim_id), None)
        if claim is None:
            raise ResearchError("approval.claim_id: nieznane twierdzenie")
        payload = {
            "schema_version": APPROVAL_VERSION,
            "run_id": run_id,
            "claim_id": claim_id,
            "bundle_sha256": bundle_sha256,
            "purpose": purpose,
            "reviewer": reviewer,
            "decision": decision,
            "date": decision_date,
            "rationale": rationale,
        }
        validate_decision(payload, package, claim)
        directory = ensure_directory(workspace / "review" / run_id / "approvals", "approvals")
        path = directory / f"claim-{claim_id}.json"
        write_json(path, payload, replace=True)
        return path
    except OSError:
        raise ResearchError(
            "approval: nie można bezpiecznie zapisać decyzji. "
            "Ponownie zwaliduj pakiet i odczytaj aktualny stan przed kolejną decyzją."
        ) from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Zapisz lokalną decyzję operatora o twierdzeniu.")
    parser.add_argument("run_id")
    parser.add_argument("claim_id")
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    parser.add_argument("--bundle-sha256", required=True, help="SHA-256 przejrzanego research-index.json")
    parser.add_argument("--purpose", required=True, choices=("demonstration", "production"))
    parser.add_argument("--reviewer", required=True)
    parser.add_argument("--decision", required=True, choices=("approved", "rejected"))
    parser.add_argument("--date", default=date.today().isoformat())
    parser.add_argument("--rationale", required=True)
    args = parser.parse_args(argv)
    try:
        print(record_approval(
            args.workspace, args.run_id, args.claim_id, bundle_sha256=args.bundle_sha256,
            purpose=args.purpose, reviewer=args.reviewer, decision=args.decision, decision_date=args.date,
            rationale=args.rationale,
        ))
    except ResearchError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
