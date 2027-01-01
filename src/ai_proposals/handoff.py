"""Rebuild engine inputs from the approved proposal and its live dependencies."""

from contextlib import contextmanager
from pathlib import Path

from ..research.package import require_match
from . import review
from .review_contracts import ReviewError, digest, version
from .structured import ProposalError

VERSION = 1
RESEARCH = "research_proposal"
SCRIPT = "script_proposal"


@contextmanager
def current_input(workspace: Path, proposal_id: str, kind: str, *, path: Path | None = None):
    """Keep the proposal review lock until the caller finishes using this input."""
    with review.current_import(workspace, proposal_id, path=path, kind=kind) as (export, context, original):
        revision = export["revision"]
        binding = revision["proposal"]
        try:
            manifest = review._validate_content(workspace, binding, context, revision["content"])
        except ProposalError:
            raise ReviewError("STALE: engine input dependencies are no longer current") from None
        response = original["llm_response"]
        provenance = {
            "schema_version": VERSION,
            "authorship": export["authorship"],
            "proposal_id": proposal_id,
            "proposal_schema_version": original["schema_version"],
            "proposal_package_sha256": binding["package_sha256"],
            **binding["ai_origin"],
            "llm_request_id": response["request_id"],
            "llm_request_schema_version": 1,
            "llm_request_sha256": original["sha256"]["llm_request"],
            "llm_response_schema_version": response["schema_version"],
            "llm_response_sha256": original["sha256"]["llm_response"],
            "reviewed_import_schema_version": export["schema_version"],
            "reviewed_import_sha256": digest(export),
            "state_sha256": export["state_sha256"],
            "revision": {key: value for key, value in revision.items() if key not in {
                "content", "proposal", "dependencies",
            }},
            "revision_sha256": digest(revision),
            "decision": {key: value for key, value in export["decision"].items() if key != "dependencies"},
            "dependencies": revision["dependencies"],
        }
        yield manifest, provenance


def replay_input(workspace: Path, kind: str, provenance: dict) -> dict:
    """Revalidate stored provenance against the current ledger and recover its input."""
    if not isinstance(provenance, dict):
        raise ReviewError("INVALID_IMPORT: missing AI provenance")
    version(provenance.get("schema_version"), VERSION)
    with current_input(workspace, provenance.get("proposal_id"), kind) as (manifest, expected):
        require_match(provenance, expected, "ai_provenance")
    return manifest
