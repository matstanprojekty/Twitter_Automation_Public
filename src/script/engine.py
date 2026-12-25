"""Offline production and validation of script packages."""

import argparse
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from ..research.package import read_object, require_match
from ..research.providers import ensure_directory, local_workspace
from ..research.report import write_json
from ..research.validation import ResearchError
from .manifest import load_manifest
from .package import (
    INDEX, MAX_ARTIFACT_BYTES, build_documents, build_index, script_identity, validate_package,
)


def produce(workspace: Path, manifest_name: str) -> Path:
    try:
        workspace = local_workspace(workspace)
        manifest = load_manifest(workspace / "input", manifest_name)
        run_id = uuid4().hex
        identity = script_identity(run_id)
        documents = build_documents(workspace, identity, manifest)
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
            require_match(documents, build_documents(workspace, identity, manifest), "research")
            try:
                destination.lstat()
            except FileNotFoundError:
                draft.rename(destination)
            else:
                raise ResearchError("run_id: katalog przebiegu już istnieje")
        return destination / INDEX
    except OSError:
        raise ResearchError("script_package: nie można bezpiecznie zapisać przebiegu") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Twórz i waliduj lokalne szkice scenariuszy.")
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("produce")
    create.add_argument("manifest", help="Ścieżka względem workspace/input")
    check = commands.add_parser("validate")
    check.add_argument("run_id")
    args = parser.parse_args(argv)
    try:
        if args.command == "produce":
            print(produce(args.workspace, args.manifest))
        else:
            package = validate_package(args.workspace, args.run_id)
            print(package["review_status"])
    except ResearchError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
