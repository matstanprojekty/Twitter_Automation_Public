"""Offline creation and validation of local subtitle packages."""

import argparse
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from ..research.providers import ensure_directory, local_workspace
from ..research.validation import ResearchError
from .package import INDEX, build_package, validate_directory, validate_package, verify_source_digests


def produce(workspace: Path, manifest_name: str) -> Path:
    try:
        workspace = local_workspace(workspace)
        run_id = uuid4().hex
        files = build_package(workspace, manifest_name, run_id)
        root = ensure_directory(ensure_directory(workspace / "output", "output") / "subtitles", "subtitles")
        destination = root / run_id
        with TemporaryDirectory(prefix=".staging-", dir=root) as staging:
            draft = Path(staging) / run_id
            draft.mkdir()
            for name, content in files.items():
                (draft / name).write_bytes(content)
            package = validate_directory(workspace, draft, run_id, planned=files)
            try:
                destination.lstat()
            except FileNotFoundError:
                verify_source_digests(workspace, package["sources"])
                draft.rename(destination)
            else:
                raise ResearchError("run_id: katalog przebiegu już istnieje")
        return destination / INDEX
    except OSError:
        raise ResearchError("subtitle_package: nie można bezpiecznie zapisać przebiegu") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Twórz i waliduj lokalne pakiety napisów.")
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
