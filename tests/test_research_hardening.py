import json
import shutil
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from hashlib import sha256
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from src.research import report
from src.research.approval import main as approval_main
from src.research.approval import record_approval
from src.research.demo import TEMPLATE, run_demo
from src.research.engine import produce
from src.research.package import validate_package
from src.research.validation import ResearchError


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def store(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


class ResearchHardeningTests(unittest.TestCase):
    def setUp(self):
        self.workspace = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.input = self.workspace / "input"
        shutil.copytree(TEMPLATE, self.input)
        self.manifest_path = self.input / "nas-san.json"
        self.manifest = read(self.manifest_path)
        self.claim_id = self.manifest["claims"][0]["claim_id"]

    def produce(self, *, production=False):
        if production:
            for source in self.manifest["sources"]:
                source["provenance"]["kind"] = "user_supplied"
        store(self.manifest_path, self.manifest)
        return produce(self.workspace, self.manifest_path.name)

    def validate(self, index):
        return validate_package(self.workspace, index.parent.name)

    def output(self, index):
        return self.workspace / "output" / index.parent.name

    def review(self, index):
        return self.workspace / "review" / index.parent.name / "review.json"

    def approve(self, index, **changes):
        data = {
            "bundle_sha256": sha256(index.read_bytes()).hexdigest(),
            "purpose": "production",
            "reviewer": "Operator testowy",
            "decision": "approved",
            "decision_date": "2026-12-22",
            "rationale": "Decyzja w teście lokalnym.",
        }
        return record_approval(self.workspace, index.parent.name, self.claim_id, **(data | changes))

    def update_registry_digest(self, index, artifact):
        value = read(index)
        value["sha256"][artifact.name] = sha256(artifact.read_bytes()).hexdigest()
        store(index, value)

    def set_verdict(self, verdict):
        self.manifest["claims"][0]["assessment"] = {
            "reviewer": "Recenzent testowy", "date": "2026-12-22",
            "rationale": "Ocena materiału testowego.", "verdict": verdict,
        }

    def test_refuted_claim_cannot_be_approved_for_either_purpose(self):
        self.set_verdict("refuted")
        for purpose in ("demonstration", "production"):
            with self.subTest(purpose=purpose):
                index = self.produce(production=purpose == "production")
                with self.assertRaisesRegex(ResearchError, "refuted.*nowego pakietu"):
                    self.approve(index, purpose=purpose)
                self.assertFalse((self.review(index).parent / "approvals").exists())
                self.approve(index, purpose=purpose, decision="rejected")
                self.assertEqual(self.validate(index).approval_statuses[self.claim_id], "rejected")

    def test_refuted_claim_without_a_decision_can_be_read(self):
        self.set_verdict("refuted")
        package = self.validate(self.produce(production=True))
        self.assertEqual(package.claims[0]["verification_status"], "refuted")
        self.assertEqual(package.approval_statuses[self.claim_id], "pending")
        self.assertEqual(package.approved_for_production, ())

    def test_manually_written_approval_for_refuted_claim_invalidates_package(self):
        self.set_verdict("refuted")
        index = self.produce(production=True)
        path = self.approve(index, decision="rejected")
        approval = read(path)
        approval["decision"] = "approved"
        store(path, approval)
        with self.assertRaisesRegex(ResearchError, "refuted"):
            self.validate(index)

    def test_production_selection_checks_refuted_verdict_independently(self):
        self.set_verdict("refuted")
        index = self.produce(production=True)
        path = self.approve(index, decision="rejected")
        package = self.validate(index)
        approval = read(path) | {"decision": "approved"}
        approvals = {self.claim_id: approval}
        inconsistent = replace(package, approvals=approvals)
        approval["decision"] = "rejected"
        approvals.clear()
        self.assertEqual(inconsistent.approvals[self.claim_id]["decision"], "approved")
        self.assertEqual(inconsistent.approved_for_production, ())

    def test_corrected_claim_requires_new_package_and_new_decision(self):
        self.set_verdict("refuted")
        original = self.produce(production=True)
        rejection = self.approve(original, decision="rejected")
        old_digest = read(rejection)["bundle_sha256"]

        self.manifest["claims"][0]["text"] += " Korekta."
        self.set_verdict("verified")
        corrected = self.produce(production=True)
        pending = self.validate(corrected)
        self.assertNotEqual(pending.bundle_sha256, old_digest)
        self.assertEqual(pending.approval_statuses[self.claim_id], "pending")
        with self.assertRaisesRegex(ResearchError, "approval.bundle_sha256"):
            self.approve(corrected, bundle_sha256=old_digest)
        self.approve(corrected)
        approved, = self.validate(corrected).approved_for_production
        self.assertEqual(approved["text"], self.manifest["claims"][0]["text"])
        self.assertEqual(self.validate(original).approval_statuses[self.claim_id], "rejected")

    def test_eligible_approvals_remain_valid_for_other_verdicts(self):
        for verdict in ("unverified", "verified", "inconclusive"):
            with self.subTest(verdict=verdict):
                if verdict != "unverified":
                    self.set_verdict(verdict)
                index = self.produce(production=True)
                decision = self.approve(index)
                self.assertEqual(read(decision)["schema_version"], 1)
                approved, = self.validate(index).approved_for_production
                self.assertEqual(approved["verification_status"], verdict)

    def test_validated_package_is_immutable_through_all_views(self):
        index = self.produce(production=True)
        self.approve(index)
        package = self.validate(index)
        approved = package.approved_for_production
        (claim,) = approved
        for container, key in (
            (claim, "text"),
            (claim["source_ids"], 0),
            (claim["evidence"], 0),
            (claim["evidence"][0], "quote"),
            (package.sources, 0),
            (package.claims, 0),
            (package.sources[0]["provenance"], "kind"),
            (package.brief["scope"]["include"], 0),
            (package.source_texts, package.sources[0]["source_id"]),
            (package.approvals, self.claim_id),
            (package.approvals[self.claim_id], "decision"),
            (package.approval_statuses, self.claim_id),
            (approved, 0),
        ):
            with self.subTest(container=type(container).__name__, key=key):
                with self.assertRaises(TypeError):
                    container[key] = "zmiana robocza"
        self.assertEqual(claim["text"], self.manifest["claims"][0]["text"])
        self.assertEqual(package.bundle_sha256, sha256(index.read_bytes()).hexdigest())

    def test_claim_working_copy_has_plain_json_and_no_approval_state(self):
        index = self.produce(production=True)
        self.approve(index)
        package = self.validate(index)
        (approved,) = package.approved_for_production
        working = package.claim_working_copy(self.claim_id)
        self.assertEqual(json.loads(json.dumps(working)), working)
        self.assertEqual(set(working), {
            "claim_id", "text", "question_id", "source_ids", "evidence", "notes", "discrepancies",
        })
        working["text"] = "Wersja robocza scenariusza."
        working["evidence"][0]["quote"] = "Robocza przeróbka cytatu."
        working["source_ids"].clear()
        self.assertEqual(approved["text"], self.manifest["claims"][0]["text"])
        self.assertEqual(approved["evidence"][0]["quote"], self.manifest["claims"][0]["evidence"][0]["quote"])
        self.assertTrue(approved["source_ids"])
        self.assertEqual(package.approval_statuses[self.claim_id], "approved")
        self.assertEqual(package.bundle_sha256, sha256(index.read_bytes()).hexdigest())

    def test_approval_cli_conflict_preserves_previous_record_and_reports_failure(self):
        index = self.produce(production=True)
        path = self.approve(index)
        original = path.read_bytes()
        stdout, stderr = StringIO(), StringIO()
        with patch("src.research.report.os.replace", side_effect=PermissionError) as commit:
            with redirect_stdout(stdout), redirect_stderr(stderr):
                result = approval_main([
                    index.parent.name, self.claim_id, "--workspace", str(self.workspace),
                    "--bundle-sha256", sha256(index.read_bytes()).hexdigest(), "--purpose", "production",
                    "--reviewer", "Operator testowy", "--decision", "rejected", "--rationale", "Sprawdzono.",
                ])
        self.assertEqual(result, 1)
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("Ponownie zwaliduj pakiet", stderr.getvalue())
        commit.assert_called_once()
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(list(path.parent.iterdir()), [path])
        self.assertEqual(self.validate(index).approval_statuses[self.claim_id], "approved")

    def test_failed_decision_does_not_retry_over_independent_replacement(self):
        index = self.produce(production=True)
        path = self.approve(index)
        competing = self.workspace / "competing-decision.json"
        store(competing, read(path) | {"decision": "rejected", "reviewer": "Drugi operator"})
        atomic_replace = report.os.replace

        def finish_competing_write(temporary, destination):
            self.assertEqual(destination, path)
            self.assertEqual(read(temporary)["decision"], "approved")
            self.assertEqual(read(destination)["decision"], "approved")
            atomic_replace(competing, path)
            raise PermissionError("Testowy konflikt zapisu")

        with patch("src.research.report.os.replace", side_effect=finish_competing_write) as commit:
            with self.assertRaisesRegex(ResearchError, "Ponownie zwaliduj pakiet"):
                self.approve(index)
        commit.assert_called_once()
        self.assertEqual(list(path.parent.iterdir()), [path])
        package = self.validate(index)
        self.assertEqual(package.approval_statuses[self.claim_id], "rejected")
        self.assertEqual(package.approvals[self.claim_id]["reviewer"], "Drugi operator")

    def test_manifest_verdict_does_not_approve_claim(self):
        self.manifest["claims"][0]["assessment"] = {
            "reviewer": "Autor deklaracji", "date": "2026-12-22", "rationale": "Ocena z manifestu.", "verdict": "verified",
        }
        index = self.produce(production=True)
        package = self.validate(index)
        self.assertEqual(package.claims[0]["verification_status"], "verified")
        self.assertEqual(set(package.approval_statuses.values()), {"pending"})
        self.assertEqual(package.approved_for_production, ())
        self.assertFalse((self.review(index).parent / "approvals").exists())

    def test_local_cli_records_production_approval_without_changing_review(self):
        index = self.produce(production=True)
        immutable = [index, self.review(index), *self.output(index).glob("*.json")]
        before = {path: path.read_bytes() for path in immutable}
        with patch("builtins.print"):
            result = approval_main([
                index.parent.name, self.claim_id, "--workspace", str(self.workspace),
                "--bundle-sha256", sha256(index.read_bytes()).hexdigest(), "--purpose", "production",
                "--reviewer", "Operator testowy", "--decision", "approved", "--rationale", "Sprawdzono.",
            ])
        self.assertEqual(result, 0)
        package = self.validate(index)
        self.assertEqual(package.approval_statuses[self.claim_id], "approved")
        self.assertEqual([claim["claim_id"] for claim in package.approved_for_production], [self.claim_id])
        self.assertEqual(before, {path: path.read_bytes() for path in immutable})
        self.assertEqual(read(self.review(index))["status"], "pending_manual_review")

    def test_operator_can_change_a_decision_to_rejected(self):
        index = self.produce(production=True)
        self.approve(index)
        self.approve(index, decision="rejected")
        package = self.validate(index)
        self.assertEqual(package.approval_statuses[self.claim_id], "rejected")
        self.assertEqual(package.approved_for_production, ())

    def test_demonstration_approval_never_enters_production(self):
        index = run_demo(self.workspace)
        with self.assertRaisesRegex(ResearchError, "approval.purpose"):
            self.approve(index)
        decision = read(self.approve(index, purpose="demonstration"))
        self.assertEqual(decision["schema_version"], 1)
        self.assertEqual(decision["purpose"], "demonstration")
        package = self.validate(index)
        self.assertEqual(package.approval_statuses[self.claim_id], "approved")
        self.assertEqual(package.approved_for_production, ())

    def test_incomplete_evidence_and_unresolved_discrepancies_block_approval(self):
        claim = self.manifest["claims"][0]
        complete = claim["evidence"]
        for evidence, discrepancies in (
            ([], []), (complete[:1], []), (complete, ["Otwarta kwestia wymagająca przeglądu."]),
        ):
            with self.subTest(evidence=len(evidence), discrepancies=bool(discrepancies)):
                claim.update(evidence=evidence, discrepancies=discrepancies)
                index = self.produce(production=True)
                with self.assertRaisesRegex(ResearchError, "pełne dowody"):
                    self.approve(index)
                self.approve(index, decision="rejected")
                self.assertEqual(self.validate(index).approved_for_production, ())

    def test_operator_cannot_approve_a_different_bundle_digest(self):
        index = self.produce(production=True)
        with self.assertRaisesRegex(ResearchError, "approval.bundle_sha256"):
            self.approve(index, bundle_sha256="0" * 64)
        self.assertEqual(self.validate(index).approval_statuses[self.claim_id], "pending")

    def test_changed_claim_invalidates_approval_even_for_consistent_artifacts(self):
        index = self.produce(production=True)
        self.approve(index)
        claims = self.output(index) / "claims.json"
        value = read(claims)
        value["claims"][0]["text"] += " Korekta."
        store(claims, value)
        self.update_registry_digest(index, claims)
        with self.assertRaisesRegex(ResearchError, "approval.bundle_sha256"):
            self.validate(index)

    def test_removed_required_artifact(self):
        for target in ("sources.json", "claims.json", "technical-report.json", "review.json", "research-package.json"):
            with self.subTest(target=target):
                index = self.produce()
                path = self.review(index) if target == "review.json" else self.output(index) / target
                path.unlink()
                with self.assertRaisesRegex(ResearchError, "nie można odczytać"):
                    self.validate(index)

    def test_replaced_registry(self):
        index = self.produce()
        original = self.output(index) / "sources.json"
        data = read(original)
        data["sources"][0]["title"] = "Inny rejestr."
        store(original, data)
        with self.assertRaisesRegex(ResearchError, "sources.json: niezgodna suma"):
            self.validate(index)

    def test_changed_source_snapshot(self):
        index = self.produce()
        snapshot = self.output(index) / "snapshots" / "source-nas.txt"
        snapshot.write_bytes(snapshot.read_bytes() + b"x")
        with self.assertRaisesRegex(ResearchError, "source.snapshot: niezgodna suma"):
            self.validate(index)

    def test_invalid_version_and_inconsistent_run_id(self):
        for field, change in (("schema_version", 1), ("schema_version", True), ("run_id", "0" * 32)):
            with self.subTest(field=field, change=change):
                index = self.produce()
                artifact = self.output(index) / "claims.json"
                value = read(artifact)
                value[field] = change
                store(artifact, value)
                self.update_registry_digest(index, artifact)
                with self.assertRaisesRegex(ResearchError, f"claims.json.{field}"):
                    self.validate(index)

    def test_index_path_is_constrained_to_the_run(self):
        index = self.produce()
        value = read(index)
        value["package"] = f"./{value['package']}"
        store(index, value)
        with self.assertRaisesRegex(ResearchError, "index.package"):
            self.validate(index)

    def test_index_requires_completed_handoff_and_supported_schema(self):
        for field, change in (("handoff_status", "processing"), ("technical_status", "failed"), ("schema_version", 1)):
            with self.subTest(field=field):
                index = self.produce()
                value = read(index)
                value[field] = change
                store(index, value)
                with self.assertRaisesRegex(ResearchError, f"index.{field}"):
                    self.validate(index)

    def test_rehashed_registry_with_unresolved_reference_is_rejected(self):
        index = self.produce()
        artifact = self.output(index) / "claims.json"
        value = read(artifact)
        value["claims"][0]["source_ids"][0] = "unknown"
        store(artifact, value)
        self.update_registry_digest(index, artifact)
        with self.assertRaisesRegex(ResearchError, "źródło nie istnieje"):
            self.validate(index)

    def test_concurrent_runs_keep_all_independent_packages_valid(self):
        store(self.manifest_path, self.manifest)
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(produce, self.workspace, self.manifest_path.name) for _ in range(8)]
            indices = [future.result() for future in futures]
        self.assertEqual(len(set(indices)), 8)
        for index in indices:
            self.assertEqual(self.validate(index).brief["run_id"], index.parent.name)

    def test_partial_primary_report_does_not_publish_index(self):
        earlier = self.produce()
        original_dump = json.dump

        def partial_dump(data, stream, **kwargs):
            if "source_count" in data:
                stream.write("{")
                raise OSError("test interrupted primary report")
            original_dump(data, stream, **kwargs)

        with patch("src.research.report.json.dump", side_effect=partial_dump):
            with self.assertRaisesRegex(ResearchError, "filesystem_error"):
                self.produce()
        (diagnostic,) = list((self.workspace / "processing").glob("*/technical-report.json"))
        self.assertEqual(read(diagnostic)["status"], "failed")
        self.assertEqual(list((self.input / "research").glob("*/research-index.json")), [earlier])
        self.assertFalse(list(self.workspace.rglob("*.tmp")))
        self.validate(earlier)

    def test_partial_fallback_report_leaves_no_final_file_or_temp(self):
        original_dump = json.dump

        def partial_dump(data, stream, **kwargs):
            if "source_count" in data or data.get("status") == "failed":
                stream.write("{")
                raise OSError("test interrupted both reports")
            original_dump(data, stream, **kwargs)

        with patch("src.research.report.json.dump", side_effect=partial_dump):
            with self.assertRaisesRegex(ResearchError, "brak raportu"):
                self.produce()
        self.assertFalse(list(self.workspace.rglob("technical-report.json")))
        self.assertFalse(list(self.workspace.rglob("research-index.json")))
        self.assertFalse(list(self.workspace.rglob("*.tmp")))

    def test_failed_atomic_replacement_preserves_existing_report(self):
        path = self.workspace / "technical-report.json"
        report.write_json(path, {"status": "passed"})
        before = path.read_bytes()
        with patch("src.research.report.os.replace", side_effect=OSError):
            with self.assertRaises(OSError):
                report.write_json(path, {"status": "failed"}, replace=True)
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(list(self.workspace.glob("*.tmp")))
        with self.assertRaises(FileExistsError):
            report.write_json(path, {"status": "failed"})
        self.assertEqual(path.read_bytes(), before)
