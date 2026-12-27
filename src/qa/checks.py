"""QA adapters for the published Research, Script, Graphic, Audio, Media and Subtitle contracts."""

import io
import math
import warnings
import wave
from fractions import Fraction
from pathlib import Path

from ..audio.manifest import load_manifest as load_audio
from ..audio.processing import TARGET_LUFS
from ..audio.quality import LUFS_TOLERANCE, MAX_PEAK_DBTP, MIN_DURATION, verify as verify_audio
from ..graphics.manifest import sources as validate_graphic_sources, text as graphic_text
from ..media_process import MediaToolUnavailable, probe_document
from ..research import package as research
from ..research.validation import ResearchError, identifier, items, record, unique
from ..script import package as script
from ..script.manifest import validate_manifest as validate_script_manifest
from ..subtitles import package as subtitles
from ..subtitles.manifest import MAX_SCENES, load_manifest as load_subtitles, narration
from ..subtitles.sources import audio_locale, wav_metadata
from ..video.manifest import (
    FPS, HEIGHT, SAMPLE_RATE, WIDTH, ProductionError, load_manifest as load_video, required_text,
)
from ..video.render import as_fraction, output_errors, run_tool, tool_path as tool
from .evidence import Evidence, UnstableInputs
from .manifest import COMPONENTS

PENDING = "pending_manual_review"
PASS, WARNING, FAIL, NOT_CHECKED = "PASS", "WARNING", "FAIL", "NOT_CHECKED"
MISMATCH = "Compare the selected references and correct the source package."
REBUILD = "Inspect the source engine locally and supply its complete, valid output."
LIMITATION = "Review the evidence manually or supply the missing evidence."
NONE = "No technical action required."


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
    return probe_document(raw)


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
        self.identity("research", project_id=brief["project_id"], purpose=brief["purpose"],
                      language=next((tag for tag in brief["target_languages"]
                                     if tag == self.manifest["language"]), brief["target_languages"][0]))
        return bundle

    def script_dependencies(self, run_id: str) -> None:
        research.run_identity(run_id)
        prefix = f"output/script/{run_id}"
        self.evidence.read(f"{prefix}/{script.INDEX}", ".json")
        for name in script.FILES:
            self.evidence.read(f"{prefix}/{name}", ".json")
        draft = self.evidence.json(f"{prefix}/{script.PACKAGE}")
        manifest = validate_script_manifest(draft.get("manifest"))
        self.research_dependencies(manifest["research"]["run_id"])

    def script(self, run_id: str) -> dict:
        self.script_dependencies(run_id)
        package = script.validate_package(self.workspace, run_id)
        manifest = package["manifest"]
        self.identity("script", project_id=package["research_provenance"]["project_id"],
                      language=manifest["language"], scenes=[scene["id"] for scene in manifest["scenes"]],
                      purpose=manifest["purpose"])
        self.add("script", "SCRIPT_RESEARCH_CURRENT", PASS,
                 "Script claims, source snapshots and approval digests checked against current Research records.")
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
            self.png(image["path"], "graphics", entry["id"])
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
            data, samples, rate = self.wav(name)
            archived = self.evidence.read(f"output/{run_id}/{filename}", ".wav")
            self.test("audio", "WAV_ARCHIVED_COPY", data == archived,
                      "Assembly WAV compared byte-for-byte with archived output.", scene=scene)
            with wave.open(io.BytesIO(data), "rb") as wav:
                valid = (rate == SAMPLE_RATE and wav.getsampwidth() == 2 and wav.getnchannels() == 1
                         and samples / rate >= MIN_DURATION)
            if not valid:
                self.test("audio", "WAV_PCM", False, "WAV PCM checked against Audio Engine parameters.", scene=scene)
                continue
            research.require_match(detail.get("status"), "passed", "audio.scene.status")
            research.require_match(detail.get("file"), filename, "audio.scene.file")
            fresh = {}
            verify_audio(tool("ffmpeg"), tool("ffprobe"), self.workspace / "input" / name, fresh,
                         restricted_env=True)
            self.test("audio", "WAV_PCM_AND_LOUDNESS", True,
                      "Current WAV decoded and checked with Audio Engine acceptance rules.", scene=scene)
            self.test("audio", "AUDIO_REPORT_METADATA", detail.get("decoded") is True and all(
                type(detail.get(key)) in (int, float)
                and math.isclose(detail[key], fresh[key], rel_tol=0, abs_tol=tolerance)
                for key, tolerance in (("duration_seconds", 1 / SAMPLE_RATE),
                                       ("integrated_lufs", 0.1), ("true_peak_dbtp", 0.1))
            ), "Stored audio measurements compared with current measurements.", scene=scene)
        self.gap("audio", "AUDIO_HISTORICAL_NORMALIZATION_UNVERIFIED",
                 "Audio Engine v1 does not bind its normalization report to a historical WAV digest.")
        return {"entries": entries, "manifest": manifest, "index": index_name}

    def video_dependencies(self, name: str) -> tuple[dict, list[dict]]:
        data = self.evidence.json(f"input/{name}")
        record(data, "video_manifest", "schema_version project_id title language video scenes")
        record(data["video"], "video", "width height fps")
        entries = scene_entries(data["scenes"])
        for entry in entries:
            record(entry, "video_scene", "id image audio")
            for key, suffix in (("image", ".png"), ("audio", ".wav")):
                asset = asset_reference(entry[key], key)
                self.evidence.read(f"input/{asset['path']}", suffix)
        return data, entries

    def video_manifest(self, name: str) -> dict:
        data, entries = self.video_dependencies(name)
        media = load_video(self.workspace / "input", name)
        self.identity("video_manifest", project_id=media.project_id, language=media.language,
                      scenes=[scene.scene_id for scene in media.scenes])
        for entry, scene in zip(entries, media.scenes, strict=True):
            self.png(entry["image"]["path"], "video_manifest", scene.scene_id)
            _, samples, rate = self.wav(entry["audio"]["path"])
            frames = (samples * FPS + rate - 1) // rate
            self.test("video_manifest", "WAV_FRAME_ROUNDING", frames == scene.frames,
                      "Assembly frames compared with the PCM sample count rounded up.", scene=scene.scene_id)
        return {"data": data, "entries": entries, "media": media}

    def subtitles(self, run_id: str) -> dict:
        prefix = f"output/subtitles/{run_id}"
        package_index = self.evidence.json(f"{prefix}/{subtitles.INDEX}")
        for filename in ("subtitles.srt", "subtitles.vtt", "subtitle-index.json", "technical-report.json", "review.json"):
            self.evidence.read(f"{prefix}/{filename}", Path(filename).suffix)
        name = package_index["sources"]["manifest"]["path"]
        self.evidence.read(f"input/{name}", ".json")
        manifest, _ = load_subtitles(self.workspace / "input", name)
        for key in ("audio_index", "video_manifest"):
            if manifest[key] is not None:
                self.evidence.read(f"input/{manifest[key]}", ".json")
        for scene in manifest["scenes"]:
            self.wav(scene["audio"]["path"])
        images = []
        if manifest["video_manifest"] is not None:
            _, images = self.video_dependencies(manifest["video_manifest"])
        script_id = manifest["provenance"]["script_run_id"]
        if script_id is not None:
            self.script_dependencies(script_id)
        package = subtitles.validate_package(self.workspace, run_id)
        for scene in images:
            self.png(scene["image"]["path"], "subtitles", scene["id"])
        report = self.evidence.json(f"{prefix}/technical-report.json")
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
        return {"manifest": manifest, "report": report, "package": package}

    def film(self, run_id: str) -> dict:
        name = f"output/{run_id}/film.mp4"
        path = self.evidence.read(name, ".mp4")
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
        entries = scene_entries(report.get("scenes"))
        self.identity("film", project_id=active_project["id"], language=active_project["language"],
                      scenes=[scene["id"] for scene in entries])
        data, assembly = self.video_dependencies(report["manifest"])
        media = load_video(self.workspace / "input", report["manifest"])
        for scene in assembly:
            self.png(scene["image"]["path"], "film", scene["id"])
            self.wav(scene["audio"]["path"])
        research.require_match(active_project, {
            "id": media.project_id, "title": media.title, "language": media.language,
        }, "film.manifest.project")
        frames = sum(scene.frames for scene in media.scenes)
        expected = [{**entry, "frames": scene.frames} for entry, scene in zip(assembly, media.scenes, strict=True)]
        research.require_match(entries, expected, "film.scenes")
        research.require_match(report.get("expected"), {
            "container": "mp4", "video_codec": "h264", "audio_codec": "aac", "width": WIDTH,
            "height": HEIGHT, "fps": FPS, "sample_rate": SAMPLE_RATE, "audio_channels": 2,
            "frames": frames, "duration_seconds": frames / FPS,
        }, "film.expected")
        probe = inspect_film(tool("ffprobe"), path)
        try:
            errors = output_errors(probe, frames)
        except (AttributeError, TypeError):
            raise MediaToolUnavailable("response") from None
        self.test("film", "FILM_STREAMS_AND_DURATION", not errors,
                  "FFprobe inspected the current MP4 against Media Engine acceptance rules.")
        if not errors:
            stream = next(stream for stream in probe["streams"] if stream["codec_type"] == "video")
            duration = as_fraction(stream.get("duration"))
            self.test("film", "FILM_VIDEO_DURATION",
                      duration is not None and abs(duration - Fraction(frames, FPS)) <= Fraction(1, FPS),
                      "Video stream duration compared with the assembly within one frame.")
            decode_film(tool("ffmpeg"), path)
            self.add("film", "FILM_DECODED", PASS, "Both current MP4 streams decoded to completion.")
        self.test("film", "FILM_REPORT_PROBE", not output_errors(report["probe"], frames),
                  "Stored Media Engine probe metadata checked against the assembly frame count.")
        self.evidence.read(name, ".mp4")
        self.gap("film", "FILM_CONTENT_ORIGIN_UNVERIFIED",
                 "Media Engine v1 has no render-time hashes proving which source bytes reached the film.")
        return {"frames": frames, "manifest": report["manifest"], "data": data}

    def link(self, component: str, code: str, condition: bool | None, description: str) -> None:
        if condition is None:
            self.gap(component, code, description, required=self.full)
        else:
            self.test(component, code, condition, description)

    def cross_check(self) -> None:
        found = self.components
        draft = found.get("script")
        captions = found.get("subtitles")
        assembly = found.get("video_manifest")
        sound = found.get("audio")
        graphics = found.get("graphics")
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
        if assembly and graphics:
            self.link("video_manifest", "ASSEMBLY_GRAPHICS",
                      scene_assets(assembly["entries"], "image") == scene_assets(graphics, "image"),
                      "Assembly image references compared with the selected Graphic run.")
        if assembly and sound:
            self.link("video_manifest", "ASSEMBLY_AUDIO",
                      scene_assets(assembly["entries"], "audio") == scene_assets(sound["entries"], "audio"),
                      "Assembly WAV references compared with the selected Audio run.")
        if assembly and captions:
            linked = captions["manifest"]["video_manifest"]
            self.link("subtitles", "SUBTITLE_ASSEMBLY_RUN",
                      None if linked is None else linked == self.refs["video_manifest"],
                      "Subtitle provenance compared with the selected assembly manifest.")
            scene_frames = [(scene.scene_id, scene.frames) for scene in assembly["media"].scenes]
            timing = [(scene["id"], scene["frame_count"]) for scene in captions["report"]["scenes"]]
            self.link("subtitles", "SUBTITLE_ASSEMBLY_TIMELINE", timing == scene_frames,
                      "Subtitle scene frame counts compared with the assembly.")
            self.link("subtitles", "SUBTITLE_ASSEMBLY_AUDIO",
                      scene_assets(captions["manifest"]["scenes"], "audio") == scene_assets(assembly["entries"], "audio"),
                      "Subtitle and assembly WAV references compared.")
        if film and assembly:
            self.link("film", "FILM_ASSEMBLY_RUN", film["manifest"] == self.refs["video_manifest"],
                      "Film report references the selected assembly manifest.")
        if film and captions:
            report = captions["report"]
            self.link("film", "FILM_SUBTITLE_TIMELINE", report["fps"] == FPS and report["total_frames"] == film["frames"],
                      "Subtitle timeline and film compared in Media Engine frames.")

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
            try:
                self.components[component] = getattr(self, component)(reference)
            except UnstableInputs:
                raise
            except MediaToolUnavailable as exc:
                self.gap(component, "COMPONENT_CHECK_UNAVAILABLE", exc.descriptions[exc.reason], required=required)
            except (ToolsUnavailable, OSError):
                self.gap(component, "COMPONENT_CHECK_UNAVAILABLE", "A local check could not run.", required=required)
            except (ProductionError, ValueError, KeyError, TypeError, IndexError, AttributeError):
                self.add(component, "COMPONENT_INVALID", FAIL,
                         "A dependency was missing, invalid or inconsistent.", REBUILD, required=required)
                self.gap(component, "COMPONENT_CHECKS_SKIPPED",
                         "The invalid component prevented further checks.", required=required)
            else:
                self.add(component, "COMPONENT_CHECKED", PASS, "Available component contracts checked.",
                         required=required)
        try:
            self.cross_check()
        except UnstableInputs:
            raise
        except (ProductionError, ValueError, KeyError, TypeError):
            self.add("qa", "CROSS_COMPONENT_REFERENCE_INVALID", FAIL,
                     "One or more cross-component references were inconsistent.", MISMATCH)
        for name in sorted(self.manifest["criteria"].get("png_sha256", {}).keys() - self.images.keys()):
            if not any(item["path"] == f"input/{name}" for item in self.image_integrity):
                self.add("graphics", "PNG_REFERENCE_UNUSED", FAIL,
                         "A supplied PNG reference was outside the checked image set.", MISMATCH)
