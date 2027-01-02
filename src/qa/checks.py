"""QA adapters for the published Research, Script, Graphic, Audio, Media and Subtitle contracts."""

import io
import warnings
import wave
from collections.abc import Iterator
from contextlib import contextmanager
from fractions import Fraction
from pathlib import Path

from ..audio.manifest import load_manifest as load_audio
from ..audio.processing import TARGET_LUFS
from ..audio.quality import LUFS_TOLERANCE, MAX_PEAK_DBTP, MIN_DURATION, verify as verify_audio
from ..graphics.manifest import sources as validate_graphic_sources, text as graphic_text
from ..media_process import MediaToolUnavailable, probe_document
from ..research import package as research
from ..research.providers import local_parts
from ..research.validation import DependencyUnavailable, ResearchError, identifier, items, record, unique
from ..script import package as script
from ..script.manifest import validate_manifest as validate_script_manifest
from ..subtitles import package as subtitles
from ..subtitles.manifest import MAX_SCENE_MS, MAX_SCENES, integer, load_manifest as load_subtitles, narration
from ..subtitles.sources import (
    audio_locale, indexed_audio, script_reference, video_reference, wav_metadata,
)
from ..video.manifest import (
    FPS, HEIGHT, LANGUAGE_TAG, SAMPLE_RATE, WIDTH, ProductionError, required_text,
)
from ..video.render import run_tool, tool_path as tool
from .evidence import DependencyAccessDenied, Evidence, UnstableInputs, parse_json
from .manifest import COMPONENTS
from .probe import (
    FRAME_TOLERANCE, SAMPLE_TOLERANCE, FilmMeasurements, film_measurements, number, wav_probe_matches,
)

PENDING = "pending_manual_review"
PASS, WARNING, FAIL, NOT_CHECKED = "PASS", "WARNING", "FAIL", "NOT_CHECKED"
MISMATCH = "Compare the selected references and correct the source package."
REBUILD = "Inspect the source engine locally and supply its complete, valid output."
LIMITATION = "Review the evidence manually or supply the missing evidence."
NONE = "No technical action required."
ASSEMBLY_ASSETS = (("image", ".png"), ("audio", ".wav"))


class ToolsUnavailable(Exception):
    """A local technical check could not run."""


def aggregate(findings: list[dict]) -> tuple[str, bool]:
    complete = not any(item["required"] and item["status"] == NOT_CHECKED for item in findings)
    if any(item["status"] == FAIL for item in findings):
        return FAIL, complete
    if not complete or not any(item["status"] == PASS and item["required"] for item in findings):
        return NOT_CHECKED, complete
    if any(item["status"] == WARNING for item in findings):
        return WARNING, complete
    return PASS, complete


def run_document(data: dict, run_id: str) -> None:
    research.require_identity(data, {"schema_version": 1, "run_id": run_id}, "record")


def scene_entries(value: object, key: str = "id") -> list[dict]:
    entries = items(value, "scenes", 1, MAX_SCENES)
    ids = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ResearchError("invalid scene record")
        ids.append(identifier(entry.get(key), "scene"))
    unique(ids, "scenes")
    return entries


def project(value: object) -> dict:
    data = record(value, "project", "id title language")
    identifier(data["id"], "project.id")
    if any(not isinstance(data[key], str) or not data[key].strip() for key in ("title", "language")):
        raise ResearchError("invalid project metadata")
    return data


def asset_reference(value: object, field: str) -> dict:
    asset = record(value, field, "path provenance")
    required_text(asset, "path", field)
    origin = record(asset["provenance"], field, "source rights")
    for key in ("source", "rights"):
        required_text(origin, key, field)
    return asset


def scene_assets(scenes: list[dict], asset: str) -> list:
    return [(scene["id"], {key: scene[asset][key] for key in ("path", "provenance")})
            for scene in scenes]


def assembly_entries(value: object, *, report: bool = False) -> list[dict]:
    entries = scene_entries(value)
    for entry in entries:
        record(entry, "assembly_scene", "id image audio frames" if report else "id image audio")
        for key, suffix in ASSEMBLY_ASSETS:
            asset = asset_reference(entry[key], key)
            local_parts(asset["path"], suffix, key)
        if report:
            integer(entry["frames"], "frames", 1, (MAX_SCENE_MS * FPS + 999) // 1000)
    return entries


def inspect_film(ffprobe: str, path: Path) -> dict:
    raw = run_tool(ffprobe, [
        "-v", "error", "-protocol_whitelist", "file",
        "-f", "mov", "-enable_drefs", "0", "-use_absolute_path", "0",
        "-show_entries", (
            "format=format_name,duration:format_tags=major_brand:"
            "stream=codec_type,codec_name,width,height,avg_frame_rate,r_frame_rate,"
            "nb_frames,sample_rate,channels,duration"
        ),
        "-of", "json", str(path),
    ], path.parent, timeout=30, restricted_env=True)
    return probe_document(raw, allow_partial=True)


def decode_film(ffmpeg: str, path: Path) -> None:
    run_tool(ffmpeg, [
        "-nostdin", "-v", "error", "-xerror", "-protocol_whitelist", "file",
        "-f", "mov", "-enable_drefs", "0", "-use_absolute_path", "0",
        "-err_detect", "explode", "-i", str(path),
        "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-",
    ], path.parent, timeout=120, restricted_env=True)


class Audit:
    def __init__(self, evidence: Evidence, manifest: dict):
        self.evidence = evidence
        self.workspace = evidence.workspace
        self.manifest = manifest
        self.refs = manifest["references"]
        self.full = manifest["scope"] == "full"
        self.findings: list[dict] = []
        self.components: dict = {}
        self.images: dict = {}
        self.image_integrity: list[dict] = []
        self.image_checks_unavailable = False

    def add(self, component: str, code: str, status: str, description: str,
            action: str = NONE, *, required: bool = True, scene: str | None = None) -> None:
        finding = {
            "component": component, "code": code, "status": status, "required": required,
            "severity": {PASS: "info", WARNING: "warning", FAIL: "blocking",
                         NOT_CHECKED: "blocking" if required else "info"}[status],
            "description": description, "operator_action": action,
        }
        if scene is not None:
            finding["scene_id"] = scene
        self.findings.append(finding)

    def test(self, component: str, code: str, condition: bool, description: str,
             *, scene: str | None = None) -> None:
        self.add(component, code, PASS if condition else FAIL, description,
                 NONE if condition else MISMATCH, scene=scene)

    def gap(self, component: str, code: str, description: str, *, required: bool = False) -> None:
        self.add(component, code, NOT_CHECKED, description, LIMITATION, required=required)

    def unavailable(self, component: str, description: str) -> None:
        self.gap(component, "COMPONENT_CHECK_UNAVAILABLE", description,
                 required=component in self.manifest["required_components"])

    @contextmanager
    def check(self, component: str, label: str = "", *, images: bool = False) -> Iterator[None]:
        prefix = f"{label}. " if label else ""
        try:
            yield
        except UnstableInputs:
            raise
        except MediaToolUnavailable as exc:
            self.unavailable(component, prefix + exc.descriptions[exc.reason])
        except DependencyUnavailable:
            self.unavailable(component, prefix + "Live evidence could not be checked.")
        except (DependencyAccessDenied, ToolsUnavailable, OSError) as exc:
            if images:
                self.image_checks_unavailable = True
            description = ("The OS denied access to a QA dependency."
                           if isinstance(exc, (DependencyAccessDenied, PermissionError))
                           else "A local check could not run.")
            self.unavailable(component, prefix + description)
        except (ProductionError, ValueError, KeyError, TypeError, IndexError, AttributeError):
            required = component in self.manifest["required_components"]
            self.add(component, "COMPONENT_INVALID", FAIL,
                     prefix + "A dependency was missing, invalid or inconsistent.", REBUILD, required=required)
            self.gap(component, "COMPONENT_CHECKS_SKIPPED",
                     "The invalid dependency prevented further checks.", required=required)

    def identity(self, component: str, *, project_id: str | None = None,
                 language: str | None = None, scenes: list | None = None,
                 purpose: str | None = None) -> None:
        if project_id is not None:
            self.test(component, "PROJECT_ID", project_id == self.manifest["project_id"],
                      "Project identifier compared with QA manifest.")
        else:
            self.gap(component, "PROJECT_ID_UNAVAILABLE", "Source contract has no project identifier.")
        if language is not None:
            self.test(component, "LANGUAGE", audio_locale(language) == self.manifest["language"].lower(),
                      "Language compared with QA manifest.")
        else:
            self.gap(component, "LANGUAGE_UNAVAILABLE", "Source contract has no language.")
        if scenes is not None:
            self.test(component, "SCENE_ORDER", scenes == self.manifest["scenes"],
                      "Scene identifiers and order compared with QA manifest.")
        if purpose is not None:
            self.test(component, "PURPOSE", purpose == self.manifest["purpose"],
                      "Structured source purpose compared with QA manifest.")
        else:
            self.gap(component, "PURPOSE_UNAVAILABLE", "Source contract has no structured purpose.")

    def research_dependencies(self, run_id: str) -> None:
        research.run_identity(run_id)
        self.evidence.read(f"input/research/{run_id}/research-index.json", ".json")
        for name in research.OUTPUT_FILES:
            self.evidence.read(f"output/{run_id}/{name}", ".json")
        self.evidence.read(f"review/{run_id}/review.json", ".json")
        metadata = self.evidence.json(f"output/{run_id}/sources.json")
        for source in items(metadata.get("sources"), "sources", 0, 32):
            source_id = identifier(source["source_id"], "source_id")
            self.evidence.read(f"output/{run_id}/snapshots/source-{source_id}.txt", ".txt")
        self.evidence.research_approvals(run_id)

    def research(self, run_id: str):
        self.research_dependencies(run_id)
        bundle = research.validate_package(self.workspace, run_id)
        brief = bundle.brief
        if "ai_provenance" in brief:
            self.evidence.provenance_checks.add((research.validate_package, run_id))
            self.add("research", "AI_PROVENANCE_CURRENT", PASS,
                     "Reviewed simulated AI revision and its current dependencies checked.")
        self.identity("research", project_id=brief["project_id"], purpose=brief["purpose"],
                      language=next((tag for tag in brief["target_languages"]
                                     if tag == self.manifest["language"]), brief["target_languages"][0]))
        return bundle

    def script_dependencies(self, run_id: str) -> dict:
        research.run_identity(run_id)
        prefix = f"output/script/{run_id}"
        self.evidence.read(f"{prefix}/{script.INDEX}", ".json")
        for name in script.FILES:
            self.evidence.read(f"{prefix}/{name}", ".json")
        draft = self.evidence.json(f"{prefix}/{script.PACKAGE}")
        manifest = validate_script_manifest(draft.get("manifest"))
        self.research_dependencies(manifest["research"]["run_id"])
        return draft

    def track_script_provenance(self, run_id: str, package: dict) -> None:
        if ("ai_provenance" in package
                or package["research_provenance"]["schema_version"] == research.AI_PACKAGE_VERSION):
            self.evidence.provenance_checks.add((script.validate_package, run_id))

    def script(self, run_id: str) -> dict:
        self.script_dependencies(run_id)
        package = script.validate_package(self.workspace, run_id)
        manifest = package["manifest"]
        self.identity("script", project_id=package["research_provenance"]["project_id"],
                      language=manifest["language"], scenes=[scene["id"] for scene in manifest["scenes"]],
                      purpose=manifest["purpose"])
        self.add("script", "SCRIPT_RESEARCH_CURRENT", PASS,
                 "Script claims, source snapshots and approval digests checked against current Research records.")
        self.track_script_provenance(run_id, package)
        if "ai_provenance" in package:
            self.add("script", "AI_PROVENANCE_CURRENT", PASS,
                     "Reviewed simulated AI revision and its current dependencies checked.")
        return package

    def png(self, name: str, component: str, scene: str) -> None:
        if name in self.images:
            self.test(component, "PNG_REUSED", self.images[name],
                      "Previously checked PNG referenced by the assembly.", scene=scene)
            return
        data = self.evidence.read(f"input/{name}", ".png")
        observed = self.evidence.files[f"input/{name}"]
        expected = self.manifest["criteria"].get("png_sha256", {}).get(name)
        state = "observed_only" if expected is None else ("reference_matched" if expected == observed else "mismatch")
        integrity = {
            "path": f"input/{name}", "observed_sha256": observed,
            "reference_sha256": expected, "state": state,
            "reference_status": "not_supplied" if expected is None else "operator_supplied",
        }
        self.image_integrity.append(integrity)
        if expected is None:
            required = self.full
            self.add(component, "PNG_REFERENCE_MISSING", NOT_CHECKED if required else WARNING,
                     "Current PNG SHA-256 recorded. No prior reference was supplied.", LIMITATION,
                     required=required, scene=scene)
        else:
            self.test(component, "PNG_REFERENCE_SHA256", expected == observed,
                      "Current PNG SHA-256 compared with the operator reference.", scene=scene)
        try:
            from PIL import Image
        except ModuleNotFoundError:
            raise ToolsUnavailable from None
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(data), formats=["PNG"]) as image:
                    dimensions = image.size
                    if max(dimensions) > 8192 or dimensions[0] * dimensions[1] > 40_000_000:
                        raise ResearchError("PNG exceeds the pixel limit")
                    if getattr(image, "n_frames", 1) != 1:
                        raise ResearchError("expected a single static PNG frame")
                    image.verify()
                with Image.open(io.BytesIO(data), formats=["PNG"]) as image:
                    image.load()
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise ResearchError("invalid PNG") from None
        required_dimensions = self.manifest["criteria"].get("png_dimensions")
        integrity["dimensions"] = dict(zip(("width", "height"), dimensions, strict=True))
        valid = required_dimensions is None or dimensions == (required_dimensions["width"], required_dimensions["height"])
        self.test(component, "PNG_DECODE_AND_DIMENSIONS", valid,
                  "PNG decoded and dimensions checked against applicable limits.", scene=scene)
        self.images[name] = valid

    def graphics(self, run_id: str) -> list:
        index = self.evidence.json(f"input/graphics/{run_id}/video-images.json")
        run_document(index, run_id)
        keys = "schema_version run_id images" + (" language" if "language" in index else "")
        record(index, "graphics_index", keys)
        entries = scene_entries(index["images"])
        items(entries, "images", 1, 12)
        if "language" in index:
            graphic_text(index, "language", "graphics_index", 64)
        self.identity("graphics", language=index.get("language"), scenes=[entry["id"] for entry in entries])
        for entry in entries:
            record(entry, "image_entry", "id title image sources")
            graphic_text(entry, "title", "image_entry", 120)
            validate_graphic_sources(entry, "image_entry")
            image = asset_reference(entry["image"], "image")
            research.require_match(image["path"], f"graphics/{run_id}/{entry['id']}.png", "image.path")
        self.components["graphics"] = entries
        for entry in entries:
            with self.check("graphics", "Graphic PNG", images=True):
                self.png(entry["image"]["path"], "graphics", entry["id"])
        return entries

    def wav(self, name: str) -> tuple[bytes, int, int]:
        data = self.evidence.read(f"input/{name}", ".wav")
        samples, rate = wav_metadata(data, "audio")
        return data, samples, rate

    def audio(self, run_id: str) -> dict:
        index_name = f"audio/{run_id}/video-audio.json"
        index = self.evidence.json(f"input/{index_name}")
        run_document(index, run_id)
        active_project = project(index.get("project"))
        entries = scene_entries(index.get("scenes"))
        self.identity("audio", project_id=active_project["id"], language=active_project["language"],
                      scenes=[entry["id"] for entry in entries])
        report = self.evidence.json(f"output/{run_id}/technical-report.json", floats=True)
        review = self.evidence.json(f"review/{run_id}/review.json")
        for document in (report, review):
            run_document(document, run_id)
            research.require_match(document.get("project"), active_project, "audio.project")
        for key in ("status", "audio_validation", "handoff_status"):
            research.require_match(report.get(key), "passed", "audio.report")
        research.require_match(report.get("errors"), [], "audio.errors")
        research.require_match(report.get("expected"), {
            "format": "wav", "codec": "pcm_s16le", "bits_per_sample": 16,
            "sample_rate": SAMPLE_RATE, "channels": 1, "integrated_lufs": TARGET_LUFS,
            "lufs_tolerance": LUFS_TOLERANCE, "max_true_peak_dbtp": MAX_PEAK_DBTP,
            "min_duration_seconds": MIN_DURATION,
        }, "audio.expected")
        research.require_match(review.get("status"), PENDING, "audio.review_status")
        research.require_match(review.get("technical_report"), f"output/{run_id}/technical-report.json", "audio.report")
        research.require_match(review.get("video_audio_index"), f"input/{index_name}", "audio.index")
        name = report["manifest"]
        self.evidence.json(f"input/{name}", floats=True)
        manifest = load_audio(self.workspace / "input", name)
        tts = report["tts"]
        for key in ("provider", "voice"):
            research.require_match(tts.get(key), getattr(manifest, key), "audio.tts")
        if manifest.provider == "qa-fixture":
            self.test("audio", "FIXTURE_PURPOSE", self.manifest["purpose"] == "demonstration",
                      "QA fixture adapter restricted to demonstration material.")
        research.require_match(active_project, {
            "id": manifest.project_id, "title": manifest.title, "language": manifest.language,
        }, "audio.manifest.project")
        research.require_match([scene.scene_id for scene in manifest.scenes], [entry["id"] for entry in entries],
                               "audio.manifest.scenes")
        if manifest.pronunciation_dictionary is not None:
            self.evidence.json(f"input/{manifest.pronunciation_dictionary}")
        details = scene_entries(report.get("scenes"))
        research.require_match([detail["id"] for detail in details], [entry["id"] for entry in entries], "audio.scenes")
        for entry, detail in zip(entries, details, strict=True):
            scene = entry["id"]
            filename = f"scene-{scene}.wav"
            audio = asset_reference(entry.get("audio"), "audio")
            name = f"audio/{run_id}/{filename}"
            research.require_match(audio["path"], name, "audio.path")
            research.require_match(detail.get("status"), "passed", "audio.scene.status")
            research.require_match(detail.get("file"), filename, "audio.scene.file")
        # A later measurement failure does not invalidate already checked index links.
        linked_audio = {"entries": entries, "manifest": manifest, "index": index_name}
        self.components["audio"] = linked_audio
        for entry, detail in zip(entries, details, strict=True):
            with self.check("audio"):
                self.check_audio_scene(run_id, entry, detail)
        self.gap("audio", "AUDIO_HISTORICAL_NORMALIZATION_UNVERIFIED",
                 "Audio Engine v1 does not bind its normalization report to a historical WAV digest.")
        return linked_audio

    def check_audio_scene(self, run_id: str, entry: dict, detail: dict) -> None:
        scene = entry["id"]
        filename = f"scene-{scene}.wav"
        name = entry["audio"]["path"]
        data, samples, rate = self.wav(name)
        with self.check("audio", "Archived WAV copy"):
            archived = self.evidence.read(f"output/{run_id}/{filename}", ".wav")
            self.test("audio", "WAV_ARCHIVED_COPY", data == archived,
                      "Assembly WAV compared byte-for-byte with archived output.", scene=scene)
        duration = Fraction(samples, rate)
        tolerances = {
            "duration_seconds": SAMPLE_TOLERANCE, "integrated_lufs": Fraction(1, 10),
            "true_peak_dbtp": Fraction(1, 10),
        }
        stored = {key: number(detail[key]) if type(detail.get(key)) in (int, float) else None
                  for key in tolerances}
        stored_duration = stored["duration_seconds"]
        duration_matches = (stored_duration is not None and stored_duration > 0
                            and abs(stored_duration - duration) <= SAMPLE_TOLERANCE)
        self.test("audio", "AUDIO_REPORT_PCM_DURATION", duration_matches,
                  "Reported duration compared with the exact PCM sample count and rate.", scene=scene)
        report_valid = (duration_matches and detail.get("decoded") is True
                        and wav_probe_matches(detail.get("probe"), duration)
                        and None not in stored.values())
        description = "Stored WAV probe and audio measurements compared with the current WAV."
        if not report_valid:
            self.test("audio", "AUDIO_REPORT_METADATA", False, description, scene=scene)
        with wave.open(io.BytesIO(data), "rb") as wav:
            valid = (rate == SAMPLE_RATE and wav.getsampwidth() == 2 and wav.getnchannels() == 1
                     and duration >= Fraction(str(MIN_DURATION)))
        if not valid:
            self.test("audio", "WAV_PCM", False, "WAV PCM checked against Audio Engine parameters.", scene=scene)
            return
        fresh = {}
        verify_audio(tool("ffmpeg"), tool("ffprobe"), self.workspace / "input" / name, fresh,
                     restricted_env=True)
        if not wav_probe_matches(fresh["probe"], duration):
            raise MediaToolUnavailable("response")
        self.test("audio", "WAV_PCM_AND_LOUDNESS", True,
                  "Current WAV decoded and checked with Audio Engine acceptance rules.", scene=scene)
        if report_valid:
            self.test("audio", "AUDIO_REPORT_METADATA",
                      wav_probe_matches(detail["probe"], duration, current=fresh["probe"]) and all(
                          abs(stored[key] - number(fresh[key])) <= tolerance
                          for key, tolerance in tolerances.items()
                      ), description, scene=scene)

    def assembly_references(self, name: str) -> dict:
        data = self.evidence.json(f"input/{name}")
        record(data, "video_manifest", "schema_version project_id title language video scenes")
        integer(data["schema_version"], "video.schema_version", 1, 1)
        metadata = project({"id": data["project_id"], "title": data["title"], "language": data["language"]})
        if not LANGUAGE_TAG.fullmatch(metadata["language"]):
            raise ResearchError("Invalid assembly language tag")
        research.require_match(data["video"], {"width": WIDTH, "height": HEIGHT, "fps": FPS}, "video")
        return {"name": name, "entries": assembly_entries(data["scenes"]), "project": metadata, "frames": {}}

    def assembly_artifacts(self, component: str, assembly: dict, *, declared: dict | None = None) -> None:
        for entry in assembly["entries"]:
            scene = entry["id"]
            with self.check(component, "Assembly PNG", images=True):
                self.png(entry["image"]["path"], component, scene)
            with self.check(component, "Assembly WAV"):
                _, samples, rate = self.wav(entry["audio"]["path"])
                frames = (samples * FPS + rate - 1) // rate
                assembly["frames"][scene] = frames
                if declared is None:
                    self.add(component, "WAV_FRAME_ROUNDING", PASS,
                             "Assembly scene frame count derived from verified PCM.", scene=scene)
                else:
                    self.test(component, "WAV_FRAME_ROUNDING", frames == declared[scene],
                              "Reported scene frames compared with the rounded PCM sample count.", scene=scene)

    def video_manifest(self, name: str) -> dict:
        assembly = self.assembly_references(name)
        metadata = assembly["project"]
        self.identity("video_manifest", project_id=metadata["id"], language=metadata["language"],
                      scenes=[entry["id"] for entry in assembly["entries"]])
        self.assembly_index_links("video_manifest", assembly)
        self.assembly_artifacts("video_manifest", assembly)
        return assembly

    def subtitle_assembly_dependency(self, manifest: dict, reference: dict, report: dict | None) -> list[dict]:
        name = manifest["video_manifest"]
        assembly = self.assembly_references(name)
        research.require_match(self.evidence.files[f"input/{name}"], reference["sha256"], "video_manifest.sha256")
        for entry in assembly["entries"]:
            for key, suffix in ASSEMBLY_ASSETS:
                self.evidence.read(f"input/{entry[key]['path']}", suffix)
        if report is not None:
            current = video_reference(self.workspace / "input", manifest, report["scenes"])
            research.require_match(current, reference, "video_manifest")
        return assembly["entries"]

    def subtitles(self, run_id: str) -> dict | None:
        prefix = f"output/subtitles/{run_id}"
        artifacts = {name: self.evidence.read(f"{prefix}/{name}", Path(name).suffix)
                     for name in (subtitles.INDEX, *subtitles.ARTIFACTS)}
        package = parse_json(artifacts[subtitles.INDEX], subtitles.INDEX)
        subtitles.verify_artifact_digests(package, artifacts, run_id)
        sources = package["sources"]
        name = sources["manifest"]["path"]
        self.evidence.read(f"input/{name}", ".json")
        input_root = self.workspace / "input"
        manifest, digest = load_subtitles(input_root, name)
        if digest != self.evidence.files[f"input/{name}"]:
            raise UnstableInputs("Subtitle Manifest changed during inspection")

        report = None
        with self.check("subtitles", "Local subtitle artifacts and source WAVs"):
            report = subtitles.local_timeline(
                run_id, manifest, {"path": name, "sha256": digest}, package, artifacts,
                lambda path, _limit, _field: self.evidence.read(f"input/{path}", ".wav"),
            )

        dependencies_start = len(self.findings)
        if manifest["audio_index"] is not None:
            with self.check("subtitles", "Subtitle audio index"):
                self.evidence.read(f"input/{manifest['audio_index']}", ".json")
                research.require_match(indexed_audio(input_root, manifest), sources["audio_index"], "audio_index")
        images = []
        if manifest["video_manifest"] is not None:
            with self.check("subtitles", "Subtitle assembly dependency", images=True):
                images = self.subtitle_assembly_dependency(manifest, sources["video_manifest"], report)
        script_id = manifest["provenance"]["script_run_id"]
        if script_id is not None:
            with self.check("subtitles", "Subtitle Script Package"):
                script_package = self.script_dependencies(script_id)
                research.require_match(script_reference(self.workspace, manifest), sources["script"], "script")
                self.track_script_provenance(script_id, script_package)

        dependencies_current = report is not None and not any(
            finding["status"] in (FAIL, NOT_CHECKED) for finding in self.findings[dependencies_start:]
        )
        for entry in images:
            with self.check("subtitles", "Subtitle assembly PNG", images=True):
                self.png(entry["image"]["path"], "subtitles", entry["id"])
        if report is None:
            return None
        if dependencies_current:
            self.add("subtitles", "SUBTITLE_DEPENDENCIES_CURRENT", PASS,
                     "Referenced Subtitle Package source contracts and digests checked.")
        self.identity("subtitles", project_id=package["project_id"], language=package["language"],
                      scenes=[scene["id"] for scene in report["scenes"]], purpose=package["purpose"])
        self.gap("subtitles", "SPEECH_MATCH_UNVERIFIED", "Speech-to-text agreement requires a manual review.")
        self.add("subtitles", "SUBTITLE_FILES_AND_WAV_SHA256", PASS,
                 "SRT, WebVTT, cue boundaries and referenced WAV digests verified by Subtitle Engine.")
        warning_codes = {warning["code"] for warning in report["warnings"]}
        for code, description in (
            ("line_too_long", "Subtitle lines exceed the configured character limit."),
            ("too_many_lines", "Subtitle cues exceed the configured line count."),
            ("duration_too_short", "Subtitle cues are shorter than the configured readability target."),
            ("duration_too_long", "Subtitle cues exceed the configured readability duration."),
            ("reading_speed_too_high", "Subtitle cues exceed the configured reading speed."),
        ):
            if code in warning_codes:
                self.add("subtitles", f"SUBTITLE_{code.upper()}", WARNING, description, LIMITATION, required=False)
        if package["timing_mode"] == "estimated":
            self.add("subtitles", "SUBTITLE_TIMING_ESTIMATED", WARNING,
                     "Subtitle cues use estimated timing.", LIMITATION, required=False)
        return {"manifest": manifest, "report": report, "package": package if dependencies_current else {}}

    def film(self, run_id: str) -> dict:
        name = f"output/{run_id}/film.mp4"
        report = self.evidence.json(f"output/{run_id}/technical-report.json", floats=True)
        review = self.evidence.json(f"review/{run_id}/review.json")
        for document in (report, review):
            run_document(document, run_id)
        active_project = project(report.get("project"))
        research.require_match(review.get("project"), active_project, "film.project")
        research.require_match(review.get("status"), PENDING, "film.review_status")
        research.require_match(review.get("film"), name, "film.path")
        research.require_match(review.get("technical_report"), f"output/{run_id}/technical-report.json", "film.report")
        research.require_match(report.get("status"), "passed", "film.report_status")
        research.require_match(report.get("errors"), [], "film.errors")
        entries = assembly_entries(report.get("scenes"), report=True)
        self.identity("film", project_id=active_project["id"], language=active_project["language"],
                      scenes=[scene["id"] for scene in entries])
        declared = {scene["id"]: scene["frames"] for scene in entries}
        frames = sum(declared.values())
        expected_verified = False
        with self.check("film", "Expected film metadata"):
            research.require_match(report.get("expected"), {
                "container": "mp4", "video_codec": "h264", "audio_codec": "aac", "width": WIDTH,
                "height": HEIGHT, "fps": FPS, "sample_rate": SAMPLE_RATE, "audio_channels": 2,
                "frames": frames, "duration_seconds": frames / FPS,
            }, "film.expected")
            expected_verified = True
        stored = film_measurements(report.get("probe"), frames)
        if not stored.passed:
            self.test("film", "FILM_REPORT_PROBE", False,
                      "Stored MP4 probe measurements checked against the declared timeline and format.")

        assembly = None
        with self.check("film", "Assembly references", images=True):
            manifest_name = report["manifest"]
            local_parts(manifest_name, ".json", "film.manifest")
            if "video_manifest" in self.refs:
                self.link("film", "FILM_ASSEMBLY_RUN", manifest_name == self.refs["video_manifest"],
                          "Film report references the selected assembly manifest.")
            candidate = self.assembly_references(manifest_name)
            research.require_match(active_project, candidate["project"], "film.manifest.project")
            references = [{key: entry[key] for key in ("id", "image", "audio")} for entry in entries]
            research.require_match(references, candidate["entries"], "film.scenes")
            assembly = candidate
            explicit = self.components.get("video_manifest")
            if not explicit or explicit["name"] != manifest_name:
                self.assembly_index_links("film", assembly)
        if assembly is not None:
            self.assembly_artifacts("film", assembly, declared=declared)

        current = None
        with self.check("film", "Rendered MP4"):
            path = self.evidence.read(name, ".mp4")
            current = film_measurements(inspect_film(tool("ffprobe"), path), frames)
            self.check_film_streams(path, current, stored)
            self.evidence.read(name, ".mp4")
        self.gap("film", "FILM_CONTENT_ORIGIN_UNVERIFIED",
                 "Media Engine v1 has no render-time hashes proving which source bytes reached the film.")
        return {
            "declared": declared, "expected_verified": expected_verified, "assembly": assembly,
            "measured_timeline": current.timeline if current is not None else None,
        }

    def check_film_streams(self, path: Path, current: FilmMeasurements, stored: FilmMeasurements) -> None:
        invalid = False in current.checks or current.video_duration is False
        if False in current.checks or None not in current.checks:
            self.test("film", "FILM_STREAMS_AND_DURATION", all(current.checks),
                      "Current MP4 streams and duration checked against the Media Engine contract.")
        if current.durations[2] is not None:
            self.test("film", "FILM_VIDEO_DURATION", current.video_duration,
                      "Current video stream duration compared with the declared timeline within one frame.")
        if stored.passed:
            durations_agree = all(
                abs(saved - measured) <= FRAME_TOLERANCE
                for saved, measured in zip(stored.durations, current.durations, strict=True)
                if measured is not None
            )
            if invalid or not durations_agree or current.complete:
                self.test("film", "FILM_REPORT_PROBE", not invalid and durations_agree,
                          "Stored and current MP4 measurements compared within one frame.")
        if not current.complete:
            raise MediaToolUnavailable("response")
        if current.passed:
            try:
                decode_film(tool("ffmpeg"), path)
            except MediaToolUnavailable as exc:
                self.unavailable("film", f"MP4 decoding unavailable. {exc.descriptions[exc.reason]}")
            else:
                self.add("film", "FILM_DECODED", PASS, "Both current MP4 streams decoded to completion.")

    def link(self, component: str, code: str, condition: bool | None, description: str) -> None:
        if condition is None:
            self.gap(component, code, description, required=self.full)
        else:
            self.test(component, code, condition, description)

    def cross_check(self) -> None:
        found = self.components
        draft = found.get("script")
        captions = found.get("subtitles")
        explicit_assembly = found.get("video_manifest")
        sound = found.get("audio")
        film = found.get("film")

        if draft and "research" in self.refs:
            self.link("script", "SCRIPT_RESEARCH_RUN", draft["research_provenance"]["run_id"] == self.refs["research"],
                      "Script research run compared with the selected Research Package.")
        if sound and draft:
            self.link("audio", "AUDIO_SCRIPT_NARRATION", [
                (scene.scene_id, narration(scene.narration, "audio.narration")) for scene in sound["manifest"].scenes
            ] == [(scene["id"], narration(scene["narration"], "script.narration"))
                  for scene in draft["manifest"]["scenes"]], "Audio input narration compared with the selected script.")
        if captions and draft:
            linked = captions["manifest"]["provenance"]["script_run_id"]
            self.link("subtitles", "SUBTITLE_SCRIPT_RUN", None if linked is None else linked == self.refs["script"],
                      "Subtitle provenance compared with the selected Script Package.")
        if captions and sound:
            subtitle_manifest = captions["manifest"]
            linked = subtitle_manifest["audio_index"]
            self.link("subtitles", "SUBTITLE_AUDIO_RUN", None if linked is None else linked == sound["index"],
                      "Subtitle audio index compared with the selected Audio run.")
            self.link("subtitles", "SUBTITLE_AUDIO_ASSETS",
                      scene_assets(subtitle_manifest["scenes"], "audio") == scene_assets(sound["entries"], "audio"),
                      "Subtitle WAV references compared with the selected Audio run.")
        if captions and explicit_assembly:
            self.assembly_subtitle_links(explicit_assembly, captions)
        if film and captions:
            film_assembly = film["assembly"]
            if film_assembly and (not explicit_assembly or film_assembly["name"] != explicit_assembly["name"]):
                self.assembly_subtitle_links(film_assembly, captions)
        if "film" in self.refs and "subtitles" in self.refs:
            self.film_subtitle_timelines(film, captions)

    def film_subtitle_timelines(self, film: dict | None, captions: dict | None) -> None:
        declared_match = measured_match = None
        timeline = film["measured_timeline"] if film is not None else None
        missing_measurement = ""
        if timeline is None:
            missing_measurement = "Usable current MP4 timing measurements are unavailable."
        elif captions is not None:
            missing_measurement = "Current MP4 timing measurements are incomplete."
        if captions is None:
            missing_measurement = (missing_measurement + " The subtitle timeline could not be verified "
                                   "from local artifacts and source WAVs.").strip()
        if film is not None and captions is not None:
            report = captions["report"]
            declared = list(film["declared"].items())
            expected = [(scene["id"], scene["frame_count"]) for scene in report["scenes"]]
            if declared != expected or report["fps"] != FPS:
                declared_match = False
            elif film["expected_verified"] and film["assembly"] is not None:
                declared_match = True
            if timeline is not None:
                measured_match = timeline.matches(report["total_frames"], report["fps"])

        required = self.full or {"film", "subtitles"}.issubset(self.manifest["required_components"])
        for code, result, description, unavailable in (
            ("FILM_SUBTITLE_DECLARED_TIMELINE", declared_match,
             "Declared film and subtitle scene timelines compared.",
             "Declared timeline comparison requires the validated assembly and reports."),
            ("FILM_SUBTITLE_TIMELINE", measured_match,
             "Current MP4 timing compared with the subtitle timeline verified from local artifacts and source WAVs.",
             missing_measurement),
        ):
            if result is None:
                self.gap("film", code, unavailable, required=required)
            else:
                self.add("film", code, PASS if result else FAIL, description,
                         NONE if result else MISMATCH, required=required)

    def assembly_index_links(self, component: str, assembly: dict) -> None:
        graphics = self.components.get("graphics")
        sound = self.components.get("audio")
        if graphics:
            self.link(component, "ASSEMBLY_GRAPHICS",
                      scene_assets(assembly["entries"], "image") == scene_assets(graphics, "image"),
                      "Assembly image references compared with the selected Graphic run.")
        if sound:
            self.link(component, "ASSEMBLY_AUDIO",
                      scene_assets(assembly["entries"], "audio") == scene_assets(sound["entries"], "audio"),
                      "Assembly WAV references compared with the selected Audio run.")

    def assembly_subtitle_links(self, assembly: dict, captions: dict) -> None:
        linked = captions["manifest"]["video_manifest"]
        self.link("subtitles", "SUBTITLE_ASSEMBLY_RUN",
                  None if linked is None else linked == assembly["name"],
                  "Subtitle provenance compared with the selected assembly manifest.")
        timing = {scene["id"]: scene["frame_count"] for scene in captions["report"]["scenes"]}
        verified_frames = assembly["frames"]
        available_match = all(timing.get(scene) == count for scene, count in verified_frames.items())
        complete = len(verified_frames) == len(assembly["entries"])
        if not available_match or complete:
            self.test("subtitles", "SUBTITLE_ASSEMBLY_TIMELINE",
                      available_match and list(timing) == list(verified_frames),
                      "Subtitle scene frame counts compared with verified assembly WAVs.")
        else:
            self.link("subtitles", "SUBTITLE_ASSEMBLY_TIMELINE", None,
                      "Subtitle timeline comparison requires the unverified assembly WAVs.")
        self.link("subtitles", "SUBTITLE_ASSEMBLY_AUDIO",
                  scene_assets(captions["manifest"]["scenes"], "audio") == scene_assets(assembly["entries"], "audio"),
                  "Subtitle and assembly WAV references compared.")

    def run(self) -> None:
        for component in COMPONENTS:
            required = component in self.manifest["required_components"]
            reference = self.refs.get(component)
            if reference is None:
                if required:
                    self.add(component, "COMPONENT_MISSING", FAIL, "Required reference was not supplied.", REBUILD)
                    self.gap(component, "COMPONENT_CHECKS_SKIPPED",
                             "Artifact checks require the missing component.", required=True)
                else:
                    self.gap(component, "COMPONENT_OUT_OF_SCOPE", "Component was outside the declared QA scope.")
                continue
            start = len(self.findings)
            with self.check(component, images=component in ("graphics", "video_manifest", "subtitles", "film")):
                checked = getattr(self, component)(reference)
                if checked is not None:
                    self.components[component] = checked
            if not any(item["status"] == FAIL or item["code"] == "COMPONENT_CHECK_UNAVAILABLE"
                       for item in self.findings[start:]):
                self.add(component, "COMPONENT_CHECKED", PASS, "Available component contracts checked.",
                         required=required)
        try:
            self.cross_check()
        except UnstableInputs:
            raise
        except (ProductionError, ValueError, KeyError, TypeError):
            self.add("qa", "CROSS_COMPONENT_REFERENCE_INVALID", FAIL,
                     "One or more cross-component references were inconsistent.", MISMATCH)
        observed_images = {item["path"] for item in self.image_integrity}
        for name in sorted(self.manifest["criteria"].get("png_sha256", {})):
            if f"input/{name}" in observed_images:
                continue
            if self.image_checks_unavailable:
                self.gap("graphics", "PNG_REFERENCE_NOT_CHECKED",
                         "The relevant image checks could not finish.", required=True)
            else:
                self.add("graphics", "PNG_REFERENCE_UNUSED", FAIL,
                         "A supplied PNG reference was outside the checked image set.", MISMATCH)
