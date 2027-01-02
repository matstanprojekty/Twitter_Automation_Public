"""Build and validate pending-review script packages against current research."""

import json
from hashlib import sha256
from pathlib import Path

from ..research.package import read_object, require_match, run_identity, validate_package as validate_research
from ..research.providers import local_workspace
from ..research.validation import DependencyUnavailable, ResearchError
from .manifest import VERSION, estimated_narration_total, validate_manifest

INDEX = "script-index.json"
PACKAGE = "script-package.json"
REPORT = "technical-report.json"
REVIEW = "review.json"
FILES = (PACKAGE, REPORT, REVIEW)
MAX_ARTIFACT_BYTES = 2 * 1024 * 1024
AI_PACKAGE_VERSION = 2
REVIEW_STATUS = "pending_manual_review"
HANDOFF_STATUS = "blocked_pending_script_review"


def script_identity(run_id: str, *, version: int = VERSION) -> dict:
    run_identity(run_id)
    return {"schema_version": version, "run_id": run_id}


def approval_digest(decision: dict) -> str:
    data = json.dumps(decision, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return sha256(data.encode("ascii")).hexdigest()


def research_references(workspace: Path, manifest: dict) -> tuple[dict, list, list]:
    reference = manifest["research"]
    research = validate_research(workspace, reference["run_id"])
    if research.bundle_sha256 != reference["bundle_sha256"]:
        raise ResearchError("research.bundle_sha256: scenariusz dotyczy innej wersji pakietu")
    if research.brief["purpose"] != manifest["purpose"]:
        raise ResearchError("purpose: niezgodne przeznaczenie pakietu Research Engine")
    if manifest["language"] not in research.brief["target_languages"]:
        raise ResearchError("language: język spoza zakresu pakietu Research Engine")

    claims = {claim["claim_id"]: claim for claim in research.claims}
    if manifest["purpose"] == "production":
        approved = {claim["claim_id"] for claim in research.approved_for_production}
    else:
        # Research validation already checks eligibility and purpose of every demo decision.
        approved = {claim_id for claim_id, status in research.approval_statuses.items() if status == "approved"}

    claim_ids = dict.fromkeys(claim_id for scene in manifest["scenes"] for claim_id in scene["claim_ids"])
    references = []
    source_ids = {}
    for claim_id in claim_ids:
        if claim_id not in claims:
            raise ResearchError("claim_ids: nieznane twierdzenie")
        if claim_id not in approved:
            raise ResearchError("claim_ids: brak dopuszczalnej decyzji Research Approval")
        claim = research.claim_working_copy(claim_id)
        decision = dict(research.approvals[claim_id])
        references.append({
            "claim_id": claim_id,
            "source_ids": claim["source_ids"],
            "evidence_spans": [
                {key: evidence[key] for key in ("source_id", "start", "end")}
                for evidence in claim["evidence"]
            ],
            "approval_schema_version": decision["schema_version"],
            "approval_sha256": approval_digest(decision),
        })
        source_ids.update(dict.fromkeys(claim["source_ids"]))

    sources = {source["source_id"]: source for source in research.sources}
    provenance = {
        **reference,
        "schema_version": research.brief["schema_version"],
        "project_id": research.brief["project_id"],
        "purpose": research.brief["purpose"],
    }
    return provenance, references, [
        {key: sources[source_id][key] for key in ("source_id", "snapshot", "sha256")}
        for source_id in source_ids
    ]


def build_documents(workspace: Path, identity: dict, manifest: dict, *, ai_provenance: dict | None = None) -> dict:
    provenance, claims, sources = research_references(workspace, manifest)
    package = {
        **identity,
        "manifest": manifest,
        "research_provenance": provenance,
        "claim_references": claims,
        "source_references": sources,
        "authorship": "manual" if ai_provenance is None else "simulated_ai",
        "review_status": REVIEW_STATUS,
        "handoff_status": HANDOFF_STATUS,
        **({"ai_provenance": ai_provenance, "production_handoff_allowed": False}
           if ai_provenance is not None else {}),
    }
    report = {
        **identity,
        "status": "passed",
        "scene_count": len(manifest["scenes"]),
        "claim_count": len(claims),
        "source_count": len(sources),
        "estimated_total_narration_seconds": estimated_narration_total(manifest["scenes"]),
    }
    review = {
        **identity,
        "status": REVIEW_STATUS,
        "package": PACKAGE,
        "scene_ids": [scene["id"] for scene in manifest["scenes"]],
        "checks": ["factual_accuracy", "paraphrases_and_language", "visual_instructions", "pacing"],
    }
    return {PACKAGE: package, REPORT: report, REVIEW: review}


def build_index(identity: dict, manifest: dict, hashes: dict) -> dict:
    return {
        **identity,
        "package": PACKAGE,
        "technical_report": REPORT,
        "review": REVIEW,
        "purpose": manifest["purpose"],
        "language": manifest["language"],
        "scene_ids": [scene["id"] for scene in manifest["scenes"]],
        "technical_status": "passed",
        "review_status": REVIEW_STATUS,
        "handoff_status": HANDOFF_STATUS,
        "sha256": hashes,
    }


def validate_directory(workspace: Path, directory: Path, run_id: str, *, planned: dict | None = None) -> dict:
    """Check a complete on-disk package, optionally against the producer's original plan."""
    directory = local_workspace(directory)
    index, _ = read_object(directory, INDEX, INDEX)
    version = index.get("schema_version")
    if type(version) is not int or version not in (VERSION, AI_PACKAGE_VERSION):
        raise ResearchError("script_index.schema_version: nieobsługiwana wersja")
    identity = script_identity(run_id, version=version)
    documents = {}
    hashes = {}
    for name in FILES:
        documents[name], hashes[name] = read_object(directory, name, name, MAX_ARTIFACT_BYTES)
    manifest = validate_manifest(documents[PACKAGE].get("manifest"))
    require_match(index, build_index(identity, manifest, hashes), INDEX)
    ai_provenance = None
    if version == AI_PACKAGE_VERSION:
        from ..ai_proposals.handoff import SCRIPT, replay_input

        ai_provenance = documents[PACKAGE].get("ai_provenance")
        require_match(manifest, replay_input(workspace, SCRIPT, ai_provenance), "reviewed script manifest")
    expected = build_documents(workspace, identity, manifest, ai_provenance=ai_provenance)
    for name in FILES:
        require_match(documents[name], expected[name], name)
        if planned is not None:
            require_match(documents[name], planned[name], name)
    return documents[PACKAGE]


def validate_package(workspace: Path, run_id: str) -> dict:
    """Return a checked package snapshot for manual review."""
    run_identity(run_id)
    try:
        workspace = local_workspace(workspace)
        return validate_directory(workspace, workspace / "output" / "script" / run_id, run_id)
    except PermissionError:
        raise DependencyUnavailable("script_package: brak dostępu do artefaktów") from None
    except OSError:
        raise ResearchError("script_package: nie można bezpiecznie odczytać artefaktów") from None
