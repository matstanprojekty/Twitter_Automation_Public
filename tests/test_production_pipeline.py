import shutil
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from src.pipeline import demo, engine, storage
from src.pipeline.adapters import Adapter
from src.pipeline.manifest import DEPENDENCIES, validate_manifest
from src.qa import engine as qa
from src.qa.demo import NoiseFixture, TEMPLATES, read
from src.research.validation import ResearchError
from src.subtitles import engine as subtitles
from src.subtitles.package import json_bytes
from src.video import engine as video


class ProductionPipelineTests(unittest.TestCase):
    def setUp(self):
        processing = Path("workspace/processing")
        processing.mkdir(parents=True, exist_ok=True)
        directory = TemporaryDirectory(prefix="pipeline-test-", dir=processing)
        self.addCleanup(directory.cleanup)
        self.workspace = Path(directory.name).resolve()
        self.fixture = NoiseFixture()

    def create(self, variant="en"):
        manifest_name = demo.prepare(self.workspace, variant)
        self.state = engine.create(self.workspace, manifest_name)
        self.run_id = self.state["run_id"]
        return manifest_name

    def run_pipeline(self, action="resume", retry=False):
        return engine.operate(self.workspace, self.run_id, action, fixture=self.fixture, retry=retry)

    def approve_research(self, state):
        return demo.fixture_research_decision(self.workspace, state)

    def approve_script(self, state):
        return demo.fixture_script_decision(self.workspace, state)

    def start_approved(self):
        self.create()
        self.approve_research(self.run_pipeline("run"))
        return self.approve_script(self.run_pipeline())

    def run_directory(self):
        return storage.directory(self.workspace, self.run_id)

    def stage(self, state, name, status):
        entry = state["stages"][name]
        self.assertEqual(entry["status"], status, entry)
        return entry

    def test_manifest_strict_versions_purpose_paths_and_required_stages(self):
        document = read(TEMPLATES / "pipeline" / "nas-san-en.json")
        for language in ("pl-PL", "en-US", "en-GB"):
            validate_manifest({**document, "language": language})
        for key, value in (
            ("schema_version", True), ("schema_version", 2), ("run_id", "../outside"),
            ("language", "en"), ("purpose", "test"), ("required_approvals", []),
            ("required_stages", ["script", "research"]), ("targets", []),
        ):
            with self.subTest(key=key, value=value), self.assertRaises(ResearchError):
                validate_manifest({**document, key: value})
        with self.assertRaises(ResearchError):
            validate_manifest({**document, "inputs": {**document["inputs"], "script": "../script.json"}})
        qa = {"full_scope_checked": True, "required_checks_complete": True, "production_handoff_allowed": False}
        for status, accepted in (("PASS", True), ("WARNING", True), ("FAIL", False), ("NOT_CHECKED", False)):
            self.assertIs(engine.technical_pass({**qa, "technical_status": status}), accepted)

    def test_isolated_runs_and_explicit_gates_resume_and_revoke(self):
        manifest_name = self.create()
        with self.assertRaises(FileExistsError):
            engine.create(self.workspace, manifest_name)
        another = engine.create(self.workspace, demo.prepare(self.workspace, "en"))
        first = self.run_pipeline("run")
        self.stage(first, "research_review", engine.WAITING)
        self.stage(first, "script", engine.BLOCKED)
        self.assertIsNone(first["script_decision"])
        self.approve_research(first)
        second = self.run_pipeline()
        script = self.stage(second, "script", engine.COMPLETED)
        self.stage(second, "script_review", engine.WAITING)
        self.stage(second, "graphics", engine.BLOCKED)
        self.assertEqual(first["stages"]["research"]["attempt"], second["stages"]["research"]["attempt"])
        with self.assertRaises(ResearchError):
            engine.operate(self.workspace, self.run_id, "decide-script", decision={
                "expected_digest": "0" * 64, "decision": "approved", "reviewer": "test",
                "rationale": "test", "decision_date": "2026-01-01",
            })
        self.approve_script(second)
        # Stop on audio preflight after successfully passing the editorial gate.
        with patch.object(Adapter, "audio_dependencies", side_effect=ResearchError("fixture")):
            third = self.run_pipeline()
        self.stage(third, "graphics", engine.COMPLETED)
        self.stage(third, "audio", engine.FAILED)
        self.assertEqual(script["attempt"], third["stages"]["script"]["attempt"])
        self.assertEqual(third, self.run_pipeline())
        revoked = demo.fixture_script_decision(self.workspace, third, "revoked")
        self.stage(revoked, "script_review", engine.STALE)
        self.stage(revoked, "graphics", engine.STALE)
        self.stage(self.run_pipeline(), "script_review", engine.WAITING)
        self.assertEqual(another["stages"]["research"]["status"], engine.PENDING)
        self.assertFalse(storage.summary(revoked)["production_handoff_allowed"])
        self.assertTrue((self.workspace / script["result"]["entrypoint"]).exists())

    def test_research_revocation_and_script_input_edit_invalidate_editorial_decision(self):
        self.create()
        first = self.run_pipeline("run")
        approval_path = self.approve_research(first)
        approved_record = approval_path.read_bytes()
        second = self.run_pipeline()
        self.approve_script(second)
        demo.fixture_research_decision(self.workspace, second, "rejected")
        state = self.run_pipeline("validate")
        self.stage(state, "research", engine.COMPLETED)
        self.stage(state, "research_review", engine.STALE)
        self.stage(state, "script", engine.STALE)
        approval_path.write_bytes(approved_record)
        state = self.run_pipeline(retry=True)
        self.stage(state, "script_review", engine.WAITING)
        self.assertNotEqual(second["stages"]["script"]["attempt"], state["stages"]["script"]["attempt"])
        self.approve_script(state)
        script_input = self.workspace / "input" / state["manifest"]["inputs"]["script"]
        draft = read(script_input)
        draft["style_requirements"].append("Use unambiguous terminology.")
        script_input.write_bytes(json_bytes(draft))
        invalidated = self.run_pipeline("status")
        self.stage(invalidated, "script", engine.STALE)
        self.assertFalse(storage.summary(invalidated)["ready_for_manual_review"])

    def test_import_verified_research_records_observed_origin_and_demo_cannot_enter_production(self):
        manifest_name = self.create()
        first = self.run_pipeline("run")
        reference = first["stages"]["research"]["result"]["engine_run_id"]
        manifest = deepcopy(first["manifest"])
        manifest["inputs"]["research"] = {"import_run_id": reference}
        manifest["run_id"] = uuid4().hex
        path = self.workspace / "input" / manifest_name
        path.write_bytes(json_bytes(manifest))
        engine.create(self.workspace, manifest_name)
        self.run_id = manifest["run_id"]
        imported = self.run_pipeline("run")
        result = self.stage(imported, "research", engine.COMPLETED)["result"]
        self.assertEqual(result["origin"], "imported_observed")
        self.assertEqual(result["engine_run_id"], reference)
        manifest.update(run_id=uuid4().hex, purpose="production")
        path.write_bytes(json_bytes(manifest))
        engine.create(self.workspace, manifest_name)
        self.run_id = manifest["run_id"]
        state = self.run_pipeline("run")
        self.stage(state, "research", engine.FAILED)
        self.stage(state, "script", engine.BLOCKED)

    def test_execution_does_not_start_if_running_revision_write_fails(self):
        self.create()
        with (
            patch.object(storage, "publish_directory", side_effect=OSError("disk fault")),
            patch.object(Adapter, "execute", autospec=True) as execute,
        ):
            with self.assertRaises(OSError):
                self.run_pipeline("run")
        execute.assert_not_called()
        persisted = self.run_pipeline("status")
        self.stage(persisted, "research", engine.PENDING)

    def test_running_research_rechecks_pinned_input_before_adapter_execution(self):
        manifest_name = self.create()
        research_file = self.workspace / "input" / read(self.workspace / "input" / manifest_name)["inputs"]["research"]
        source = self.workspace / "input" / read(research_file)["sources"][0]["local_path"]
        original = source.read_bytes()
        save = storage.save

        def mutate_after_running(path, state):
            save(path, state)
            if state["stages"]["research"]["status"] == engine.RUNNING:
                self.stage(storage.load(path), "research", engine.RUNNING)
                source.write_bytes(original + b"\n")

        with (
            patch.object(storage, "save", mutate_after_running),
            patch.object(Adapter, "execute", autospec=True) as execute,
        ):
            blocked = self.run_pipeline("run")
            execute.assert_not_called()
        self.stage(blocked, "research", engine.FAILED)
        self.stage(storage.load(self.run_directory()), "research", engine.FAILED)
        self.assertEqual(list(self.workspace.glob("input/research/*/research-index.json")), [])
        source.write_bytes(original)
        self.assertEqual(self.run_pipeline(), blocked)
        self.stage(self.run_pipeline(retry=True), "research", engine.COMPLETED)

    def test_commit_failure_after_execution_requires_explicit_retry(self):
        self.create()
        write = storage.save

        def fail_final(path, state):
            if state["stages"]["research"]["status"] == engine.COMPLETED:
                raise OSError("disk fault")
            return write(path, state)

        with patch.object(storage, "save", side_effect=fail_final):
            with self.assertRaises(OSError):
                self.run_pipeline("run")
        published = set(self.workspace.glob("input/research/*/research-index.json"))
        self.assertEqual(len(published), 1)
        interrupted = self.run_pipeline("status")
        self.assertEqual(self.stage(interrupted, "research", engine.FAILED)["code"], "INTERRUPTED")
        self.assertEqual(interrupted, self.run_pipeline())
        retried = self.run_pipeline(retry=True)
        self.stage(retried, "research", engine.COMPLETED)
        self.assertTrue(published < set(self.workspace.glob("input/research/*/research-index.json")))

    def test_revision_integrity_rejects_modified_report_index_and_registry(self):
        self.create()
        run = self.run_directory()
        revision = run / f"{self.state['revision']:012d}"
        registry = run / storage.REGISTRY
        index = revision / storage.INDEX
        report = revision / storage.REPORT
        for path, replacement in (
            (report, b"{}\n"), (index, index.read_bytes() + b"\n"), (registry, b"not a database"),
        ):
            with self.subTest(path=path.name, replacement=replacement[:40]):
                original = path.read_bytes()
                try:
                    path.write_bytes(replacement)
                    for action in ("report", "resume"):
                        with self.assertRaises(ResearchError):
                            self.run_pipeline(action, retry=True)
                finally:
                    path.write_bytes(original)
        # A report with the right digest still has to describe the index.
        original_registry, original_report = registry.read_bytes(), report.read_bytes()
        try:
            (run / "production-current.json").write_bytes(json_bytes({
                "schema_version": 1, "run_id": self.run_id, "revision": self.state["revision"],
                "index_sha256": sha256(index.read_bytes()).hexdigest(),
                "report_sha256": sha256(original_report).hexdigest(),
            }))
            registry.unlink()
            for action in ("report", "resume"):
                with self.assertRaisesRegex(ResearchError, "missing production registry"):
                    self.run_pipeline(action, retry=True)
            self.assertFalse(registry.exists())
            registry.write_bytes(original_registry)
            report.write_bytes(b"{}\n")
            with storage.registry(run) as connection:
                connection.execute("UPDATE revisions SET report_sha256 = ?", (sha256(b"{}\n").hexdigest(),))
            with self.assertRaisesRegex(ResearchError, "inconsistent"):
                self.run_pipeline("report")
        finally:
            registry.write_bytes(original_registry)
            report.write_bytes(original_report)

    def test_process_interruption_before_and_after_registry_commit(self):
        child = """
import os
import sqlite3
import sys
from pathlib import Path
from src.pipeline import engine

class InterruptConnection(sqlite3.Connection):
    commits = 0

    def execute(self, sql, parameters=()):
        if sql == "COMMIT":
            InterruptConnection.commits += 1
            if InterruptConnection.commits == 2:
                if sys.argv[3] == "after":
                    super().execute(sql, parameters)
                os._exit(47)
        return super().execute(sql, parameters)

connect = sqlite3.connect
sqlite3.connect = lambda *args, **kwargs: connect(*args, factory=InterruptConnection, **kwargs)
engine.operate(Path(sys.argv[1]), sys.argv[2], "run")
"""
        for position in ("before", "after"):
            with self.subTest(position=position):
                self.create()
                run = self.run_directory()
                previous = set(self.workspace.glob("input/research/*/research-index.json"))
                process = subprocess.run(
                    [sys.executable, "-B", "-c", child, str(self.workspace), self.run_id, position],
                    capture_output=True, timeout=30,
                )
                self.assertEqual(process.returncode, 47, process.stderr)
                (run / ".lock").rmdir()
                committed = storage.load(run)
                produced = set(self.workspace.glob("input/research/*/research-index.json"))
                self.assertEqual(len(produced - previous), 1)
                if position == "before":
                    self.stage(committed, "research", engine.RUNNING)
                    candidate = committed["revision"] + 1
                    orphan = run / f"{candidate:012d}"
                    self.stage(read(orphan / storage.INDEX), "research", engine.COMPLETED)
                    interrupted = self.run_pipeline("status")
                    self.assertEqual(self.stage(interrupted, "research", engine.FAILED)["code"], "INTERRUPTED")
                    self.assertGreater(interrupted["revision"], candidate)
                    self.assertEqual(interrupted, self.run_pipeline())
                    with storage.registry(run) as connection:
                        self.assertIsNone(connection.execute(
                            "SELECT revision FROM revisions WHERE revision = ?", (candidate,),
                        ).fetchone())
                    self.stage(self.run_pipeline(retry=True), "research_review", engine.WAITING)
                    self.assertTrue(orphan.exists())
                    self.assertTrue(produced < set(self.workspace.glob("input/research/*/research-index.json")))
                else:
                    self.stage(committed, "research", engine.COMPLETED)
                    self.stage(self.run_pipeline(), "research_review", engine.WAITING)
                    self.assertEqual(produced, set(self.workspace.glob("input/research/*/research-index.json")))

    def test_concurrent_registry_writers_reject_stale_snapshot_and_inconsistent_head(self):
        self.create()
        run = self.run_directory()
        barrier = Barrier(2, timeout=10)

        def write(marker):
            state = storage.load(run)
            state["stages"]["research"]["code"] = marker
            barrier.wait()
            try:
                storage.save(run, state)
            except ResearchError as exc:
                return str(exc)
            return marker

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(write, ("first", "second")))
        current = storage.load(run)
        self.assertIn(current["stages"]["research"]["code"], outcomes)
        self.assertEqual(sum(value.startswith("STALE_STATE") for value in outcomes), 1)
        self.assertEqual(current["revision"], self.state["revision"] + 1)
        with storage.registry(run) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM revisions").fetchone(), (2,))
            connection.execute("UPDATE head SET revision = ?", (self.state["revision"],))
        with self.assertRaisesRegex(ResearchError, "head is inconsistent"):
            self.run_pipeline("report")

    def test_script_approval_contract_rechecked_after_rehash(self):
        approved = self.start_approved()
        valid = approved["script_decision"]["record"]
        missing = dict(valid)
        del missing["reviewer"]
        invalid = (
            ("version", {**valid, "schema_version": 2}),
            ("bool version", {**valid, "schema_version": True}),
            ("missing field", missing),
            ("extra field", {**valid, "extra": False}),
            ("wrong operator type", {**valid, "reviewer": ["operator"]}),
            ("empty rationale", {**valid, "rationale": " "}),
            ("calendar date", {**valid, "date": "2026-02-31"}),
            ("invalid choice", {**valid, "decision": "accept"}),
            ("wrong project purpose", {**valid, "purpose": "production"}),
            ("different scenario", {**valid, "script_run_id": uuid4().hex}),
            ("invalid digest syntax", {**valid, "script_sha256": "A" * 64}),
            ("different script digest", {**valid, "script_sha256": "a" * 64}),
            ("stale Research decision", {**valid, "research_review_attempt": uuid4().hex}),
        )
        for label, payload in invalid:
            with self.subTest(label=label):
                current = storage.load(self.run_directory())
                current["script_decision"] = {"record": payload, "sha256": sha256(json_bytes(payload)).hexdigest()}
                storage.save(self.run_directory(), current)
                waiting = self.run_pipeline(retry=True)
                self.stage(waiting, "script_review", engine.WAITING)
                self.stage(waiting, "graphics", engine.BLOCKED)
        with self.assertRaises(ResearchError):
            engine.operate(self.workspace, self.run_id, "decide-script", decision={
                "expected_digest": valid["script_sha256"], "decision": "approved",
                "reviewer": " ", "rationale": "test", "decision_date": "2026-01-01",
            })
        self.assertEqual(storage.load(self.run_directory())["script_decision"]["record"], invalid[-1][1])

    def test_changed_input_during_execution_cannot_be_committed_as_success(self):
        self.create()
        execute = Adapter.execute

        def change(adapter, stage, manifest):
            result = execute(adapter, stage, manifest)
            path = self.workspace / "input" / manifest
            path.write_bytes(path.read_bytes() + b"\n")
            return result

        with patch.object(Adapter, "execute", change):
            state = self.run_pipeline("run")
        failed = self.stage(state, "research", engine.FAILED)
        self.assertIsNone(failed["result"])
        self.assertTrue((self.workspace / failed["diagnostic_entrypoint"]).exists())
        self.stage(state, "script", engine.BLOCKED)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires local multimedia tools")
    def test_bilingual_demonstration_and_order(self):
        for variant in ("pl", "en"):
            with self.subTest(variant=variant):
                result = demo.run_demo(self.workspace, variant)
                self.assertEqual(result["baseline_qa"], "PASS")
                self.assertEqual(result["diagnostic_qa"], "FAIL")
                self.assertTrue(result["recovered"]["ready_for_manual_review"])
                self.assertFalse(result["recovered"]["production_handoff_allowed"])
                self.run_id = result["run_id"]
                state = self.run_pipeline("report")
                attempts = {name: entry.get("attempt") for name, entry in state["stages"].items()}
                self.assertEqual(state, self.run_pipeline())
                for name, dependencies in DEPENDENCIES.items():
                    if dependencies:
                        self.assertEqual(state["stages"][name]["dependencies"],
                                         {parent: attempts[parent] for parent in dependencies})
                demo.fixture_research_decision(self.workspace, state, "rejected")
                revoked = self.run_pipeline("validate")
                self.stage(revoked, "research_review", engine.STALE)
                self.stage(revoked, "qa", engine.STALE)
                self.assertFalse(storage.summary(revoked)["ready_for_manual_review"])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires local multimedia tools")
    def test_real_qa_missing_reference_and_partial_pass_block_complete_package(self):
        self.create()
        self.approve_research(self.run_pipeline("run"))
        self.approve_script(self.run_pipeline())
        write = Adapter.write_input

        def incomplete(adapter, attempt, stage, document):
            if stage == "qa":
                del document["references"]["subtitles"]
            return write(adapter, attempt, stage, document)

        with patch.object(Adapter, "write_input", incomplete):
            state = self.run_pipeline()
        result = self.stage(state, "qa", engine.FAILED)["result"]
        self.assertEqual(result["validation"]["technical_status"], "FAIL")
        self.assertFalse(storage.summary(state)["ready_for_manual_review"])

        def partial(adapter, attempt, stage, document):
            if stage == "qa":
                document.update(scope="partial", required_components=["research"],
                                references={"research": document["references"]["research"]}, criteria={})
            return write(adapter, attempt, stage, document)

        with patch.object(Adapter, "write_input", partial):
            state = self.run_pipeline(retry=True)
        result = self.stage(state, "qa", engine.FAILED)["result"]
        self.assertEqual(result["validation"]["technical_status"], "PASS")
        self.assertFalse(result["validation"]["full_scope_checked"])
        self.stage(state, "final_review", engine.BLOCKED)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires local multimedia tools")
    def test_qa_binds_exact_attempt_and_components_on_acceptance_and_review(self):
        self.start_approved()
        other = self.run_pipeline()
        self.assertTrue(storage.summary(other)["ready_for_manual_review"])
        other_qa = other["stages"]["qa"]["result"]
        self.start_approved()
        execute = Adapter.execute

        def foreign(adapter, stage, name):
            if stage == "qa":
                return self.workspace / other_qa["entrypoint"]
            return execute(adapter, stage, name)

        with patch.object(Adapter, "execute", foreign):
            rejected = self.run_pipeline()
        self.assertEqual(rejected["manifest"]["language"], other["manifest"]["language"])
        self.assertEqual(rejected["manifest"]["project_id"], other["manifest"]["project_id"])
        rejected_qa = self.stage(rejected, "qa", engine.FAILED)
        self.assertEqual(rejected_qa["diagnostic_entrypoint"], other_qa["entrypoint"])
        self.assertEqual(rejected_qa["code"], "QA_PIPELINE_BINDING_MISMATCH")
        self.assertFalse(storage.summary(rejected)["ready_for_manual_review"])

        write = Adapter.write_input
        for change in ("film", "subtitles", "criteria"):
            with self.subTest(change=change):
                def substitute(adapter, attempt, stage, document):
                    if stage == "qa":
                        if change == "film":
                            alternative = video.produce(self.workspace, document["references"]["video_manifest"])
                            document["references"]["film"] = alternative.parent.name
                        elif change == "subtitles":
                            original = read(self.workspace / adapter.result("subtitles")["entrypoint"])
                            alternative = subtitles.produce(self.workspace, original["sources"]["manifest"]["path"])
                            document["references"]["subtitles"] = alternative.parent.name
                        else:
                            document["criteria"]["png_dimensions"] = {"width": 1920, "height": 1080}
                    return write(adapter, attempt, stage, document)

                with patch.object(Adapter, "write_input", substitute):
                    result = self.run_pipeline(retry=True)
                rejected_qa = self.stage(result, "qa", engine.FAILED)
                self.assertEqual(rejected_qa["code"], "QA_PIPELINE_BINDING_MISMATCH")
                diagnostic = rejected_qa["diagnostic_entrypoint"]
                standalone = qa.validate_package(self.workspace, Path(diagnostic).parent.name)
                self.assertEqual(standalone["technical_status"], "PASS")
                self.assertFalse(storage.summary(result)["ready_for_manual_review"])

        baseline = self.run_pipeline(retry=True)
        self.assertTrue(storage.summary(baseline)["ready_for_manual_review"])
        self.assertEqual(self.run_pipeline("report"), baseline)
        accepted = baseline["stages"]["qa"]
        binding = accepted["result"]["binding"]
        self.assertEqual(binding["production_run_id"], self.run_id)
        self.assertEqual(binding["attempt"], accepted["attempt"])
        self.assertEqual(binding["references"]["film"], baseline["stages"]["media"]["result"]["engine_run_id"])
        self.assertEqual(binding["script_approval_sha256"], baseline["script_decision"]["sha256"])

        # Model a mismatched result reaching storage despite the admission check.
        mixed = deepcopy(baseline)
        mixed["stages"]["qa"]["result"] = other_qa
        storage.save(self.run_directory(), mixed)
        current = self.run_pipeline("validate")
        self.assertEqual(self.stage(current, "qa", engine.STALE)["code"], "QA_REVALIDATION_FAILED")
        self.assertIsNone(storage.summary(current)["qa"])
        self.assertFalse(storage.summary(current)["ready_for_manual_review"])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires local multimedia tools")
    def test_qa_stale_after_artifact_change_and_no_rollback_after_revocation(self):
        self.start_approved()
        ready = self.run_pipeline()
        self.assertTrue(storage.summary(ready)["ready_for_manual_review"])
        report = (self.workspace / ready["stages"]["qa"]["result"]["entrypoint"]).with_name(qa.REPORT)
        original = report.read_bytes()
        report.write_bytes(original + b"\n")
        stale = self.run_pipeline("validate")
        self.stage(stale, "qa", engine.STALE)
        self.assertIsNone(storage.summary(stale)["qa"])
        self.assertFalse(storage.summary(stale)["ready_for_manual_review"])
        report.write_bytes(original)
        ready = self.run_pipeline(retry=True)
        self.assertTrue(storage.summary(ready)["ready_for_manual_review"])

        revoked = demo.fixture_script_decision(self.workspace, ready, "revoked")
        self.stage(revoked, "qa", engine.STALE)
        self.assertFalse(storage.summary(revoked)["ready_for_manual_review"])
        run = self.run_directory()
        latest = run / f"{revoked['revision']:012d}"
        old = run / f"{ready['revision']:012d}"
        (run / "production-current.json").write_bytes(json_bytes({
            "schema_version": 1, "run_id": self.run_id, "revision": ready["revision"],
            "index_sha256": sha256((old / storage.INDEX).read_bytes()).hexdigest(),
            "report_sha256": sha256((old / storage.REPORT).read_bytes()).hexdigest(),
        }))
        self.assertTrue(latest.is_dir())
        self.assertEqual(storage.load(run), revoked)
        self.assertFalse(storage.summary(self.run_pipeline("report"))["ready_for_manual_review"])
        hidden = run / "hidden-revocation"
        self.assertEqual(latest.resolve().parent, hidden.resolve().parent)
        self.assertEqual(hidden.resolve().parent, run.resolve())
        latest.rename(hidden)
        try:
            for action in ("report", "resume"):
                with self.assertRaises(ResearchError):
                    self.run_pipeline(action, retry=True)
        finally:
            hidden.rename(latest)
        waiting = self.run_pipeline(retry=True)
        self.stage(waiting, "script_review", engine.WAITING)
        self.assertFalse(storage.summary(waiting)["ready_for_manual_review"])
        self.assertFalse(storage.summary(waiting)["production_handoff_allowed"])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires local multimedia tools")
    def test_qa_revalidation_rejects_rehashed_cached_status_or_flags(self):
        approved = self.start_approved()
        passed = self.run_pipeline()
        self.assertTrue(storage.summary(passed)["ready_for_manual_review"])
        self.assertEqual(passed["stages"]["qa"]["result"]["validation"]["technical_status"], "PASS")
        passed["stages"]["qa"]["result"]["validation"]["technical_status"] = "WARNING"
        storage.save(self.run_directory(), passed)
        mismatch = self.run_pipeline("report")
        self.assertEqual(self.stage(mismatch, "qa", engine.STALE)["code"], "QA_RESULT_MISMATCH")
        self.assertEqual(storage.summary(mismatch)["qa"]["technical_status"], "PASS")
        self.assertFalse(storage.summary(mismatch)["ready_for_manual_review"])

        settings_path = self.workspace / "input" / approved["manifest"]["inputs"]["subtitles"]
        settings = read(settings_path)
        settings["timing_mode"] = "estimated"
        del settings["cues"]
        settings_path.write_bytes(json_bytes(settings))
        baseline = self.run_pipeline(retry=True)
        canonical = baseline["stages"]["qa"]["result"]["validation"]
        self.assertEqual(canonical["technical_status"], "WARNING")
        self.assertTrue(storage.summary(baseline)["ready_for_manual_review"])
        self.assertEqual(self.run_pipeline("report"), baseline)
        for changes in (
            {"technical_status": "PASS"},
            {"technical_status": "FAIL", "full_scope_checked": False, "required_checks_complete": False},
            {"technical_status": "NOT_CHECKED"},
            {"full_scope_checked": False},
            {"required_checks_complete": False},
            {"required_checks_complete": 1},
            {"production_handoff_allowed": True},
        ):
            with self.subTest(changes=changes):
                manipulated = {**deepcopy(baseline), "revision": storage.load(self.run_directory())["revision"]}
                manipulated["stages"]["qa"]["result"]["validation"].update(changes)
                storage.save(self.run_directory(), manipulated)
                self.assertEqual(storage.load(self.run_directory()), manipulated)
                current = self.run_pipeline("report")
                rejected = self.stage(current, "qa", engine.STALE)
                self.assertEqual(rejected["code"], "QA_RESULT_MISMATCH")
                self.assertEqual(rejected["result"]["validation"], canonical)
                self.assertEqual(current, self.run_pipeline("validate"))
                report = storage.summary(current)
                self.assertEqual(report["qa"], canonical)
                self.assertFalse(report["ready_for_manual_review"])
                self.assertFalse(report["production_handoff_allowed"])
                revision = self.run_directory() / f"{current['revision']:012d}"
                self.assertEqual(read(revision / storage.REPORT), report)
        recovered = self.run_pipeline(retry=True)
        self.assertTrue(storage.summary(recovered)["ready_for_manual_review"])
        self.assertEqual(storage.summary(recovered)["qa"], canonical)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires local multimedia tools")
    def test_qa_report_uses_verified_fail_instead_of_rehashed_pass(self):
        self.start_approved()
        write = Adapter.write_input

        def incorrect_png_digest(adapter, attempt, stage, document):
            if stage == "qa":
                digests = document["criteria"]["png_sha256"]
                digests[next(iter(digests))] = "0" * 64
            return write(adapter, attempt, stage, document)

        with patch.object(Adapter, "write_input", incorrect_png_digest):
            failed = self.run_pipeline()
        stage = self.stage(failed, "qa", engine.FAILED)
        actual = stage["result"]["validation"]
        self.assertEqual(actual["technical_status"], "FAIL")
        self.assertFalse(actual["full_scope_checked"])

        manipulated = deepcopy(failed)
        candidate = manipulated["stages"]["qa"]
        candidate["status"] = engine.COMPLETED
        candidate["result"]["validation"].update(
            technical_status="PASS", full_scope_checked=True, required_checks_complete=True,
        )
        storage.save(self.run_directory(), manipulated)
        verified = self.run_pipeline("report")
        self.assertEqual(self.stage(verified, "qa", engine.STALE)["code"], "QA_RESULT_MISMATCH")
        report = storage.summary(verified)
        self.assertEqual(report["qa"], actual)
        self.assertFalse(report["ready_for_manual_review"])
        self.assertFalse(report["production_handoff_allowed"])
        self.assertEqual(self.run_pipeline("validate"), verified)
        previous = self.run_directory() / f"{manipulated['revision']:012d}"
        old_validation = read(previous / storage.REPORT)["qa"]
        self.assertEqual(old_validation["technical_status"], "PASS")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires local multimedia tools")
    def test_qa_report_marks_unavailable_validation_and_preserves_history(self):
        self.start_approved()
        baseline = self.run_pipeline()
        self.assertTrue(storage.summary(baseline)["ready_for_manual_review"])
        with patch.object(qa, "validate_package", side_effect=qa.StalePackage("validator unavailable")):
            unverified = self.run_pipeline("report")
        self.assertEqual(self.stage(unverified, "qa", engine.STALE)["code"], "QA_REVALIDATION_FAILED")
        report = storage.summary(unverified)
        self.assertIsNone(report["qa"])
        self.assertFalse(report["qa_gate_passed"])
        self.assertFalse(report["ready_for_manual_review"])
        self.assertFalse(report["production_handoff_allowed"])
        previous = self.run_directory() / f"{baseline['revision']:012d}"
        self.assertEqual(read(previous / storage.REPORT)["qa"]["technical_status"], "PASS")
        self.assertEqual(self.run_pipeline("validate"), unverified)
        self.assertTrue(storage.summary(self.run_pipeline(retry=True))["ready_for_manual_review"])


if __name__ == "__main__":
    unittest.main()
