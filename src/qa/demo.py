"""Offline NAS vs. SAN QA demonstration with explicit synthetic inputs."""

import argparse
import json
import random
import sys
import wave
from array import array
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from PIL import Image

from ..audio.engine import produce as produce_audio
from ..audio.manifest import Manifest as AudioManifest
from ..graphics.engine import produce as produce_graphics
from ..media_process import restrict_multimedia_environment
from ..research.providers import ensure_directory, local_workspace
from ..research.validation import ResearchError
from ..subtitles.engine import produce as produce_subtitles
from ..subtitles.package import json_bytes
from ..video.engine import produce as produce_video
from ..video.manifest import FPS, HEIGHT, SAMPLE_RATE, WIDTH, ProductionError
from .engine import StalePackage, produce, validate_package
from .manifest import load_manifest

TEMPLATES = Path(__file__).resolve().parents[2] / "templates"


class NoiseFixture:
    """Supply three seconds of deterministic PCM test noise through the local adapter."""

    def prepare(self, manifest: AudioManifest, input_root: Path) -> None:
        pass

    def synthesize(self, text: str, destination: Path) -> None:
        rng = random.Random(27)
        samples = array("h", (rng.randint(-8000, 8000) for _ in range(SAMPLE_RATE * 3)))
        if sys.byteorder == "big":
            samples.byteswap()
        with destination.open("xb") as stream, wave.open(stream, "wb") as track:
            track.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
            track.writeframes(samples.tobytes())


def read(path: Path) -> dict:
    return json.loads(path.read_bytes())


def save(path: Path, document: dict) -> None:
    with path.open("xb") as stream:
        stream.write(json_bytes(document))


def prepare(workspace: Path, variant: str, *, film: bool = True) -> tuple[Path, dict, Path]:
    if variant not in ("pl", "en"):
        raise ResearchError("QA demonstration requires pl or en")
    workspace = local_workspace(workspace, create=True)
    root = ensure_directory(workspace / "input", "input")
    parent = ensure_directory(root / "nas-san-qa-demo", "demo")
    directory = parent / uuid4().hex
    directory.mkdir()
    qa, _ = load_manifest(TEMPLATES / "qa", f"nas-san-{variant}.json")
    captions = read(TEMPLATES / "subtitles" / f"nas-san-{variant}.json")
    scene = next(scene for scene in captions["scenes"] if scene["id"] == "nas")
    captions["scenes"] = [scene]
    captions["timing_mode"] = "manual"
    scene["cues"] = [{"start_ms": 100, "end_ms": 2900, "text": scene["narration"]}]
    # Allow the longer of the two translations in this short technical fixture.
    captions["readability"]["max_chars_per_second"] = 30
    graphics = read(TEMPLATES / "infographics" / ("nas-san.json" if variant == "pl" else "nas-san-en.json"))
    graphics["boards"] = [graphics["boards"][0]]
    graphics["boards"][0]["id"] = scene["id"]
    graphics["language"] = qa["language"]
    save(directory / "graphics.json", graphics)
    graphic_index = produce_graphics(workspace, directory / "graphics.json")
    picture = read(graphic_index)["images"][0]["image"]
    png = root / picture["path"]
    # Capture the digest immediately after the trusted demo producer creates the board.
    qa["criteria"]["png_sha256"] = {picture["path"]: sha256(png.read_bytes()).hexdigest()}

    audio_manifest = {
        "schema_version": 1, "project_id": qa["project_id"], "title": captions["title"],
        "language": qa["language"],
        "tts": {"provider": "qa-fixture", "voice": "noise", "rights": "Synthetic QA test data only."},
        "scenes": [{"id": scene["id"], "narration": scene["narration"]}],
    }
    save(directory / "audio.json", audio_manifest)
    with restrict_multimedia_environment():
        audio_index = produce_audio(
            workspace, (directory / "audio.json").relative_to(root).as_posix(),
            providers={"qa-fixture": NoiseFixture()}, local_provider_names=frozenset({"qa-fixture"}),
        )
    track = read(audio_index)["scenes"][0]["audio"]
    scene["audio"] = {**track, "sha256": sha256((root / track["path"]).read_bytes()).hexdigest()}
    assembly = {
        "schema_version": 1, "project_id": qa["project_id"], "title": captions["title"],
        "language": qa["language"], "video": {"width": WIDTH, "height": HEIGHT, "fps": FPS},
        "scenes": [{"id": scene["id"], "image": picture, "audio": track}],
    }
    video_name = (directory / "video.json").relative_to(root).as_posix()
    save(root / video_name, assembly)
    captions.update(audio_index=audio_index.relative_to(root).as_posix(), video_manifest=video_name)
    save(directory / "subtitles.json", captions)
    subtitle_index = produce_subtitles(workspace, (directory / "subtitles.json").relative_to(root).as_posix())
    qa["references"].update(graphics=graphic_index.parent.name, audio=audio_index.parent.name,
                            video_manifest=video_name, subtitles=subtitle_index.parent.name)
    if film:
        with restrict_multimedia_environment():
            qa["references"]["film"] = produce_video(workspace, video_name).parent.name
    else:
        qa["references"].pop("film")
        qa["required_components"].remove("film")
    return directory, qa, png


def run_demo(workspace: Path, variant: str) -> dict:
    directory, qa, png = prepare(workspace, variant)
    root = directory.parents[1]

    def inspect(label: str, manifest: dict) -> dict:
        path = directory / f"qa-{label}.json"
        save(path, manifest)
        index = produce(workspace, path.relative_to(root).as_posix())
        result = validate_package(workspace, index.parent.name)
        return {"run_id": index.parent.name, "technical_status": result["technical_status"],
                "review_status": result["review_status"],
                "production_handoff_allowed": result["production_handoff_allowed"]}

    results = {"baseline": inspect("baseline", qa)}
    warning = deepcopy(qa)
    warning["criteria"].pop("png_sha256")
    results["warning"] = inspect("warning", warning)
    missing = deepcopy(qa)
    missing["references"].pop("subtitles")
    results["missing_subtitles"] = inspect("missing", missing)

    with Image.new("RGB", (WIDTH, HEIGHT), "#223366") as changed:
        changed.save(png, "PNG")
    results["changed_png"] = inspect("changed", qa)
    try:
        validate_package(workspace, results["baseline"]["run_id"])
    except StalePackage:
        results["baseline_stale"] = True
    else:
        results["baseline_stale"] = False
    actual = [results[key]["technical_status"] for key in ("baseline", "warning", "missing_subtitles", "changed_png")]
    if actual != ["PASS", "WARNING", "FAIL", "FAIL"] or not results["baseline_stale"]:
        raise ResearchError("QA demonstration did not produce the expected sequence")
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run offline NAS vs. SAN QA fixtures.")
    parser.add_argument("variant", choices=("pl", "en", "both"), nargs="?", default="both")
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    args = parser.parse_args(argv)
    try:
        for variant in ("pl", "en") if args.variant == "both" else (args.variant,):
            print(json.dumps({variant: run_demo(args.workspace, variant)}, indent=2))
    except (ProductionError, OSError):
        print("QA demonstration failed. Check local Pillow and multimedia tools.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
