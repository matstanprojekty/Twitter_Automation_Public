"""Adapt versioned engine inputs without rewriting upstream packages."""

import sys
from hashlib import sha256
from pathlib import Path

from ..audio import engine as audio
from ..audio.manifest import load_manifest as load_audio
from ..audio.providers import PiperProvider
from ..graphics import engine as graphics
from ..graphics.manifest import validate as validate_graphics
from ..qa import engine as qa
from ..qa.evidence import Evidence, file_path
from ..qa.manifest import COMPONENTS
from ..research import engine as research, package as research_package
from ..research.manifest import load_manifest as load_research
from ..research.providers import ensure_directory, read_local
from ..research.validation import ResearchError, identifier, items, record
from ..script import engine as script, package as script_package
from ..script.manifest import validate_manifest as validate_script
from ..subtitles import engine as subtitles, package as subtitle_package
from ..subtitles.package import json_bytes
from ..video import engine as media
from ..video.manifest import FPS, HEIGHT, WIDTH, load_manifest as load_media
from .manifest import technical_pass


FIXTURE_PROVIDER = "qa-fixture"
VERSIONS = {
    "research": 2, "research_review": 1, "script": 1, "script_review": 1, "graphics": 1,
    "audio": 1, "assembly": 1, "subtitles": 1, "media": 1, "qa": 1,
}
QA_STAGES = ("research", "script", "graphics", "audio", "assembly", "subtitles", "media")


class QABindingError(ResearchError):
    """A valid QA result does not belong to this pipeline attempt."""


def qa_validation(index):
    return {key: index[key] for key in (
        "technical_status", "full_scope_checked", "required_checks_complete", "production_handoff_allowed",
    )}


class Observation(Evidence):
    """Track engine input and output bytes, including locally installed Piper models."""

    def __init__(self, workspace: Path):
        super().__init__(workspace)
        self.upstream_checks = []

    def verify_upstream(self) -> None:
        for check in self.upstream_checks:
            check()

    def capture(self, name: str) -> None:
        suffix = Path(name).suffix.lower()
        if suffix == ".onnx":
            # Use the same safe local reader with a dedicated model size limit.
            digest = sha256(read_local(self.workspace, name, suffix, 128 * 1024**2, "voice")).hexdigest()
            if name in self.files and self.files[name] != digest:
                raise ResearchError("Piper model changed")
            self.files[name] = digest
        else:
            self.read(name, suffix)

    def verify(self) -> None:
        for name in tuple(self.files):
            self.capture(name)
        for run_id in self.approvals:
            self.research_approvals(run_id)
        self.verify_upstream()


class Adapter:
    def __init__(self, workspace, manifest, stages, *, fixture=None, piper_python=None):
        self.workspace = workspace
        self.root = workspace / "input"
        self.manifest = manifest
        self.stages = stages
        self.fixture = fixture
        self.piper_python = piper_python

    def result(self, stage):
        return self.stages[stage]["result"]

    def engine_id(self, stage):
        return self.result(stage)["engine_run_id"]

    def config(self, stage, observed, *, floats=False):
        return observed.json(f"input/{self.manifest['inputs'][stage]}", floats=floats)

    def research_bundle(self):
        return self.verified_research(self.engine_id("research"))

    def verified_research(self, run_id):
        bundle = research_package.validate_package(self.workspace, run_id)
        for key in ("project_id", "purpose", "topic"):
            if bundle.brief[key] != self.manifest[key]:
                raise ResearchError(f"Research {key} differs from Production Manifest")
        if self.manifest["language"] not in bundle.brief["target_languages"]:
            raise ResearchError("Research does not cover Production Manifest locale")
        return bundle

    def script_draft(self, observed, bundle):
        draft = self.config("script", observed)
        if "research" not in draft or draft["research"] is not None:
            raise ResearchError("Script draft requires research: null for pipeline binding")
        for key in ("language", "purpose", "audience", "target_format"):
            if draft.get(key) != self.manifest[key]:
                raise ResearchError(f"Script {key} differs from Production Manifest")
        draft["research"] = {"run_id": bundle.brief["run_id"], "bundle_sha256": bundle.bundle_sha256}
        return validate_script(draft)

    def script_manifest(self):
        package = script_package.validate_package(self.workspace, self.engine_id("script"))
        if package.get("production_handoff_allowed") is False:
            raise ResearchError("Script package blocks production handoff")
        return package["manifest"]

    def revalidate_handoff(self, stage, result):
        if stage == "research" and result["schema_version"] == research_package.AI_PACKAGE_VERSION:
            self.verified_research(result["engine_run_id"])
        elif stage == "script" and result["schema_version"] == script_package.AI_PACKAGE_VERSION:
            self.script_manifest()

    def write_input(self, attempt, stage, document):
        parent = ensure_directory(self.root / "pipeline", "pipeline inputs")
        parent = ensure_directory(parent / self.manifest["run_id"], "run inputs")
        directory = parent / attempt
        directory.mkdir()
        path = directory / f"{stage}.json"
        with path.open("xb") as stream:
            stream.write(json_bytes(document))
        return path.relative_to(self.root).as_posix()

    def prepare(self, stage, observed, attempt):
        """Return the exact manifest reference, recording dependencies before execution."""
        name = self.manifest["inputs"].get(stage)
        if stage == "research":
            if isinstance(name, dict):
                return None
            observed.capture(f"input/{name}")
            draft = load_research(self.root, name)
            for source in draft["sources"]:
                if source["local_path"] is not None:
                    observed.capture(f"input/{source['local_path']}")
            return name
        if stage == "script":
            document = self.script_draft(observed, self.research_bundle())
        elif stage == "graphics":
            draft = validate_graphics(self.config(stage, observed))
            if draft.get("language") != self.manifest["language"]:
                raise ResearchError("Graphics locale differs from approved script")
            if [board["id"] for board in draft["boards"]] != self.scene_ids():
                raise ResearchError("Graphics boards must match approved scene IDs and order")
            return name
        elif stage == "audio":
            draft = record(self.config(stage, observed, floats=True), "audio settings", "schema_version tts")
            approved = self.script_manifest()
            document = {**draft, **self.project(approved), "scenes": self.narrations(approved)}
        elif stage == "assembly":
            approved = self.script_manifest()
            images = self.assets(observed, "graphics", "images", "image")
            tracks = self.assets(observed, "audio", "scenes", "audio")
            document = {
                "schema_version": 1, **self.project(approved),
                "video": {"width": WIDTH, "height": HEIGHT, "fps": FPS},
                "scenes": [{"id": sid, "image": images[sid], "audio": tracks[sid]}
                           for sid in self.scene_ids()],
            }
        elif stage == "subtitles":
            approved = self.script_manifest()
            settings = self.config(stage, observed)
            keys = "schema_version timing_mode readability"
            manual = settings.get("timing_mode") == "manual"
            record(settings, "subtitle settings", keys + (" cues" if manual else ""))
            tracks = self.assets(observed, "audio", "scenes", "audio")
            scenes = self.narrations(approved)
            if manual and (not isinstance(settings["cues"], dict) or settings["cues"].keys() != tracks.keys()):
                raise ResearchError("Manual cues must target all approved scenes")
            for scene in scenes:
                track = tracks[scene["id"]]
                scene["audio"] = {**track, "sha256": observed.files[f"input/{track['path']}"]}
                if manual:
                    scene["cues"] = settings["cues"][scene["id"]]
            document = {
                "schema_version": settings["schema_version"], **self.project(approved),
                "purpose": self.manifest["purpose"], "timing_mode": settings["timing_mode"],
                "readability": settings["readability"],
                "provenance": {"kind": "script_package", "script_run_id": self.engine_id("script")},
                "audio_index": self.result("audio")["entrypoint"].removeprefix("input/"),
                "video_manifest": self.result("assembly")["entrypoint"].removeprefix("input/"),
                "scenes": scenes,
            }
        elif stage == "media":
            return self.result("assembly")["entrypoint"].removeprefix("input/")
        elif stage == "qa":
            document = self.qa_manifest()
        else:
            raise ResearchError("Unknown production stage")
        name = self.write_input(attempt, stage, document)
        observed.capture(f"input/{name}")
        if stage == "audio":
            self.audio_dependencies(name, observed)
        return name

    def qa_manifest(self):
        return {
            "schema_version": 1, "scope": "full", "required_components": list(COMPONENTS),
            **{key: self.manifest[key] for key in ("project_id", "language", "purpose")},
            "scenes": self.scene_ids(),
            "references": {
                **{key: self.engine_id(key) for key in ("research", "script", "graphics", "audio", "subtitles")},
                "video_manifest": self.result("assembly")["entrypoint"].removeprefix("input/"),
                "film": self.engine_id("media"),
            },
            "criteria": {"png_sha256": {
                path.removeprefix("input/"): digest
                for path, digest in self.result("graphics")["sha256"].items() if path.endswith(".png")
            }},
        }

    def validate_qa(self, run_id, observed, editorial):
        index = qa.validate_package(self.workspace, run_id)
        if not technical_pass(index):
            return index, None  # Retain negative QA as diagnostics.

        attempt = self.stages["qa"]["attempt"]
        production_run = self.manifest["run_id"]
        document = self.qa_manifest()
        manifest_path = f"input/pipeline/{production_run}/{attempt}/qa.json"
        manifest_digest = sha256(json_bytes(document)).hexdigest()
        manifest_reference = {"path": manifest_path, "sha256": manifest_digest}
        sources = index["sources"]
        if (observed.files.get(manifest_path) != manifest_digest or sources["manifest"] != manifest_reference
                or sources["references"] != document["references"]
                or sources["research_approval_files"] != observed.approvals):
            raise QABindingError("QA manifest, references or Research decisions differ from this attempt")

        artifacts = {path: digest for stage in QA_STAGES for path, digest in self.result(stage)["sha256"].items()}
        for research_id, names in observed.approvals.items():
            for name in names or ():
                path = f"review/{research_id}/approvals/{name}"
                artifacts[path] = observed.files[path]
        if any(sources["sha256"].get(path) != digest for path, digest in artifacts.items()):
            raise QABindingError("QA artifact versions differ from this attempt")
        return index, {
            "production_run_id": production_run, "attempt": attempt, "qa_run_id": run_id,
            "manifest": manifest_reference, "references": document["references"],
            **{key: document[key] for key in ("project_id", "language", "purpose")},
            "script_approval_sha256": editorial["sha256"],
            "research_review_attempt": editorial["record"]["research_review_attempt"],
        }

    def audio_dependencies(self, name, observed):
        manifest = load_audio(self.root, name)
        if manifest.provider == "piper":
            observed.capture(f"input/voices/{manifest.voice}.onnx")
            observed.capture(f"input/voices/{manifest.voice}.onnx.json")
        elif not (manifest.provider == FIXTURE_PROVIDER and self.manifest["purpose"] == "demonstration"
                  and self.fixture is not None):
            raise ResearchError("Pipeline permits local Piper or a demonstration fixture only")
        if manifest.pronunciation_dictionary:
            observed.capture(f"input/{manifest.pronunciation_dictionary}")

    def project(self, approved):
        return {"project_id": self.manifest["project_id"], "title": approved["title"],
                "language": approved["language"]}

    @staticmethod
    def narrations(approved):
        return [{key: scene[key] for key in ("id", "narration")} for scene in approved["scenes"]]

    def scene_ids(self):
        return [scene["id"] for scene in self.script_manifest()["scenes"]]

    def assets(self, observed, stage, collection, key):
        entrypoint = self.result(stage)["entrypoint"]
        return {entry["id"]: entry[key] for entry in observed.json(entrypoint)[collection]}

    def imported_research_index(self):
        run_id = self.manifest["inputs"]["research"]["import_run_id"]
        return self.root / "research" / run_id / "research-index.json"

    def execute(self, stage, name):
        if stage == "research" and name is None:
            return self.imported_research_index()
        if stage == "graphics":
            return graphics.produce(self.workspace, file_path(self.workspace, f"input/{name}", ".json"))
        if stage == "audio":
            providers = {"piper": PiperProvider(self.piper_python or Path(sys.executable))}
            if self.fixture is not None and self.manifest["purpose"] == "demonstration":
                providers[FIXTURE_PROVIDER] = self.fixture
            return audio.produce(
                self.workspace, name, providers=providers, local_provider_names=frozenset({FIXTURE_PROVIDER}),
            )
        if stage == "assembly":
            load_media(self.root, name)
            return self.root / name
        engines = {"research": research, "script": script, "subtitles": subtitles, "media": media, "qa": qa}
        return engines[stage].produce(self.workspace, name)

    def collect(self, stage, path, *, qa_observation=None, editorial=None):
        """Collect references and the validation outcome of the returned package."""
        run_id = None if stage == "assembly" else path.parent.name
        entrypoint = path.relative_to(self.workspace).as_posix()
        evidence = Observation(self.workspace)
        evidence.capture(entrypoint)
        validation = {"technical_status": "passed"}
        origin = "produced"
        binding = None
        version = VERSIONS[stage]
        if stage == "research":
            for name in research_package.OUTPUT_FILES:
                evidence.capture(f"output/{run_id}/{name}")
            evidence.capture(f"review/{run_id}/review.json")
            metadata = evidence.json(f"output/{run_id}/sources.json")
            for source in items(metadata.get("sources"), "sources", 0, 32):
                source_id = identifier(source["source_id"], "source_id")
                evidence.capture(f"output/{run_id}/snapshots/source-{source_id}.txt")
            bundle = self.verified_research(run_id)
            version = bundle.brief["schema_version"]
            if isinstance(self.manifest["inputs"]["research"], dict):
                origin = "imported_observed"
        elif stage == "script":
            for name in script_package.FILES:
                evidence.capture(f"output/script/{run_id}/{name}")
            package = script_package.validate_package(self.workspace, run_id)
            if package.get("production_handoff_allowed") is False:
                raise ResearchError("Script package blocks production handoff")
            version = package["schema_version"]
            validation["handoff_status"] = package["handoff_status"]
        elif stage in ("graphics", "audio"):
            collection, key = ("images", "image") if stage == "graphics" else ("scenes", "audio")
            index = evidence.json(entrypoint)
            for item in index[collection]:
                ref = item[key]["path"]
                evidence.capture(f"input/{ref}")
                if stage == "audio":
                    evidence.capture(f"output/{run_id}/{Path(ref).name}")
            if stage == "audio":
                evidence.capture(f"output/{run_id}/technical-report.json")
                evidence.capture(f"review/{run_id}/review.json")
        elif stage == "subtitles":
            for name in subtitle_package.ARTIFACTS:
                evidence.capture(f"output/subtitles/{run_id}/{name}")
            package = subtitle_package.validate_package(self.workspace, run_id)
            validation["handoff_status"] = package["handoff_status"]
        elif stage == "media":
            evidence.capture(f"output/{run_id}/technical-report.json")
            evidence.capture(f"review/{run_id}/review.json")
        elif stage == "qa":
            if entrypoint != f"output/qa/{run_id}/{qa.INDEX}":
                raise QABindingError("QA entrypoint differs from the engine contract")
            for name in qa.DOCUMENTS:
                evidence.capture(f"output/qa/{run_id}/{name}")
            index, binding = self.validate_qa(run_id, qa_observation, editorial)
            validation = qa_validation(index)
        evidence.verify()
        result = {
            "entrypoint": entrypoint, "engine_run_id": run_id, "origin": origin,
            "schema_version": version, "sha256": evidence.files, "validation": validation,
        }
        if stage == "qa":
            result["binding"] = binding
        return result
