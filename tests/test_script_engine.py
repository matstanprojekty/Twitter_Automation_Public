import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import UUID

from src.research import demo as research_demo
from src.research.approval import record_approval
from src.research.engine import produce as produce_research
from src.research.package import validate_package as validate_research
from src.research.validation import ResearchError
from src.script import demo, engine
from src.script.manifest import MAX_MANIFEST_BYTES, validate_manifest
from src.script.package import HANDOFF_STATUS, INDEX, PACKAGE, REPORT, REVIEW, REVIEW_STATUS, validate_package


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, document: dict) -> None:
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")


class ScriptEngineTests(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(TemporaryDirectory())
        self.workspace = Path(temporary).resolve() / "workspace"
        self.input = self.workspace / "input"
        self.input.mkdir(parents=True)
        self.output = self.workspace / "output" / "script"

    def research(self, *, verdict="verified", evidence=True, discrepancies=()):
        research = read_json(research_demo.TEMPLATE / "nas-san.json")
        quote = "Test bench A recorded 12 samples."
        source = research["sources"][0]
        source.update(
            source_id="lab",
            title="Synthetic bench log",
            language="en-US",
            provenance={"kind": "user_supplied", "description": "Synthetic data for production-path testing"},
            local_path="bench.txt",
            sha256=sha256(quote.encode()).hexdigest(),
        )
        (self.input / "bench.txt").write_bytes(quote.encode())
        claim = {
            "claim_id": "sample-count", "question_id": "bench", "text": quote, "source_ids": ["lab"],
            "evidence": [{"source_id": "lab", "start": 0, "end": len(quote), "quote": quote}] if evidence else [],
            "assessment": {
                "reviewer": "Test fixture", "date": "2026-01-01", "rationale": "Synthetic verdict", "verdict": verdict,
            } if verdict else None,
            "notes": [], "discrepancies": list(discrepancies),
        }
        research.update(
            project_id="bench", topic="Bench data", educational_goal="Read a test log",
            scope={"include": ["Sample count"], "exclude": []},
            research_questions=[{"question_id": "bench", "text": "How many samples were recorded?"}],
            sources=[source], claims=[claim],
        )
        save_json(self.input / "bench.json", research)
        index = produce_research(self.workspace, "bench.json")
        return validate_research(self.workspace, index.parent.name)

    def approve(self, research, claim_id="sample-count", decision="approved", rationale="Synthetic review"):
        return record_approval(
            self.workspace, research.brief["run_id"], claim_id,
            bundle_sha256=research.bundle_sha256, purpose=research.brief["purpose"], reviewer="Test fixture",
            decision=decision, decision_date="2026-01-01", rationale=rationale,
        )

    def manifest(self, research, language="en-GB"):
        return {
            "schema_version": 1, "purpose": "production",
            "research": {"run_id": research.brief["run_id"], "bundle_sha256": research.bundle_sha256},
            "title": "Reading a bench log", "audience": "Trainees", "educational_goals": ["Read a sample count"],
            "difficulty": "beginner", "language": language, "target_format": "educational_video",
            "estimated_duration_seconds": 10, "style_requirements": ["Use simple words"],
            "scenes": [{
                "id": "count", "order": 1, "title": "Sample count", "kind": "factual",
                "narration": "Bench A recorded twelve samples.", "claim_ids": ["sample-count"],
                "visual_instructions": ["Show the number of samples"], "estimated_narration_seconds": 5,
                "language": language,
            }],
        }

    def produce(self, manifest: dict) -> Path:
        save_json(self.input / "script.json", manifest)
        return engine.produce(self.workspace, "script.json")

    def validate(self, path: Path) -> dict:
        return validate_package(self.workspace, path.parent.name)

    def test_bilingual_demo_requires_explicit_demo_approvals(self):
        research_index = research_demo.run_demo(self.workspace)
        research = validate_research(self.workspace, research_index.parent.name)
        with self.assertRaisesRegex(ResearchError, "Research Approval"):
            demo.run_demo(self.workspace, research.brief["run_id"])
        self.assertFalse(self.output.exists())
        for claim in research.claims:
            self.approve(research, claim["claim_id"])
        pl, en = demo.run_demo(self.workspace, research.brief["run_id"])
        pl_package, en_package = self.validate(pl), self.validate(en)
        for index, package, language in ((pl, pl_package, "pl-PL"), (en, en_package, "en-US")):
            summary = read_json(index)
            self.assertEqual(summary["scene_ids"], ["intro", "nas", "san", "differences", "use-cases", "summary"])
            self.assertEqual(summary["purpose"], "demonstration")
            self.assertEqual(summary["language"], language)
            self.assertEqual(package["review_status"], REVIEW_STATUS)
            self.assertEqual(package["handoff_status"], HANDOFF_STATUS)
            self.assertEqual(len(package["claim_references"]), 6)
            self.assertEqual(len(package["source_references"]), 2)
        self.assertEqual(pl_package["claim_references"], en_package["claim_references"])
        self.assertNotEqual(pl_package["manifest"]["scenes"][0]["narration"],
                            en_package["manifest"]["scenes"][0]["narration"])

    def test_valid_production_reuses_research_contract_and_stays_pending(self):
        research = self.research()
        self.approve(research)
        index = self.produce(self.manifest(research))
        package = self.validate(index)
        self.assertEqual(package["authorship"], "manual")
        self.assertEqual(package["research_provenance"]["bundle_sha256"], research.bundle_sha256)
        self.assertEqual(package["research_provenance"]["schema_version"], 2)
        self.assertEqual(package["manifest"]["scenes"][0]["language"], "en-GB")
        self.assertEqual(package["claim_references"][0]["approval_schema_version"], 1)
        self.assertEqual(package["source_references"][0]["sha256"], research.sources[0]["sha256"])
        self.assertEqual(read_json(index.parent / REVIEW)["status"], REVIEW_STATUS)
        self.assertEqual(read_json(index)["handoff_status"], HANDOFF_STATUS)

    def test_demo_cli_reports_completed_polish_package_when_english_fails(self):
        research_index = research_demo.run_demo(self.workspace)
        research_id = research_index.parent.name
        research = validate_research(self.workspace, research_id)
        for claim in research.claims:
            self.approve(research, claim["claim_id"])
        real_produce = demo.produce

        def fail_english(workspace, name):
            if name.endswith("/nas-san-en.json"):
                raise ResearchError("testowa awaria zapisu")
            return real_produce(workspace, name)

        stdout, stderr = StringIO(), StringIO()
        with patch.object(demo, "produce", side_effect=fail_english) as produce:
            with redirect_stdout(stdout), redirect_stderr(stderr):
                result = demo.main([research_id, "--workspace", str(self.workspace)])
        self.assertEqual(result, 1)
        self.assertEqual(
            [Path(call.args[1]).name for call in produce.call_args_list],
            ["nas-san-pl.json", "nas-san-en.json"],
        )
        self.assertEqual(stderr.getvalue().strip(), "demo (en-US): testowa awaria zapisu")
        paths = stdout.getvalue().splitlines()
        self.assertEqual(len(paths), 1)
        index = Path(paths[0])
        self.assertEqual(index, self.output / index.parent.name / INDEX)
        self.assertEqual(list(self.output.iterdir()), [index.parent])
        self.assertEqual(self.validate(index)["manifest"]["language"], "pl-PL")

    def test_absent_and_rejected_approval(self):
        research = self.research()
        for status in ("pending", "rejected"):
            if status == "rejected":
                self.approve(research, decision="rejected")
            with self.subTest(status=status), self.assertRaisesRegex(ResearchError, "Research Approval"):
                self.produce(self.manifest(research))
        self.assertFalse(self.output.exists())

    def test_revocation_removal_and_changed_decision_invalidate_output(self):
        research = self.research()
        approval_path = self.approve(research)
        index = self.produce(self.manifest(research))
        self.approve(research, rationale="Replacement approval")
        with self.assertRaisesRegex(ResearchError, "niespójny"):
            self.validate(index)
        self.approve(research, decision="rejected")
        with self.assertRaisesRegex(ResearchError, "Research Approval"):
            self.validate(index)
        approval_path.unlink()
        with self.assertRaisesRegex(ResearchError, "Research Approval"):
            self.validate(index)
        self.assertTrue(index.is_file())

    def test_refuted_missing_evidence_and_unresolved_discrepancies(self):
        cases = ({"verdict": "refuted"}, {"evidence": False, "verdict": None}, {"discrepancies": ["Open question"]})
        for case in cases:
            with self.subTest(case=case):
                research = self.research(**case)
                with self.assertRaises(ResearchError):
                    self.approve(research)
                with self.assertRaisesRegex(ResearchError, "Research Approval"):
                    self.produce(self.manifest(research))

    def test_changed_research_files_block_creation_and_validation(self):
        research = self.research()
        self.approve(research)
        manifest = self.manifest(research)
        index = self.produce(manifest)
        base = self.workspace / "output" / research.brief["run_id"]
        for file in ("claims.json", research.sources[0]["snapshot"]):
            with self.subTest(file=file):
                path = base / file
                original = path.read_bytes()
                path.write_bytes(original + b" ")
                with self.assertRaisesRegex(ResearchError, "suma"):
                    self.produce(manifest)
                with self.assertRaisesRegex(ResearchError, "suma"):
                    self.validate(index)
                path.write_bytes(original)

    def test_wrong_research_digest_and_unknown_claim(self):
        research = self.research()
        self.approve(research)
        manifest = self.manifest(research)
        manifest["scenes"][0]["claim_ids"] = ["unknown"]
        with self.assertRaisesRegex(ResearchError, "nieznane twierdzenie"):
            self.produce(manifest)
        manifest["research"]["bundle_sha256"] = "0" * 64
        with self.assertRaisesRegex(ResearchError, "bundle_sha256"):
            self.produce(manifest)

    def test_demo_cannot_enter_production_and_production_cannot_enter_demo(self):
        index = research_demo.run_demo(self.workspace)
        demonstration = validate_research(self.workspace, index.parent.name)
        manifest = read_json(demo.TEMPLATES / "nas-san-pl.json")
        manifest["research"] = self.manifest(demonstration)["research"]
        manifest["purpose"] = "production"
        with self.assertRaisesRegex(ResearchError, "przeznaczenie"):
            self.produce(manifest)
        manifest = self.manifest(self.research())
        manifest["purpose"] = "demonstration"
        with self.assertRaisesRegex(ResearchError, "przeznaczenie"):
            self.produce(manifest)

    def test_invalid_scene_shapes(self):
        manifest = self.manifest(self.research())
        scene = manifest["scenes"][0]
        for changes in (
            {"language": "en-US"}, {"order": True}, {"order": 2}, {"narration": ""},
            {"claim_ids": []}, {"kind": "organizational"}, {"visual_instructions": []},
            {"estimated_narration_seconds": -1}, {"subtitle_notes": None}, {"image": "input/board.png"},
        ):
            with self.subTest(changes=changes), self.assertRaisesRegex(ResearchError, "scenes"):
                validate_manifest({**manifest, "scenes": [{**scene, **changes}]})
        with self.assertRaisesRegex(ResearchError, "language"):
            validate_manifest({**manifest, "language": "en"})
        with self.assertRaisesRegex(ResearchError, "schema_version"):
            validate_manifest({**manifest, "schema_version": True})

    def test_case_insensitive_duplicate_ids(self):
        manifest = self.manifest(self.research())
        scene = manifest["scenes"][0]
        with self.assertRaisesRegex(ResearchError, "scenes.id"):
            validate_manifest({**manifest, "scenes": [scene, {**scene, "id": "COUNT", "order": 2}]})
        scene["claim_ids"].append("SAMPLE-COUNT")
        with self.assertRaisesRegex(ResearchError, "claim_ids"):
            validate_manifest(manifest)

    def test_estimated_material_duration_covers_all_narration(self):
        research = self.research()
        self.approve(research)
        manifest = self.manifest(research)
        first = manifest["scenes"][0]
        second = {**first, "id": "closing", "order": 2, "estimated_narration_seconds": 4}
        manifest["scenes"].append(second)

        for estimated_duration in (10, 9):
            with self.subTest(estimated_duration=estimated_duration):
                manifest["estimated_duration_seconds"] = estimated_duration
                index = self.produce(manifest)
                self.assertEqual(self.validate(index)["manifest"]["estimated_duration_seconds"], estimated_duration)
                self.assertEqual(read_json(index.parent / REPORT)["estimated_total_narration_seconds"], 9)

        manifest["estimated_duration_seconds"] = 8
        with self.assertRaisesRegex(ResearchError, "estimated_duration_seconds"):
            self.produce(manifest)
        manifest["estimated_duration_seconds"] = 1
        manifest["scenes"] = [{**first, "estimated_narration_seconds": 3600}]
        with self.assertRaisesRegex(ResearchError, "estimated_duration_seconds"):
            self.produce(manifest)
        self.assertEqual(len(list(self.output.iterdir())), 2)

    def test_unsafe_paths_large_deep_and_duplicate_json(self):
        for name in ("../script.json", "C:/script.json", "CON.json", "folder\\script.json"):
            with self.subTest(name=name), self.assertRaisesRegex(ResearchError, "ścieżka"):
                engine.produce(self.workspace, name)
        for data, error in (
            (" " * (MAX_MANIFEST_BYTES + 1), "limit bajtów"),
            ('{"schema_version":1,"schema_version":1}', "powtórzona"),
            ("[" * 9 + "]" * 9, "głębokość"),
        ):
            (self.input / "script.json").write_text(data, encoding="utf-8")
            with self.subTest(error=error), self.assertRaisesRegex(ResearchError, error):
                engine.produce(self.workspace, "script.json")

    def test_tampered_output_and_rehashed_invalid_review(self):
        research = self.research()
        self.approve(research)
        index = self.produce(self.manifest(research))
        package_path = index.parent / PACKAGE
        original = package_path.read_bytes()
        package_path.write_bytes(original + b" ")
        with self.assertRaisesRegex(ResearchError, INDEX):
            self.validate(index)
        package_path.write_bytes(original)
        review_path = index.parent / REVIEW
        save_json(review_path, {**read_json(review_path), "status": "approved"})
        index_data = read_json(index)
        index_data["sha256"][REVIEW] = sha256(review_path.read_bytes()).hexdigest()
        save_json(index, index_data)
        with self.assertRaisesRegex(ResearchError, REVIEW):
            self.validate(index)

    def test_write_and_publish_failures_preserve_other_packages(self):
        research = self.research()
        self.approve(research)
        manifest = self.manifest(research)
        index = self.produce(manifest)
        original = index.read_bytes()

        def fail_index(path, content):
            if path.name == INDEX:
                raise OSError("private path")
            real_write(path, content)

        real_write = engine.write_json
        with patch.object(engine, "write_json", side_effect=fail_index):
            with self.assertRaisesRegex(ResearchError, "bezpiecznie zapisać") as error:
                self.produce(manifest)
            self.assertNotIn("private path", str(error.exception))
        with patch.object(Path, "rename", side_effect=OSError):
            with self.assertRaisesRegex(ResearchError, "bezpiecznie zapisać"):
                self.produce(manifest)
        self.assertEqual(list(self.output.iterdir()), [index.parent])
        self.assertEqual(index.read_bytes(), original)
        self.validate(index)

    def test_corrupted_staged_artifacts_are_rejected_before_publication(self):
        research = self.research()
        self.approve(research)
        manifest = self.manifest(research)
        index = self.produce(manifest)
        original = {path.name: path.read_bytes() for path in index.parent.iterdir()}
        real_write = engine.write_json

        for artifact in (REPORT, PACKAGE, REVIEW, INDEX):
            def write_changed_artifact(path, content):
                if path.name == artifact:
                    content = deepcopy(content)
                    if artifact == PACKAGE:
                        content["manifest"]["title"] = "Valid title absent from the source manifest"
                    else:
                        content["unexpected"] = True
                real_write(path, content)

            with self.subTest(artifact=artifact), patch.object(engine, "write_json", side_effect=write_changed_artifact):
                with self.assertRaisesRegex(ResearchError, artifact.replace(".", r"\.")):
                    self.produce(manifest)
                self.assertEqual(list(self.output.iterdir()), [index.parent])

        def write_and_change_report_hash(path, content):
            real_write(path, content)
            if path.name == INDEX:
                report = path.with_name(REPORT)
                report.write_bytes(report.read_bytes() + b" ")

        with patch.object(engine, "write_json", side_effect=write_and_change_report_hash):
            with self.assertRaisesRegex(ResearchError, INDEX):
                self.produce(manifest)
        self.assertEqual(list(self.output.iterdir()), [index.parent])
        self.assertEqual({path.name: path.read_bytes() for path in index.parent.iterdir()}, original)
        self.validate(index)

    def test_collision_preserves_prior_package(self):
        research = self.research()
        self.approve(research)
        manifest = self.manifest(research)
        index = self.produce(manifest)
        original = index.read_bytes()
        changed = deepcopy(manifest)
        changed["title"] = "Revised title"
        with patch.object(engine, "uuid4", return_value=UUID(index.parent.name)):
            with self.assertRaisesRegex(ResearchError, "już istnieje"):
                self.produce(changed)
        self.assertEqual(index.read_bytes(), original)
        self.assertEqual(self.validate(index)["manifest"], manifest)

    def test_approval_change_during_write_prevents_commit_of_run(self):
        research = self.research()
        self.approve(research)
        real_write = engine.write_json

        def revoke_before_publish(path, content):
            real_write(path, content)
            if path.name == INDEX:
                self.approve(research, decision="rejected")

        with patch.object(engine, "write_json", side_effect=revoke_before_publish):
            with self.assertRaisesRegex(ResearchError, "Research Approval"):
                self.produce(self.manifest(research))
        self.assertEqual(list(self.output.iterdir()), [])
