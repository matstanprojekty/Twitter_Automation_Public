"""Offline Research Engine CLI and atomic local handoff."""

import argparse
import sys
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from .claims import resolve_claims
from .manifest import load_manifest
from .package import HANDOFF_STATUS, OUTPUT_FILES, REVIEW_STATUS, package_payload, run_identity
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
    try:
        workspace = local_workspace(workspace, create=True)
        processing = ensure_directory(workspace / "processing", "processing")
        run_id = uuid4().hex
        work = processing / run_id
        work.mkdir()
    except OSError:
        raise ResearchError("workspace: nie można przygotować katalogu przebiegu") from None

    identity = run_identity(run_id)
    output_ref = f"output/{run_id}/research-package.json"
    stage = "manifest"
    try:
        input_root = ensure_directory(workspace / "input", "input")
        manifest = load_manifest(input_root, manifest_name)
        stage = "sources"
        staged_output = work / "output"
        (staged_output / "snapshots").mkdir(parents=True)
        sources, texts, _ = snapshot_sources(
            manifest["sources"],
            LocalSourceProvider(input_root) if provider is None else provider,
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
        write_json(staged_output / "research-package.json", package_payload(manifest, identity, sources, issues))
        staged_review = work / "review"
        staged_review.mkdir()
        write_json(staged_review / "review.json", {
            **identity, "status": REVIEW_STATUS, "package": output_ref, "issues": issues,
        })
        staged_index = work / "index"
        staged_index.mkdir()
        hashes = {name: sha256((staged_output / name).read_bytes()).hexdigest() for name in OUTPUT_FILES}
        hashes["review.json"] = sha256((staged_review / "review.json").read_bytes()).hexdigest()
        write_json(staged_index / "research-index.json", {
            **identity, "package": output_ref, "technical_status": "passed", "review_status": REVIEW_STATUS,
            "handoff_status": HANDOFF_STATUS, "sha256": hashes,
        })

        stage = "handoff"
        output = ensure_directory(workspace / "output", "output") / run_id
        review = ensure_directory(workspace / "review", "review") / run_id
        index = ensure_directory(input_root / "research", "input/research") / run_id
        publish_directory(staged_output, output)
        publish_directory(staged_review, review)
        publish_directory(staged_index, index)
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
    parser.add_argument("manifest", help="Ścieżka JSON względem workspace/input")
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    args = parser.parse_args(argv)
    try:
        index = produce(args.workspace, args.manifest)
    except ResearchError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(index)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
