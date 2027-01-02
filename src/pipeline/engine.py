"""Sequential Production Pipeline with explicit operator gates."""

import argparse
import sys
from copy import deepcopy
from datetime import date
from functools import partial
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from ..media_process import restrict_multimedia_environment
from ..research.providers import local_workspace
from ..research.validation import ResearchError
from ..subtitles.package import json_bytes
from ..video.manifest import ProductionError
from . import storage
from .adapters import Adapter, Observation, QABindingError, qa_validation
from .manifest import DEPENDENCIES, technical_pass, validate_manifest, validate_script_approval

COMPLETED = "completed"
PENDING = "pending"
RUNNING = "running"
WAITING = "pending_manual_review"
BLOCKED = "blocked_dependency"
FAILED = "failed"
STALE = "stale"
ENGINE_ERRORS = (ProductionError, OSError, ValueError, RuntimeError, KeyError, TypeError)


def create(workspace: Path, manifest_name: str) -> dict:
    workspace = local_workspace(workspace)
    observed = Observation(workspace)
    path = f"input/{manifest_name}"
    manifest = validate_manifest(observed.json(path))
    run = storage.directory(workspace, manifest["run_id"], create=True)
    state = {
        "schema_version": 1, "run_id": manifest["run_id"], "revision": 0, "manifest": manifest,
        "manifest_source": {"path": path, "sha256": observed.files[path]},
        "script_decision": None, "stages": {name: {"status": PENDING} for name in DEPENDENCIES},
    }
    observed.verify()
    storage.initialize(run, state)
    return state


def observe_expected(workspace, files, approvals):
    observed = Observation(workspace)
    for path in files:
        observed.capture(path)
    for run_id in approvals:
        observed.research_approvals(run_id)
    if observed.files != files or observed.approvals != approvals:
        raise ResearchError("Dependency differs from its recorded version")
    return observed


class ProductionRun:
    def __init__(self, workspace, directory, state, *, fixture=None, piper_python=None):
        self.workspace = workspace
        self.directory = directory
        self.state = state
        self.stages = state["stages"]
        self.adapter = Adapter(workspace, state["manifest"], self.stages, fixture=fixture, piper_python=piper_python)

    def save(self):
        storage.save(self.directory, self.state)

    def update(self, stage, status, code=None, **fields):
        self.stages[stage].update(status=status, code=code, **fields)

    def dependencies(self, stage):
        return {key: self.stages[key].get("attempt") for key in DEPENDENCIES[stage]}

    def blocked(self, stage):
        return any(self.stages[key]["status"] != COMPLETED for key in DEPENDENCIES[stage])

    def refresh(self):
        """Invalidate downstream stages in dependency order, preserving old results."""
        for stage in DEPENDENCIES:
            entry = self.stages[stage]
            status = entry["status"]
            if status == RUNNING:
                self.update(stage, FAILED, "INTERRUPTED")
            elif self.blocked(stage):
                if entry.get("result") is not None:
                    self.update(stage, STALE, "DEPENDENCY_NOT_CURRENT")
                elif status not in (FAILED, STALE):
                    self.update(stage, BLOCKED, "DEPENDENCY_NOT_READY")
            elif stage == "final_review":
                self.update(stage, PENDING)
            elif status == COMPLETED:
                if entry["dependencies"] != self.dependencies(stage):
                    self.update(stage, STALE, "DEPENDENCY_VERSION_CHANGED")
                    continue
                try:
                    observe_expected(self.workspace, entry["inputs"], entry["approval_files"])
                    observe_expected(self.workspace, entry["result"]["sha256"], {})
                    self.adapter.revalidate_handoff(stage, entry["result"])
                    if stage == "script_review":
                        self.approved_editorial()
                except ENGINE_ERRORS:
                    self.update(stage, STALE, "EVIDENCE_CHANGED")
            elif status == BLOCKED:
                self.update(stage, PENDING)

        qa = self.stages["qa"]
        if qa["status"] == STALE and qa["code"] != "QA_RESULT_MISMATCH" and qa.get("result") is not None:
            qa["result"]["validation"] = None

    def dependencies_observation(self, stage):
        files = {}
        approvals = {}
        upstream_checks = []
        remaining = list(DEPENDENCIES[stage])
        seen = set()
        while remaining:
            name = remaining.pop()
            if name in seen:
                continue
            seen.add(name)
            entry = self.stages[name]
            if name in ("research", "script"):
                upstream_checks.append(partial(self.adapter.revalidate_handoff, name, entry["result"]))
            elif name == "script_review":
                upstream_checks.append(self.approved_editorial)
            for recorded in (entry["inputs"], entry["result"]["sha256"]):
                for path, digest in recorded.items():
                    if path in files and files[path] != digest:
                        raise ResearchError("Upstream observations disagree")
                    files[path] = digest
            approvals.update(entry["approval_files"])
            remaining.extend(DEPENDENCIES[name])
        observed = observe_expected(self.workspace, files, approvals)
        observed.upstream_checks.extend(upstream_checks)
        observed.verify_upstream()
        return observed

    def research_review(self, observed):
        run_id = self.adapter.engine_id("research")
        observed.research_approvals(run_id)
        bundle = self.adapter.research_bundle()
        draft = self.adapter.script_draft(observed, bundle)
        needed = {claim for scene in draft["scenes"] for claim in scene["claim_ids"]}
        if not needed <= bundle.approval_statuses.keys():
            raise ResearchError("Unknown claim in script draft")
        observed.verify()
        if any(bundle.approval_statuses[claim] != "approved" for claim in needed):
            return None
        return {
            "schema_version": 1, "origin": "operator", "sha256": {},
            "engine_run_id": run_id, "entrypoint": None,
            "validation": {"technical_status": "passed", "approved_claims": sorted(needed)},
        }

    def decision_target(self):
        script = self.adapter.result("script")
        return {
            "run_id": self.state["run_id"], "purpose": self.state["manifest"]["purpose"],
            "script_run_id": script["engine_run_id"], "script_sha256": script["sha256"][script["entrypoint"]],
            "research_review_attempt": self.stages["research_review"]["attempt"],
        }

    def approved_editorial(self):
        decision = self.state["script_decision"]
        payload = validate_script_approval(decision, self.decision_target())
        if payload["decision"] != "approved" or self.adapter.result("script_review")["decision"] != decision:
            raise ResearchError("SCRIPT_APPROVAL_CHANGED: active editorial decision differs")
        return decision

    def script_review(self, observed):
        self.adapter.research_bundle()
        self.adapter.script_manifest()
        observed.verify()
        decision = self.state["script_decision"]
        if decision is None:
            return None
        try:
            payload = validate_script_approval(decision, self.decision_target())
        except ResearchError:
            return None
        if payload["decision"] != "approved":
            return None
        return {"schema_version": 1, "origin": "operator", "sha256": {}, "decision": decision,
                "engine_run_id": payload["script_run_id"], "entrypoint": None,
                "validation": {"technical_status": "passed"}}

    def decide(self, *, expected_digest, decision, reviewer, rationale, decision_date):
        if self.stages["script"]["status"] != COMPLETED:
            raise ResearchError("SCRIPT_NOT_CURRENT: validate and complete the script stage first")
        observed = self.dependencies_observation("script_review")
        self.adapter.research_bundle()
        self.adapter.script_manifest()
        target = self.decision_target()
        if target["script_sha256"] != expected_digest:
            raise ResearchError("SCRIPT_VERSION_MISMATCH: supply the digest of the reviewed script index")
        observed.verify()
        payload = {
            "schema_version": 1, **target, "decision": decision, "reviewer": reviewer,
            "rationale": rationale, "date": decision_date,
        }
        envelope = {"record": payload, "sha256": sha256(json_bytes(payload)).hexdigest()}
        validate_script_approval(envelope, target)
        self.state["script_decision"] = envelope
        # A separate action re-evaluates the gate. Every decision is retained in its own revision.
        self.refresh()
        self.save()

    def evidence_fields(self, observed):
        return {"inputs": observed.files, "approval_files": observed.approvals}

    def stage_failed(self, stage, attempt, previous, code):
        # A predecessor may have changed during this attempt. Propagate its
        # invalidation before classifying a failure as local to this stage.
        self.stages[stage] = previous
        self.refresh()
        if self.blocked(stage):
            if "diagnostic_entrypoint" in attempt:
                previous.setdefault("diagnostic_entrypoint", attempt["diagnostic_entrypoint"])
        else:
            self.stages[stage] = attempt
            self.update(stage, FAILED, code)
        self.save()

    def execute_stage(self, stage):
        attempt = uuid4().hex
        previous = self.stages[stage]
        entry = self.stages[stage] = {
            "status": PENDING, "attempt": attempt, "dependencies": self.dependencies(stage),
            "result": None, "inputs": {}, "approval_files": {},
        }
        is_gate = stage in ("research_review", "script_review")
        try:
            observed = self.dependencies_observation(stage)
            if not is_gate:
                name = self.adapter.prepare(stage, observed, attempt)
                if stage == "research" and name is None:
                    imported = self.adapter.collect(stage, self.adapter.imported_research_index())
                    for path in imported["sha256"]:
                        observed.capture(path)
                    observed.upstream_checks.append(partial(self.adapter.revalidate_handoff, stage, imported))
            observed.verify()
        except ENGINE_ERRORS:
            self.stage_failed(stage, entry, previous, "INVALID_OR_MISSING_INPUT")
            return

        self.update(stage, RUNNING, **self.evidence_fields(observed))
        self.save()  # A failed write must prevent execution.
        try:
            observed.verify()
            if stage == "research_review":
                result = self.research_review(observed)
            elif stage == "script_review":
                result = self.script_review(observed)
            else:
                path = self.adapter.execute(stage, name)
                self.stages[stage]["diagnostic_entrypoint"] = path.relative_to(self.workspace).as_posix()
                if stage == "qa":
                    result = self.adapter.collect(stage, path, qa_observation=observed,
                                                  editorial=self.approved_editorial())
                else:
                    result = self.adapter.collect(stage, path)
            observed.verify()
        except QABindingError:
            self.update(stage, FAILED, "QA_PIPELINE_BINDING_MISMATCH")
        except ENGINE_ERRORS:
            self.stage_failed(stage, entry, previous, "EXECUTION_OR_VALIDATION_FAILED")
            return
        else:
            if result is None:
                self.update(stage, WAITING, "OPERATOR_DECISION_REQUIRED")
            elif stage == "qa" and not technical_pass(result["validation"]):
                self.update(stage, FAILED, "QA_TECHNICAL_GATE", result=result)
            else:
                self.update(stage, COMPLETED, result=result)
            self.stages[stage].update(self.evidence_fields(observed))
        self.save()

    def ready(self):
        self.refresh()
        qa = self.stages["qa"]
        result = qa.get("result")
        if self.blocked("qa") or result is None:
            return
        if qa["status"] not in (COMPLETED, FAILED) and qa.get("code") != "QA_RESULT_MISMATCH":
            return
        try:
            observed = self.dependencies_observation("final_review")
            index, binding = self.adapter.validate_qa(self.adapter.engine_id("qa"), observed, self.approved_editorial())
            observed.verify()
            validation = qa_validation(index)
            if technical_pass(validation):
                if binding is None or binding != result["binding"]:
                    raise ResearchError("Full QA binding differs")
            else:
                # The adapter returns non-qualifying results without a handoff binding.
                # Their manifest still has to belong to the observed attempt.
                path = f"input/pipeline/{self.state['run_id']}/{qa['attempt']}/qa.json"
                if index["sources"]["manifest"] != {"path": path, "sha256": observed.files[path]}:
                    raise ResearchError("QA result does not belong to this attempt")
        except ENGINE_ERRORS:
            result["validation"] = None
            self.update("qa", STALE, "QA_REVALIDATION_FAILED")
            self.update("final_review", BLOCKED, "DEPENDENCY_NOT_READY")
            return

        cached = result.get("validation")
        if cached != validation or any(type(cached[key]) is not type(value) for key, value in validation.items()):
            # Keep the conflicting record in its previous revision and report the verified values.
            result["validation"] = validation
            self.update("qa", STALE, "QA_RESULT_MISMATCH")
            self.update("final_review", BLOCKED, "DEPENDENCY_NOT_READY")
            return
        if qa["status"] != COMPLETED:
            return
        if not technical_pass(validation):
            self.update("qa", FAILED, "QA_TECHNICAL_GATE")
            self.update("final_review", BLOCKED, "DEPENDENCY_NOT_READY")
            return
        self.update("final_review", WAITING, "OWNER_REVIEW_REQUIRED",
                    dependencies=self.dependencies("final_review"))

    def advance(self, *, retry):
        for stage in DEPENDENCIES:
            if stage == "final_review":
                break
            if self.blocked(stage):
                continue
            status = self.stages[stage]["status"]
            if status == COMPLETED:
                continue
            gate = stage in ("research_review", "script_review")
            if (status == FAILED and not retry) or (status == STALE and not (retry or gate)):
                break
            self.execute_stage(stage)
            if self.stages[stage]["status"] != COMPLETED:
                break
        self.ready()


def operate(workspace: Path, run_id: str, action: str, *, retry=False, fixture=None,
            piper_python=None, decision=None) -> dict:
    workspace = local_workspace(workspace)
    directory = storage.directory(workspace, run_id)
    with storage.locked(directory), restrict_multimedia_environment():
        state = storage.load(directory)
        original = deepcopy(state)
        run = ProductionRun(workspace, directory, state, fixture=fixture, piper_python=piper_python)
        run.refresh()
        if action in ("run", "resume"):
            run.advance(retry=retry)
        elif action == "decide-script":
            run.decide(**decision)
        elif action in ("status", "validate", "report"):
            run.ready()
        else:
            raise ResearchError("Unknown pipeline action")
        if state != original:
            # Compare the committed revision independently of writes during stage transitions.
            if state != storage.load(directory):
                run.save()
        return state


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the local Production Pipeline.")
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("create").add_argument("manifest", help="Path relative to workspace/input")
    for action in ("run", "resume", "status", "validate", "report"):
        command = commands.add_parser(action)
        command.add_argument("run_id")
        if action in ("run", "resume"):
            command.add_argument("--retry", action="store_true", help="Explicitly retry failed or stale stages")
            command.add_argument("--piper-python", type=Path)
            command.add_argument("--demo-fixture", action="store_true", help="Supply synthetic demonstration WAVs")
    command = commands.add_parser("decide-script")
    command.add_argument("run_id")
    command.add_argument("--script-sha256", dest="expected_digest", required=True)
    command.add_argument("--decision", choices=("approved", "rejected", "revoked"), required=True)
    command.add_argument("--reviewer", required=True)
    command.add_argument("--rationale", required=True)
    command.add_argument("--date", dest="decision_date", default=date.today().isoformat())
    args = parser.parse_args(argv)
    try:
        if args.action == "create":
            state = create(args.workspace, args.manifest)
        else:
            decision = ({key: getattr(args, key) for key in (
                "expected_digest", "decision", "reviewer", "rationale", "decision_date",
            )} if args.action == "decide-script" else None)
            fixture = None
            if getattr(args, "demo_fixture", False):
                from ..qa.demo import NoiseFixture

                fixture = NoiseFixture()
            state = operate(args.workspace, args.run_id, args.action, decision=decision, fixture=fixture,
                            retry=getattr(args, "retry", False), piper_python=getattr(args, "piper_python", None))
        document = state if args.action in ("status", "validate") else storage.summary(state)
        sys.stdout.buffer.write(json_bytes(document))
    except ResearchError as exc:
        print(exc, file=sys.stderr)
        return 1
    except ENGINE_ERRORS:
        print("Pipeline command failed. Check the run, local inputs and storage.", file=sys.stderr)
        return 1
    states = {entry["status"] for entry in state["stages"].values()}
    if FAILED in states:
        return 2
    if STALE in states:
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
