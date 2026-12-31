"""Run the offline NAS vs. SAN review and import demonstration in PL and EN."""

import argparse
import json
from pathlib import Path

from ..llm.contracts import Language, Purpose
from ..research.approval import record_approval
from ..research.demo import run_demo as run_research
from ..research.package import validate_package
from . import review
from .demo import fixture, submit
from .review_contracts import ReviewError

OPERATOR = {
    "operator_id": "simulated-nas-san-operator", "date": "2026-12-30",
    "rationale": "Simulated operator action / Symulowana czynność operatora NAS vs. SAN",
    "simulated": True,
}


def _decision(workspace, proposal_id, current, action):
    revision = current["review"]["revision"]
    return review.decide(
        workspace, proposal_id, expected_state_sha256=current["state_sha256"], revision_id=revision["revision_id"],
        content_sha256=revision["content_sha256"], action=action, operator=OPERATOR,
    )


def _research_decision(workspace, run_id, claim_id, decision):
    package = validate_package(workspace, run_id)
    return record_approval(
        workspace, run_id, claim_id, bundle_sha256=package.bundle_sha256,
        purpose="demonstration", reviewer=OPERATOR["operator_id"], decision=decision,
        decision_date=OPERATOR["date"], rationale=OPERATOR["rationale"],
    )


def _blocked(label, expected, operation, *args, **kwargs):
    try:
        operation(*args, **kwargs)
    except ReviewError as exc:
        if not str(exc).startswith(expected + ":"):
            raise
        print(f"simulated {label}: {expected}")
    else:
        raise RuntimeError(f"Unexpected acceptance in demo case {label}")


def run_demo(workspace: Path) -> None:
    for language in Language:
        run_id = run_research(workspace).parent.name
        for claim_id in ("access-model", "file-protocols"):
            _research_decision(workspace, run_id, claim_id, "approved")
        targets = {}
        for purpose in Purpose:
            content = fixture(purpose, language)
            path = submit(workspace, run_id, purpose, language, json.dumps(content))
            proposal_id = path.parent.name
            registered = review.register(workspace, proposal_id)
            draft = content["content"]
            if purpose is Purpose.RESEARCH_PROPOSAL:
                draft["claims"][0]["notes"].append(
                    "Uściślono zakres demonstracji." if language is Language.POLISH else "Clarified demo scope."
                )
            else:
                draft["title"] += " (demonstracja)" if language is Language.POLISH else " (demo)"
            revised = review.revise(
                workspace, proposal_id, draft, expected_state_sha256=registered["state_sha256"], operator=OPERATOR,
            )
            approved = _decision(workspace, proposal_id, revised, "approve")
            exported = review.prepare_import(workspace, proposal_id, expected_state_sha256=approved["state_sha256"])
            package = review.validate_import(workspace, proposal_id, exported)
            assert package["authorship"] == "simulated_ai" and package["production_handoff_allowed"] is False
            assert package["format"] == "reviewed_import_package" and "manifest" not in package
            print(f"simulated {language} {purpose}: {proposal_id} revision 2 approved ({package['authorship']})")
            print(f"simulated {language} Reviewed Import Package: {exported}")
            targets[purpose] = proposal_id, approved, exported, draft

        proposal_id, approved, exported, draft = targets[Purpose.RESEARCH_PROPOSAL]
        draft["claims"][0]["notes"].append("030A.2")
        pending = review.revise(
            workspace, proposal_id, draft, expected_state_sha256=approved["state_sha256"], operator=OPERATOR,
        )
        _blocked(f"{language} edited after approval", "IMPORT_BLOCKED", review.validate_import,
                 workspace, proposal_id, exported)
        rejected = _decision(workspace, proposal_id, pending, "reject")
        _blocked(f"{language} rejected", "IMPORT_BLOCKED", review.prepare_import, workspace, proposal_id,
                 expected_state_sha256=rejected["state_sha256"])

        proposal_id, approved, exported, _ = targets[Purpose.SCRIPT_PROPOSAL]
        _decision(workspace, proposal_id, approved, "revoke")
        _blocked(f"{language} revoked", "IMPORT_BLOCKED", review.validate_import, workspace, proposal_id, exported)

        purpose = Purpose.SCRIPT_PROPOSAL
        path = submit(workspace, run_id, purpose, language, json.dumps(fixture(purpose, language)))
        proposal_id = path.parent.name
        approved = _decision(workspace, proposal_id, review.register(workspace, proposal_id), "approve")
        exported = review.prepare_import(workspace, proposal_id, expected_state_sha256=approved["state_sha256"])
        _research_decision(workspace, run_id, "access-model", "rejected")
        stale = review.status(workspace, proposal_id)
        assert stale["review"]["status"] == "stale" and stale["review"]["decision"]["decision"] == "approved"
        _blocked(f"{language} dependency changed", "STALE", review.validate_import, workspace, proposal_id, exported)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the simulated NAS vs. SAN operator review demo.")
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    args = parser.parse_args(argv)
    run_demo(args.workspace)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
