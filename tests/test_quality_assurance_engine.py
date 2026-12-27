import json
import os
import shutil
import subprocess
import unittest
import wave
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import StringIO
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image

from src.media_process import MediaToolUnavailable, multimedia_env, multimedia_restricted
from src.qa import demo, engine
from src.qa.checks import FAIL, NOT_CHECKED, PASS, WARNING, ToolsUnavailable, aggregate, inspect_film
from src.qa.evidence import Evidence, UnstableInputs
from src.qa.manifest import COMPONENTS, validate_manifest
from src.research import demo as research_demo
from src.research.approval import record_approval
from src.research.engine import produce as produce_research
from src.research.package import validate_package as validate_research
from src.research.validation import ResearchError
from src.script.engine import produce as produce_script
from src.subtitles.engine import produce as produce_subtitles
from src.subtitles.package import json_bytes, validate_package as validate_subtitles
from src.video.manifest import ProductionError
from src.video.render import run_tool, tool_path


class QAFixture(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(TemporaryDirectory())
        self.workspace = Path(temporary).resolve() / "workspace"
        self.root = self.workspace / "input"
        self.root.mkdir(parents=True)
        self.addCleanup(self.assert_no_staging)

    def assert_no_staging(self):
        self.assertEqual(list((self.workspace / "output" / "qa").glob(".staged-*")), [])

    def save(self, data, name="qa.json"):
        demo.save(self.root / name, data)
        return name

    def qa(self, data, name="qa.json"):
        return engine.produce(self.workspace, self.save(data, name))

    def status(self, path):
        return demo.read(path)["technical_status"]

    def codes(self, path, status):
        findings = demo.read(path.with_name(engine.FINDINGS))["findings"]
        return {entry["code"] for entry in findings if entry["status"] == status}

    def manifest(self, *, purpose="demonstration", language="en-US", required=("research",)):
        return {
            "schema_version": 1, "project_id": "nas-san-demo", "language": language,
            "purpose": purpose, "scope": "partial", "scenes": ["nas"],
            "required_components": list(required), "references": {}, "criteria": {},
        }

    def research_and_script(self):
        index = research_demo.run_demo(self.workspace)
        research = validate_research(self.workspace, index.parent.name)
        draft = demo.read(demo.TEMPLATES / "script" / "nas-san-en.json")
        still_caption = demo.read(demo.TEMPLATES / "subtitles" / "nas-san-en.json")
        captions = next(scene for scene in still_caption["scenes"] if scene["id"] == "nas")
        scene = next(scene for scene in draft["scenes"] if scene["id"] == "nas")
        scene.update(order=1, narration=captions["narration"])
        draft.update(title=still_caption["title"], scenes=[scene],
                     research={"run_id": index.parent.name, "bundle_sha256": research.bundle_sha256})
        for claim_id in scene["claim_ids"]:
            self.decision(index.parent.name, research.bundle_sha256, claim_id, "approved")
        script_index = produce_script(self.workspace, self.save(draft, "script.json"))
        return research, script_index.parent.name, scene["claim_ids"][0]

    def decision(self, run_id, digest, claim_id, decision):
        # Exercise the real Research Approval API in this disposable test workspace.
        return record_approval(
            self.workspace, run_id, claim_id, bundle_sha256=digest, purpose="demonstration",
            reviewer="QA test fixture", decision=decision, decision_date="2026-01-01",
            rationale="Synthetic unit test record",
        )


class QAContracts(QAFixture):
    def test_en_gb_research_scope_passes_end_to_end(self):
        run = research_demo.run_demo(self.workspace)
        manifest = self.manifest(language="en-GB")
        manifest["references"]["research"] = run.parent.name
        path = self.qa(manifest)
        self.assertEqual(self.status(path), PASS)
        self.assertIn("LANGUAGE", self.codes(path, PASS))

    def test_strict_manifest_supports_all_locales_and_requires_full_components(self):
        for language in ("pl-PL", "en-US", "en-GB"):
            original = self.manifest(language=language)
            self.assertEqual(validate_manifest(original), original)
        base = self.manifest()
        for change in (
            {"schema_version": True}, {"scenes": ["nas", "NAS"]}, {"language": "en"},
            {"references": {"video_manifest": "../escape.json"}}, {"scope": "full"},
            {"criteria": {"png_sha256": {"board.png": "invalid"}}}, {"references": {"audio": "bank"}},
            {"unexpected": True},
        ):
            with self.subTest(change=change), self.assertRaises(ResearchError):
                validate_manifest({**base, **change})

    def test_rejects_bad_json_before_publishing(self):
        for data in (b'{"schema_version":1,"schema_version":1}', b'{', bytes(130 * 1024)):
            with self.subTest(size=len(data)), self.assertRaises(ResearchError):
                (self.root / "bad.json").write_bytes(data)
                engine.produce(self.workspace, "bad.json")
        self.assertFalse((self.workspace / "output" / "qa").exists())

    def test_aggregation_prioritizes_fail_and_required_not_checked(self):
        def finding(status, required=True):
            return {"status": status, "required": required}
        self.assertEqual(aggregate([finding(PASS), finding(NOT_CHECKED, False)]), (PASS, True))
        self.assertEqual(aggregate([finding(PASS), finding(WARNING, False)]), (WARNING, True))
        self.assertEqual(aggregate([finding(PASS), finding(WARNING), finding(NOT_CHECKED)]), (NOT_CHECKED, False))
        self.assertEqual(aggregate([finding(FAIL), finding(NOT_CHECKED)]), (FAIL, False))
        self.assertEqual(aggregate([finding(NOT_CHECKED, False)]), (NOT_CHECKED, True))

    def test_missing_full_components_publish_diagnostic_with_blocked_handoff(self):
        data = self.manifest(required=COMPONENTS)
        data["scope"] = "full"
        path = self.qa(data)
        index = engine.validate_package(self.workspace, path.parent.name)
        self.assertEqual(index["technical_status"], FAIL)
        self.assertFalse(index["required_checks_complete"])
        self.assertFalse(index["full_scope_checked"])
        self.assertFalse(index["production_handoff_allowed"])
        self.assertEqual(index["handoff_status"], "blocked_technical_qa")

    def test_research_locale_mismatch_and_demo_isolation(self):
        brief = demo.read(research_demo.TEMPLATE / "nas-san.json")
        for source in brief["sources"]:
            shutil.copyfile(research_demo.TEMPLATE / source["local_path"], self.root / source["local_path"])
        brief["target_languages"] = ["en-US"]
        research = produce_research(self.workspace, self.save(brief, "research.json"))
        path = self.qa({
            **self.manifest(purpose="production", language="en-GB"),
            "references": {"research": research.parent.name},
        })
        self.assertEqual({"LANGUAGE", "PURPOSE"}, self.codes(path, FAIL))

    def test_qa_multimedia_env_omits_arbitrary_credentials(self):
        private_values = {"AWS_SECRET_ACCESS_KEY": "test", "ELEVENLABS_API_KEY": "test",
                          "OPENAI_API_KEY": "test", "FFREPORT": "test", "PATH": "fixture"}
        with patch.dict(os.environ, private_values, clear=True):
            self.assertEqual(multimedia_env(restricted=True), {"PATH": "fixture"})

    def test_revoked_claim_invalidates_previous_package_and_blocks_new_run(self):
        research, script, claim_id = self.research_and_script()
        run_id = research.brief["run_id"]
        data = {
            **self.manifest(required=("research", "script")),
            "references": {"research": run_id, "script": script},
        }
        original = self.qa(data)
        self.assertEqual(self.status(original), PASS)
        review = demo.read(original.with_name(engine.REVIEW))
        self.assertEqual(review["status"], "pending_manual_review")
        self.assertEqual(review["upstream_script_handoff"], "blocked_pending_script_review")
        self.assertFalse(review["production_handoff_allowed"])
        self.decision(run_id, research.bundle_sha256, claim_id, "rejected")
        with self.assertRaises(engine.StalePackage):
            engine.validate_package(self.workspace, original.parent.name)
        self.assertEqual(self.status(self.qa(data, "changed.json")), FAIL)

    def test_snapshot_and_report_digest_changes_are_detected(self):
        research = research_demo.run_demo(self.workspace)
        original = self.qa({**self.manifest(), "references": {"research": research.parent.name}})
        snapshot = next((self.workspace / "output" / research.parent.name / "snapshots").glob("*.txt"))
        snapshot.write_bytes(snapshot.read_bytes() + b"\n")
        with self.assertRaises(engine.StalePackage):
            engine.validate_package(self.workspace, original.parent.name)
        report = original.with_name(engine.REPORT)
        report.write_bytes(report.read_bytes() + b" ")
        with self.assertRaisesRegex(ResearchError, "artifact digest"):
            engine.validate_package(self.workspace, original.parent.name)

    def test_write_and_publish_failures_keep_prior_package(self):
        research = research_demo.run_demo(self.workspace)
        name = self.save({**self.manifest(), "references": {"research": research.parent.name}})
        original = engine.produce(self.workspace, name)
        saved = original.read_bytes()
        original_open = Path.open

        def write_error(path, mode="r", *args, **kwargs):
            if path.name == engine.REVIEW and mode == "xb":
                raise OSError("private diagnostic detail")
            return original_open(path, mode, *args, **kwargs)

        with patch.object(Path, "open", write_error), self.assertRaises(ResearchError):
            engine.produce(self.workspace, name)
        with patch.object(engine, "publish_directory", side_effect=OSError), self.assertRaises(ResearchError):
            engine.produce(self.workspace, name)
        self.assertEqual(original.read_bytes(), saved)
        self.assertEqual(list(original.parent.parent.iterdir()), [original.parent])
        self.assertEqual(engine.validate_package(self.workspace, original.parent.name)["technical_status"], PASS)

    def test_inputs_changing_during_staging_abort_the_run(self):
        research = research_demo.run_demo(self.workspace)
        name = self.save({**self.manifest(), "references": {"research": research.parent.name}})
        verify = Evidence.verify

        def mutate(evidence):
            path = self.root / name
            path.write_bytes(path.read_bytes() + b" ")
            verify(evidence)

        with patch.object(Evidence, "verify", mutate), self.assertRaises(UnstableInputs):
            engine.produce(self.workspace, name)
        self.assertEqual(list((self.workspace / "output" / "qa").iterdir()), [])

    def test_graphic_reference_must_be_used_and_reports_omit_private_content(self):
        data = self.manifest(required=("graphics",))
        data["criteria"]["png_sha256"] = {"unrelated.png": "0" * 64}
        path = self.qa(data)
        self.assertIn("PNG_REFERENCE_UNUSED", self.codes(path, FAIL))
        self.assertNotIn("unrelated.png", path.with_name(engine.FINDINGS).read_text())


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "local multimedia tools required")
class QAMedia(QAFixture):
    def deny_read(self, *targets):
        open_file = Path.open

        def guarded(path, *args, **kwargs):
            if path in targets:
                raise PermissionError("synthetic 027E access denial")
            return open_file(path, *args, **kwargs)

        return patch.object(Path, "open", guarded)

    def select(self, qa, *components):
        selected = deepcopy(qa)
        selected["references"] = {key: qa["references"][key] for key in components}
        selected["required_components"] = list(components)
        return selected

    def report(self, qa, component):
        return self.workspace / "output" / qa["references"][component] / "technical-report.json"

    def altered_report(self, qa, component):
        report = self.report(qa, component)
        original = report.read_bytes()
        self.addCleanup(report.write_bytes, original)
        return report, json.loads(original)

    def standalone_timeline(self):
        directory, qa, _ = demo.prepare(self.workspace, "en")
        selected = self.select(qa, "film", "subtitles")
        captions = demo.read(directory / "subtitles.json")
        captions["video_manifest"] = None
        subtitle_name = self.save(captions, "timeline-subtitles.json")
        subtitles = produce_subtitles(self.workspace, subtitle_name)
        selected["references"]["subtitles"] = subtitles.parent.name
        film = self.report(qa, "film").with_name("film.mp4")
        return selected, directory / "video.json", film, subtitles.parent

    def short_film(self, film):
        short = film.with_name("short.mp4")
        run_tool(tool_path("ffmpeg"), [
            "-v", "error", "-nostdin", "-protocol_whitelist", "file",
            "-i", str(film), "-t", "1.066667", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-brand", "mp42", str(short),
        ], film.parent, timeout=30, restricted_env=True)
        shutil.copyfile(short, film)
        probe = inspect_film(tool_path("ffprobe"), film)
        video = next(stream for stream in probe["streams"] if stream["codec_type"] == "video")
        self.assertEqual((probe["format"]["duration"], video["nb_frames"]), ("1.066667", "32"))
        return probe

    def test_shared_assembly_denial_preserves_independent_film_subtitle_timelines(self):
        directory, qa, _ = demo.prepare(self.workspace, "en")
        selected = self.select(qa, "graphics", "film", "subtitles")
        assembly = directory / "video.json"
        report, original = self.altered_report(selected, "film")
        film = report.with_name("film.mp4")
        subtitle_id = selected["references"]["subtitles"]
        subtitle_report = self.workspace / "output" / "subtitles" / subtitle_id / "technical-report.json"
        self.assertEqual(demo.read(subtitle_report)["total_frames"], 90)

        with self.deny_read(assembly):
            with self.assertRaises(ResearchError):
                validate_subtitles(self.workspace, subtitle_id)
            code, path, _ = self.run_qa_cli(self.save(selected, "denied-assembly-matching.json"))
            self.assertEqual(code, 3)
            self.assertIn("FILM_SUBTITLE_TIMELINE", self.codes(path, PASS))
            self.assertNotIn("SUBTITLE_DEPENDENCIES_CURRENT", self.codes(path, PASS))
            engine.validate_package(self.workspace, path.parent.name)
        with self.assertRaises(engine.StalePackage):
            engine.validate_package(self.workspace, path.parent.name)
        validate_subtitles(self.workspace, subtitle_id)

        probe = self.short_film(film)
        for claimed in (90, 32):
            if claimed == 32:
                original["scenes"][0]["frames"] = claimed
                original["expected"].update(frames=claimed, duration_seconds=claimed / 30)
                original["probe"] = probe
                report.write_bytes(json_bytes(original))
            for required in (True, False):
                with self.subTest(claimed=claimed, required=required):
                    selected["required_components"] = ["graphics", "film", "subtitles"] if required else ["graphics"]
                    with self.deny_read(assembly):
                        code, path, _ = self.run_qa_cli(self.save(selected, f"shared-{claimed}-{required}.json"))
                    self.assertEqual(code, 2)
                    findings = demo.read(path.with_name(engine.FINDINGS))["findings"]
                    measured, = (item for item in findings if item["code"] == "FILM_SUBTITLE_TIMELINE")
                    self.assertEqual((measured["status"], measured["required"]), (FAIL, required))
                    self.assertIn("SUBTITLE_FILES_AND_WAV_SHA256", self.codes(path, PASS))
                    self.assertIn("COMPONENT_CHECK_UNAVAILABLE", self.codes(path, NOT_CHECKED))
                    self.assertIn("FILM_SUBTITLE_DECLARED_TIMELINE",
                                  self.codes(path, FAIL if claimed == 32 else NOT_CHECKED))
                    self.assertIn("FILM_STREAMS_AND_DURATION", self.codes(path, FAIL if claimed == 90 else PASS))

    def test_separate_assemblies_distinguish_missing_wav_and_mp4_evidence(self):
        directory, qa, _ = demo.prepare(self.workspace, "en")
        selected = self.select(qa, "graphics", "film", "subtitles")
        film_assembly = directory / "video.json"
        subtitle_assembly = self.root / self.save(demo.read(film_assembly), "separate-assembly.json")
        manifest = demo.read(directory / "subtitles.json")
        manifest["video_manifest"] = subtitle_assembly.relative_to(self.root).as_posix()
        subtitle_index = produce_subtitles(self.workspace, self.save(manifest, "separate-subtitles.json"))
        selected["references"]["subtitles"] = subtitle_index.parent.name
        wav = self.root / manifest["scenes"][0]["audio"]["path"]
        film = self.report(selected, "film").with_name("film.mp4")

        for label, denied, expected, subtitle_verified, current in (
            ("available", (), PASS, True, True),
            ("film-assembly", (film_assembly,), PASS, True, True),
            ("subtitle-assembly", (subtitle_assembly,), PASS, True, False),
            ("wav", (wav,), NOT_CHECKED, False, False),
            ("mp4", (film,), NOT_CHECKED, True, True),
            ("assembly-and-wav", (subtitle_assembly, wav), NOT_CHECKED, False, False),
            ("assembly-and-mp4", (subtitle_assembly, film), NOT_CHECKED, True, False),
            ("both", (film_assembly, subtitle_assembly, wav, film), NOT_CHECKED, False, False),
        ):
            with self.subTest(access=label):
                with self.deny_read(*denied):
                    path = self.qa(selected, f"separate-{label}.json")
                self.assertIn("FILM_SUBTITLE_TIMELINE", self.codes(path, expected))
                passes = self.codes(path, PASS)
                self.assertEqual("SUBTITLE_FILES_AND_WAV_SHA256" in passes, subtitle_verified)
                self.assertEqual("SUBTITLE_DEPENDENCIES_CURRENT" in passes, current)
                if film_assembly not in denied and subtitle_verified:
                    self.assertIn("SUBTITLE_ASSEMBLY_RUN", self.codes(path, FAIL))
                if not subtitle_verified:
                    findings = demo.read(path.with_name(engine.FINDINGS))["findings"]
                    measured, = (item for item in findings if item["code"] == "FILM_SUBTITLE_TIMELINE")
                    self.assertIn("source WAVs", measured["description"])

    def test_denied_assembly_cannot_make_mutated_subtitle_artifacts_trustworthy(self):
        directory, qa, _ = demo.prepare(self.workspace, "en")
        selected = self.select(qa, "graphics", "film", "subtitles")
        assembly = directory / "video.json"
        manifest = demo.read(directory / "subtitles.json")
        wav = self.root / manifest["scenes"][0]["audio"]["path"]
        subtitle_id = selected["references"]["subtitles"]
        out = self.workspace / "output" / "subtitles" / subtitle_id
        index = out / "subtitle-package.json"
        report = out / "technical-report.json"
        cue_index = out / "subtitle-index.json"
        original_index, original_report = index.read_bytes(), report.read_bytes()
        original_cues, original_wav = cue_index.read_bytes(), wav.read_bytes()
        selected["required_components"] = ["graphics"]
        for label in ("broken-index", "artifact-digest", "forged-report", "forged-cues", "wav-digest"):
            with self.subTest(mutation=label):
                index.write_bytes(original_index)
                report.write_bytes(original_report)
                cue_index.write_bytes(original_cues)
                wav.write_bytes(original_wav)
                if label == "broken-index":
                    index.write_bytes(b"{")
                elif label == "artifact-digest":
                    report.write_bytes(original_report + b" ")
                elif label == "wav-digest":
                    wav.write_bytes(original_wav[:-1] + bytes([original_wav[-1] ^ 1]))
                else:
                    target = report if label == "forged-report" else cue_index
                    changed = demo.read(target)
                    if target == report:
                        changed["total_frames"] = 32
                    else:
                        changed["cues"][0]["end_ms"] = 950
                    target.write_bytes(json_bytes(changed))
                    forged = demo.read(index)
                    forged["artifacts"][target.name] = sha256(target.read_bytes()).hexdigest()
                    index.write_bytes(json_bytes(forged))
                with self.deny_read(assembly):
                    code, path, _ = self.run_qa_cli(self.save(selected, f"mutated-{label}.json"))
                self.assertEqual(code, 2)
                self.assertIn("COMPONENT_INVALID", self.codes(path, FAIL))
                self.assertIn("FILM_SUBTITLE_TIMELINE", self.codes(path, NOT_CHECKED))
                self.assertNotIn("SUBTITLE_FILES_AND_WAV_SHA256", self.codes(path, PASS))

    def test_subtitle_timeline_uses_actual_shorter_and_longer_mp4(self):
        selected, _, film, subtitles = self.standalone_timeline()
        report = demo.read(subtitles / "technical-report.json")
        last_cue = demo.read(subtitles / "subtitle-index.json")["cues"][-1]
        self.assertEqual((report["total_frames"], report["fps"]), (90, 30))
        self.assertLess(last_cue["end_ms"], 3000)
        correct = self.qa(selected, "timeline-original.json")
        self.assertEqual(self.status(correct), PASS)
        self.assertTrue({"FILM_SUBTITLE_TIMELINE", "FILM_SUBTITLE_DECLARED_TIMELINE"}
                        <= self.codes(correct, PASS))

        source = film.with_name("original.mp4")
        shutil.copyfile(film, source)
        selected["required_components"].remove("film")
        for label, duration, loop in (("shorter", "1", "0"), ("longer", "4", "1")):
            with self.subTest(length=label):
                rendered = film.with_name(f"{label}.mp4")
                run_tool(tool_path("ffmpeg"), [
                    "-v", "error", "-nostdin", "-protocol_whitelist", "file",
                    "-stream_loop", loop, "-i", str(source), "-t", duration,
                    "-c", "copy", "-brand", "mp42", str(rendered),
                ], film.parent, timeout=30, restricted_env=True)
                shutil.copyfile(rendered, film)
                result = self.qa(selected, f"timeline-{label}.json")
                self.assertEqual(self.status(result), FAIL)
                self.assertIn("FILM_SUBTITLE_DECLARED_TIMELINE", self.codes(result, PASS))
                self.assertIn("FILM_SUBTITLE_TIMELINE", self.codes(result, FAIL))

    def test_subtitle_timeline_handles_independent_source_access(self):
        selected, assembly, film, _ = self.standalone_timeline()
        cases = (
            ("mp4", (film,), True, PASS, NOT_CHECKED, 3),
            ("manifest", (assembly,), True, NOT_CHECKED, PASS, 3),
            ("both-required", (film, assembly), True, NOT_CHECKED, NOT_CHECKED, 3),
            ("both-optional", (film, assembly), False, NOT_CHECKED, NOT_CHECKED, 0),
        )
        for label, denied, film_required, declared, measured, expected in cases:
            with self.subTest(access=label):
                qa = deepcopy(selected)
                if assembly in denied:
                    qa["criteria"].pop("png_sha256")
                if not film_required:
                    qa["required_components"].remove("film")
                with self.deny_read(*denied):
                    code, path, _ = self.run_qa_cli(self.save(qa, f"timeline-{label}.json"))
                self.assertEqual(code, expected)
                self.assertIn("FILM_SUBTITLE_DECLARED_TIMELINE", self.codes(path, declared))
                findings = demo.read(path.with_name(engine.FINDINGS))["findings"]
                timeline, = (item for item in findings if item["code"] == "FILM_SUBTITLE_TIMELINE")
                self.assertEqual((timeline["status"], timeline["required"]), (measured, film_required))

    def test_subtitle_timeline_reports_probe_gaps_separately_from_declared_conflicts(self):
        selected, _, _, _ = self.standalone_timeline()
        report, original = self.altered_report(selected, "film")
        partial = deepcopy(original["probe"])
        next(s for s in partial["streams"] if s["codec_type"] == "video").pop("duration")
        with patch("src.qa.checks.inspect_film", return_value=partial):
            code, path, _ = self.run_qa_cli(self.save(selected, "timeline-partial-probe.json"))
        self.assertEqual(code, 3)
        self.assertIn("FILM_SUBTITLE_TIMELINE", self.codes(path, NOT_CHECKED))
        self.assertIn("FILM_SUBTITLE_DECLARED_TIMELINE", self.codes(path, PASS))

        with patch("src.qa.checks.inspect_film", side_effect=MediaToolUnavailable("timeout")):
            code, path, _ = self.run_qa_cli(self.save(selected, "timeline-timeout.json"))
        self.assertEqual(code, 3)
        self.assertIn("FILM_SUBTITLE_TIMELINE", self.codes(path, NOT_CHECKED))

        original["scenes"][0]["frames"] = 89
        original["expected"].update(frames=89, duration_seconds=89 / 30)
        original["probe"]["format"]["duration"] = "2.966667"
        for stream in original["probe"]["streams"]:
            stream["duration"] = "2.966667"
            if stream["codec_type"] == "video":
                stream["nb_frames"] = "89"
        report.write_bytes(json_bytes(original))
        selected["required_components"].remove("film")
        with patch("src.qa.checks.inspect_film", side_effect=MediaToolUnavailable("timeout")):
            code, path, _ = self.run_qa_cli(self.save(selected, "timeline-declared-conflict.json"))
        self.assertEqual(code, 2)
        self.assertIn("FILM_SUBTITLE_DECLARED_TIMELINE", self.codes(path, FAIL))
        self.assertIn("FILM_SUBTITLE_TIMELINE", self.codes(path, NOT_CHECKED))

    def test_measured_subtitle_timeline_uses_one_frame_duration_tolerance(self):
        selected, _, _, _ = self.standalone_timeline()
        baseline = demo.read(self.report(selected, "film"))["probe"]
        scenarios = (
            ("format", "duration", "91/30", PASS),
            ("video", "duration", "89/30", PASS),
            ("format", "duration", "3.033334", FAIL),
            ("video", "duration", "2.966666", FAIL),
            ("video", "nb_frames", "89", FAIL),
            ("video", "avg_frame_rate", "25/1", FAIL),
        )
        for index, (section, field, value, expected) in enumerate(scenarios):
            with self.subTest(section=section, field=field, value=value):
                probe = deepcopy(baseline)
                target = (probe["format"] if section == "format"
                          else next(s for s in probe["streams"] if s["codec_type"] == "video"))
                target[field] = value
                with patch("src.qa.checks.inspect_film", return_value=probe):
                    result = self.qa(selected, f"timeline-boundary-{index}.json")
                self.assertIn("FILM_SUBTITLE_TIMELINE", self.codes(result, expected))
                self.assertIn("FILM_SUBTITLE_DECLARED_TIMELINE", self.codes(result, PASS))

    def test_assembly_links_survive_unreadable_sources(self):
        directory, qa, png = demo.prepare(self.workspace, "en")
        _, foreign, _ = demo.prepare(self.workspace, "en", film=False)
        wav = self.root / demo.read(directory / "video.json")["scenes"][0]["audio"]["path"]
        scenarios = (
            ("audio", wav, False, False, True, 2),
            ("audio", wav, True, False, True, 2),
            ("audio", wav, True, True, True, 2),
            ("graphics", png, False, False, True, 2),
            ("graphics", png, True, True, True, 2),
            ("graphics", wav, False, False, False, 0),
            ("graphics", wav, True, False, False, 3),
        )
        for index, (package, denied, required, explicit, mixed, expected) in enumerate(scenarios):
            with self.subTest(package=package, required=required, explicit=explicit, mixed=mixed):
                selected = self.select(qa, package, "film")
                if not required:
                    selected["required_components"].remove("film")
                if explicit:
                    selected["references"]["video_manifest"] = qa["references"]["video_manifest"]
                if mixed:
                    selected["references"][package] = foreign["references"][package]
                if package == "graphics" and mixed:
                    selected["criteria"]["png_sha256"] = foreign["criteria"]["png_sha256"]
                with self.deny_read(denied):
                    code, path, _ = self.run_qa_cli(self.save(selected, f"source-link-{index}.json"))
                self.assertEqual(code, expected)
                self.assertIn(f"ASSEMBLY_{package.upper()}", self.codes(path, FAIL if mixed else PASS))
                findings = demo.read(path.with_name(engine.FINDINGS))["findings"]
                if code == 0:
                    self.assertTrue(any(finding["component"] == "film" and finding["status"] == NOT_CHECKED
                                        and not finding["required"] for finding in findings))
                self.assertIn("COMPONENT_CHECK_UNAVAILABLE", self.codes(path, NOT_CHECKED))
                self.assertIn("FILM_DECODED", self.codes(path, PASS))

    def test_unsafe_assembly_path_is_not_trusted_for_links(self):
        directory, qa, _ = demo.prepare(self.workspace, "en")
        selected = self.select(qa, "audio", "film")
        video = directory / "video.json"
        manifest = demo.read(video)
        manifest["scenes"][0]["audio"]["path"] = "../disallowed.wav"
        video.write_bytes(json_bytes(manifest))
        invalid_manifest = self.qa(selected, "invalid-assembly-path.json")
        self.assertIn("COMPONENT_INVALID", self.codes(invalid_manifest, FAIL))
        self.assertNotIn("ASSEMBLY_AUDIO", self.codes(invalid_manifest, PASS))
        self.assertIn("FILM_DECODED", self.codes(invalid_manifest, PASS))

        report, contents = self.altered_report(qa, "film")
        contents["scenes"][0]["audio"]["path"] = "../disallowed.wav"
        report.write_bytes(json_bytes(contents))
        path = self.qa(selected)
        self.assertEqual(self.status(path), FAIL)
        self.assertIn("COMPONENT_INVALID", self.codes(path, FAIL))
        self.assertNotIn("ASSEMBLY_AUDIO", self.codes(path, PASS))
        self.assertNotIn("FILM_DECODED", self.codes(path, PASS))

    def test_film_report_and_mp4_checks_survive_unreadable_sources(self):
        directory, qa, png = demo.prepare(self.workspace, "en")
        selected = self.select(qa, "film")
        wav = self.root / demo.read(directory / "video.json")["scenes"][0]["audio"]["path"]
        previous = self.qa(selected, "film-before-access-error.json")
        previous_bytes = {p.name: p.read_bytes() for p in previous.parent.iterdir()}
        report, original = self.altered_report(qa, "film")
        scenarios = ((wav, False, True), (wav, True, True), (png, True, True), (png, True, False))
        for index, (denied, wrong_width, usable_probe) in enumerate(scenarios):
            with self.subTest(asset=denied.suffix, wrong_width=wrong_width, usable_probe=usable_probe):
                contents = deepcopy(original)
                if wrong_width:
                    next(s for s in contents["probe"]["streams"] if s["codec_type"] == "video")["width"] = 640
                report.write_bytes(json_bytes(contents))
                name = self.save(selected, f"film-source-{index}.json")
                with self.deny_read(denied):
                    if usable_probe:
                        code, path, _ = self.run_qa_cli(name)
                    else:
                        with patch("src.qa.checks.inspect_film", return_value={"format": {}, "streams": [{}]}):
                            code, path, _ = self.run_qa_cli(name)
                self.assertEqual(code, 2 if wrong_width else 3)
                self.assertIn("FILM_REPORT_PROBE", self.codes(path, FAIL if wrong_width else PASS))
                self.assertIn("COMPONENT_CHECK_UNAVAILABLE", self.codes(path, NOT_CHECKED))
                self.assertEqual("FILM_DECODED" in self.codes(path, PASS), usable_probe)
                self.assertEqual({p.name: p.read_bytes() for p in previous.parent.iterdir()}, previous_bytes)

    def test_pcm_duration_is_checked_independently_of_tools_and_archive(self):
        directory, qa, _ = demo.prepare(self.workspace, "en", film=False)
        selected = self.select(qa, "audio")
        selected["criteria"].pop("png_sha256")
        report, original = self.altered_report(qa, "audio")
        wav = self.root / demo.read(directory / "video.json")["scenes"][0]["audio"]["path"]
        archive = report.with_name(wav.name)
        cases = (
            (9999, False, 2), (9999, True, 2), (3, True, 3),
            ("3", True, 2), (True, True, 2),
            (3.000020833333333, True, 3), (3.000020833333334, True, 2),
        )
        for index, (duration, timeout, expected) in enumerate(cases):
            with self.subTest(duration=duration, timeout=timeout):
                contents = deepcopy(original)
                contents["scenes"][0]["duration_seconds"] = duration
                report.write_bytes(json_bytes(contents))
                name = self.save(selected, f"pcm-duration-{index}.json")
                if timeout:
                    with patch("src.qa.checks.verify_audio", side_effect=MediaToolUnavailable("timeout")):
                        code, path, _ = self.run_qa_cli(name)
                    self.assertIn("COMPONENT_CHECK_UNAVAILABLE", self.codes(path, NOT_CHECKED))
                    self.assertNotIn("WAV_PCM_AND_LOUDNESS", self.codes(path, PASS))
                else:
                    code, path, _ = self.run_qa_cli(name)
                    self.assertIn("WAV_PCM_AND_LOUDNESS", self.codes(path, PASS))
                self.assertEqual(code, expected)
                self.assertIn("AUDIO_REPORT_PCM_DURATION", self.codes(path, FAIL if expected == 2 else PASS))
        with self.deny_read(archive):
            failure = self.qa(selected, "pcm-bad-duration-with-unreadable-archive.json")
        self.assertIn("AUDIO_REPORT_PCM_DURATION", self.codes(failure, FAIL))
        self.assertIn("COMPONENT_CHECK_UNAVAILABLE", self.codes(failure, NOT_CHECKED))

        report.write_bytes(json_bytes(original))
        with wave.open(str(wav), "rb") as stream:
            samples = stream.readframes(stream.getnframes())
        guid = bytes.fromhex("0100000000001000800000aa00389b71")
        fmt = pack("<HHIIHHHHI", 0xFFFE, 1, 48000, 96000, 2, 16, 22, 16, 4) + guid
        chunks = b"fmt " + pack("<I", len(fmt)) + fmt + b"data" + pack("<I", len(samples)) + samples
        extensible = b"RIFF" + pack("<I", 4 + len(chunks)) + b"WAVE" + chunks
        for target in (wav, archive):
            target.write_bytes(extensible)
        path = self.qa(selected, "extensible-pcm.json")
        self.assertEqual(self.status(path), PASS)
        self.assertTrue({"AUDIO_REPORT_PCM_DURATION", "WAV_PCM_AND_LOUDNESS"} <= self.codes(path, PASS))

    def test_partial_implicit_and_explicit_assembly_reject_foreign_packages(self):
        _, qa, _ = demo.prepare(self.workspace, "en")
        _, other, _ = demo.prepare(self.workspace, "en", film=False)
        for component, finding in (("audio", "ASSEMBLY_AUDIO"), ("graphics", "ASSEMBLY_GRAPHICS")):
            for explicit in (False, True):
                with self.subTest(component=component, explicit=explicit):
                    selected = self.select(qa, "film", component)
                    selected["references"][component] = other["references"][component]
                    if component == "graphics":
                        selected["criteria"]["png_sha256"].update(other["criteria"]["png_sha256"])
                    if explicit:
                        selected["references"]["video_manifest"] = qa["references"]["video_manifest"]
                    path = self.qa(selected, f"{component}-{explicit}.json")
                    self.assertEqual(self.status(path), FAIL)
                    self.assertIn(finding, self.codes(path, FAIL))
        selected = self.select(qa, "film", "audio")
        selected["references"]["audio"] = other["references"]["audio"]
        with patch("src.qa.checks.verify_audio", side_effect=MediaToolUnavailable("timeout")):
            mixed = self.qa(selected, "foreign-audio-timeout.json")
        self.assertIn("ASSEMBLY_AUDIO", self.codes(mixed, FAIL))
        self.assertIn("COMPONENT_CHECK_UNAVAILABLE", self.codes(mixed, NOT_CHECKED))

    def test_partial_same_run_matches_and_conflicting_assembly_is_reported(self):
        _, qa, _ = demo.prepare(self.workspace, "en")
        selected = self.select(qa, "film", "audio", "graphics")
        for explicit in (False, True):
            with self.subTest(explicit=explicit):
                if explicit:
                    selected["references"]["video_manifest"] = qa["references"]["video_manifest"]
                result = self.qa(selected, f"same-{explicit}.json")
                self.assertEqual(self.status(result), PASS)
                self.assertTrue({"ASSEMBLY_AUDIO", "ASSEMBLY_GRAPHICS"} <= self.codes(result, PASS))
        _, other, _ = demo.prepare(self.workspace, "en", film=False)
        selected["references"]["video_manifest"] = other["references"]["video_manifest"]
        selected["criteria"]["png_sha256"].update(other["criteria"]["png_sha256"])
        conflict = self.qa(selected, "conflict.json")
        self.assertEqual(self.status(conflict), FAIL)
        self.assertTrue({"FILM_ASSEMBLY_RUN", "ASSEMBLY_AUDIO", "ASSEMBLY_GRAPHICS"} <= self.codes(conflict, FAIL))
        self.assertTrue({"ASSEMBLY_AUDIO", "ASSEMBLY_GRAPHICS"} <= self.codes(conflict, PASS))

    def test_film_report_mismatch_and_decoder_timeout_are_independent(self):
        _, qa, _ = demo.prepare(self.workspace, "en")
        report, original = self.altered_report(qa, "film")
        for bad_report in (False, True):
            for timeout in (False, True):
                with self.subTest(bad_report=bad_report, timeout=timeout):
                    saved = deepcopy(original)
                    if bad_report:
                        next(s for s in saved["probe"]["streams"] if s["codec_type"] == "video")["width"] = 640
                    report.write_bytes(json_bytes(saved))
                    name = self.save(self.select(qa, "film"), f"decode-{bad_report}-{timeout}.json")
                    if timeout:
                        with patch("src.qa.checks.decode_film", side_effect=MediaToolUnavailable("timeout")):
                            code, path, _ = self.run_qa_cli(name)
                    else:
                        code, path, _ = self.run_qa_cli(name)
                    self.assertEqual(code, 2 if bad_report else (3 if timeout else 0))
                    self.assertIn("FILM_REPORT_PROBE", self.codes(path, FAIL if bad_report else PASS))
                    self.assertIn("FILM_STREAMS_AND_DURATION", self.codes(path, PASS))
                    if timeout:
                        self.assertIn("COMPONENT_CHECK_UNAVAILABLE", self.codes(path, NOT_CHECKED))
                    else:
                        self.assertIn("FILM_DECODED", self.codes(path, PASS))

    def test_film_probe_distinguishes_incomplete_data_from_confirmed_defects(self):
        _, qa, _ = demo.prepare(self.workspace, "en")
        selected = self.select(qa, "film")
        baseline = demo.read(self.report(qa, "film"))["probe"]
        optional_missing = deepcopy(baseline)
        optional_missing["format"].pop("bit_rate", None)
        for stream in optional_missing["streams"]:
            stream.pop("index", None)
            stream.pop("start_time", None)
        wrong_type = deepcopy(baseline)
        next(s for s in wrong_type["streams"] if s["codec_type"] == "video")["width"] = "1920"
        partially_invalid = deepcopy(baseline)
        next(s for s in partially_invalid["streams"] if s["codec_type"] == "video")["width"] = 640
        partially_invalid["format"].pop("duration")
        missing_audio = {**baseline, "streams": [s for s in baseline["streams"] if s["codec_type"] != "audio"]}
        cases = (
            ("review", '{"format": {}, "streams": [{}]}', 3),
            ("empty-probe", '{"format": {}, "streams": []}', 3),
            ("bad-json", "{", 3),
            ("bad-type", json.dumps(wrong_type), 3),
            ("partial-failure", json.dumps(partially_invalid), 2),
            ("missing-audio", json.dumps(missing_audio), 2),
            ("optional", json.dumps(optional_missing), 0),
        )
        for label, payload, expected in cases:
            with self.subTest(label=label):
                def tool(executable, args, cwd, **kwargs):
                    if "-show_entries" in args:
                        return payload
                    return run_tool(executable, args, cwd, **kwargs)

                with patch("src.qa.checks.run_tool", side_effect=tool):
                    code, path, _ = self.run_qa_cli(self.save(selected, f"probe-{label}.json"))
                self.assertEqual(code, expected)
                if expected == 2:
                    self.assertIn("FILM_STREAMS_AND_DURATION", self.codes(path, FAIL))
                if expected == 3 or label == "partial-failure":
                    self.assertIn("COMPONENT_CHECK_UNAVAILABLE", self.codes(path, NOT_CHECKED))
                if expected == 3:
                    self.assertEqual(self.codes(path, FAIL), set())

    def test_permission_denied_is_not_defective_evidence(self):
        directory, qa, png = demo.prepare(self.workspace, "en", film=False)
        wav = self.root / demo.read(directory / "video.json")["scenes"][0]["audio"]["path"]
        open_file = Path.open
        for component, denied_path in (("audio", wav), ("graphics", png), ("audio", self.report(qa, "audio"))):
            with self.subTest(component=component, suffix=denied_path.suffix):
                selected = self.select(qa, component)
                if component == "audio":
                    selected["criteria"].pop("png_sha256")

                def denied(path, *args, **kwargs):
                    if path == denied_path:
                        raise PermissionError("SYNTHETIC_027C_PRIVATE_PATH")
                    return open_file(path, *args, **kwargs)

                with patch.object(Path, "open", denied):
                    code, path, output = self.run_qa_cli(
                        self.save(selected, f"denied-{component}-{denied_path.suffix[1:]}.json"),
                    )
                self.assertEqual(code, 3)
                self.assertEqual(self.codes(path, FAIL), set())
                self.assertIn("COMPONENT_CHECK_UNAVAILABLE", self.codes(path, NOT_CHECKED))
                self.assertNotIn("SYNTHETIC_027C_PRIVATE_PATH", output + path.with_name(engine.FINDINGS).read_text())
                with self.assertRaises(engine.StalePackage):
                    engine.validate_package(self.workspace, path.parent.name)

    def test_missing_corrupt_unsafe_and_mixed_access_failures_remain_blocking(self):
        directory, qa, _ = demo.prepare(self.workspace, "en", film=False)
        selected = self.select(qa, "audio")
        selected["criteria"].pop("png_sha256")
        wav = self.root / demo.read(directory / "video.json")["scenes"][0]["audio"]["path"]
        original = wav.read_bytes()
        wav.unlink()
        self.assertEqual(self.status(self.qa(selected, "missing-wav.json")), FAIL)
        wav.write_bytes(b"corrupt")
        self.assertEqual(self.status(self.qa(selected, "corrupt-wav.json")), FAIL)
        wav.write_bytes(original)
        assembly = demo.read(directory / "video.json")
        assembly["scenes"][0]["audio"]["path"] = "../disallowed.wav"
        unsafe = self.select(qa, "video_manifest")
        unsafe["references"]["video_manifest"] = self.save(assembly, "unsafe-video.json")
        self.assertEqual(self.status(self.qa(unsafe, "unsafe.json")), FAIL)

        mixed = deepcopy(selected)
        mixed["required_components"].append("subtitles")
        open_file = Path.open

        def denied(path, *args, **kwargs):
            if path == wav:
                raise PermissionError("synthetic denied audio")
            return open_file(path, *args, **kwargs)

        with patch.object(Path, "open", denied):
            code, path, _ = self.run_qa_cli(self.save(mixed, "denied-and-missing.json"))
        self.assertEqual(code, 2)
        self.assertIn("COMPONENT_MISSING", self.codes(path, FAIL))
        self.assertIn("COMPONENT_CHECK_UNAVAILABLE", self.codes(path, NOT_CHECKED))

    def test_wav_report_required_fields_and_optional_metadata(self):
        _, qa, _ = demo.prepare(self.workspace, "en", film=False)
        selected = self.select(qa, "audio")
        selected["criteria"].pop("png_sha256")
        report, original = self.altered_report(qa, "audio")
        for key, value in (("codec_name", "pcm_s24le"), ("sample_rate", "44100"), ("channels", True)):
            with self.subTest(key=key):
                saved = deepcopy(original)
                saved["scenes"][0]["probe"]["stream"][key] = value
                report.write_bytes(json_bytes(saved))
                result = self.qa(selected, f"audio-{key}.json")
                self.assertIn("AUDIO_REPORT_METADATA", self.codes(result, FAIL))
                self.assertIn("WAV_PCM_AND_LOUDNESS", self.codes(result, PASS))
        original["scenes"][0]["probe"]["stream"].pop("bit_rate", None)
        original["scenes"][0]["probe"]["format"].pop("filename", None)
        report.write_bytes(json_bytes(original))
        self.assertIn("AUDIO_REPORT_METADATA", self.codes(self.qa(selected, "audio-optional.json"), PASS))

    def test_incomplete_wav_probe_is_not_a_defect(self):
        _, qa, _ = demo.prepare(self.workspace, "en", film=False)
        selected = self.select(qa, "audio")
        selected["criteria"].pop("png_sha256")
        recorded = demo.read(self.report(qa, "audio"))["scenes"][0]["probe"]
        recorded["stream"]["channels"] = "1"
        response = {"format": recorded["format"], "streams": [recorded["stream"]]}
        with patch("src.audio.quality.run_tool", return_value=json.dumps(response)):
            code, path, _ = self.run_qa_cli(self.save(selected))
        self.assertEqual(code, 3)
        self.assertEqual(self.codes(path, FAIL), set())
        self.assertIn("COMPONENT_CHECK_UNAVAILABLE", self.codes(path, NOT_CHECKED))

    def test_film_report_duration_tolerance_and_optional_metadata(self):
        _, qa, _ = demo.prepare(self.workspace, "en")
        selected = self.select(qa, "film")
        report, original = self.altered_report(qa, "film")
        for index, (duration, expected) in enumerate((
            ("3.033333", PASS), ("3.033334", FAIL), ("9999", FAIL), (True, FAIL),
        )):
            with self.subTest(duration=duration):
                doc = deepcopy(original)
                stream = next(s for s in doc["probe"]["streams"] if s["codec_type"] == "video")
                stream["duration"] = duration
                stream.pop("bit_rate", None)
                report.write_bytes(json_bytes(doc))
                result = self.qa(selected, f"film-duration-{index}.json")
                self.assertEqual(self.status(result), expected)
                self.assertIn("FILM_REPORT_PROBE", self.codes(result, expected))
                self.assertIn("FILM_VIDEO_DURATION", self.codes(result, PASS))

    def test_complete_scope_preserves_manual_review_even_after_pass(self):
        directory, qa, _ = demo.prepare(self.workspace, "en")
        research, script, _ = self.research_and_script()
        captions = demo.read(directory / "subtitles.json")
        captions["provenance"] = {"kind": "script_package", "script_run_id": script}
        subtitle_name = self.save(captions, "bound-subtitles.json")
        new_subtitles = produce_subtitles(self.workspace, subtitle_name)
        qa.update(scope="full", required_components=list(COMPONENTS))
        qa["references"].update(research=research.brief["run_id"], script=script, subtitles=new_subtitles.parent.name)
        path = self.qa(qa)
        self.assertEqual(self.codes(path, FAIL), set())
        index = engine.validate_package(self.workspace, path.parent.name)
        self.assertEqual(index["technical_status"], PASS)
        self.assertTrue(index["full_scope_checked"])
        self.assertFalse(index["production_handoff_allowed"])
        review = demo.read(path.with_name(engine.REVIEW))
        self.assertEqual(review["status"], "pending_manual_review")
        for key in ("upstream_script_handoff", "upstream_subtitle_handoff"):
            self.assertEqual(review[key], "blocked_pending_script_review")
        self.assertIn("FILM_DECODED", self.codes(path, PASS))
        self.assertIn("FILM_SUBTITLE_TIMELINE", self.codes(path, PASS))
        self.assertIn("FILM_SUBTITLE_DECLARED_TIMELINE", self.codes(path, PASS))
        self.assertTrue({"ASSEMBLY_AUDIO", "ASSEMBLY_GRAPHICS", "FILM_ASSEMBLY_RUN"} <= self.codes(path, PASS))
        with self.deny_read(directory / "video.json"):
            denied = self.qa(qa, "full-denied-assembly.json")
        self.assertEqual(self.status(denied), NOT_CHECKED)
        self.assertFalse(demo.read(denied)["full_scope_checked"])
        self.assertIn("FILM_SUBTITLE_TIMELINE", self.codes(denied, PASS))
        self.assertNotIn("SUBTITLE_DEPENDENCIES_CURRENT", self.codes(denied, PASS))
        review = demo.read(denied.with_name(engine.REVIEW))
        self.assertEqual(review["upstream_script_handoff"], "blocked_pending_script_review")
        self.assertIsNone(review["upstream_subtitle_handoff"])
        _, foreign, _ = demo.prepare(self.workspace, "en", film=False)
        different = deepcopy(qa)
        different["references"]["audio"] = foreign["references"]["audio"]
        mixed = self.qa(different, "full-foreign-audio.json")
        self.assertEqual(self.status(mixed), FAIL)
        self.assertIn("ASSEMBLY_AUDIO", self.codes(mixed, FAIL))
        wav = self.root / demo.read(directory / "video.json")["scenes"][0]["audio"]["path"]
        with self.deny_read(wav):
            blocked = self.qa(different, "full-foreign-audio-unreadable.json")
        self.assertEqual(self.status(blocked), FAIL)
        self.assertIn("ASSEMBLY_AUDIO", self.codes(blocked, FAIL))
        self.assertIn("COMPONENT_CHECK_UNAVAILABLE", self.codes(blocked, NOT_CHECKED))
        qa["criteria"].pop("png_sha256")
        incomplete = self.qa(qa, "full-without-reference.json")
        self.assertEqual(self.status(incomplete), NOT_CHECKED)
        self.assertIn("PNG_REFERENCE_MISSING", self.codes(incomplete, NOT_CHECKED))

    def test_png_reference_absence_valid_replacement_and_corruption(self):
        _, qa, png = demo.prepare(self.workspace, "en", film=False)
        prior = self.qa(qa)
        self.assertEqual(self.status(prior), PASS)
        no_reference = deepcopy(qa)
        no_reference["criteria"].pop("png_sha256")
        warning = self.qa(no_reference, "observed.json")
        self.assertEqual(self.status(warning), WARNING)
        observed = demo.read(warning)["sources"]["png_integrity"][0]
        self.assertEqual(observed["state"], "observed_only")
        self.assertEqual(observed["reference_status"], "not_supplied")
        self.assertIsNone(observed["reference_sha256"])
        with Image.new("RGB", (1920, 1080), "blue") as image:
            image.save(png)
        replaced = self.qa(qa, "replaced.json")
        self.assertIn("PNG_REFERENCE_SHA256", self.codes(replaced, FAIL))
        self.assertIn("PNG_DECODE_AND_DIMENSIONS", self.codes(replaced, PASS))
        with self.assertRaises(engine.StalePackage):
            engine.validate_package(self.workspace, prior.parent.name)
        png.write_bytes(b"invalid")
        broken = self.qa(qa, "broken.json")
        self.assertIn("COMPONENT_INVALID", self.codes(broken, FAIL))

    def test_subtitle_axis_mismatch_and_tampered_srt(self):
        directory, qa, _ = demo.prepare(self.workspace, "en", film=False)
        captions = demo.read(directory / "subtitles.json")
        caption_scene = captions["scenes"][0]
        path = directory / "short.wav"
        with wave.open(str(path), "wb") as track:
            track.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
            track.writeframes(bytes(48000 * 2))
        caption_scene["audio"].update(path=path.relative_to(self.root).as_posix(),
                                      sha256=sha256(path.read_bytes()).hexdigest())
        caption_scene["cues"][0]["end_ms"] = 900
        captions.update(audio_index=None, video_manifest=None)
        shorter = produce_subtitles(self.workspace, self.save(captions, "short.json"))
        qa["references"].pop("audio")
        qa["required_components"].remove("audio")
        qa["references"]["subtitles"] = shorter.parent.name
        path = self.qa(qa)
        self.assertIn("SUBTITLE_ASSEMBLY_TIMELINE", self.codes(path, FAIL))
        (shorter.parent / "subtitles.srt").write_bytes(b"corrupt")
        path = self.qa(qa, "corrupt-srt.json")
        self.assertIn("COMPONENT_INVALID", self.codes(path, FAIL))

    def test_failed_pcm_or_mp4_cannot_inherit_upstream_pass(self):
        directory, qa, _ = demo.prepare(self.workspace, "en")
        film = self.workspace / "output" / qa["references"]["film"] / "film.mp4"
        film.write_bytes(b"invalid MP4")
        film_result = self.qa(qa)
        self.assertEqual(self.status(film_result), FAIL)
        video_manifest = demo.read(directory / "video.json")
        (self.root / video_manifest["scenes"][0]["audio"]["path"]).write_bytes(b"invalid WAV")
        wav_result = self.qa(qa, "wav.json")
        self.assertEqual(self.status(wav_result), FAIL)

    def test_scene_and_language_mismatches_and_required_probe_unavailable(self):
        _, qa, _ = demo.prepare(self.workspace, "en", film=False)
        mismatch = {**qa, "scenes": ["unrelated"], "language": "en-GB"}
        self.assertTrue({"SCENE_ORDER", "LANGUAGE"} <= self.codes(self.qa(mismatch), FAIL))
        with patch("src.qa.checks.tool", side_effect=ToolsUnavailable):
            unavailable = self.qa(qa, "unavailable.json")
        self.assertEqual(self.status(unavailable), NOT_CHECKED)
        self.assertIn("COMPONENT_CHECK_UNAVAILABLE", self.codes(unavailable, NOT_CHECKED))

    def run_qa_cli(self, name):
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            code = engine.main(["--workspace", str(self.workspace), "--manifest", name])
        lines = output.getvalue().splitlines()
        if lines[0].startswith("QA run "):
            run_id = lines[0].removeprefix("QA run ")
            index = self.workspace / "output" / "qa" / run_id / engine.INDEX
            return code, index, output.getvalue()
        return code, None, output.getvalue()

    def assert_tool_unavailable(self, result, description):
        code, path, output = result
        self.assertEqual(code, 3)
        self.assertEqual(self.status(path), NOT_CHECKED)
        self.assertNotIn("COMPONENT_INVALID", self.codes(path, FAIL))
        findings = demo.read(path.with_name(engine.FINDINGS))["findings"]
        self.assertEqual([finding["description"] for finding in findings
                          if finding["code"] == "COMPONENT_CHECK_UNAVAILABLE"], [description])
        self.assertNotIn("SYNTHETIC_027A_DETAIL", output)
        for artifact in path.parent.iterdir():
            self.assertNotIn(b"SYNTHETIC_027A_DETAIL", artifact.read_bytes())
        index = demo.read(path)
        self.assertFalse(index["required_checks_complete"])
        self.assertFalse(index["production_handoff_allowed"])
        self.assertEqual(index["review_status"], "pending_manual_review")
        self.assertEqual(index["handoff_status"], "blocked_technical_qa")

    def test_ffmpeg_permission_error_at_loudness_launch_is_not_checked(self):
        _, qa, _ = demo.prepare(self.workspace, "en", film=False)
        name = self.save(qa)
        run = subprocess.run
        attempts = 0

        def launch(args, **kwargs):
            nonlocal attempts
            if Path(args[0]).stem == "ffmpeg":
                self.assertTrue(any("print_format=json" in item for item in args))
                attempts += 1
                raise PermissionError("SYNTHETIC_027A_DETAIL")
            return run(args, **kwargs)

        with patch("subprocess.run", side_effect=launch):
            self.assert_tool_unavailable(self.run_qa_cli(name), "A multimedia process could not start.")
        self.assertEqual(attempts, 1)

    def test_missing_ffmpeg_or_ffprobe_is_not_checked(self):
        _, qa, _ = demo.prepare(self.workspace, "en", film=False)
        name = self.save(qa)
        which = shutil.which
        for executable in ("ffmpeg", "ffprobe"):
            with self.subTest(executable=executable):
                with patch("src.video.render.shutil.which",
                           side_effect=lambda command: None if command == executable else which(command)):
                    self.assert_tool_unavailable(self.run_qa_cli(name),
                                                 "A required multimedia executable was not found.")

    def test_timeouts_are_not_checked_at_ffmpeg_and_ffprobe_boundaries(self):
        _, qa, _ = demo.prepare(self.workspace, "en", film=False)
        name = self.save(qa)
        run = subprocess.run
        for executable in ("ffmpeg", "ffprobe"):
            with self.subTest(executable=executable):
                def launch(args, **kwargs):
                    if Path(args[0]).stem == executable:
                        raise subprocess.TimeoutExpired(args, kwargs["timeout"], stderr=b"SYNTHETIC_027A_DETAIL")
                    return run(args, **kwargs)

                with patch("subprocess.run", side_effect=launch):
                    self.assert_tool_unavailable(self.run_qa_cli(name),
                                                 "A multimedia process exceeded its time limit.")

    def test_ambiguous_ffmpeg_failure_and_bad_probe_response_are_not_checked(self):
        _, qa, _ = demo.prepare(self.workspace, "en", film=False)
        name = self.save(qa)
        run = subprocess.run

        def unexpected_exit(args, **kwargs):
            if Path(args[0]).stem == "ffmpeg":
                return subprocess.CompletedProcess(args, 1, "", "SYNTHETIC_027A_DETAIL unrecognized option")
            return run(args, **kwargs)

        with patch("subprocess.run", side_effect=unexpected_exit):
            self.assert_tool_unavailable(self.run_qa_cli(name),
                                         "A multimedia process failed without confirming a defect in the input.")
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, "SYNTHETIC_027A_DETAIL", "")):
            self.assert_tool_unavailable(self.run_qa_cli(name),
                                         "A multimedia process did not return usable inspection data.")

    def test_working_tools_detect_bad_film_and_publish_diagnostic_with_exit_two(self):
        _, qa, _ = demo.prepare(self.workspace, "en")
        film = self.workspace / "output" / qa["references"]["film"] / "film.mp4"
        film.write_bytes(b"synthetic invalid MP4")
        # FFmpeg can reject this input with a large unsigned exit code on Windows.
        with self.assertRaisesRegex(ProductionError, "rejected invalid input"):
            run_tool(tool_path("ffmpeg"), [
                "-v", "error", "-protocol_whitelist", "file", "-f", "mov", "-i", str(film), "-f", "null", "-",
            ], film.parent, timeout=30, restricted_env=True)
        code, path, _ = self.run_qa_cli(self.save(qa))
        self.assertEqual(code, 2)
        self.assertEqual(self.status(path), FAIL)
        self.assertIn("COMPONENT_INVALID", self.codes(path, FAIL))
        self.assertNotIn("COMPONENT_CHECK_UNAVAILABLE", self.codes(path, NOT_CHECKED))
        self.assertFalse(demo.read(path)["production_handoff_allowed"])
        self.assertEqual(engine.validate_package(self.workspace, path.parent.name)["technical_status"], FAIL)

    def test_independent_failure_takes_precedence_over_unavailable_tool(self):
        _, qa, _ = demo.prepare(self.workspace, "en", film=False)
        qa["references"].pop("subtitles")
        with patch("src.video.render.shutil.which", return_value=None):
            code, path, _ = self.run_qa_cli(self.save(qa))
        self.assertEqual(code, 2)
        self.assertEqual(self.status(path), FAIL)
        self.assertIn("COMPONENT_MISSING", self.codes(path, FAIL))
        self.assertIn("COMPONENT_CHECK_UNAVAILABLE", self.codes(path, NOT_CHECKED))
        self.assertFalse(demo.read(path)["production_handoff_allowed"])

    def test_good_media_and_engine_publication_error_have_distinct_exit_codes(self):
        _, qa, _ = demo.prepare(self.workspace, "en", film=False)
        name = self.save(qa)
        code, path, _ = self.run_qa_cli(name)
        self.assertEqual(code, 0)
        self.assertEqual(self.status(path), PASS)
        with patch.object(engine, "publish_directory", side_effect=OSError("SYNTHETIC_027A_DETAIL")):
            code, missing, output = self.run_qa_cli(name)
        self.assertEqual(code, 1)
        self.assertIsNone(missing)
        self.assertNotIn("SYNTHETIC_027A_DETAIL", output)
        self.assertEqual(list(path.parent.parent.iterdir()), [path.parent])

    def test_pl_en_demo_creation_and_qa_share_the_process_allowlist(self):
        allowed_env = multimedia_env(restricted=True)
        denied_env = {
            "OPENAI_API_KEY": "synthetic-openai", "ELEVENLABS_API_KEY": "synthetic-elevenlabs",
            "AWS_SECRET_ACCESS_KEY": "synthetic-aws", "FFREPORT": "synthetic-ffreport",
            "QA_PRIVATE_CONFIG": "synthetic-config",
        }
        parent_env = {**allowed_env, **denied_env}
        run = subprocess.run
        calls = []

        def observe(args, **kwargs):
            self.assertEqual(kwargs["env"], allowed_env)
            self.assertFalse(kwargs.get("shell", False))
            self.assertEqual(args[args.index("-protocol_whitelist") + 1], "file")
            self.assertIn(kwargs["timeout"], (30, 120, 300))
            self.assertEqual(dict(os.environ), parent_env)
            calls.append(Path(args[0]).stem)
            return run(args, **kwargs)

        for variant in ("pl", "en"):
            with self.subTest(variant=variant), patch.dict(os.environ, parent_env, clear=True):
                with patch("subprocess.run", side_effect=observe):
                    calls.clear()
                    _, qa, _ = demo.prepare(self.workspace, variant)
                    self.assertEqual(set(calls), {"ffmpeg", "ffprobe"})
                    self.assertGreaterEqual(len(calls), 6)
                    self.assertFalse(multimedia_restricted())
                    calls.clear()
                    path = self.qa(qa, f"isolated-{variant}.json")
                    self.assertEqual(set(calls), {"ffmpeg", "ffprobe"})
                    self.assertGreaterEqual(len(calls), 4)
                    self.assertEqual(self.status(path), PASS)
                self.assertEqual(dict(os.environ), parent_env)
        self.assertEqual(multimedia_env(restricted=True), allowed_env)
