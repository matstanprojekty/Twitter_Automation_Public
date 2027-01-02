"""Manual review API and a guarded, demonstration-only import boundary."""

import json
import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from ..research.engine import publish_directory
from ..research.manifest import MAX_MANIFEST_BYTES, validate_manifest as validate_research_manifest
from ..research.package import _copy_json
from ..research.providers import ensure_directory, local_workspace, read_local
from ..research.validation import DependencyUnavailable, ResearchError
from ..script.manifest import validate_manifest as validate_script_manifest
from ..script.package import approval_digest
from . import engine, review_storage as storage
from .review_contracts import (
    APPROVED, MAX_BYTES, PENDING, REJECTED, STALE, VERSION, ReviewError,
    changed_fields, checksum, digest, json_bytes, operator_action, parse_document,
)
from .structured import Code, ProposalError

IMPORT_NAMESPACE = "reviewed-ai-imports"
IMPORT_FILE = "reviewed-import-package.json"


def show(workspace: Path, proposal_id: str) -> dict:
    """Show the immutable AI Proposal Package, independently of review registration."""
    return engine.load(workspace, proposal_id)


def _inputs(workspace, proposal_id):
    package, package_sha256, context = engine.load_snapshot(workspace, proposal_id)
    research, _, sources, _ = context
    binding = {key: package["proposal"][key] for key in (
        "proposal_id", "kind", "project_id", "language", "purpose", "authorship", "production_handoff_allowed",
    )}
    binding["package_sha256"] = package_sha256
    binding["ai_origin"] = {key: package["llm_response"][key] for key in ("provider_id", "model_id", "origin")}
    dependencies = {
        "research": package["research"],
        "sources": sources,
        "research_approvals": [
            {"claim_id": claim_id, "schema_version": approval["schema_version"], "sha256": approval_digest(dict(approval))}
            for claim_id, approval in sorted(research.approvals.items())
        ],
    }
    return binding, dependencies, context, package


def _validate_content(workspace, binding, context, content):
    research, inputs, sources, decisions = context
    if binding["kind"] == "research_proposal":
        draft = engine._research_draft(content, research, sources)
        manifest = _copy_json({key: research.brief[key] for key in (
            "project_id", "topic", "educational_goal", "audience", "research_questions", "scope", "reporting",
        )})
        manifest["schema_version"] = 1
        manifest["target_languages"] = [binding["language"]]
        manifest["reporting"]["language"] = binding["language"]
        manifest["sources"] = [
            {**_copy_json({key: value for key, value in source.items()
                           if key not in {"snapshot", "bytes", "metadata_status"}}),
             "local_path": source["snapshot"]}
            for source in research.sources
        ]
        manifest["claims"] = [
            {key: claim[key] for key in engine.CLAIM_FIELDS.split()} | {"assessment": None}
            for claim in draft["claims"]
        ]
        manifest = validate_research_manifest(manifest)
    else:
        engine._script_draft(workspace, content, inputs, decisions, reloading=True)
        manifest = validate_script_manifest({
            **content, "schema_version": 1, "purpose": "demonstration", "language": binding["language"],
            "research": {key: inputs["research"][key] for key in ("run_id", "bundle_sha256")},
        })
    raw = json_bytes(manifest)
    if len(raw) > MAX_MANIFEST_BYTES:
        raise ReviewError("INVALID_CONTRACT: manifest exceeds the engine size limit")
    parse_document(raw)
    return manifest


def _original_content(package):
    # load_snapshot has already validated and replayed the structured response.
    return json.loads(package["llm_response"]["content"])["content"]


def _revision(binding, dependencies, content, *, previous=None, edit=None):
    return {
        "schema_version": VERSION, "proposal": binding, "dependencies": dependencies,
        "revision_id": uuid4().hex, "revision_number": 1 if previous is None else previous["revision_number"] + 1,
        "parent_revision_id": None if previous is None else previous["revision_id"],
        "content": content, "content_sha256": digest(content), "edit": edit,
        "changed_fields": [] if previous is None else changed_fields(previous["content"], content),
    }


def _pending(revision):
    return {"schema_version": VERSION, "revision": revision, "decision": None, "status": PENDING, "stale_reason": None}


def register(workspace: Path, proposal_id: str) -> dict:
    """Explicitly open a review at revision 1 using the original AI content."""
    binding, dependencies, context, package = _inputs(workspace, proposal_id)
    content = _original_content(package)
    _validate_content(workspace, binding, context, content)
    return storage.initialize(storage.directory(workspace, proposal_id, create=True),
                              _pending(_revision(binding, dependencies, content)))


def _live(workspace, proposal_id, history):
    try:
        binding, dependencies, context, package = _inputs(workspace, proposal_id)
    except ProposalError as exc:
        return ("dependencies_changed" if exc.code is Code.STALE else "original_unavailable"), None
    initial = history[0]["review"]["revision"]
    if binding != initial["proposal"]:
        return "original_unavailable", None
    if json_bytes(_original_content(package)) != json_bytes(initial["content"]):
        raise ReviewError("INVALID_STATE: initial revision differs from the original proposal")
    if dependencies != initial["dependencies"]:
        return "dependencies_changed", None
    try:
        for event in history:
            snapshot = event["review"]
            if snapshot["status"] == PENDING:
                _validate_content(workspace, binding, context, snapshot["revision"]["content"])
    except ProposalError as exc:
        if exc.code is Code.STALE:
            return "dependencies_changed", None
        raise ReviewError("INVALID_STATE: invalid content in revision history") from None
    except DependencyUnavailable:
        raise
    except ResearchError:
        raise ReviewError("INVALID_STATE: invalid content in revision history") from None
    return None, (context, package)


@contextmanager
def _current(workspace, proposal_id, *, kind=None):
    with storage.transaction(storage.directory(workspace, proposal_id)) as db:
        history = storage.read_history(db, proposal_id)
        if kind is not None and history[0]["review"]["revision"]["proposal"]["kind"] != kind:
            raise ReviewError("INVALID_IMPORT: proposal does not target this engine")
        review = history[-1]["review"]
        reason, inputs = _live(workspace, proposal_id, history)
        if reason and review["status"] != STALE:
            history.append(storage.append(db, proposal_id, history, {
                **review, "status": STALE, "stale_reason": reason,
            }))
            # Persist the invalidation even if the requested operation reports a failure.
            db.execute("COMMIT")
        yield db, history, inputs


def _require_current(current, expected_state_sha256):
    if current["review"]["status"] == STALE:
        raise ReviewError("STALE: review dependencies or original are no longer current")
    if checksum(expected_state_sha256) != current["state_sha256"]:
        raise ReviewError("STALE_STATE: the review changed since it was read")
    return current["review"]


def status(workspace: Path, proposal_id: str) -> dict:
    """Return the latest review and its optimistic concurrency token."""
    with _current(workspace, proposal_id) as (_, history, _):
        return history[-1]


def history(workspace: Path, proposal_id: str) -> list[dict]:
    """Return validated historical snapshots, oldest first."""
    with _current(workspace, proposal_id) as (_, events, _):
        return events


def validate_revision(workspace: Path, proposal_id: str, content: dict, *, expected_state_sha256: str) -> dict:
    """Validate proposed content and return its digest and top-level changes."""
    with _current(workspace, proposal_id) as (_, events, inputs):
        previous = _require_current(events[-1], expected_state_sha256)["revision"]
        _validate_content(workspace, previous["proposal"], inputs[0], content)
        return {"content_sha256": digest(content), "changed_fields": changed_fields(previous["content"], content)}


def revise(workspace: Path, proposal_id: str, content: dict, *, expected_state_sha256: str, operator: dict) -> dict:
    """Save a fresh pending revision, with an explicit human edit record."""
    operator_action(operator)
    with _current(workspace, proposal_id) as (db, events, inputs):
        previous = _require_current(events[-1], expected_state_sha256)["revision"]
        _validate_content(workspace, previous["proposal"], inputs[0], content)
        revision = _revision(previous["proposal"], previous["dependencies"], content, previous=previous, edit=operator)
        return storage.append(db, proposal_id, events, _pending(revision))


def decide(
    workspace: Path, proposal_id: str, *, expected_state_sha256: str,
    revision_id: str, content_sha256: str, action: str, operator: dict,
) -> dict:
    """Record a manual approval, rejection or revocation for the exact reviewed content."""
    operator_action(operator)
    with _current(workspace, proposal_id) as (db, events, _):
        review = _require_current(events[-1], expected_state_sha256)
        revision = review["revision"]
        if revision_id != revision["revision_id"] or checksum(content_sha256) != revision["content_sha256"]:
            raise ReviewError("STALE_STATE: decision does not identify the current content")
        decision = {
            "schema_version": VERSION, "decision_id": uuid4().hex, "revision_id": revision_id,
            "content_sha256": content_sha256, "dependencies": revision["dependencies"],
            "action": action, "decision": APPROVED if action == "approve" else REJECTED, "operator": operator,
        }
        return storage.append(db, proposal_id, events, {**review, "decision": decision, "status": decision["decision"]})


def _import_document(current):
    review = current["review"]
    if review["status"] == STALE:
        raise ReviewError("STALE: review dependencies or original are no longer current")
    if review["status"] != APPROVED:
        raise ReviewError("IMPORT_BLOCKED: current revision requires an approval")
    revision = review["revision"]
    return {
        "schema_version": VERSION, "format": "reviewed_import_package",
        "state_sha256": current["state_sha256"], "revision": revision,
        "decision": review["decision"], "review_status": APPROVED, "purpose": "demonstration",
        "production_handoff_allowed": False, "authorship": "simulated_ai",
    }


def _publish_import(staged, destination, expected):
    identity = staged.lstat()
    try:
        publish_directory(staged, destination)
    except (OSError, ResearchError):
        raise ReviewError("INVALID_IMPORT: could not publish import package") from None

    try:
        if os.path.samestat(identity, destination.lstat()) and (
            read_local(destination, IMPORT_FILE, ".json", MAX_BYTES, IMPORT_FILE) == expected
        ):
            return
    except (OSError, ResearchError):
        pass

    # Leave the destination untouched. Its name may already refer to another directory.
    raise ReviewError(f"INVALID_IMPORT: published export failed verification (export {destination.name})")


def prepare_import(workspace: Path, proposal_id: str, *, expected_state_sha256: str) -> Path:
    """Publish and verify a local export of the currently approved revision."""
    with _current(workspace, proposal_id) as (_, events, _):
        _require_current(events[-1], expected_state_sha256)
        raw = json_bytes(_import_document(events[-1]))
    parse_document(raw)
    output = ensure_directory(local_workspace(workspace) / "output" / IMPORT_NAMESPACE, IMPORT_NAMESPACE)
    path = output / uuid4().hex
    try:
        with TemporaryDirectory(prefix=".staging-", dir=output) as temporary:
            staged = Path(temporary) / "package"
            staged.mkdir()
            with (staged / IMPORT_FILE).open("xb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            readback = read_local(staged, IMPORT_FILE, ".json", MAX_BYTES, IMPORT_FILE)
            if readback != raw:
                raise ReviewError("INVALID_IMPORT: export readback differed")
            # Hold the writer lock through the rename and verification at the final path.
            with _current(workspace, proposal_id) as (_, events, _):
                current = events[-1]
                _require_current(current, expected_state_sha256)
                expected = json_bytes(_import_document(current))
                if read_local(staged, IMPORT_FILE, ".json", MAX_BYTES, IMPORT_FILE) != expected:
                    raise ReviewError("INVALID_IMPORT: export differs from the current approved state")
                _publish_import(staged, path, expected)
    except OSError:
        raise ReviewError("INVALID_IMPORT: could not write import package") from None
    return path / IMPORT_FILE


@contextmanager
def current_import(workspace: Path, proposal_id: str, *, path: Path | None = None, kind: str | None = None):
    """Reconstruct the live import under the review lock and optionally check the export."""
    with _current(workspace, proposal_id, kind=kind) as (_, events, inputs):
        expected = _import_document(events[-1])
        if path is not None:
            directory = local_workspace(path.parent)
            raw = read_local(directory, path.name, ".json", MAX_BYTES, IMPORT_FILE)
            parse_document(raw)
            if raw != json_bytes(expected):
                raise ReviewError("INVALID_IMPORT: package differs from the current approved revision and decision")
        yield expected, *inputs


def validate_import(workspace: Path, proposal_id: str, path: Path) -> dict:
    """Return the current reviewed package after checking all bytes and live dependencies."""
    if path is None:
        raise ReviewError("INVALID_IMPORT: required Reviewed Import Package path")
    with current_import(workspace, proposal_id, path=path) as (expected, _, _):
        return expected
