"""Demonstrate the local NAS vs. SAN engine handoff in Polish and English."""

import argparse
import json
from pathlib import Path

from ..llm.contracts import Language, Purpose
from ..research import engine as research
from ..research.demo import run_demo as seed_research
from ..research.package import validate_package as validate_research
from ..research.validation import ResearchError
from ..script import engine as script
from ..script.package import HANDOFF_STATUS, validate_package as validate_script
from . import review
from .demo import fixture, submit
from .review_contracts import json_bytes
from .review_demo import OPERATOR, _decision, _research_decision
from .structured import Code, ProposalError


def draft_fixture(purpose, language):
    draft = fixture(purpose, language)
    if purpose is Purpose.SCRIPT_PROPOSAL:
        scene = draft["content"]["scenes"][1]
        scene["claim_ids"] = ["access-model"]
        scene["narration"] = (
            "NAS udostępnia pliki, a SAN zapewnia dostęp do pamięci blokowej."
            if language is Language.POLISH else "NAS shares files. A SAN gives hosts access to block storage."
        )
    return draft


def prepare_reviewed(workspace, run_id, purpose, language):
    draft = draft_fixture(purpose, language)
    proposal_id = submit(workspace, run_id, purpose, language, json.dumps(draft)).parent.name
    initial = review.register(workspace, proposal_id)
    content = draft["content"]
    if purpose is Purpose.RESEARCH_PROPOSAL:
        content["claims"][0]["notes"].append(
            "Uściślono zakres demonstracji." if language is Language.POLISH else "Clarified demo scope."
        )
    else:
        content["title"] += " (demonstracja)" if language is Language.POLISH else " (demo)"
    revised = review.revise(
        workspace, proposal_id, content, expected_state_sha256=initial["state_sha256"], operator=OPERATOR,
    )
    approved = _decision(workspace, proposal_id, revised, "approve")
    path = review.prepare_import(workspace, proposal_id, expected_state_sha256=approved["state_sha256"])
    return proposal_id, path, approved


def expect_blocked(label, code, operation):
    try:
        operation()
    except (ResearchError, ProposalError) as exc:
        if code not in str(exc):
            raise
        print(f"  {label} [{code}]")
    else:
        raise RuntimeError(f"Unexpected acceptance in demo case {label}")


def run_demo(workspace: Path) -> None:
    pipeline_runs = set(workspace.glob("output/pipeline/*"))
    for language in Language:
        base_id = seed_research(workspace).parent.name
        research_id, research_export, _ = prepare_reviewed(workspace, base_id, Purpose.RESEARCH_PROPOSAL, language)
        research_run = research.import_reviewed(workspace, research_id, research_export).parent.name
        bundle = validate_research(workspace, research_run)
        claim = bundle.claims[0]
        assert claim["verification_status"] == "unverified" and not bundle.approvals
        print(f"{language} simulated Research proposal {research_id}, edited and approved")
        print(f"  Research v{bundle.brief['schema_version']} run {research_run}: unverified, pending Research Approval")
        expect_blocked("Script requires Research Approval", str(Code.REFERENCE), lambda: submit(
            workspace, research_run, Purpose.SCRIPT_PROPOSAL, language,
            json.dumps(draft_fixture(Purpose.SCRIPT_PROPOSAL, language)),
        ))
        _research_decision(workspace, research_run, claim["claim_id"], "approved")
        print(f"  Separate simulated Research Approval: {claim['claim_id']}")

        script_id, script_export, approved = prepare_reviewed(workspace, research_run, Purpose.SCRIPT_PROPOSAL, language)
        script_run = script.import_reviewed(workspace, script_id, script_export).parent.name
        package = validate_script(workspace, script_run)
        for document in (bundle.brief, package):
            origin = document["ai_provenance"]
            assert origin["authorship"] == "simulated_ai" and origin["revision"]["edit"]["simulated"]
            assert origin["revision"]["revision_number"] == 2 and origin["decision"]["decision"] == "approved"
            assert document["production_handoff_allowed"] is False
        assert package["authorship"] == "simulated_ai" and package["handoff_status"] == HANDOFF_STATUS
        assert set(workspace.glob("output/pipeline/*")) == pipeline_runs
        print(f"{language} simulated Script proposal {script_id}, edited and approved")
        print(f"  Script v{package['schema_version']} run {script_run}: {HANDOFF_STATUS}")
        print("  Both runs retain simulated_ai, revision 2 and production_handoff_allowed=false")

        mismatch = script_export.with_name("demo-mismatch.json")
        document = review.validate_import(workspace, script_id, script_export)
        document["revision"]["content_sha256"] = "0" * 64
        with mismatch.open("xb") as stream:
            stream.write(json_bytes(document))
        expect_blocked("Mismatched revision digest", "INVALID_IMPORT",
                       lambda: script.import_reviewed(workspace, script_id, mismatch))
        expect_blocked("Wrong engine", "INVALID_IMPORT",
                       lambda: script.import_reviewed(workspace, research_id, research_export))
        _decision(workspace, script_id, approved, "revoke")
        expect_blocked("Revoked export", "IMPORT_BLOCKED",
                       lambda: script.import_reviewed(workspace, script_id, script_export))
        expect_blocked("Revoked Script run", "IMPORT_BLOCKED", lambda: validate_script(workspace, script_run))

        stale_id, stale_export, _ = prepare_reviewed(workspace, research_run, Purpose.SCRIPT_PROPOSAL, language)
        _research_decision(workspace, research_run, claim["claim_id"], "rejected")
        expect_blocked("Changed Research Approval", "STALE",
                       lambda: script.import_reviewed(workspace, stale_id, stale_export))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    args = parser.parse_args(argv)
    run_demo(args.workspace)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
