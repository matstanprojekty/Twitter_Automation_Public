"""Offline Research Engine CLI and atomic local handoff."""

import argparse
import sys
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from .claims import resolve_claims
from .manifest import load_manifest
from .package import (
    AI_PACKAGE_VERSION, HANDOFF_STATUS, OUTPUT_FILES, PACKAGE_VERSION, REVIEW_STATUS,
    package_payload, read_object, require_identity, require_match, run_identity, validate_contents, validate_package,
)
from .providers import LocalSourceProvider, SourceProvider, ensure_directory, local_workspace
from .report import review_issues, technical_report, write_json
from .sources import snapshot_sources
from .validation import ResearchError


def publish_directory(staged: Path, destination: Path) -> None:
    # The exclusively created processing directory reserves this run ID.
    # lstat also detects dangling links at the destination.
    try:
        destination.lstat()
    except FileNotFoundError:
        staged.rename(destination)
        return
    raise ResearchError("handoff: docelowy katalog przebiegu jest zajęty")


def produce(
    workspace: Path, manifest_name: str, *, provider: SourceProvider | None = None,
) -> Path:
    return _produce(workspace, manifest_name, provider=provider)


def import_reviewed(workspace: Path, proposal_id: str, package_path: Path) -> Path:
    """Create an independent pending-review Research run from a current approved export."""
    if package_path is None:
        raise ResearchError("INVALID_IMPORT: required Reviewed Import Package path")
    return _produce(workspace, None, reviewed=(proposal_id, package_path))


def _produce(
    workspace: Path, manifest_name: str | None, *, provider: SourceProvider | None = None,
    reviewed: tuple[str, Path] | None = None,
) -> Path:
    from ..ai_proposals.handoff import RESEARCH, current_input

    try:
        workspace = local_workspace(workspace, create=True)
        processing = ensure_directory(workspace / "processing", "processing")
        run_id = uuid4().hex
        work = processing / run_id
        work.mkdir()
    except OSError:
        raise ResearchError("workspace: nie można przygotować katalogu przebiegu") from None

    identity = run_identity(run_id, version=AI_PACKAGE_VERSION if reviewed is not None else PACKAGE_VERSION)
    output_ref = f"output/{run_id}/research-package.json"
    stage = "manifest"
    try:
        input_root = ensure_directory(workspace / "input", "input")
        provenance = None
        if reviewed is None:
            manifest = load_manifest(input_root, manifest_name)
            source_provider = LocalSourceProvider(input_root) if provider is None else provider
        else:
            proposal_id, package_path = reviewed
            with current_input(workspace, proposal_id, RESEARCH, path=package_path) as (manifest, provenance):
                source_provider = LocalSourceProvider(workspace / "output" / provenance["dependencies"]["research"]["run_id"])
        stage = "sources"
        staged_output = work / "output"
        (staged_output / "snapshots").mkdir(parents=True)
        sources, texts, _ = snapshot_sources(
            manifest["sources"],
            source_provider,
            staged_output,
        )
        stage = "evidence"
        claims = resolve_claims(manifest["claims"], texts)
        questions = manifest["research_questions"]
        issues = review_issues(questions, sources, claims)
        stage = "artifacts"
        write_json(staged_output / "sources.json", {**identity, "sources": sources})
        write_json(staged_output / "claims.json", {**identity, "claims": claims})
        write_json(staged_output / "technical-report.json",
                   technical_report(identity, questions, sources, claims, issues))
        write_json(staged_output / "research-package.json",
                   package_payload(manifest, identity, sources, issues, ai_provenance=provenance))
        staged_review = work / "review"
        staged_review.mkdir()
        write_json(staged_review / "review.json", {
            **identity, "status": REVIEW_STATUS, "package": output_ref, "issues": issues,
        })
        staged_index = work / "index"
        staged_index.mkdir()
        hashes = {name: sha256((staged_output / name).read_bytes()).hexdigest() for name in OUTPUT_FILES}
        hashes["review.json"] = sha256((staged_review / "review.json").read_bytes()).hexdigest()
        index_document = {
            **identity, "package": output_ref, "technical_status": "passed", "review_status": REVIEW_STATUS,
            "handoff_status": HANDOFF_STATUS, "sha256": hashes,
        }
        write_json(staged_index / "research-index.json", index_document)

        stage = "handoff"
        output = ensure_directory(workspace / "output", "output") / run_id
        review = ensure_directory(workspace / "review", "review") / run_id
        index = ensure_directory(input_root / "research", "input/research") / run_id
        if reviewed is None:
            publish_directory(staged_output, output)
            publish_directory(staged_review, review)
            publish_directory(staged_index, index)
        else:
            with current_input(workspace, proposal_id, RESEARCH, path=package_path) as (current, current_provenance):
                require_match(provenance, current_provenance, "ai_provenance")
                documents = {}
                for name, expected in hashes.items():
                    root = staged_review if name == "review.json" else staged_output
                    documents[name], actual = read_object(root, name, name)
                    require_identity(documents[name], identity, name)
                    require_match(actual, expected, name)
                require_match(documents["research-package.json"].get("ai_provenance"), provenance, "ai_provenance")
                validate_contents(staged_output, identity, documents, reviewed_manifest=current)
                staged, index_digest = read_object(staged_index, "research-index.json", "index")
                require_match(staged, index_document, "index")
                publish_directory(staged_output, output)
                publish_directory(staged_review, review)
                publish_directory(staged_index, index)
            require_match(validate_package(workspace, run_id).bundle_sha256, index_digest, "published index")
    except (ResearchError, OSError) as exc:
        # A custom provider may include sensitive data in its own exceptions.
        # Safe diagnostics below use only the engine's stages and fixed codes.
        failure = {
            **identity,
            "status": "failed",
            "failed_stage": stage,
            "error_code": "invalid_input" if isinstance(exc, ResearchError) else "filesystem_error",
        }
        diagnostic = work / "technical-report.json"
        try:
            write_json(diagnostic, failure)
        except OSError:
            raise ResearchError(f"Przebieg {run_id}: błąd na etapie {stage}; brak raportu") from None
        if isinstance(exc, ResearchError) and provider is None:
            detail = str(exc)
        else:
            detail = failure["error_code"]
        raise ResearchError(f"Przebieg {run_id}, etap {stage}: {detail}") from None
    return index / "research-index.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Uruchom lokalny Research Engine.")
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("manifest", nargs="?", help="Ścieżka JSON względem workspace/input")
    inputs.add_argument("--import-reviewed", nargs=2, metavar=("PROPOSAL_ID", "PACKAGE"))
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    args = parser.parse_args(argv)
    try:
        if args.import_reviewed:
            proposal_id, package_path = args.import_reviewed
            index = import_reviewed(args.workspace, proposal_id, Path(package_path))
        else:
            index = produce(args.workspace, args.manifest)
    except ResearchError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(index)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
