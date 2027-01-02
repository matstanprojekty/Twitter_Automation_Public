import json
import sqlite3
import unittest
import wave
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src.ai_proposals import review, review_storage
from src.ai_proposals.handoff_demo import draft_fixture, prepare_reviewed
from src.ai_proposals.review_contracts import ReviewUnavailable, digest, json_bytes
from src.ai_proposals.review_demo import OPERATOR, _decision, _research_decision
from src.ai_proposals.demo import submit
from src.ai_proposals.structured import Code, ProposalError
from src.llm.contracts import Language, Purpose
from src.pipeline import demo as pipeline_demo, engine as pipeline, storage
from src.pipeline.adapters import Adapter
from src.qa import engine as qa
from src.qa.demo import NoiseFixture
from src.research import engine as research
from src.research.demo import run_demo as seed_research
from src.research.package import validate_package as validate_research
from src.research.validation import DependencyUnavailable, ResearchError
from src.script import engine as script
from src.script.package import HANDOFF_STATUS, validate_package as validate_script
from src.subtitles import engine as subtitles
from src.subtitles.manifest import DEFAULT_READABILITY
from src.subtitles.sources import script_reference


class AIProvenanceHandoffTests(unittest.TestCase):
    def setUp(self):
        self.workspace = Path(self.enterContext(TemporaryDirectory())) / "workspace"
        self.seed = seed_research(self.workspace).parent.name
        self.language = Language.ENGLISH

    def prepare(self, purpose, run_id):
        return prepare_reviewed(self.workspace, run_id, purpose, self.language)

    def imported_research(self):
        proposal_id, export, decision = self.prepare(Purpose.RESEARCH_PROPOSAL, self.seed)
        path = research.import_reviewed(self.workspace, proposal_id, export)
        return path, proposal_id, export, decision

    def script_export(self):
        research_index, *_ = self.imported_research()
        run_id = research_index.parent.name
        _research_decision(self.workspace, run_id, "access-model", "approved")
        return run_id, *self.prepare(Purpose.SCRIPT_PROPOSAL, run_id)

    def imported_script(self):
        research_run, proposal_id, export, decision = self.script_export()
        path = script.import_reviewed(self.workspace, proposal_id, export)
        return research_run, path, proposal_id, export, decision

    def subtitle_input(self, run_id):
        manifest = validate_script(self.workspace, run_id)["manifest"]
        scenes = []
        for scene in manifest["scenes"]:
            wav = self.workspace / "input" / f"{run_id}-{scene['id']}.wav"
            with wave.open(str(wav), "wb") as stream:
                stream.setparams((1, 2, 16_000, 0, "NONE", "not compressed"))
                stream.writeframes(bytes(8 * 16_000 * 2))
            scenes.append({
                "id": scene["id"], "narration": scene["narration"],
                "audio": {
                    "path": wav.name, "sha256": sha256(wav.read_bytes()).hexdigest(),
                    "provenance": {"source": "Synthetic test fixture", "rights": "Test data"},
                },
            })
        name = f"subtitles-{run_id}.json"
        (self.workspace / "input" / name).write_bytes(json_bytes({
            "schema_version": 1, "project_id": "nas-san-demo", "title": manifest["title"],
            "language": self.language, "purpose": "demonstration", "timing_mode": "estimated",
            "provenance": {"kind": "script_package", "script_run_id": run_id},
            "audio_index": None, "video_manifest": None, "readability": DEFAULT_READABILITY, "scenes": scenes,
        }))
        return name, [scene["id"] for scene in scenes]

    def subtitle_qa_input(self, script_run_id):
        subtitle_name, scenes = self.subtitle_input(script_run_id)
        path = subtitles.produce(self.workspace, subtitle_name)
        name = f"qa-{script_run_id}.json"
        (self.workspace / "input" / name).write_bytes(json_bytes({
            "schema_version": 1, "project_id": "nas-san-demo", "language": self.language,
            "purpose": "demonstration", "scope": "partial", "required_components": ["subtitles"],
            "scenes": scenes, "references": {"subtitles": path.parent.name}, "criteria": {},
        }))
        return name

    def assert_provenance(self, actual, proposal_id, export, state):
        original = review.show(self.workspace, proposal_id)
        row = state["review"]["revision"]
        provenance = dict(actual["ai_provenance"])
        self.assertEqual(provenance["schema_version"], 1)
        self.assertEqual(provenance["authorship"], "simulated_ai")
        self.assertEqual(provenance["origin"], "simulated")
        self.assertEqual(provenance["proposal_id"], proposal_id)
        self.assertEqual(provenance["provider_id"], "structured-fixture")
        self.assertEqual(provenance["model_id"], "nas-san-json-v1")
        self.assertEqual(provenance["llm_request_id"], original["llm_response"]["request_id"])
        self.assertEqual(provenance["llm_request_sha256"], original["sha256"]["llm_request"])
        self.assertEqual(provenance["llm_response_sha256"], original["sha256"]["llm_response"])
        self.assertEqual(provenance["reviewed_import_sha256"], sha256(export.read_bytes()).hexdigest())
        self.assertEqual(provenance["state_sha256"], state["state_sha256"])
        self.assertEqual(provenance["revision_sha256"], digest(row))
        self.assertEqual(provenance["revision"]["revision_id"], row["revision_id"])
        self.assertEqual(provenance["revision"]["content_sha256"], row["content_sha256"])
        self.assertEqual(provenance["revision"]["edit"], OPERATOR)
        self.assertEqual(provenance["decision"]["decision_id"], state["review"]["decision"]["decision_id"])
        self.assertEqual(provenance["decision"]["decision"], "approved")
        self.assertIs(actual["production_handoff_allowed"], False)

    def rewrite_artifact(self, index_path, artifact, change):
        data = json.loads(artifact.read_bytes())
        change(data)
        artifact.write_bytes(json_bytes(data))
        index = json.loads(index_path.read_bytes())
        index["sha256"][artifact.name] = sha256(artifact.read_bytes()).hexdigest()
        index_path.write_bytes(json_bytes(index))

    def test_research_import_keeps_sources_edit_and_unverified_claims(self):
        path, proposal_id, export, decision = self.imported_research()
        imported = validate_research(self.workspace, path.parent.name)
        seed = validate_research(self.workspace, self.seed)
        self.assertEqual(imported.brief["schema_version"], 3)
        self.assertEqual(imported.sources, seed.sources)
        self.assertEqual(imported.source_texts, seed.source_texts)
        self.assertEqual(imported.claims[0]["notes"][-1], "Clarified demo scope.")
        self.assertEqual(imported.claims[0]["verification_status"], "unverified")
        self.assertEqual(imported.approval_statuses, {"access-model": "pending"})
        self.assertEqual(imported.approved_for_production, ())
        self.assert_provenance(imported.brief, proposal_id, export, decision)
        self.assertEqual(imported.brief["ai_provenance"]["dependencies"]["research"]["schema_version"], 2)
        self.assertFalse((self.workspace / "review" / path.parent.name / "approvals").exists())
        self.assertFalse((self.workspace / "output" / "pipeline").exists())

    def test_script_import_keeps_ai_authorship_and_independent_review_gate(self):
        run_id, index, proposal_id, export, decision = self.imported_script()
        package = validate_script(self.workspace, index.parent.name)
        self.assertEqual(package["schema_version"], 2)
        self.assertEqual(package["manifest"]["schema_version"], 1)
        self.assertEqual(package["authorship"], "simulated_ai")
        self.assertTrue(package["manifest"]["title"].endswith(" (demo)"))
        self.assertEqual(package["review_status"], "pending_manual_review")
        self.assertEqual(package["handoff_status"], HANDOFF_STATUS)
        self.assertEqual(package["research_provenance"]["run_id"], run_id)
        self.assertEqual(package["claim_references"][0]["claim_id"], "access-model")
        self.assert_provenance(package, proposal_id, export, decision)
        self.assertEqual(package["ai_provenance"]["dependencies"]["research"]["schema_version"], 3)
        self.assertFalse((self.workspace / "output" / "pipeline").exists())

    def test_proposal_acceptance_does_not_authorize_research_claim_use(self):
        path, *_ = self.imported_research()
        raw = json.dumps(draft_fixture(Purpose.SCRIPT_PROPOSAL, self.language))
        with self.assertRaises(ProposalError) as error:
            submit(self.workspace, path.parent.name, Purpose.SCRIPT_PROPOSAL, self.language, raw)
        self.assertIs(error.exception.code, Code.REFERENCE)

    def test_revoked_research_blocks_import_approval_and_dependent_script(self):
        path, proposal_id, export, decision = self.imported_research()
        _research_decision(self.workspace, path.parent.name, "access-model", "approved")
        script_id, script_path, _ = self.prepare(Purpose.SCRIPT_PROPOSAL, path.parent.name)
        _decision(self.workspace, proposal_id, decision, "revoke")
        with self.assertRaisesRegex(ResearchError, "IMPORT_BLOCKED"):
            research.import_reviewed(self.workspace, proposal_id, export)
        with self.assertRaisesRegex(ResearchError, "IMPORT_BLOCKED"):
            validate_research(self.workspace, path.parent.name)
        with self.assertRaisesRegex(ResearchError, "STALE"):
            script.import_reviewed(self.workspace, script_id, script_path)
        self.assertTrue(path.is_file())

    def test_edited_and_rejected_revision_withdraws_approval(self):
        path, proposal_id, export, approved = self.imported_research()
        content = approved["review"]["revision"]["content"]
        content["claims"][0]["notes"].append("Updated demonstration.")
        pending = review.revise(
            self.workspace, proposal_id, content, expected_state_sha256=approved["state_sha256"], operator=OPERATOR,
        )
        with self.assertRaisesRegex(ResearchError, "IMPORT_BLOCKED"):
            research.import_reviewed(self.workspace, proposal_id, export)
        rejected = _decision(self.workspace, proposal_id, pending, "reject")
        with self.assertRaisesRegex(ResearchError, "IMPORT_BLOCKED"):
            research.import_reviewed(self.workspace, proposal_id, export)
        revised = review.revise(
            self.workspace, proposal_id, {**content, "claims": [
                {**content["claims"][0], "notes": content["claims"][0]["notes"][:-1]},
            ]}, expected_state_sha256=rejected["state_sha256"], operator=OPERATOR,
        )
        _decision(self.workspace, proposal_id, revised, "approve")
        with self.assertRaisesRegex(ResearchError, "INVALID_IMPORT"):
            research.import_reviewed(self.workspace, proposal_id, export)
        with self.assertRaisesRegex(ResearchError, "ai_provenance"):
            validate_research(self.workspace, path.parent.name)

    def test_script_dependency_change_blocks_import_and_existing_package(self):
        run_id, path, proposal_id, export, _ = self.imported_script()
        _research_decision(self.workspace, run_id, "access-model", "rejected")
        with self.assertRaisesRegex(ResearchError, "STALE"):
            script.import_reviewed(self.workspace, proposal_id, export)
        with self.assertRaisesRegex(ResearchError, "STALE"):
            validate_script(self.workspace, path.parent.name)
        self.assertTrue(path.is_file())

    def test_exports_reject_wrong_proposal_kind_ids_digests_and_versions(self):
        proposal_id, export, _ = self.prepare(Purpose.RESEARCH_PROPOSAL, self.seed)
        other_id, _, _ = self.prepare(Purpose.RESEARCH_PROPOSAL, self.seed)
        with self.assertRaisesRegex(ResearchError, "INVALID_IMPORT"):
            research.import_reviewed(self.workspace, other_id, export)
        with self.assertRaisesRegex(ResearchError, "INVALID_IMPORT"):
            script.import_reviewed(self.workspace, proposal_id, export)
        for operation in (research.import_reviewed, script.import_reviewed, review.validate_import):
            with self.subTest(operation=operation.__module__), self.assertRaisesRegex(ResearchError, "INVALID_IMPORT"):
                operation(self.workspace, proposal_id, None)
        for key, value in (("schema_version", 2), ("state_sha256", "0" * 64)):
            with self.subTest(key=key):
                forged = {**json.loads(export.read_bytes()), key: value}
                path = export.with_name("forged.json")
                path.write_bytes(json_bytes(forged))
                with self.assertRaisesRegex(ResearchError, "INVALID_IMPORT"):
                    research.import_reviewed(self.workspace, proposal_id, path)
        self.assertEqual(len(list((self.workspace / "input" / "research").iterdir())), 1)

    def test_resealed_research_rejects_source_metadata_and_provenance_forgery(self):
        path, *_ = self.imported_research()
        output = self.workspace / "output" / path.parent.name
        sources = output / "sources.json"
        package = output / "research-package.json"
        for artifact, change, error in (
            (sources, lambda d: d["sources"][0].update(title="Forged"), "reviewed research manifest"),
            (package, lambda d: d["ai_provenance"]["revision"].update(revision_id="0" * 32), "ai_provenance"),
            (package, lambda d: d["ai_provenance"].update(schema_version=2), "unsupported schema version"),
            (package, lambda d: d.update(production_handoff_allowed=True), "package"),
        ):
            original, index = artifact.read_bytes(), path.read_bytes()
            with self.subTest(error=error), self.assertRaisesRegex(ResearchError, error):
                self.rewrite_artifact(path, artifact, change)
                validate_research(self.workspace, path.parent.name)
            artifact.write_bytes(original)
            path.write_bytes(index)

    def test_resealed_script_cannot_relabel_authorship_or_change_content(self):
        _, path, *_ = self.imported_script()
        package = path.with_name("script-package.json")
        for change, error in (
            (lambda d: d.update(authorship="manual"), "script-package"),
            (lambda d: d["manifest"].update(title="Forged"), "reviewed script manifest"),
            (lambda d: d["ai_provenance"].update(llm_request_sha256="0" * 64), "ai_provenance"),
        ):
            original, index = package.read_bytes(), path.read_bytes()
            with self.subTest(error=error), self.assertRaisesRegex(ResearchError, error):
                self.rewrite_artifact(path, package, change)
                validate_script(self.workspace, path.parent.name)
            package.write_bytes(original)
            path.write_bytes(index)

    def test_old_output_versions_remain_valid_and_unknown_versions_fail(self):
        seed = validate_research(self.workspace, self.seed)
        self.assertEqual(seed.brief["schema_version"], 2)
        self.assertNotIn("ai_provenance", seed.brief)
        _research_decision(self.workspace, self.seed, "access-model", "approved")
        content = draft_fixture(Purpose.SCRIPT_PROPOSAL, self.language)["content"]
        manifest = {
            **content, "purpose": "demonstration", "language": self.language, "schema_version": 1,
            "research": {"run_id": self.seed, "bundle_sha256": seed.bundle_sha256},
        }
        (self.workspace / "input" / "manual.json").write_bytes(json_bytes(manifest))
        manual = script.produce(self.workspace, "manual.json")
        package = validate_script(self.workspace, manual.parent.name)
        self.assertEqual((package["schema_version"], package["authorship"]), (1, "manual"))
        self.assertNotIn("ai_provenance", package)
        seed_index = self.workspace / "input" / "research" / self.seed / "research-index.json"
        for index, validate in ((manual, validate_script), (seed_index, validate_research)):
            original = json.loads(index.read_bytes())
            for version in (True, 99):
                with self.subTest(index=index.name, version=version), self.assertRaisesRegex(
                    ResearchError, "schema_version",
                ):
                    index.write_bytes(json_bytes({**original, "schema_version": version}))
                    validate(self.workspace, index.parent.name)

    def test_script_rechecks_approval_after_staging_and_keeps_previous_run(self):
        _, path, proposal_id, export, approved = self.imported_script()
        validate_directory = script.validate_directory

        def revoke_after_staging(*args, **kwargs):
            validate_directory(*args, **kwargs)
            _decision(self.workspace, proposal_id, approved, "revoke")

        with patch.object(script, "validate_directory", side_effect=revoke_after_staging):
            with self.assertRaisesRegex(ResearchError, "IMPORT_BLOCKED"):
                script.import_reviewed(self.workspace, proposal_id, export)
        self.assertEqual(list(path.parent.parent.iterdir()), [path.parent])

    def test_script_import_reports_output_filesystem_errors_and_can_retry(self):
        _, prior, proposal_id, export, approved = self.imported_script()
        original = prior.read_bytes()
        for error in (OSError("disk fault"), PermissionError("output access denied")):
            with self.subTest(error=type(error).__name__):
                with patch.object(script, "publish_directory", side_effect=error):
                    with self.assertRaisesRegex(ResearchError, "^script_package:"):
                        script.import_reviewed(self.workspace, proposal_id, export)
                self.assertEqual(list(prior.parent.parent.iterdir()), [prior.parent])
                self.assertEqual(review.status(self.workspace, proposal_id), approved)
                self.assertEqual(prior.read_bytes(), original)
        retry = script.import_reviewed(self.workspace, proposal_id, export)
        self.assertNotEqual(retry, prior)
        for path in (prior, retry):
            self.assertEqual(validate_script(self.workspace, path.parent.name)["authorship"], "simulated_ai")
        self.assertEqual(prior.read_bytes(), original)

    def test_review_registry_failures_remain_distinct_and_roll_back(self):
        _, prior, proposal_id, export, approved = self.imported_script()
        original = prior.read_bytes()
        history = review.history(self.workspace, proposal_id)
        content = {**approved["review"]["revision"]["content"], "title": "Synthetic revised scenario"}
        connect = sqlite3.connect

        class FailingCommit(sqlite3.Connection):
            def execute(self, sql, parameters=(), /):
                if sql == "COMMIT":
                    error = sqlite3.OperationalError("synthetic commit failure")
                    error.sqlite_errorcode = sqlite3.SQLITE_IOERR
                    raise error
                return super().execute(sql, parameters)

        def fail_registry_commit(database, **options):
            if f"/{proposal_id}/" in str(database):
                options["factory"] = FailingCommit
            return connect(database, **options)

        with patch.object(review_storage, "_check_file", side_effect=PermissionError("registry access denied")):
            with self.assertRaisesRegex(ReviewUnavailable, "review registry is unavailable"):
                script.import_reviewed(self.workspace, proposal_id, export)
        revision_token = approved["state_sha256"]
        with patch.object(review_storage.sqlite3, "connect", side_effect=fail_registry_commit):
            with self.assertRaisesRegex(ReviewUnavailable, "review registry is unavailable"):
                script.import_reviewed(self.workspace, proposal_id, export)
            with self.assertRaisesRegex(ReviewUnavailable, "review registry is unavailable"):
                review.revise(
                    self.workspace, proposal_id, content, expected_state_sha256=revision_token, operator=OPERATOR,
                )
        self.assertEqual(review.history(self.workspace, proposal_id), history)
        self.assertEqual(list(prior.parent.parent.iterdir()), [prior.parent])
        self.assertEqual(prior.read_bytes(), original)

        retry = script.import_reviewed(self.workspace, proposal_id, export)
        self.assertEqual(validate_script(self.workspace, retry.parent.name)["authorship"], "simulated_ai")
        revised = review.revise(
            self.workspace, proposal_id, content, expected_state_sha256=revision_token, operator=OPERATOR,
        )
        self.assertEqual(revised["review"]["revision"]["revision_number"], 3)
        self.assertEqual(prior.read_bytes(), original)

    def test_research_fault_leaves_prior_runs_and_no_index_for_new_run(self):
        previous, proposal_id, export, _ = self.imported_research()
        publish = research.publish_directory

        def fail_review(staged, destination):
            if staged.name == "review":
                destination.mkdir()
                (destination / "sentinel.txt").write_bytes(b"other writer")
            publish(staged, destination)

        with patch.object(research, "publish_directory", side_effect=fail_review):
            with self.assertRaisesRegex(ResearchError, "handoff"):
                research.import_reviewed(self.workspace, proposal_id, export)
        indexes = list((self.workspace / "input" / "research").glob("*/research-index.json"))
        self.assertEqual({entry.parent.name for entry in indexes}, {self.seed, previous.parent.name})
        sentinel, = self.workspace.glob("review/*/sentinel.txt")
        self.assertEqual(sentinel.read_bytes(), b"other writer")
        validate_research(self.workspace, previous.parent.name)

    def test_qa_and_subtitles_read_new_versions_and_recheck_revocation(self):
        run_id, index, proposal_id, _, approved = self.imported_script()
        script_id = index.parent.name
        manifest = validate_script(self.workspace, script_id)["manifest"]
        subtitle_input = {
            **manifest, "project_id": "nas-san-demo", "provenance": {"script_run_id": script_id},
        }
        self.assertEqual(script_reference(self.workspace, subtitle_input)["handoff_status"], HANDOFF_STATUS)
        (self.workspace / "input" / "qa.json").write_bytes(json_bytes({
            "schema_version": 1, "project_id": "nas-san-demo", "language": self.language,
            "purpose": "demonstration", "scope": "partial", "required_components": ["research", "script"],
            "scenes": [scene["id"] for scene in manifest["scenes"]],
            "references": {"research": run_id, "script": script_id}, "criteria": {},
        }))
        qa_path = qa.produce(self.workspace, "qa.json")
        checked = qa.validate_package(self.workspace, qa_path.parent.name)
        self.assertEqual(checked["technical_status"], "PASS")
        self.assertIs(checked["production_handoff_allowed"], False)
        findings = json.loads(qa_path.with_name(qa.FINDINGS).read_bytes())["findings"]
        self.assertEqual({f["component"] for f in findings if f["code"] == "AI_PROVENANCE_CURRENT"},
                         {"research", "script"})
        build = qa.build

        def revoke_after_inspection(*args, **kwargs):
            result = build(*args, **kwargs)
            _decision(self.workspace, proposal_id, approved, "revoke")
            return result

        with patch.object(qa, "build", side_effect=revoke_after_inspection):
            with self.assertRaisesRegex(ResearchError, "AI provenance changed during QA"):
                qa.produce(self.workspace, "qa.json")
        self.assertEqual(list(qa_path.parent.parent.iterdir()), [qa_path.parent])
        with self.assertRaises(qa.StalePackage):
            qa.validate_package(self.workspace, qa_path.parent.name)
        with self.assertRaisesRegex(ResearchError, "IMPORT_BLOCKED"):
            script_reference(self.workspace, subtitle_input)

    def test_explicit_pipeline_demo_import_preserves_both_gates_and_refreshes_provenance(self):
        index, proposal_id, _, approved = self.imported_research()
        imported_id = index.parent.name
        manifest_name = pipeline_demo.prepare(self.workspace, "en")
        path = self.workspace / "input" / manifest_name
        manifest = json.loads(path.read_bytes())
        manifest["inputs"]["research"] = {"import_run_id": imported_id}
        path.write_bytes(json_bytes(manifest))
        run_id = pipeline.create(self.workspace, manifest_name)["run_id"]
        waiting = pipeline.operate(self.workspace, run_id, "run")
        self.assertEqual(waiting["stages"]["research"]["result"]["schema_version"], 3)
        self.assertEqual(waiting["stages"]["research_review"]["status"], pipeline.WAITING)
        self.assertEqual(waiting["stages"]["script"]["status"], pipeline.BLOCKED)
        _research_decision(self.workspace, imported_id, "access-model", "approved")
        waiting = pipeline.operate(self.workspace, run_id, "resume")
        self.assertEqual(waiting["stages"]["script"]["status"], pipeline.COMPLETED)
        self.assertEqual(waiting["stages"]["script_review"]["status"], pipeline.WAITING)
        self.assertEqual(waiting["stages"]["graphics"]["status"], pipeline.BLOCKED)
        self.assertIsNone(waiting["script_decision"])
        self.assertIs(storage.summary(waiting)["production_handoff_allowed"], False)
        _decision(self.workspace, proposal_id, approved, "revoke")
        stale = pipeline.operate(self.workspace, run_id, "status")
        self.assertEqual(stale["stages"]["research"]["status"], pipeline.STALE)
        self.assertEqual(stale["stages"]["script"]["status"], pipeline.STALE)

    def test_subtitle_rechecks_script_revocation_after_staging(self):
        _, script_index, proposal_id, _, approved = self.imported_script()
        name, _ = self.subtitle_input(script_index.parent.name)
        prior = subtitles.produce(self.workspace, name)
        original = prior.read_bytes()
        validate_directory = subtitles.validate_directory

        def revoke_after_staging(*args, **kwargs):
            package = validate_directory(*args, **kwargs)
            _decision(self.workspace, proposal_id, approved, "revoke")
            return package

        with patch.object(subtitles, "validate_directory", side_effect=revoke_after_staging):
            with self.assertRaisesRegex(ResearchError, "IMPORT_BLOCKED"):
                subtitles.produce(self.workspace, name)
        self.assertEqual(list(prior.parent.parent.iterdir()), [prior.parent])
        self.assertEqual(prior.read_bytes(), original)

    def test_subtitle_only_qa_tracks_current_script_v1_and_v2_with_research_v3(self):
        run_id, imported_index, *_ = self.imported_script()
        bundle = validate_research(self.workspace, run_id)
        content = draft_fixture(Purpose.SCRIPT_PROPOSAL, self.language)["content"]
        manual_name = "manual-from-approved-research.json"
        (self.workspace / "input" / manual_name).write_bytes(json_bytes({
            **content, "schema_version": 1, "purpose": "demonstration", "language": self.language,
            "research": {"run_id": run_id, "bundle_sha256": bundle.bundle_sha256},
        }))
        manual_index = script.produce(self.workspace, manual_name)
        self.assertEqual(validate_script(self.workspace, manual_index.parent.name)["schema_version"], 1)

        for index in (manual_index, imported_index):
            with self.subTest(script_index=index.parent.name):
                name = self.subtitle_qa_input(index.parent.name)
                _, evidence = qa.build(self.workspace, name, run_id)
                self.assertEqual({identity for _, identity in evidence.provenance_checks}, {index.parent.name})
                path = qa.produce(self.workspace, name)
                result = qa.validate_package(self.workspace, path.parent.name)
                self.assertIn(result["technical_status"], ("PASS", "WARNING"))
                self.assertIs(result["production_handoff_allowed"], False)
                findings = json.loads(path.with_name(qa.FINDINGS).read_bytes())["findings"]
                self.assertIn("SUBTITLE_DEPENDENCIES_CURRENT", {f["code"] for f in findings})

    def test_subtitle_only_qa_rejects_revocation_after_inspection(self):
        _, script_index, proposal_id, _, approved = self.imported_script()
        name = self.subtitle_qa_input(script_index.parent.name)
        prior = qa.produce(self.workspace, name)
        original = prior.read_bytes()
        build = qa.build

        def revoke_after_inspection(*args, **kwargs):
            result = build(*args, **kwargs)
            _decision(self.workspace, proposal_id, approved, "revoke")
            return result

        with patch.object(qa, "build", side_effect=revoke_after_inspection):
            with self.assertRaisesRegex(ResearchError, "AI provenance changed during QA"):
                qa.produce(self.workspace, name)
        self.assertEqual(list(prior.parent.parent.iterdir()), [prior.parent])
        self.assertEqual(prior.read_bytes(), original)
        diagnostic = qa.produce(self.workspace, name)
        self.assertEqual(json.loads(diagnostic.read_bytes())["technical_status"], "FAIL")

    def test_subtitle_only_qa_distinguishes_unavailable_registry_from_stale(self):
        _, script_index, proposal_id, _, _ = self.imported_script()
        name = self.subtitle_qa_input(script_index.parent.name)
        _, evidence = qa.build(self.workspace, name, script_index.parent.name)
        connect = sqlite3.connect

        def busy_script_registry(database, *args, **kwargs):
            if f"/{proposal_id}/" in str(database):
                error = sqlite3.OperationalError("database is locked")
                error.sqlite_errorcode = sqlite3.SQLITE_BUSY
                raise error
            return connect(database, *args, **kwargs)

        with patch.object(review_storage.sqlite3, "connect", side_effect=busy_script_registry):
            with self.assertRaisesRegex(DependencyUnavailable, "could not be checked during QA"):
                evidence.verify()
            diagnostic = qa.produce(self.workspace, name)
            self.assertEqual(json.loads(diagnostic.read_bytes())["technical_status"], "NOT_CHECKED")
            findings = json.loads(diagnostic.with_name(qa.FINDINGS).read_bytes())["findings"]
            blocking = [f for f in findings if f["component"] == "subtitles" and f["required"]]
            self.assertIn("COMPONENT_CHECK_UNAVAILABLE", {f["code"] for f in blocking})
            self.assertNotIn("FAIL", {f["status"] for f in blocking})
        self.assertEqual(review.status(self.workspace, proposal_id)["review"]["status"], "approved")
        self.assertEqual(validate_script(self.workspace, script_index.parent.name)["authorship"], "simulated_ai")

    def test_pipeline_revalidates_research_after_subtitles_before_media(self):
        research_index, proposal_id, _, approved = self.imported_research()
        research_run = research_index.parent.name
        _research_decision(self.workspace, research_run, "access-model", "approved")
        name = pipeline_demo.prepare(self.workspace, "en")
        path = self.workspace / "input" / name
        manifest = json.loads(path.read_bytes())
        manifest["inputs"]["research"] = {"import_run_id": research_run}
        path.write_bytes(json_bytes(manifest))
        run_id = pipeline.create(self.workspace, name)["run_id"]
        fixture = NoiseFixture()
        waiting = pipeline.operate(self.workspace, run_id, "run", fixture=fixture)
        self.assertEqual(waiting["stages"]["script_review"]["status"], pipeline.WAITING)
        pipeline_demo.fixture_script_decision(self.workspace, waiting)
        save = storage.save
        execute = Adapter.execute
        calls = []
        revoked = False

        def revoke_after_subtitles(directory, state):
            nonlocal revoked
            save(directory, state)
            if not revoked and state["stages"]["subtitles"]["status"] == pipeline.COMPLETED:
                _decision(self.workspace, proposal_id, approved, "revoke")
                revoked = True

        def record_execution(adapter, stage, config):
            calls.append(stage)
            return execute(adapter, stage, config)

        with (
            patch.object(storage, "save", revoke_after_subtitles),
            patch.object(Adapter, "execute", record_execution),
        ):
            blocked = pipeline.operate(self.workspace, run_id, "resume", fixture=fixture)
            self.assertTrue(revoked)
            self.assertNotIn("media", calls)
            stages = blocked["stages"]
            for stage in ("research", "research_review", "script", "script_review",
                          "graphics", "audio", "assembly", "subtitles"):
                self.assertEqual(stages[stage]["status"], pipeline.STALE, stage)
            for stage in ("media", "qa", "final_review"):
                self.assertEqual(stages[stage]["status"], pipeline.BLOCKED, stage)
            self.assertIsNone(stages["media"].get("result"))
            self.assertFalse(storage.summary(blocked)["ready_for_manual_review"])
            self.assertFalse(storage.summary(blocked)["production_handoff_allowed"])
            for stage in ("research", "script", "subtitles"):
                self.assertTrue((self.workspace / stages[stage]["result"]["entrypoint"]).is_file())
            calls.clear()
            self.assertEqual(pipeline.operate(self.workspace, run_id, "resume", fixture=fixture), blocked)
            self.assertFalse(calls)
            retry = pipeline.operate(self.workspace, run_id, "resume", retry=True, fixture=fixture)
            self.assertFalse(calls)
            self.assertEqual(retry["stages"]["research"]["status"], pipeline.FAILED)
            self.assertNotEqual(retry["stages"]["research"]["attempt"], stages["research"]["attempt"])
            self.assertTrue(research_index.is_file())

    def test_media_rechecks_research_approval_after_running_is_committed(self):
        research_index, *_ = self.imported_research()
        research_run = research_index.parent.name
        _research_decision(self.workspace, research_run, "access-model", "approved")
        name = pipeline_demo.prepare(self.workspace, "en")
        path = self.workspace / "input" / name
        manifest = json.loads(path.read_bytes())
        manifest["inputs"]["research"] = {"import_run_id": research_run}
        path.write_bytes(json_bytes(manifest))
        run_id = pipeline.create(self.workspace, name)["run_id"]
        fixture = NoiseFixture()
        waiting = pipeline.operate(self.workspace, run_id, "run", fixture=fixture)
        pipeline_demo.fixture_script_decision(self.workspace, waiting)
        save = storage.save
        execute = Adapter.execute
        calls = []
        prior_indexes = {}

        def reject_after_media_running(directory, state):
            save(directory, state)
            if not prior_indexes and state["stages"]["media"]["status"] == pipeline.RUNNING:
                stages = storage.load(directory)["stages"]
                self.assertEqual(stages["media"]["status"], pipeline.RUNNING)
                self.assertEqual(stages["subtitles"]["status"], pipeline.COMPLETED)
                for stage in ("research", "script", "subtitles"):
                    index = self.workspace / stages[stage]["result"]["entrypoint"]
                    prior_indexes[index] = index.read_bytes()
                _research_decision(self.workspace, research_run, "access-model", "rejected")

        def record_execution(adapter, stage, config):
            calls.append(stage)
            return execute(adapter, stage, config)

        with (
            patch.object(storage, "save", reject_after_media_running),
            patch.object(Adapter, "execute", record_execution),
        ):
            blocked = pipeline.operate(self.workspace, run_id, "resume", fixture=fixture)
            self.assertTrue(prior_indexes)
            self.assertNotIn("media", calls)
            stages = storage.load(storage.directory(self.workspace, run_id))["stages"]
            self.assertEqual(stages, blocked["stages"])
            self.assertEqual(stages["research"]["status"], pipeline.COMPLETED)
            for stage in ("research_review", "script", "script_review", "graphics", "audio", "assembly", "subtitles"):
                self.assertEqual(stages[stage]["status"], pipeline.STALE, stage)
            for stage in ("media", "qa", "final_review"):
                self.assertEqual(stages[stage]["status"], pipeline.BLOCKED, stage)
            self.assertFalse(storage.summary(blocked)["ready_for_manual_review"])
            self.assertFalse(storage.summary(blocked)["production_handoff_allowed"])
            self.assertEqual({path: path.read_bytes() for path in prior_indexes}, prior_indexes)

            calls.clear()
            waiting_again = pipeline.operate(self.workspace, run_id, "resume", fixture=fixture)
            self.assertEqual(waiting_again["stages"]["research_review"]["status"], pipeline.WAITING)
            self.assertEqual(waiting_again["stages"]["script"]["status"], pipeline.STALE)
            self.assertFalse(calls)
            _research_decision(self.workspace, research_run, "access-model", "approved")
            paused = pipeline.operate(self.workspace, run_id, "resume", fixture=fixture)
            self.assertFalse(calls)
            self.assertEqual(paused["stages"]["script"]["status"], pipeline.STALE)
            retried = pipeline.operate(self.workspace, run_id, "resume", retry=True, fixture=fixture)
            self.assertEqual(calls, ["script"])
            self.assertEqual(retried["stages"]["script_review"]["status"], pipeline.WAITING)
            self.assertEqual({path: path.read_bytes() for path in prior_indexes}, prior_indexes)

    def test_running_imported_research_rechecks_provenance_before_adapter_execution(self):
        index, proposal_id, _, approved = self.imported_research()
        original = index.read_bytes()
        name = pipeline_demo.prepare(self.workspace, "en")
        path = self.workspace / "input" / name
        manifest = json.loads(path.read_bytes())
        manifest["inputs"]["research"] = {"import_run_id": index.parent.name}
        path.write_bytes(json_bytes(manifest))
        run_id = pipeline.create(self.workspace, name)["run_id"]
        save = storage.save

        def revoke_after_research_running(directory, state):
            save(directory, state)
            if state["stages"]["research"]["status"] == pipeline.RUNNING:
                self.assertEqual(storage.load(directory)["stages"]["research"]["status"], pipeline.RUNNING)
                _decision(self.workspace, proposal_id, approved, "revoke")

        with (
            patch.object(storage, "save", revoke_after_research_running),
            patch.object(Adapter, "execute", autospec=True) as execute,
        ):
            blocked = pipeline.operate(self.workspace, run_id, "run")
            execute.assert_not_called()
        self.assertEqual(blocked["stages"]["research"]["status"], pipeline.FAILED)
        self.assertEqual(blocked["stages"]["research_review"]["status"], pipeline.BLOCKED)
        self.assertFalse(storage.summary(blocked)["ready_for_manual_review"])
        self.assertEqual(index.read_bytes(), original)

    def test_public_cli_imports_both_kinds(self):
        proposal_id, export, _ = self.prepare(Purpose.RESEARCH_PROPOSAL, self.seed)
        with redirect_stdout(StringIO()) as result:
            self.assertEqual(research.main([
                "--workspace", str(self.workspace), "--import-reviewed", proposal_id, str(export),
            ]), 0)
        research_index = Path(result.getvalue().strip())
        run_id = research_index.parent.name
        _research_decision(self.workspace, run_id, "access-model", "approved")
        proposal_id, export, _ = self.prepare(Purpose.SCRIPT_PROPOSAL, run_id)
        with redirect_stdout(StringIO()) as result:
            self.assertEqual(script.main([
                "--workspace", str(self.workspace), "import-reviewed", proposal_id, str(export),
            ]), 0)
        self.assertTrue(Path(result.getvalue().strip()).is_file())
