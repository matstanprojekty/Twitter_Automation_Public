"""Bind the bilingual fixture drafts to an explicitly approved research demo."""

import argparse
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from ..research.package import read_object, validate_package
from ..research.providers import ensure_directory, local_workspace
from ..research.report import write_json
from ..research.validation import ResearchError
from .engine import produce
from .manifest import MAX_MANIFEST_BYTES

TEMPLATES = Path(__file__).resolve().parents[2] / "templates" / "script"
DEMO_VARIANTS = (("pl-PL", "nas-san-pl.json"), ("en-US", "nas-san-en.json"))


class DemoLanguageError(ResearchError):
    """A failed language with the indexes of previously completed variants."""

    def __init__(self, language: str, completed: tuple[Path, ...], detail: str) -> None:
        super().__init__(f"demo ({language}): {detail}")
        self.completed = completed


def run_demo(workspace: Path, research_run_id: str) -> tuple[Path, ...]:
    try:
        workspace = local_workspace(workspace)
        research = validate_package(workspace, research_run_id)
        if research.brief["purpose"] != "demonstration" or research.brief["project_id"] != "nas-san-demo":
            raise ResearchError("demo: wymagany pakiet demonstracyjny NAS vs. SAN")
        input_root = workspace / "input"
        demos = ensure_directory(input_root / "nas-san-script-demo", "demo")
        paths = []
        with TemporaryDirectory(prefix="drafts-", dir=demos) as directory:
            for language, name in DEMO_VARIANTS:
                try:
                    manifest, _ = read_object(TEMPLATES, name, "demo", MAX_MANIFEST_BYTES)
                    manifest["research"] = {"run_id": research_run_id, "bundle_sha256": research.bundle_sha256}
                    path = Path(directory) / name
                    write_json(path, manifest)
                    paths.append(produce(workspace, path.relative_to(input_root).as_posix()))
                except ResearchError as exc:
                    raise DemoLanguageError(language, tuple(paths), str(exc)) from None
                except OSError:
                    raise DemoLanguageError(language, tuple(paths), "nie można bezpiecznie przygotować danych") from None
        return tuple(paths)
    except OSError:
        raise ResearchError("demo: nie można bezpiecznie przygotować danych") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Uruchom polski i angielski pokaz Script Engine NAS vs. SAN.")
    parser.add_argument("research_run_id")
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    args = parser.parse_args(argv)
    try:
        for path in run_demo(args.workspace, args.research_run_id):
            print(path)
    except ResearchError as exc:
        if isinstance(exc, DemoLanguageError):
            for path in exc.completed:
                print(path, flush=True)
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
