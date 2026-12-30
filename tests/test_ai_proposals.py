"""Offline contract, storage and workflow verification for stage 030A."""

import json
import unittest
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src.ai_proposals import engine
from src.ai_proposals.demo import FixtureProvider, fixture, submit
from src.ai_proposals.structured import Code, ProposalError
from src.llm.contracts import ErrorCode, FinishReason, Language, Metric, MetricStatus, Origin, ProviderKind, Purpose
from src.llm.provider import ProviderRegistry
from src.research.approval import record_approval
from src.research.demo import run_demo
from src.research.package import validate_package

PL, EN = Language.POLISH, Language.ENGLISH
RESEARCH, SCRIPT = Purpose.RESEARCH_PROPOSAL, Purpose.SCRIPT_PROPOSAL
TIMEOUT_NS = 1_000_000_000


class ProposalTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.workspace = Path(temporary.name)
        self.research_index = run_demo(self.workspace)
        self.run_id = self.research_index.parent.name
        self.output = self.workspace / "output" / engine.NAMESPACE

    def approve(self, claim_id, decision="approved", rationale="Explicit synthetic test decision."):
        research = validate_package(self.workspace, self.run_id)
        return record_approval(
            self.workspace, self.run_id, claim_id, bundle_sha256=research.bundle_sha256,
            purpose="demonstration", reviewer="Fixture operator", decision=decision,
            decision_date="2026-12-30", rationale=rationale,
        )

    def approved_script(self):
        self.approve("access-model")
        self.approve("file-protocols")

    def submit(self, purpose=RESEARCH, language=PL, payload=None, finish=FinishReason.STOP):
        if payload is None:
            payload = fixture(purpose, language)
        raw = payload if isinstance(payload, str) else json.dumps(payload)
        return submit(self.workspace, self.run_id, purpose, language, raw, finish)

    def read(self, path):
        return engine.load(self.workspace, path.parent.name)

    def rejected(self, code, function, *args, **kwargs):
        with self.assertRaises(ProposalError) as caught:
            function(*args, **kwargs)
        self.assertIs(caught.exception.code, code)
        return caught.exception

    def assert_no_drafts(self):
        self.assertFalse(self.output.exists() and list(self.output.iterdir()))

    def test_bilingual_research_keeps_evidence_and_unverified_status(self):
        for language in PL, EN:
            with self.subTest(language=language):
                result = self.read(self.submit(language=language))
                proposal = result["proposal"]
                claim = proposal["draft"]["claims"][0]
                self.assertEqual(proposal["language"], language)
                self.assertEqual(proposal["purpose"], "demonstration")
                self.assertEqual(proposal["authorship"], "simulated_ai")
                self.assertEqual(proposal["review_status"], "pending_manual_review")
                self.assertEqual(claim["evidence_status"], "available")
                self.assertEqual(claim["verification_status"], "unverified")
        self.assertFalse(validate_package(self.workspace, self.run_id).approvals)

    def test_missing_and_partial_evidence_are_explicit(self):
        for count, status in ((0, "missing"), (1, "partial")):
            with self.subTest(status=status):
                payload = fixture(RESEARCH, PL)
                claim = payload["content"]["claims"][0]
                claim["evidence"] = claim["evidence"][:count]
                draft = self.read(self.submit(payload=payload))["proposal"]["draft"]
                self.assertEqual(draft["claims"][0]["evidence_status"], status)
                self.assertIn({"code": f"evidence_{status}", "claim_id": claim["claim_id"]}, draft["review_issues"])

    def test_bilingual_script_uses_explicit_versioned_approvals_and_stays_isolated(self):
        self.approved_script()
        for language in PL, EN:
            with self.subTest(language=language):
                result = self.read(self.submit(SCRIPT, language))
                proposal = result["proposal"]
                self.assertEqual(proposal["language"], language)
                self.assertFalse(proposal["production_handoff_allowed"])
                self.assertEqual(proposal["review_status"], "pending_manual_review")
                self.assertEqual(proposal["authorship"], "simulated_ai")
                refs = proposal["draft"]["claim_references"]
                self.assertEqual([ref["claim_id"] for ref in refs], ["access-model", "file-protocols"])
                research = validate_package(self.workspace, self.run_id)
                for ref in refs:
                    decision = dict(research.approvals[ref["claim_id"]])
                    self.assertEqual(ref["approval_sha256"], engine.approval_digest(decision))
                    self.assertEqual(ref["approval_schema_version"], 1)
        self.assertFalse((self.workspace / "output" / "script").exists())
        self.assertFalse((self.workspace / "input" / "script").exists())
        self.assertFalse((self.workspace / "review" / "script").exists())

    def test_json_duplicate_keys_at_root_and_nested(self):
        for raw in ('{"kind":1,"kind":2}', '{"content":{"a":1,"a":2}}'):
            self.rejected(Code.JSON, self.submit, payload=raw)
        self.assert_no_drafts()

    def test_json_rejects_malformed_and_noninteger_values(self):
        for raw in ('{"schema_version":', '{}{}', '```json\n{}\n```', '[NaN]', '[1.5]', '[' + '1' * 50 + ']'):
            with self.subTest(raw=raw):
                self.rejected(Code.JSON, self.submit, payload=raw)

    def test_json_depth_and_node_limits(self):
        for value in ("[" * 9 + "0" + "]" * 9, json.dumps([0] * 2048)):
            self.rejected(Code.JSON, self.submit, payload=value)

    def test_response_size_uses_llm_limits(self):
        error = self.rejected(Code.LLM, self.submit, payload="x" * 16001)
        self.assertIs(error.llm_error, ErrorCode.INVALID_RESPONSE)

    def test_length_cutoff_rejects_even_complete_json(self):
        self.rejected(Code.TRUNCATED, self.submit, finish=FinishReason.LENGTH)
        self.assert_no_drafts()

    def test_response_schema_rejects_wrong_versions_types_and_fields(self):
        for changes in (
            {"schema_version": True}, {"schema_version": 2}, {"kind": SCRIPT}, {"content": []},
            {"extra": 1}, {"content": {}}, {"content": {"claims": []}},
        ):
            with self.subTest(changes=changes):
                self.rejected(Code.CONTRACT, self.submit, payload={**fixture(RESEARCH, PL), **changes})

    def test_research_rejects_model_attempts_to_set_metadata_or_review(self):
        for key in ("assessment", "verification_status", "rights"):
            payload = fixture(RESEARCH, PL)
            payload["content"]["claims"][0][key] = "verified"
            self.rejected(Code.CONTRACT, self.submit, payload=payload)

    def test_unknown_question_source_and_unlinked_evidence(self):
        for changes in ({"question_id": "missing"}, {"source_ids": ["unknown"]}, {"source_ids": ["san"]}):
            payload = fixture(RESEARCH, PL)
            payload["content"]["claims"][0].update(changes)
            self.rejected(Code.REFERENCE, self.submit, payload=payload)

    def test_quote_and_range_are_checked_against_source(self):
        for case in ("quote", "length", "outside", "duplicate"):
            with self.subTest(case=case):
                payload = fixture(RESEARCH, PL)
                evidence = payload["content"]["claims"][0]["evidence"]
                span = evidence[0]
                if case == "quote":
                    span["quote"] = "X" + span["quote"][1:]
                elif case == "length":
                    span["end"] += 1
                elif case == "outside":
                    span["start"] += 10_000
                    span["end"] += 10_000
                else:
                    evidence.append(span.copy())
                self.rejected(Code.REFERENCE, self.submit, payload=payload)

    def test_script_does_not_accept_unknown_pending_or_rejected_claims(self):
        self.approved_script()
        self.approve("lun", "rejected")
        for claim_id in ("absent", "nas-uses", "lun"):
            payload = fixture(SCRIPT, PL)
            payload["content"]["scenes"][1]["claim_ids"] = [claim_id]
            self.rejected(Code.REFERENCE, self.submit, SCRIPT, payload=payload)

    def test_script_scene_validation_uses_existing_contract(self):
        self.approved_script()
        for changes in (
            {"estimated_narration_seconds": True}, {"estimated_narration_seconds": 30},
            {"order": 4}, {"language": EN}, {"claim_ids": []}, {"visual_instructions": []},
        ):
            payload = fixture(SCRIPT, PL)
            payload["content"]["scenes"][1].update(changes)
            self.rejected(Code.CONTRACT, self.submit, SCRIPT, payload=payload)

    def test_revoke_delete_or_edit_decision_invalidates_script(self):
        self.approved_script()
        path = self.submit(SCRIPT)
        self.approve("access-model", rationale="Edited decision with the same outcome.")
        self.rejected(Code.STALE, self.read, path)
        path = self.submit(SCRIPT)
        self.approve("access-model", "rejected")
        self.rejected(Code.STALE, self.read, path)
        self.rejected(Code.REFERENCE, self.submit, SCRIPT)
        decision = self.approve("access-model")
        path = self.submit(SCRIPT)
        decision.unlink()
        self.rejected(Code.STALE, self.read, path)

    def test_changed_research_index_or_source_invalidates_proposal(self):
        path = self.submit()
        self.research_index.write_bytes(self.research_index.read_bytes() + b"\n")
        self.rejected(Code.STALE, self.read, path)
        path = self.submit()
        snapshot = self.workspace / "output" / self.run_id / "snapshots" / "source-nas.txt"
        snapshot.write_bytes(snapshot.read_bytes() + b"\n")
        self.rejected(Code.STALE, self.read, path)
        self.rejected(Code.REFERENCE, self.submit)

    def test_package_provenance_hashes_and_replay_without_execution(self):
        with patch("src.ai_proposals.engine.execute", wraps=engine.execute) as execute:
            path = self.submit()
        request = execute.call_args.args[0]
        with patch("src.ai_proposals.engine.execute", side_effect=AssertionError):
            result = self.read(path)
        llm = result["llm_response"]
        self.assertEqual(llm["origin"], Origin.SIMULATED)
        self.assertEqual(llm["request_id"], request.request_id)
        self.assertEqual(result["research"]["bundle_sha256"], sha256(self.research_index.read_bytes()).hexdigest())
        self.assertEqual(result["sha256"]["content"], sha256(llm["content"].encode()).hexdigest())
        self.assertNotIn("messages", path.read_text(encoding="utf-8"))

    def test_measured_duration_below_timeout_is_saved_and_read_without_execution(self):
        self.approved_script()
        for purpose in RESEARCH, SCRIPT:
            for duration_ns in (125_000_000, TIMEOUT_NS - 1):
                with self.subTest(purpose=purpose, duration_ns=duration_ns):
                    with patch("src.llm.provider.monotonic_ns", side_effect=(0, duration_ns)):
                        path = self.submit(purpose)
                    with patch("src.ai_proposals.engine.execute", side_effect=AssertionError):
                        result = self.read(path)
                    self.assertEqual(
                        result["llm_response"]["metadata"]["duration_ns"],
                        {"status": "measured", "value": duration_ns},
                    )

    def test_dispatcher_timeout_at_and_above_limit_prevents_publication(self):
        self.approved_script()
        for purpose in RESEARCH, SCRIPT:
            for duration_ns in (TIMEOUT_NS, TIMEOUT_NS + 1):
                with self.subTest(purpose=purpose, duration_ns=duration_ns):
                    with patch("src.llm.provider.monotonic_ns", side_effect=(0, duration_ns)):
                        error = self.rejected(Code.LLM, self.submit, purpose)
                    self.assertIs(error.llm_error, ErrorCode.TIMEOUT)
        self.assert_no_drafts()

    def test_generation_checks_dispatcher_duration_before_writing(self):
        self.approved_script()
        invalid_durations = (
            Metric(status=MetricStatus.MEASURED, value=TIMEOUT_NS),
            Metric(status=MetricStatus.MEASURED, value=TIMEOUT_NS + 1),
            Metric(status=MetricStatus.ESTIMATED, value=10),
            Metric(),
        )

        def result_with_invalid_duration(request, registry):
            provider = FixtureProvider(json.dumps(fixture(request.purpose, request.language)))
            response = provider.generate(request)
            return replace(response, metadata=replace(response.metadata, duration_ns=duration))

        for purpose in RESEARCH, SCRIPT:
            for duration in invalid_durations:
                with self.subTest(purpose=purpose, duration=duration):
                    with (patch("src.ai_proposals.engine.execute", side_effect=result_with_invalid_duration),
                          patch("src.ai_proposals.engine.write_json") as write):
                        self.rejected(Code.INTEGRITY, self.submit, purpose)
                        write.assert_not_called()
        self.assert_no_drafts()

    def test_rehashed_package_rejects_invalid_duration_metrics(self):
        self.approved_script()
        invalid_metrics = (
            ("measured", TIMEOUT_NS), ("measured", TIMEOUT_NS + 1),
            ("estimated", 100), ("unavailable", None), ("unavailable", 100),
            ("measured", -1), ("measured", True), ("measured", 1.5),
            ("measured", "100"), ("measured", None), ("unknown", 100),
        )
        for purpose in RESEARCH, SCRIPT:
            path = self.submit(purpose)
            index = path.with_name(engine.INDEX)
            document = self.read(path)
            index_data = json.loads(index.read_bytes())
            for status, value in (("measured", TIMEOUT_NS - 1), *invalid_metrics):
                with self.subTest(purpose=purpose, status=status, value=value):
                    response = document["llm_response"]
                    response["metadata"]["duration_ns"] = {"status": status, "value": value}
                    canonical = json.dumps(response, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
                    document["sha256"]["llm_response"] = sha256(canonical.encode("ascii")).hexdigest()
                    raw = json.dumps(document).encode("ascii")
                    path.write_bytes(raw)
                    index_data["package_sha256"] = sha256(raw).hexdigest()
                    index.write_bytes(json.dumps(index_data).encode("ascii"))
                    if value == TIMEOUT_NS - 1:
                        self.assertEqual(self.read(path), document)
                    else:
                        self.rejected(Code.INTEGRITY, self.read, path)

    def test_tampering_is_rejected_with_or_without_recalculated_file_hash(self):
        path = self.submit()
        result = self.read(path)
        result["proposal"]["review_status"] = "approved"
        path.write_text(json.dumps(result), encoding="utf-8")
        self.rejected(Code.INTEGRITY, self.read, path)
        index = path.with_name(engine.INDEX)
        index_data = json.loads(index.read_bytes())
        index_data["package_sha256"] = sha256(path.read_bytes()).hexdigest()
        index.write_text(json.dumps(index_data), encoding="utf-8")
        self.rejected(Code.INTEGRITY, self.read, path)

    def test_traversal_and_hard_link_are_rejected(self):
        self.rejected(Code.STORAGE, engine.load, self.workspace, "../foreign")
        path = self.submit()
        link = self.workspace / "hardlink.json"
        link.hardlink_to(path)
        self.rejected(Code.INTEGRITY, self.read, path)

    def test_atomic_save_failure_leaves_no_visible_or_staged_draft(self):
        with patch("src.ai_proposals.engine.publish_directory", side_effect=OSError("internal path")):
            error = self.rejected(Code.STORAGE, self.submit)
        self.assertNotIn("internal path", str(error))
        self.assert_no_drafts()
        self.assertEqual(list((self.workspace / "processing" / engine.NAMESPACE).iterdir()), [])

    def test_staged_bytes_and_freshness_checked_before_publication(self):
        self.approved_script()
        engine_write = engine.write_json

        def revoke_after_write(path, document):
            engine_write(path, document)
            if path.name == engine.INDEX:
                self.approve("access-model", "rejected")

        with patch("src.ai_proposals.engine.write_json", side_effect=revoke_after_write):
            self.rejected(Code.STALE, self.submit, SCRIPT)
        self.assert_no_drafts()

    def test_dispatcher_rejects_local_inference_and_sanitizes_adapter_error(self):
        adapter = FixtureProvider(json.dumps(fixture(RESEARCH, PL)))
        adapter.configuration = replace(adapter.configuration, kind=ProviderKind.LOCAL)
        registry = ProviderRegistry()
        with patch.object(adapter, "generate", side_effect=AssertionError) as generate:
            registry.register(adapter)
            kwargs = dict(
                purpose=RESEARCH, language=PL, registry=registry,
                provider_id="structured-fixture", model_id="nas-san-json-v1",
            )
            error = self.rejected(Code.LLM, engine.generate, self.workspace, self.run_id, **kwargs)
            self.assertIs(error.llm_error, ErrorCode.POLICY_DENIED)
            generate.assert_not_called()
        adapter.configuration = replace(adapter.configuration, kind=ProviderKind.TEST)
        registry = ProviderRegistry()
        with patch.object(adapter, "generate", side_effect=RuntimeError("private diagnostic")):
            registry.register(adapter)
            error = self.rejected(Code.LLM, engine.generate, self.workspace, self.run_id, **{**kwargs, "registry": registry})
            self.assertIs(error.llm_error, ErrorCode.EXECUTION_FAILED)
            self.assertNotIn("private diagnostic", str(error))
        self.assert_no_drafts()

    def test_offline_code_like_content_remains_text(self):
        payload = fixture(RESEARCH, PL)
        payload["content"]["claims"][0]["text"] = "__import__('socket').create_connection(('example.invalid', 1))"
        self.approved_script()
        with (patch("socket.socket", side_effect=AssertionError),
              patch("socket.getaddrinfo", side_effect=AssertionError),
              patch("subprocess.Popen", side_effect=AssertionError)):
            self.assertEqual(
                self.read(self.submit(payload=payload))["proposal"]["draft"]["claims"][0]["text"],
                payload["content"]["claims"][0]["text"],
            )
            self.read(self.submit(SCRIPT))

    def test_production_research_is_rejected_before_llm(self):
        research = validate_package(self.workspace, self.run_id)
        brief = dict(research.brief)
        brief["purpose"] = "production"
        with (patch("src.ai_proposals.engine.validate_package", return_value=replace(research, brief=brief)),
              patch("src.ai_proposals.engine.execute") as execute):
            self.rejected(Code.REFERENCE, self.submit)
            execute.assert_not_called()
