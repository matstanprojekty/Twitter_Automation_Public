"""Run, publish and revalidate a local Quality Assurance Package v1."""

import argparse
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from ..research.engine import publish_directory
from ..research.package import require_identity, run_identity
from ..research.providers import ensure_directory, local_workspace, read_local
from ..research.validation import ResearchError
from ..script.package import HANDOFF_STATUS as SCRIPT_HANDOFF_STATUS
from ..subtitles.package import json_bytes
from .checks import FAIL, NOT_CHECKED, PASS, WARNING, Audit, aggregate
from .evidence import Evidence, UnstableInputs, parse_json
from .manifest import VERSION, load_manifest

INDEX = "qa-index.json"
REPORT = "technical-report.json"
FINDINGS = "findings.json"
REVIEW = "review.json"
DOCUMENTS = (REPORT, FINDINGS, REVIEW)
MAX_PACKAGE_FILE = 4 * 1024 * 1024
REVIEW_STATUS = "pending_manual_review"


class StalePackage(ResearchError):
    """The stored package no longer describes the current QA dependencies."""


def build(workspace: Path, manifest_name: str, run_id: str) -> tuple[dict[str, bytes], Evidence]:
    manifest, manifest_digest = load_manifest(workspace / "input", manifest_name)
    identity = {"schema_version": VERSION, "run_id": run_id}
    evidence = Evidence(workspace)
    evidence.read(f"input/{manifest_name}", ".json")
    if evidence.files[f"input/{manifest_name}"] != manifest_digest:
        raise UnstableInputs("QA manifest changed during inspection")
    audit = Audit(evidence, manifest)
    audit.run()
    result, checks_complete = aggregate(audit.findings)
    scope = manifest["scope"]
    handoff = "blocked_pending_manual_review" if result in (PASS, WARNING) else "blocked_technical_qa"
    state = {
        "technical_status": result,
        "required_checks_complete": checks_complete,
        "full_scope_checked": scope == "full" and checks_complete and result in (PASS, WARNING),
        "review_status": REVIEW_STATUS,
        "handoff_status": handoff,
        "production_handoff_allowed": False,
    }
    sources = {
        "manifest": {"path": f"input/{manifest_name}", "sha256": manifest_digest},
        "references": manifest["references"],
        "sha256": dict(sorted(evidence.files.items())),
        "research_approval_files": dict(sorted(evidence.approvals.items())),
        "png_integrity": audit.image_integrity,
    }
    report = {
        **identity, **state, **{key: manifest[key] for key in ("project_id", "language", "purpose", "scope")},
        "required_components": manifest["required_components"],
        "finding_counts": {status: sum(item["status"] == status for item in audit.findings)
                           for status in (PASS, WARNING, FAIL, NOT_CHECKED)},
    }
    upstream_script = audit.components.get("script", {}).get("handoff_status")
    upstream_subtitle = audit.components.get("subtitles", {}).get("package", {}).get("handoff_status")
    documents = {
        REPORT: json_bytes(report),
        FINDINGS: json_bytes({**identity, "findings": audit.findings}),
        REVIEW: json_bytes({
            **identity, **state, "status": REVIEW_STATUS, "package": INDEX,
            "upstream_script_handoff": (
                SCRIPT_HANDOFF_STATUS if upstream_subtitle == SCRIPT_HANDOFF_STATUS else upstream_script
            ),
            "upstream_subtitle_handoff": upstream_subtitle,
            "checks": ["educational_accuracy", "rights_and_provenance", "narration_and_translation",
                       "subtitle_speech_and_readability", "final_cut_and_owner_approval"],
        }),
    }
    documents[INDEX] = json_bytes({
        **identity, **state, "sources": sources,
        "artifacts": {name: sha256(data).hexdigest() for name, data in documents.items()},
    })
    if any(len(data) > MAX_PACKAGE_FILE for data in documents.values()):
        raise ResearchError("QA package file exceeds the byte limit")
    return documents, evidence


def read_directory(directory: Path, run_id: str) -> tuple[dict, dict[str, bytes]]:
    directory = local_workspace(directory)
    data = read_local(directory, INDEX, ".json", MAX_PACKAGE_FILE, "qa_index")
    index = parse_json(data, "qa_index")
    require_identity(index, {"schema_version": VERSION, "run_id": run_id}, "qa_index")
    artifacts = index.get("artifacts")
    if not isinstance(artifacts, dict) or artifacts.keys() != set(DOCUMENTS):
        raise ResearchError("QA package artifact list is invalid")
    documents = {INDEX: data}
    for name in DOCUMENTS:
        data = read_local(directory, name, ".json", MAX_PACKAGE_FILE, name)
        if sha256(data).hexdigest() != artifacts[name]:
            raise ResearchError("QA package artifact digest differs")
        documents[name] = data
    return index, documents


def produce(workspace: Path, manifest_name: str) -> Path:
    """Return a QA index even after a negative check. Engine errors raise instead."""
    try:
        workspace = local_workspace(workspace)
        run_id = uuid4().hex
        documents, evidence = build(workspace, manifest_name, run_id)
        qa_root = ensure_directory(ensure_directory(workspace / "output", "output") / "qa", "qa")
        destination = qa_root / run_id
        with TemporaryDirectory(prefix=".staged-", dir=qa_root) as stage:
            staged = Path(stage) / "package"
            staged.mkdir()
            for name, data in documents.items():
                with (staged / name).open("xb") as stream:
                    stream.write(data)
            _, actual = read_directory(staged, run_id)
            if actual != documents:
                raise ResearchError("QA package staging verification failed")
            evidence.verify()
            publish_directory(staged, destination)
        return destination / INDEX
    except OSError:
        raise ResearchError("QA engine could not read or write its local package") from None


def validate_package(workspace: Path, run_id: str) -> dict:
    """Verify stored output against a fresh run of the same contracts and evidence."""
    run_identity(run_id)
    try:
        workspace = local_workspace(workspace)
        directory = workspace / "output" / "qa" / run_id
        index, saved = read_directory(directory, run_id)
        try:
            name = index["sources"]["manifest"]["path"]
            if not isinstance(name, str) or not name.startswith("input/"):
                raise ResearchError("invalid QA manifest reference")
            expected, evidence = build(workspace, name.removeprefix("input/"), run_id)
        except (ResearchError, KeyError, TypeError):
            raise StalePackage("QA inputs cannot be revalidated") from None
        if saved != expected:
            raise StalePackage("QA package differs from the current dependencies or checks")
        evidence.verify()
        _, current = read_directory(directory, run_id)
        if current != saved:
            raise UnstableInputs("QA package changed during validation")
        return index
    except OSError:
        raise ResearchError("QA package could not be read") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run local QA checks or revalidate a QA package.")
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--manifest", help="QA manifest JSON relative to workspace/input")
    inputs.add_argument("--validate", metavar="RUN_ID")
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    args = parser.parse_args(argv)
    try:
        if args.validate:
            index = validate_package(args.workspace, args.validate)
        else:
            path = produce(args.workspace, args.manifest)
            index, _ = read_directory(path.parent, path.parent.name)
            print(f"QA run {path.parent.name}")
    except ResearchError:
        print("QA engine error: invalid manifest, stale package or local I/O failure.", file=sys.stderr)
        return 1
    print(index["technical_status"])
    return {PASS: 0, WARNING: 0, FAIL: 2, NOT_CHECKED: 3}[index["technical_status"]]


if __name__ == "__main__":
    raise SystemExit(main())
