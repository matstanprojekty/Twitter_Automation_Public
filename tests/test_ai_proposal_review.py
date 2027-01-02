"""Contract, state, concurrency and import checks for the offline review MVP."""

import json
import sqlite3
import stat
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stderr
from copy import deepcopy
from hashlib import sha256
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch

from src.ai_proposals import engine, review, review_cli, review_storage as storage
from src.ai_proposals.demo import fixture, submit
from src.ai_proposals.review_contracts import ReviewError, digest, json_bytes, parse_document, validate_review
from src.ai_proposals.review_demo import OPERATOR, run_demo
from src.ai_proposals.structured import ProposalError
from src.llm.contracts import Language, Purpose
from src.research.approval import record_approval
from src.research.demo import run_demo as run_research
from src.research.engine import produce as produce_research
from src.research.package import validate_package
from src.research.validation import ResearchError
from src.script.engine import produce as produce_script


class ReviewTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.workspace = Path(temporary.name)
        self.run_id = run_research(self.workspace).parent.name

    def _research_approval(self, claim_id, decision="approved", rationale="Simulated operator action."):
        package = validate_package(self.workspace, self.run_id)
        return record_approval(
            self.workspace, self.run_id, claim_id, bundle_sha256=package.bundle_sha256,
            purpose="demonstration", reviewer=OPERATOR["operator_id"], decision=decision,
            decision_date=OPERATOR["date"], rationale=rationale,
        )

    def _propose(self, purpose=Purpose.RESEARCH_PROPOSAL, language=Language.POLISH):
        if purpose is Purpose.SCRIPT_PROPOSAL:
            self._research_approval("access-model")
            self._research_approval("file-protocols")
        proposal = fixture(purpose, language)
        path = submit(self.workspace, self.run_id, purpose, language, json.dumps(proposal))
        return path, review.register(self.workspace, path.parent.name)

    def _decide(self, proposal_id, current, action="approve", **updates):
        revision = current["review"]["revision"]
        options = {
            "expected_state_sha256": current["state_sha256"], "revision_id": revision["revision_id"],
            "content_sha256": revision["content_sha256"], "action": action, "operator": OPERATOR,
        }
        return review.decide(self.workspace, proposal_id, **(options | updates))

    def _edit(self, proposal_id, current, content=None):
        if content is None:
            content = deepcopy(current["review"]["revision"]["content"])
            content["claims"][0]["notes"].append("Simulated human edit.")
        return review.revise(self.workspace, proposal_id, content,
                             expected_state_sha256=current["state_sha256"], operator=OPERATOR)

    def _export(self, proposal_id, approved):
        return review.prepare_import(self.workspace, proposal_id, expected_state_sha256=approved["state_sha256"])

    def _database(self, proposal_id):
        return storage.directory(self.workspace, proposal_id) / storage.REGISTRY

    def _rewrite_history(self, proposal_id, events):
        """Replace the documents, chain digests and head as one coherent test fixture."""
        with closing(sqlite3.connect(self._database(proposal_id), autocommit=False)) as db:
            previous = ""
            for sequence, event in enumerate(events, start=1):
                raw = json_bytes(event["review"])
                previous = storage._event_digest(previous, raw)
                db.execute("UPDATE events SET document = ?, digest = ? WHERE sequence = ?",
                           (raw, previous, sequence))
            db.execute("UPDATE head SET digest = ?", (previous,))
            db.commit()
        return previous

    def test_revision_and_decision_contracts_bind_exact_normalized_json(self):
        path, pending = self._propose()
        proposal_id = path.parent.name
        original = path.read_bytes()
        revised = self._edit(proposal_id, pending)
        approved = self._decide(proposal_id, revised)
        revision = approved["review"]["revision"]
        decision = approved["review"]["decision"]
        self.assertEqual(revision["schema_version"], 1)
        self.assertEqual(decision["schema_version"], 1)
        self.assertEqual(revision["proposal"]["package_sha256"], sha256(original).hexdigest())
        self.assertEqual(revision["proposal"]["ai_origin"]["origin"], "simulated")
        self.assertEqual(revision["revision_number"], 2)
        self.assertEqual(revision["parent_revision_id"], pending["review"]["revision"]["revision_id"])
        self.assertEqual(revision["changed_fields"], ["claims"])
        self.assertEqual(revision["edit"], OPERATOR)
        self.assertEqual(decision["operator"], OPERATOR)
        self.assertEqual(decision["revision_id"], revision["revision_id"])
        self.assertEqual(decision["content_sha256"], digest(revision["content"]))
        self.assertEqual(decision["dependencies"], revision["dependencies"])
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(review.history(self.workspace, proposal_id), [pending, revised, approved])

    def test_rejects_strict_contract_and_forged_decision_fields(self):
        path, pending = self._propose()
        proposal_id = path.parent.name
        revision = pending["review"]["revision"]
        cases = (
            {"revision_id": "0" * 32}, {"content_sha256": "0" * 64}, {"expected_state_sha256": "0" * 64},
            {"operator": OPERATOR | {"date": "2026-02-31"}}, {"operator": OPERATOR | {"simulated": 1}},
            {"operator": OPERATOR | {"extra": "spoofed"}}, {"action": True},
        )
        for options in cases:
            with self.subTest(options=options), self.assertRaises(ResearchError):
                self._decide(proposal_id, pending, **options)
        self.assertEqual(review.status(self.workspace, proposal_id), pending)
        approved = self._decide(proposal_id, pending)
        for key, value in (("schema_version", True), ("revision_id", "1" * 32), ("content_sha256", "2" * 64),
                           ("dependencies", {"sources": []}), ("operator", {})):
            malformed = deepcopy(approved["review"])
            malformed["decision"][key] = value
            with self.subTest(key=key), self.assertRaises(ResearchError):
                validate_review(malformed, pending["review"])
        self.assertEqual(revision["content_sha256"], digest(revision["content"]))

    def test_pending_rejection_and_revocation_transitions(self):
        path, pending = self._propose()
        proposal_id = path.parent.name
        with self.assertRaisesRegex(ReviewError, "IMPORT_BLOCKED"):
            self._export(proposal_id, pending)
        with self.assertRaisesRegex(ReviewError, "INVALID_TRANSITION"):
            self._decide(proposal_id, pending, "revoke")
        rejected = self._decide(proposal_id, pending, "reject")
        self.assertEqual(rejected["review"]["status"], "rejected")
        for action in ("approve", "reject", "revoke"):
            with self.assertRaisesRegex(ReviewError, "INVALID_TRANSITION"):
                self._decide(proposal_id, rejected, action)
        revised = self._edit(proposal_id, rejected)
        approved = self._decide(proposal_id, revised)
        for action in ("approve", "reject"):
            with self.assertRaisesRegex(ReviewError, "INVALID_TRANSITION"):
                self._decide(proposal_id, approved, action)
        exported = self._export(proposal_id, approved)
        revoked = self._decide(proposal_id, approved, "revoke")
        self.assertEqual(revoked["review"]["decision"]["decision"], "rejected")
        self.assertEqual(revoked["review"]["decision"]["action"], "revoke")
        with self.assertRaisesRegex(ReviewError, "IMPORT_BLOCKED"):
            review.validate_import(self.workspace, proposal_id, exported)

    def test_edit_invalidates_approval_even_when_content_returns_to_old_digest(self):
        path, pending = self._propose()
        proposal_id = path.parent.name
        original = pending["review"]["revision"]
        approved = self._decide(proposal_id, pending)
        exported = self._export(proposal_id, approved)
        revised = self._edit(proposal_id, approved)
        self.assertEqual(revised["review"]["status"], "pending_manual_review")
        self.assertIsNone(revised["review"]["decision"])
        restored = self._edit(proposal_id, revised, original["content"])
        self.assertEqual(restored["review"]["revision"]["content_sha256"], original["content_sha256"])
        with self.assertRaisesRegex(ReviewError, "STALE_STATE"):
            self._decide(proposal_id, restored, revision_id=original["revision_id"])
        with self.assertRaisesRegex(ReviewError, "IMPORT_BLOCKED"):
            review.validate_import(self.workspace, proposal_id, exported)
        approved_again = self._decide(proposal_id, restored)
        with self.assertRaisesRegex(ReviewError, "INVALID_IMPORT"):
            review.validate_import(self.workspace, proposal_id, exported)
        self.assertNotEqual(self._export(proposal_id, approved_again), exported)

    def test_research_edit_validates_current_evidence_and_cannot_set_metadata(self):
        path, pending = self._propose()
        proposal_id = path.parent.name
        original = pending["review"]["revision"]["content"]
        for key, value in (("purpose", "production"), ("authorship", "manual"), ("decision", "approved")):
            with self.subTest(key=key), self.assertRaises(ProposalError):
                self._edit(proposal_id, pending, original | {key: value})
        for key, value in (("question_id", "invented"), ("assessment", {"verdict": "verified"}),
                           ("source_ids", ["invented"])):
            changed = deepcopy(original)
            changed["claims"][0][key] = value
            with self.subTest(key=key), self.assertRaises(ProposalError):
                self._edit(proposal_id, pending, changed)
        with self.assertRaisesRegex(ReviewError, "invalid revision lineage"):
            self._edit(proposal_id, pending, original)
        self.assertEqual(review.status(self.workspace, proposal_id), pending)

    def test_script_edit_requires_approved_claim_and_valid_scene(self):
        path, pending = self._propose(Purpose.SCRIPT_PROPOSAL)
        proposal_id = path.parent.name
        original = pending["review"]["revision"]["content"]
        for field, value in (("claim_ids", ["lun"]), ("order", 8), ("language", "en-US")):
            changed = deepcopy(original)
            changed["scenes"][1][field] = value
            with self.subTest(field=field), self.assertRaises(ProposalError):
                self._edit(proposal_id, pending, changed)
        changed = original | {"title": "Synthetic edited script"}
        validated = review.validate_revision(self.workspace, proposal_id, changed,
                                             expected_state_sha256=pending["state_sha256"])
        self.assertEqual(validated, {"changed_fields": ["title"], "content_sha256": digest(changed)})
        self.assertEqual(review.status(self.workspace, proposal_id), pending)
        self.assertEqual(self._edit(proposal_id, pending, changed)["review"]["revision"]["content"], changed)

    def test_research_dependency_change_latches_stale_even_after_restore(self):
        path, pending = self._propose(Purpose.SCRIPT_PROPOSAL)
        proposal_id = path.parent.name
        approved = self._decide(proposal_id, pending)
        exported = self._export(proposal_id, approved)
        self._research_approval("access-model", rationale="Simulated operator changed rationale.")
        with self.assertRaisesRegex(ReviewError, "STALE"):
            review.validate_import(self.workspace, proposal_id, exported)
        stale = review.status(self.workspace, proposal_id)
        self.assertEqual(stale["review"]["status"], "stale")
        self.assertEqual(stale["review"]["stale_reason"], "dependencies_changed")
        self.assertEqual(stale["review"]["decision"], approved["review"]["decision"])
        self._research_approval("access-model")
        self.assertEqual(review.status(self.workspace, proposal_id), stale)
        with self.assertRaisesRegex(ReviewError, "STALE"):
            self._decide(proposal_id, stale)

    def test_research_package_snapshot_and_original_fail_closed(self):
        path, pending = self._propose()
        proposal_id = path.parent.name
        approved = self._decide(proposal_id, pending)
        exported = self._export(proposal_id, approved)
        snapshot = self.workspace / "output" / self.run_id / "snapshots" / "source-nas.txt"
        snapshot.write_bytes(snapshot.read_bytes() + b" Changed data.")
        with self.assertRaisesRegex(ReviewError, "STALE"):
            review.validate_import(self.workspace, proposal_id, exported)
        self.assertEqual(review.status(self.workspace, proposal_id)["review"]["stale_reason"], "dependencies_changed")
        # A separate proposal on fresh source snapshots exercises missing original bytes.
        self.run_id = run_research(self.workspace).parent.name
        path, pending = self._propose()
        approved = self._decide(path.parent.name, pending)
        raw = path.read_bytes()
        path.unlink()
        self.assertEqual(review.status(self.workspace, path.parent.name)["review"]["stale_reason"], "original_unavailable")
        path.write_bytes(raw)
        with self.assertRaisesRegex(ReviewError, "STALE"):
            self._export(path.parent.name, approved)

    def test_old_head_or_missing_event_cannot_restore_revoked_approval(self):
        for corruption in ("head", "event", "document", "missing_registry"):
            with self.subTest(corruption=corruption):
                path, pending = self._propose()
                proposal_id = path.parent.name
                approved = self._decide(proposal_id, pending)
                exported = self._export(proposal_id, approved)
                self._decide(proposal_id, approved, "revoke")
                database = self._database(proposal_id)
                if corruption == "missing_registry":
                    database.unlink()
                else:
                    with closing(sqlite3.connect(database, autocommit=True)) as db:
                        if corruption == "head":
                            db.execute("UPDATE head SET sequence = 2, digest = ?", (approved["state_sha256"],))
                        if corruption == "event":
                            db.execute("DELETE FROM events WHERE sequence = 3")
                        if corruption == "document":
                            db.execute("UPDATE events SET document = ? WHERE sequence = 3", (b"{}",))
                with self.assertRaisesRegex(ReviewError, "INVALID_STATE"):
                    review.validate_import(self.workspace, proposal_id, exported)

    def test_interrupted_transaction_keeps_previous_approval_and_export(self):
        path, pending = self._propose()
        proposal_id = path.parent.name
        approved = self._decide(proposal_id, pending)
        exported = self._export(proposal_id, approved)
        raw = exported.read_bytes()
        real_append = storage.append

        def abort_after_append(*args):
            real_append(*args)
            raise sqlite3.OperationalError("injected registry interruption before commit")

        with patch.object(storage, "append", side_effect=abort_after_append):
            with self.assertRaisesRegex(ReviewError, "INVALID_STATE"):
                self._edit(proposal_id, approved)
        self.assertEqual(review.history(self.workspace, proposal_id), [pending, approved])
        with patch.object(review, "publish_directory", side_effect=OSError("interrupted export")):
            with self.assertRaisesRegex(ReviewError, "INVALID_IMPORT"):
                self._export(proposal_id, approved)
        self.assertEqual(list(exported.parent.parent.iterdir()), [exported.parent])
        self.assertEqual(exported.read_bytes(), raw)
        self.assertEqual(review.validate_import(self.workspace, proposal_id, exported)["review_status"], "approved")

    def test_concurrent_stale_writer_is_rejected(self):
        path, pending = self._propose()
        proposal_id = path.parent.name
        start = Barrier(2, timeout=5)

        def decide(action):
            start.wait()
            try:
                return self._decide(proposal_id, pending, action)["review"]["status"]
            except ReviewError as exc:
                return str(exc).split(":")[0]

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(decide, ("approve", "reject")))
        self.assertIn("STALE_STATE", outcomes)
        self.assertIn(review.status(self.workspace, proposal_id)["review"]["status"], outcomes)
        self.assertEqual(len(review.history(self.workspace, proposal_id)), 2)

    def _assert_staging_blocked(self, proposal_id, approved, change, error):
        previous = self._export(proposal_id, approved)
        raw = previous.read_bytes()
        read = review.read_local

        def finish_readback(root, *args):
            staged = read(root, *args)
            self.assertTrue(root.parent.name.startswith(".staging-"))
            return change(root, staged)

        with patch.object(review, "read_local", side_effect=finish_readback), (
            patch.object(review, "publish_directory", side_effect=AssertionError("must not publish"))
        ):
            with self.assertRaisesRegex(ReviewError, error):
                self._export(proposal_id, approved)
        self.assertEqual(list(previous.parent.parent.iterdir()), [previous.parent])
        self.assertEqual(previous.read_bytes(), raw)
        return previous

    def test_dependency_rejected_during_export_aborts_publish(self):
        path, pending = self._propose(Purpose.SCRIPT_PROPOSAL)
        proposal_id = path.parent.name
        approved = self._decide(proposal_id, pending)

        def reject_dependency(_root, staged):
            self._research_approval("access-model", "rejected")
            return staged

        earlier = self._assert_staging_blocked(proposal_id, approved, reject_dependency, "^STALE:")
        self.assertEqual(review.status(self.workspace, proposal_id)["review"]["stale_reason"], "dependencies_changed")
        with self.assertRaisesRegex(ReviewError, "^STALE:"):
            review.validate_import(self.workspace, proposal_id, earlier)

    def test_revocation_during_export_aborts_publish(self):
        path, pending = self._propose()
        proposal_id = path.parent.name
        approved = self._decide(proposal_id, pending)

        def revoke(_root, staged):
            self._decide(proposal_id, approved, "revoke")
            return staged

        self._assert_staging_blocked(proposal_id, approved, revoke, "^STALE_STATE:")
        self.assertEqual(review.status(self.workspace, proposal_id)["review"]["decision"]["action"], "revoke")

    def test_new_revision_during_export_aborts_publish(self):
        path, pending = self._propose()
        proposal_id = path.parent.name
        approved = self._decide(proposal_id, pending)

        def revise(_root, staged):
            new_review = self._edit(proposal_id, approved)
            self._decide(proposal_id, new_review)
            return staged

        earlier = self._assert_staging_blocked(proposal_id, approved, revise, "^STALE_STATE:")
        current = review.status(self.workspace, proposal_id)
        self.assertEqual(current["review"]["status"], "approved")
        current_export = self._export(proposal_id, current)
        self.assertEqual(review.validate_import(self.workspace, proposal_id, current_export)["revision"],
                         current["review"]["revision"])
        with self.assertRaisesRegex(ReviewError, "^INVALID_IMPORT:"):
            review.validate_import(self.workspace, proposal_id, earlier)

    def test_corrupted_staged_file_aborts_publish(self):
        path, pending = self._propose()
        proposal_id = path.parent.name
        approved = self._decide(proposal_id, pending)

        def corrupt(root, _staged):
            tampered = b"{}"
            (root / review.IMPORT_FILE).write_bytes(tampered)
            return tampered

        earlier = self._assert_staging_blocked(proposal_id, approved, corrupt, "^INVALID_IMPORT:")
        self.assertEqual(review.validate_import(self.workspace, proposal_id, earlier)["review_status"], "approved")

    def test_bytes_changed_immediately_before_rename_fail_published_verification(self):
        path, pending = self._propose()
        proposal_id = path.parent.name
        approved = self._decide(proposal_id, pending)
        previous = self._export(proposal_id, approved)
        previous_bytes = previous.read_bytes()
        publish = review.publish_directory
        destinations = []

        def mutate_then_rename(staged, destination):
            (staged / review.IMPORT_FILE).write_bytes(b"{}")
            publish(staged, destination)
            destinations.append(destination)
            self.assertEqual((destination / review.IMPORT_FILE).read_bytes(), b"{}")

        with patch.object(review, "publish_directory", side_effect=mutate_then_rename) as rename:
            with self.assertRaisesRegex(ReviewError, "^INVALID_IMPORT: published export failed verification") as caught:
                self._export(proposal_id, approved)
            rename.assert_called_once()
        failed, = destinations
        self.assertIn(failed.name, str(caught.exception))
        invalid_export = failed / review.IMPORT_FILE
        self.assertEqual(invalid_export.read_bytes(), b"{}")
        self.assertEqual(set(previous.parent.parent.iterdir()), {previous.parent, failed})
        with self.assertRaisesRegex(ReviewError, "^INVALID_IMPORT:"):
            review.validate_import(self.workspace, proposal_id, invalid_export)
        self.assertEqual(previous.read_bytes(), previous_bytes)
        self.assertEqual(review.validate_import(self.workspace, proposal_id, previous)["review_status"], "approved")

    def test_published_directory_substituted_after_identity_check_is_left_untouched(self):
        path, pending = self._propose()
        proposal_id = path.parent.name
        approved = self._decide(proposal_id, pending)
        publish = review.publish_directory
        compare = review.os.path.samestat
        rename = Path.rename
        saved = self.workspace / "relocated-export"
        destinations = []
        identity_checks = []

        def capture_destination(staged, destination):
            publish(staged, destination)
            destinations.append(destination)

        def substitute_after_comparison(left, right):
            matches = compare(left, right)
            if matches and stat.S_ISDIR(left.st_mode):
                identity_checks.append(matches)
                destination, = destinations
                rename(destination, saved)
                destination.mkdir()
                (destination / "foreign-marker.txt").write_bytes(b"Must survive.")
            return matches

        def guard_destination(source, target):
            self.assertNotIn(source, destinations, "must not move a published directory in error recovery")
            return rename(source, target)

        with (
            patch.object(review, "publish_directory", side_effect=capture_destination),
            patch.object(review.os.path, "samestat", side_effect=substitute_after_comparison),
            patch.object(Path, "rename", autospec=True, side_effect=guard_destination),
        ):
            with self.assertRaisesRegex(ReviewError, "^INVALID_IMPORT: published export failed verification"):
                self._export(proposal_id, approved)
        replacement, = destinations
        self.assertEqual(identity_checks, [True])
        self.assertEqual((replacement / "foreign-marker.txt").read_bytes(), b"Must survive.")
        self.assertEqual(list(replacement.iterdir()), [replacement / "foreign-marker.txt"])
        self.assertTrue((saved / review.IMPORT_FILE).is_file())

    def test_rehashed_initial_revision_cannot_rewrite_ai_origin(self):
        path, pending = self._propose()
        proposal_id = path.parent.name
        revised = self._edit(proposal_id, pending)
        approved = self._decide(proposal_id, revised)
        exported = self._export(proposal_id, approved)
        history = review.history(self.workspace, proposal_id)
        initial = history[0]["review"]["revision"]
        initial["content"]["claims"][0]["notes"].append("Unrecorded edit.")
        initial["content_sha256"] = digest(initial["content"])
        self.assertIsNone(initial["edit"])
        rehashed = self._rewrite_history(proposal_id, history)
        with self.assertRaisesRegex(ReviewError, "initial revision differs"):
            self._export(proposal_id, {"state_sha256": rehashed})
        with self.assertRaisesRegex(ReviewError, "initial revision differs"):
            review.validate_import(self.workspace, proposal_id, exported)

    def test_rehashed_history_rejects_bad_lineage_and_missing_edit(self):
        for field, value in (("parent_revision_id", "0" * 32), ("edit", None), ("changed_fields", ["title"])):
            with self.subTest(field=field):
                path, pending = self._propose()
                proposal_id = path.parent.name
                revised = self._edit(proposal_id, pending)
                self._decide(proposal_id, revised)
                history = review.history(self.workspace, proposal_id)
                for event in history[1:]:
                    event["review"]["revision"][field] = value
                self._rewrite_history(proposal_id, history)
                with self.assertRaisesRegex(ReviewError, "INVALID_STATE"):
                    review.status(self.workspace, proposal_id)

    def test_rehashed_history_rejects_duplicate_revision_identity(self):
        path, pending = self._propose()
        proposal_id = path.parent.name
        second = self._edit(proposal_id, pending)
        third_content = deepcopy(second["review"]["revision"]["content"])
        third_content["claims"][0]["notes"].append("Second simulated human edit.")
        self._edit(proposal_id, second, third_content)
        history = review.history(self.workspace, proposal_id)
        history[2]["review"]["revision"]["revision_id"] = pending["review"]["revision"]["revision_id"]
        self._rewrite_history(proposal_id, history)
        with self.assertRaisesRegex(ReviewError, "INVALID_STATE"):
            review.history(self.workspace, proposal_id)

    def test_rehashed_history_revalidates_older_revision_and_decision_bindings(self):
        for target in ("older_content", "decision"):
            with self.subTest(target=target):
                path, pending = self._propose()
                proposal_id = path.parent.name
                second = self._edit(proposal_id, pending)
                content = deepcopy(second["review"]["revision"]["content"])
                content["claims"][0]["notes"].append("Second simulated human edit.")
                third = self._edit(proposal_id, second, content)
                approved = self._decide(proposal_id, third)
                exported = self._export(proposal_id, approved)
                history = review.history(self.workspace, proposal_id)
                if target == "older_content":
                    old = history[1]["review"]["revision"]
                    old["content"]["claims"][0]["evidence"][0]["quote"] = "Incorrect citation."
                    old["content_sha256"] = digest(old["content"])
                else:
                    history[-1]["review"]["decision"]["content_sha256"] = pending["review"]["revision"]["content_sha256"]
                self._rewrite_history(proposal_id, history)
                with self.assertRaisesRegex(ReviewError, "INVALID_STATE"):
                    review.validate_import(self.workspace, proposal_id, exported)

    def test_malformed_import_rejected_even_when_content_and_decision_digests_are_recomputed(self):
        path, pending = self._propose()
        proposal_id = path.parent.name
        approved = self._decide(proposal_id, pending)
        exported = self._export(proposal_id, approved)
        raw = exported.read_bytes()
        modifications = (
            ("schema_version", True), ("production_handoff_allowed", True), ("purpose", "production"),
            ("state_sha256", "a" * 64), ("authorship", "manual"),
            ("manifest", {"schema_version": 1}),
        )
        for key, value in modifications:
            with self.subTest(key=key), self.assertRaisesRegex(ReviewError, "INVALID_IMPORT"):
                exported.write_bytes(json_bytes(parse_document(raw) | {key: value}))
                review.validate_import(self.workspace, proposal_id, exported)
        modified = parse_document(raw)
        revision = modified["revision"]
        revision["content"]["claims"][0]["text"] = "Replacement."
        revision["content_sha256"] = digest(revision["content"])
        modified["decision"]["content_sha256"] = revision["content_sha256"]
        exported.write_bytes(json_bytes(modified))
        with self.assertRaisesRegex(ReviewError, "INVALID_IMPORT"):
            review.validate_import(self.workspace, proposal_id, exported)
        exported.write_bytes(b'{"schema_version":1,"schema_version":1}')
        with self.assertRaisesRegex(ReviewError, "INVALID_CONTRACT"):
            review.validate_import(self.workspace, proposal_id, exported)
        exported.unlink()
        with self.assertRaises(ResearchError):
            review.validate_import(self.workspace, proposal_id, exported)

    def _assert_native_production_blocked(self, package, produce):
        candidate = self.workspace / "input" / "import-audit.json"
        for document in (package, package["revision"], package["revision"]["content"]):
            candidate.write_bytes(json_bytes(document))
            with self.assertRaisesRegex(ResearchError, "manifest.*niezgodny zestaw"):
                produce(self.workspace, candidate.name)

    def test_research_import_is_readable_but_has_no_native_manifest_or_new_approvals(self):
        self._research_approval("access-model")
        path, pending = self._propose(language=Language.ENGLISH)
        proposal_id = path.parent.name
        before = set((self.workspace / "output").iterdir())
        approved = self._decide(proposal_id, pending)
        exported = self._export(proposal_id, approved)
        package = review.validate_import(self.workspace, proposal_id, exported)
        self.assertEqual(package["format"], "reviewed_import_package")
        self.assertEqual(package["revision"]["proposal"]["language"], "en-US")
        self.assertEqual(set(package["revision"]["content"]), {"claims"})
        self.assertNotIn("assessment", package["revision"]["content"]["claims"][0])
        self.assertNotIn("manifest", package)
        self._assert_native_production_blocked(package, produce_research)
        self._decide(proposal_id, approved, "revoke")
        with self.assertRaisesRegex(ReviewError, "IMPORT_BLOCKED"):
            review.validate_import(self.workspace, proposal_id, exported)
        self._assert_native_production_blocked(package, produce_research)
        self.assertEqual(set((self.workspace / "output").iterdir()), before | {exported.parent.parent})
        self.assertEqual(set(validate_package(self.workspace, self.run_id).approvals), {"access-model"})

    def test_script_import_cannot_be_used_as_manual_script_before_or_after_revocation(self):
        path, pending = self._propose(Purpose.SCRIPT_PROPOSAL, Language.ENGLISH)
        proposal_id = path.parent.name
        edit = pending["review"]["revision"]["content"] | {"title": "Simulated human revision"}
        revised = self._edit(proposal_id, pending, edit)
        approved = self._decide(proposal_id, revised)
        with patch.object(engine, "execute", side_effect=AssertionError("provider must not run")):
            self.assertEqual(review.show(self.workspace, proposal_id)["proposal"]["authorship"], "simulated_ai")
            exported = self._export(proposal_id, approved)
            package = review.validate_import(self.workspace, proposal_id, exported)
        self.assertEqual(package["format"], "reviewed_import_package")
        self.assertEqual(package["purpose"], "demonstration")
        self.assertEqual(package["authorship"], "simulated_ai")
        self.assertEqual(package["revision"], revised["review"]["revision"])
        self.assertEqual(package["decision"], approved["review"]["decision"])
        self.assertIs(package["production_handoff_allowed"], False)
        self.assertNotIn("manifest", package)
        self.assertNotIn("schema_version", package["revision"]["content"])
        self._assert_native_production_blocked(package, produce_script)
        self._decide(proposal_id, approved, "revoke")
        with self.assertRaisesRegex(ReviewError, "IMPORT_BLOCKED"):
            review.validate_import(self.workspace, proposal_id, exported)
        self._assert_native_production_blocked(package, produce_script)
        for namespace in ("script", "pipeline"):
            for root in ("output", "review"):
                self.assertFalse((self.workspace / root / namespace).exists())

    def test_cli_reviews_explicit_revision_and_validates_export(self):
        path, pending = self._propose()
        proposal_id = path.parent.name
        args = ["--workspace", str(self.workspace)]
        candidate = self.workspace / "candidate.json"
        content = deepcopy(pending["review"]["revision"]["content"])
        content["claims"][0]["notes"].append("Simulated CLI edit.")
        candidate.write_bytes(json_bytes(content))
        operator = ["--operator-id", OPERATOR["operator_id"], "--date", OPERATOR["date"],
                    "--rationale", OPERATOR["rationale"], "--simulated"]

        def invoke(command, *options):
            with patch("builtins.print") as printed:
                self.assertEqual(review_cli.main([*args, command, proposal_id, *options]), 0)
                return json.loads(printed.call_args.args[0])

        state = ["--state-sha256", pending["state_sha256"]]
        self.assertEqual(invoke("validate-revision", str(candidate), *state)["changed_fields"], ["claims"])
        revised = invoke("revise", str(candidate), *state, *operator)
        revision = revised["review"]["revision"]
        approved = invoke("approve", "--state-sha256", revised["state_sha256"], "--revision-id",
                          revision["revision_id"], "--content-sha256", revision["content_sha256"], *operator)
        exported = invoke("prepare-import", "--state-sha256", approved["state_sha256"])
        package = invoke("validate-import", exported["package"])
        self.assertEqual(package["authorship"], "simulated_ai")
        self.assertNotIn("manifest", package)
        invoke("revoke", "--state-sha256", approved["state_sha256"], "--revision-id",
               revision["revision_id"], "--content-sha256", revision["content_sha256"], *operator)
        with patch("builtins.print") as printed:
            self.assertEqual(review_cli.main([*args, "validate-import", proposal_id, exported["package"]]), 1)
            self.assertIn("IMPORT_BLOCKED", str(printed.call_args.args[0]))

    def test_cli_missing_argument_exits_two(self):
        stderr = StringIO()
        with redirect_stderr(stderr), self.assertRaises(SystemExit) as caught:
            review_cli.main(["prepare-import", "a" * 32])
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("usage:", stderr.getvalue())
        self.assertIn("--state-sha256", stderr.getvalue())

    def test_bilingual_demo_runs_without_network(self):
        with patch("socket.socket", side_effect=AssertionError("network socket")), (
            patch("socket.getaddrinfo", side_effect=AssertionError("DNS"))
        ), patch("builtins.print") as printed:
            run_demo(self.workspace)
        lines = [call.args[0] for call in printed.call_args_list]
        for language in Language:
            self.assertEqual(sum(f"simulated {language} Reviewed Import Package" in line for line in lines), 2)
            for outcome in ("edited after approval", "rejected", "revoked", "dependency changed"):
                self.assertTrue(any(f"simulated {language} {outcome}" in line for line in lines))


if __name__ == "__main__":
    unittest.main()
