"""Install and run the versioned NAS versus SAN demonstration fixtures."""

import argparse
import json
import sys
from pathlib import Path
from uuid import uuid4

from .engine import produce
from .providers import ensure_directory, local_workspace
from .report import write_json
from .validation import ResearchError

TEMPLATE = Path(__file__).resolve().parents[2] / "templates" / "research"
DEMO_SOURCES = ("nas-demo.txt", "san-demo.txt")


def run_demo(workspace: Path) -> Path:
    workspace = local_workspace(workspace, create=True)
    input_root = ensure_directory(workspace / "input", "input")
    demos = ensure_directory(input_root / "nas-san-research-demo", "demo")
    demo = demos / uuid4().hex
    demo.mkdir()
    for name in DEMO_SOURCES:
        with (demo / name).open("xb") as stream:
            stream.write((TEMPLATE / name).read_bytes())
    manifest = json.loads((TEMPLATE / "nas-san.json").read_text(encoding="utf-8"))
    for source in manifest["sources"]:
        source["local_path"] = (demo / source["local_path"]).relative_to(input_root).as_posix()
    manifest_path = demo / "nas-san.json"
    write_json(manifest_path, manifest)
    return produce(workspace, manifest_path.relative_to(input_root).as_posix())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Uruchom pokaz Research Engine NAS vs. SAN.")
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    args = parser.parse_args(argv)
    try:
        print(run_demo(args.workspace))
    except OSError:
        print("Nie można przygotować lokalnych danych demonstracyjnych.", file=sys.stderr)
        return 1
    except ResearchError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
