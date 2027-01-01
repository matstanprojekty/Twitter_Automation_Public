"""Offline production and validation of script packages."""

import argparse
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from ..research.engine import publish_directory
from ..research.package import read_object, require_match
from ..research.providers import ensure_directory, local_workspace
from ..research.report import write_json
from ..research.validation import ResearchError
from .manifest import VERSION, load_manifest
from .package import (
    AI_PACKAGE_VERSION, INDEX, MAX_ARTIFACT_BYTES, PACKAGE,
    build_documents, build_index, script_identity, validate_directory, validate_package,
)


def produce(workspace: Path, manifest_name: str) -> Path:
    return _produce(workspace, manifest_name)


def import_reviewed(workspace: Path, proposal_id: str, package_path: Path) -> Path:
    """Create a pending Script Approval package from an approved export."""
    if package_path is None:
        raise ResearchError("INVALID_IMPORT: required Reviewed Import Package path")
    return _produce(workspace, None, reviewed=(proposal_id, package_path))


def _produce(workspace: Path, manifest_name: str | None, *, reviewed: tuple[str, Path] | None = None) -> Path:
    from ..ai_proposals.handoff import SCRIPT, current_input

    try:
        workspace = local_workspace(workspace)
        provenance = None
        if reviewed is None:
            manifest = load_manifest(workspace / "input", manifest_name)
        else:
            proposal_id, package_path = reviewed
            with current_input(workspace, proposal_id, SCRIPT, path=package_path) as (manifest, provenance):
                pass
        run_id = uuid4().hex
        identity = script_identity(run_id, version=AI_PACKAGE_VERSION if reviewed is not None else VERSION)
        documents = build_documents(workspace, identity, manifest, ai_provenance=provenance)
        root = ensure_directory(ensure_directory(workspace / "output", "output") / "script", "script")
        destination = root / run_id
        with TemporaryDirectory(prefix=".staging-", dir=root) as staging:
            # Move only the inner directory, so temporary directory cleanup stays independent.
            draft = Path(staging) / run_id
            draft.mkdir()
            hashes = {}
            for name, document in documents.items():
                write_json(draft / name, document)
                _, hashes[name] = read_object(draft, name, name, MAX_ARTIFACT_BYTES)
            write_json(draft / INDEX, build_index(identity, manifest, hashes))
            validate_directory(workspace, draft, run_id, planned=documents)
            if reviewed is None:
                try:
                    destination.lstat()
                except FileNotFoundError:
                    draft.rename(destination)
                else:
                    raise ResearchError("run_id: katalog przebiegu już istnieje")
            else:
                with current_input(workspace, proposal_id, SCRIPT, path=package_path) as (_, current_provenance):
                    require_match(provenance, current_provenance, "ai_provenance")
                    publish_directory(draft, destination)
        if reviewed is not None:
            try:
                require_match(validate_package(workspace, run_id), documents[PACKAGE], "published script")
            except ResearchError as exc:
                raise ResearchError(f"Script run {run_id}: {exc}") from None
        return destination / INDEX
    except OSError:
        raise ResearchError("script_package: nie można bezpiecznie zapisać przebiegu") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Twórz i waliduj lokalne szkice scenariuszy.")
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("produce")
    create.add_argument("manifest", help="Ścieżka względem workspace/input")
    import_command = commands.add_parser("import-reviewed")
    import_command.add_argument("proposal_id")
    import_command.add_argument("package", type=Path)
    check = commands.add_parser("validate")
    check.add_argument("run_id")
    args = parser.parse_args(argv)
    try:
        if args.command == "produce":
            print(produce(args.workspace, args.manifest))
        elif args.command == "import-reviewed":
            print(import_reviewed(args.workspace, args.proposal_id, args.package))
        else:
            package = validate_package(args.workspace, args.run_id)
            print(package["review_status"])
    except ResearchError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
