"""Prepare NAS vs. SAN fixtures and exercise either language in a local sandbox."""

import argparse
import sys
from pathlib import Path
from uuid import uuid4

from PIL import Image

from ..qa import engine as qa
from ..qa.demo import NoiseFixture, TEMPLATES, read, save
from ..research.approval import record_approval
from ..research.package import validate_package
from ..research.providers import ensure_directory, local_workspace
from ..research.validation import ResearchError
from ..subtitles.package import json_bytes
from ..video.manifest import HEIGHT, WIDTH, ProductionError
from . import engine, storage
from .adapters import FIXTURE_PROVIDER


def prepare(workspace: Path, variant: str) -> str:
    if variant not in ("pl", "en"):
        raise ResearchError("Expected demo locale pl or en")
    workspace = local_workspace(workspace, create=True)
    root = ensure_directory(workspace / "input", "input")
    parent = ensure_directory(root / "nas-san-pipeline-demo", "demo")
    manifest = read(TEMPLATES / "pipeline" / f"nas-san-{variant}.json")
    manifest["run_id"] = uuid4().hex
    directory = parent / manifest["run_id"]
    directory.mkdir()
    prefix = directory.relative_to(root).as_posix()
    original = manifest["inputs"]
    manifest["inputs"] = {key: f"{prefix}/{name}" for key, name in original.items()}

    research = read(TEMPLATES / "research" / "nas-san.json")
    for source in research["sources"]:
        name = source["local_path"]
        with (directory / name).open("xb") as stream:
            stream.write((TEMPLATES / "research" / name).read_bytes())
        source["local_path"] = f"{prefix}/{name}"
    save(directory / original["research"], research)

    draft = read(TEMPLATES / "script" / f"nas-san-{variant}.json")
    captions = read(TEMPLATES / "subtitles" / f"nas-san-{variant}.json")
    narration = ("NAS udostępnia pliki, a SAN pamięć blokową."
                 if variant == "pl" else "NAS shares files. SAN provides block storage.")
    scene = next(scene for scene in draft["scenes"] if scene["id"] == "nas")
    scene.update(order=1, narration=narration, estimated_narration_seconds=3, claim_ids=["access-model"])
    draft.update(research=None, scenes=[scene], estimated_duration_seconds=3)
    save(directory / original["script"], draft)

    graphics = read(TEMPLATES / "infographics" / ("nas-san.json" if variant == "pl" else "nas-san-en.json"))
    graphics["boards"] = [graphics["boards"][0]]
    graphics["boards"][0]["id"] = scene["id"]
    graphics["language"] = manifest["language"]
    save(directory / original["graphics"], graphics)
    save(directory / original["audio"], {
        "schema_version": 1,
        "tts": {"provider": FIXTURE_PROVIDER, "voice": "noise", "rights": "Synthetic test data only."},
    })
    save(directory / original["subtitles"], {
        "schema_version": 1, "timing_mode": "manual",
        "readability": captions["readability"],
        "cues": {"nas": [{"start_ms": 50, "end_ms": 2950, "text": narration}]},
    })
    path = directory / "production.json"
    save(path, manifest)
    return path.relative_to(root).as_posix()


def fixture_research_decision(workspace, state, decision="approved"):
    research = state["stages"]["research"]["result"]["engine_run_id"]
    bundle = validate_package(workspace, research)
    return record_approval(
        workspace, research, "access-model", bundle_sha256=bundle.bundle_sha256,
        purpose="demonstration", reviewer="Synthetic pipeline test operator",
        decision=decision, decision_date="2026-01-01", rationale="Automated demonstration fixture only.",
    )


def fixture_script_decision(workspace, state, decision="approved"):
    result = state["stages"]["script"]["result"]
    return engine.operate(workspace, state["run_id"], "decide-script", decision={
        "expected_digest": result["sha256"][result["entrypoint"]], "decision": decision,
        "reviewer": "Synthetic pipeline test operator", "decision_date": "2026-01-01",
        "rationale": "Automated demonstration fixture only.",
    })


def run_demo(workspace: Path, variant: str) -> dict:
    state = engine.create(workspace, prepare(workspace, variant))
    run_id = state["run_id"]

    def run(action="resume", retry=False):
        return engine.operate(workspace, run_id, action, retry=retry, fixture=NoiseFixture())

    research_wait = run("run")
    fixture_research_decision(workspace, research_wait)
    script_wait = run()
    fixture_script_decision(workspace, script_wait)

    subtitle_settings = workspace / "input" / state["manifest"]["inputs"]["subtitles"]
    settings = subtitle_settings.read_bytes()
    invalid = read(subtitle_settings)
    invalid["schema_version"] = 2
    subtitle_settings.write_bytes(json_bytes(invalid))
    failure = run()
    subtitle_settings.write_bytes(settings)
    baseline = run(retry=True)
    report = storage.summary(baseline)
    if not report["ready_for_manual_review"]:
        raise ResearchError(f"Demonstration did not reach review: {report}")

    graphics = baseline["stages"]["graphics"]["result"]
    png = workspace / next(name for name in graphics["sha256"] if name.endswith(".png"))
    with Image.new("RGB", (WIDTH, HEIGHT), "#223366") as altered:
        altered.save(png, "PNG")
    stale = run("validate")
    original_qa = baseline["stages"]["qa"]
    manifest_name = next(name for name in original_qa["inputs"] if name.endswith("/qa.json"))
    negative_path = qa.produce(workspace, manifest_name.removeprefix("input/"))
    negative = qa.validate_package(workspace, negative_path.parent.name)
    recovered = run(retry=True)
    result = {
        "simulated_decisions": True, "run_id": run_id,
        "research_gate": research_wait["stages"]["research_review"]["status"],
        "script_gate": script_wait["stages"]["script_review"]["status"],
        "failed_stage": failure["stages"]["subtitles"]["code"],
        "audio_preserved_after_failure": failure["stages"]["audio"]["attempt"] == baseline["stages"]["audio"]["attempt"],
        "baseline_qa": report["qa"]["technical_status"],
        "graphics_after_change": stale["stages"]["graphics"]["status"],
        "qa_after_change": stale["stages"]["qa"]["status"],
        "diagnostic_qa": negative["technical_status"],
        "recovered": storage.summary(recovered),
    }
    if (result["research_gate"] != engine.WAITING or result["script_gate"] != engine.WAITING
            or failure["stages"]["subtitles"]["status"] != engine.FAILED
            or not result["audio_preserved_after_failure"] or result["graphics_after_change"] != engine.STALE
            or result["qa_after_change"] != engine.STALE or result["diagnostic_qa"] != "FAIL"
            or not result["recovered"]["ready_for_manual_review"]):
        raise ResearchError(f"Unexpected demonstration outcome: {result}")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prepare local NAS vs. SAN pipeline fixtures.")
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    parser.add_argument("variant", choices=("pl", "en", "both"), default="both", nargs="?")
    parser.add_argument("--simulate-operator", action="store_true", help="Run the automated demonstration scenario")
    args = parser.parse_args(argv)
    try:
        for variant in ("pl", "en") if args.variant == "both" else (args.variant,):
            if args.simulate_operator:
                print(json_bytes({variant: run_demo(args.workspace, variant)}).decode("utf-8"), end="")
            else:
                print(prepare(args.workspace, variant))
    except (ProductionError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
