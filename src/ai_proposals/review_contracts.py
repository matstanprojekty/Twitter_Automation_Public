"""Versioned JSON contracts for simulated proposal review."""

import json
import re
from hashlib import sha256

from ..research.manifest import check_depth, no_duplicate_members, reject_non_integer
from ..research.package import AI_PACKAGE_VERSION, APPROVAL_VERSION, PACKAGE_VERSION, run_identity
from ..research.validation import DependencyUnavailable, ResearchError, choice, identifier, iso_date, items, record, string, unique

VERSION = 1
MAX_BYTES = 1024 * 1024
PENDING = "pending_manual_review"
APPROVED = "approved"
REJECTED = "rejected"
STALE = "stale"
KINDS = ("research_proposal", "script_proposal")
STALE_REASONS = ("dependencies_changed", "original_unavailable", "revision_invalid")


class ReviewError(ResearchError):
    """Controlled error at the manual review boundary."""


class ReviewUnavailable(ReviewError, DependencyUnavailable):
    """The review registry could not be inspected."""


def json_bytes(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def digest(value):
    return sha256(json_bytes(value)).hexdigest()


def parse_document(raw):
    if len(raw) > MAX_BYTES:
        raise ReviewError("INVALID_CONTRACT: document too large")
    try:
        text = raw.decode("utf-8")
        check_depth(text)
        return json.loads(text, object_pairs_hook=no_duplicate_members,
                          parse_constant=reject_non_integer, parse_float=reject_non_integer)
    except (ValueError, RecursionError, ResearchError):
        raise ReviewError("INVALID_CONTRACT: invalid JSON document") from None


def checksum(value):
    if not re.fullmatch(r"[a-f0-9]{64}", string(value, "sha256", 64)):
        raise ReviewError("INVALID_CONTRACT: expected SHA-256")
    return value


def version(value, expected=VERSION):
    if type(value) is not int or value != expected:
        raise ReviewError("INVALID_CONTRACT: unsupported schema version")


def operator_action(value):
    action = record(value, "operator_action", "operator_id date rationale simulated")
    string(action["operator_id"], "operator_id", 160)
    iso_date(action["date"], "date")
    string(action["rationale"], "rationale", 2000)
    if type(action["simulated"]) is not bool:
        raise ReviewError("INVALID_CONTRACT: simulated must be boolean")


def validate_dependencies(value, *, allow_ai=True):
    dependencies = record(value, "dependencies", "research sources research_approvals")
    research = record(dependencies["research"], "research", "schema_version run_id bundle_sha256")
    if not allow_ai or research["schema_version"] != AI_PACKAGE_VERSION:
        version(research["schema_version"], PACKAGE_VERSION)
    else:
        version(research["schema_version"], AI_PACKAGE_VERSION)
    run_identity(research["run_id"])
    checksum(research["bundle_sha256"])
    sources = items(dependencies["sources"], "sources", 1, 32)
    for source in sources:
        record(source, "source", "source_id snapshot sha256")
        source_id = identifier(source["source_id"], "source_id")
        if source["snapshot"] != f"snapshots/source-{source_id}.txt":
            raise ReviewError("INVALID_CONTRACT: invalid source snapshot")
        checksum(source["sha256"])
    unique((source["source_id"] for source in sources), "sources")
    approvals = items(dependencies["research_approvals"], "research_approvals", 0, 128)
    for approval in approvals:
        record(approval, "research_approval", "claim_id schema_version sha256")
        identifier(approval["claim_id"], "claim_id")
        version(approval["schema_version"], APPROVAL_VERSION)
        checksum(approval["sha256"])
    unique((approval["claim_id"] for approval in approvals), "research_approvals")


def changed_fields(before, after):
    """Names of top-level content fields whose canonical JSON changed."""
    return sorted(
        key for key in before.keys() | after.keys()
        if key not in before or key not in after or digest(before[key]) != digest(after[key])
    )


def validate_revision(revision, previous):
    record(revision, "revision", (
        "schema_version proposal revision_id revision_number parent_revision_id content content_sha256 "
        "dependencies edit changed_fields"
    ))
    version(revision["schema_version"])
    proposal = record(revision["proposal"], "proposal", (
        "proposal_id package_sha256 kind project_id language purpose authorship production_handoff_allowed ai_origin"
    ))
    run_identity(proposal["proposal_id"])
    checksum(proposal["package_sha256"])
    choice(proposal["kind"], "kind", KINDS)
    identifier(proposal["project_id"], "project_id")
    choice(proposal["language"], "language", ("pl-PL", "en-US"))
    if (proposal["purpose"], proposal["authorship"]) != ("demonstration", "simulated_ai") or (
        proposal["production_handoff_allowed"] is not False
    ):
        raise ReviewError("INVALID_CONTRACT: invalid proposal classification")
    origin = record(proposal["ai_origin"], "ai_origin", "provider_id model_id origin")
    for field in ("provider_id", "model_id"):
        string(origin[field], field, 160)
    choice(origin["origin"], "origin", ("simulated",))
    run_identity(revision["revision_id"])
    content = revision["content"]
    if not isinstance(content, dict) or checksum(revision["content_sha256"]) != digest(content):
        raise ReviewError("INVALID_CONTRACT: revision content digest mismatch")
    validate_dependencies(revision["dependencies"], allow_ai=proposal["kind"] == "script_proposal")
    number = revision["revision_number"]
    if type(number) is not int:
        raise ReviewError("INVALID_CONTRACT: invalid revision number")
    if previous is None:
        if number != 1 or revision["parent_revision_id"] is not None or (
            revision["edit"] is not None or revision["changed_fields"] != []
        ):
            raise ReviewError("INVALID_CONTRACT: invalid initial revision")
        return
    operator_action(revision["edit"])
    if (number != previous["revision_number"] + 1 or revision["parent_revision_id"] != previous["revision_id"]
            or revision["revision_id"] == previous["revision_id"]
            or revision["proposal"] != previous["proposal"] or revision["dependencies"] != previous["dependencies"]
            or not revision["changed_fields"]
            or revision["changed_fields"] != changed_fields(previous["content"], content)):
        raise ReviewError("INVALID_CONTRACT: invalid revision lineage")


def validate_decision(decision, revision, previous_status):
    record(decision, "decision", (
        "schema_version decision_id revision_id content_sha256 dependencies decision action operator"
    ))
    version(decision["schema_version"])
    run_identity(decision["decision_id"])
    operator_action(decision["operator"])
    if (decision["revision_id"] != revision["revision_id"]
            or decision["content_sha256"] != revision["content_sha256"]
            or digest(decision["dependencies"]) != digest(revision["dependencies"])):
        raise ReviewError("INVALID_CONTRACT: decision refers to different reviewed data")
    allowed = {
        (PENDING, "approve", APPROVED),
        (PENDING, "reject", REJECTED),
        (APPROVED, "revoke", REJECTED),
    }
    choice(decision["action"], "action", ("approve", "reject", "revoke"))
    choice(decision["decision"], "decision", (APPROVED, REJECTED))
    if (previous_status, decision["action"], decision["decision"]) not in allowed:
        raise ReviewError("INVALID_TRANSITION: decision is unavailable in the current state")


def validate_review(review, previous):
    record(review, "review", "schema_version revision decision status stale_reason")
    version(review["schema_version"])
    status, revision, decision = review["status"], review["revision"], review["decision"]
    choice(status, "status", (PENDING, APPROVED, REJECTED, STALE))
    if status == STALE:
        choice(review["stale_reason"], "stale_reason", STALE_REASONS)
        if previous is None or previous["status"] == STALE or digest(review) != digest({
            **previous, "status": STALE, "stale_reason": review["stale_reason"],
        }):
            raise ReviewError("INVALID_TRANSITION: invalid stale review")
        return
    if review["stale_reason"] is not None or (previous and previous["status"] == STALE):
        raise ReviewError("INVALID_TRANSITION: stale review cannot be reopened")
    if status == PENDING:
        if decision is not None:
            raise ReviewError("INVALID_CONTRACT: pending revision contains a decision")
        validate_revision(revision, previous["revision"] if previous else None)
        return
    if previous is None or digest(revision) != digest(previous["revision"]):
        raise ReviewError("INVALID_TRANSITION: decision changed the reviewed revision")
    validate_decision(decision, revision, previous["status"])
    if status != decision["decision"]:
        raise ReviewError("INVALID_CONTRACT: review status differs from decision")
