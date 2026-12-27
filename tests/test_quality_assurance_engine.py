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
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image

from src.media_process import multimedia_env, multimedia_restricted
from src.qa import demo, engine
from src.qa.checks import FAIL, NOT_CHECKED, PASS, WARNING, ToolsUnavailable, aggregate
from src.qa.evidence import Evidence, UnstableInputs
from src.qa.manifest import COMPONENTS, validate_manifest
from src.research import demo as research_demo
from src.research.approval import record_approval
from src.research.engine import produce as produce_research
from src.research.package import validate_package as validate_research
from src.research.validation import ResearchError
from src.script.engine import produce as produce_script
from src.subtitles.engine import produce as produce_subtitles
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
        self.assertEqual(demo.read(path.with_name(engine.REVIEW))["status"], "pending_manual_review")
        self.assertIn("FILM_DECODED", self.codes(path, PASS))
        self.assertIn("FILM_SUBTITLE_TIMELINE", self.codes(path, PASS))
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
