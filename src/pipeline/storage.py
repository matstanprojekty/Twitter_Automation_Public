"""Publish immutable local revisions of the Production Package v1."""

import os
import re
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from ..qa.evidence import parse_json
from ..research.engine import publish_directory
from ..research.package import run_identity
from ..research.providers import ensure_directory, local_directory, read_local
from ..research.validation import ResearchError, record
from ..subtitles.package import json_bytes
from .manifest import DEPENDENCIES, validate_manifest

INDEX = "production-index.json"
REPORT = "production-report.json"
CURRENT = "production-current.json"
MAX_INDEX_BYTES = 16 * 1024**2
MAX_POINTER_BYTES = 1024
MAX_REVISION = 999_999_999_999


def directory(workspace: Path, run_id: str, *, create=False) -> Path:
    run_identity(run_id)
    parent = workspace
    for name in ("output", "pipeline"):
        parent /= name
        if create:
            ensure_directory(parent, name)
        else:
            local_directory(parent, name)
    return parent / run_id


@contextmanager
def locked(run: Path):
    local_directory(run, "production run")
    lock = run / ".lock"
    try:
        lock.mkdir()
    except FileExistsError:
        raise ResearchError("RUN_LOCKED: another command is active or an interrupted lock needs recovery") from None
    try:
        yield
    finally:
        lock.rmdir()


def load(run: Path) -> dict:
    pointer_bytes = read_local(run, CURRENT, ".json", MAX_POINTER_BYTES, CURRENT)
    pointer = record(parse_json(pointer_bytes, CURRENT), CURRENT,
                     "schema_version run_id revision index_sha256 report_sha256")
    revision = pointer["revision"]
    if (type(pointer["schema_version"]) is not int or pointer["schema_version"] != 1
            or pointer["run_id"] != run.name or type(revision) is not int or not 1 <= revision <= MAX_REVISION):
        raise ResearchError("INVALID_STATE: production pointer identity differs")
    for key in ("index_sha256", "report_sha256"):
        if not isinstance(pointer[key], str) or not re.fullmatch(r"[a-f0-9]{64}", pointer[key]):
            raise ResearchError("INVALID_STATE: invalid production pointer digest")
    current = run / f"{revision:012d}"
    index = read_local(current, INDEX, ".json", MAX_INDEX_BYTES, INDEX)
    report = read_local(current, REPORT, ".json", MAX_INDEX_BYTES, REPORT)
    if sha256(index).hexdigest() != pointer["index_sha256"] or sha256(report).hexdigest() != pointer["report_sha256"]:
        raise ResearchError("INVALID_STATE: production revision digest differs")
    document = record(parse_json(index, INDEX), INDEX,
                      "schema_version run_id revision manifest manifest_source script_decision stages")
    if (type(document["schema_version"]) is not int or document["schema_version"] != 1
            or document["run_id"] != run.name or type(document["revision"]) is not int
            or document["revision"] != revision or validate_manifest(document["manifest"])["run_id"] != run.name):
        raise ResearchError("INVALID_STATE: production revision identity differs")
    record(document["stages"], "production stages", " ".join(DEPENDENCIES))
    try:
        expected_report = json_bytes(summary(document))
    except (AttributeError, KeyError, TypeError):
        raise ResearchError("INVALID_STATE: malformed production stage data") from None
    if report != expected_report or read_local(run, CURRENT, ".json", MAX_POINTER_BYTES, CURRENT) != pointer_bytes:
        raise ResearchError("INVALID_STATE: production report or pointer is inconsistent")
    return document


def initialize(run: Path, state: dict) -> None:
    with TemporaryDirectory(prefix=".staging-", dir=run.parent) as staging:
        draft = Path(staging) / run.name
        draft.mkdir()
        save(draft, state)
        try:
            run.lstat()
        except FileNotFoundError:
            publish_directory(draft, run)
        else:
            raise FileExistsError("Production run ID is already reserved")


def summary(state: dict) -> dict:
    stages = state["stages"]
    qa = stages["qa"]
    final = stages["final_review"]
    ready = qa["status"] == "completed" and final["status"] == "pending_manual_review"
    return {
        "schema_version": 1, "run_id": state["run_id"], "revision": state["revision"],
        **{key: state["manifest"][key] for key in ("project_id", "language", "purpose")},
        "stages": {name: {
            "status": stage["status"], "code": stage.get("code"),
            "entrypoint": (stage.get("result") or {}).get("entrypoint"),
        } for name, stage in stages.items()},
        "script_decision_sha256": (state["script_decision"] or {}).get("sha256"),
        "qa": (qa.get("result") or {}).get("validation"),
        "qa_gate_passed": qa["status"] == "completed",
        "ready_for_manual_review": ready,
        "production_handoff_allowed": False,
    }


def save(run: Path, state: dict) -> None:
    # A previous interruption can leave an unpublished revision. Keep it for diagnosis.
    revision = state["revision"] + 1
    while revision <= MAX_REVISION:
        destination = run / f"{revision:012d}"
        try:
            destination.lstat()
        except FileNotFoundError:
            break
        revision += 1
    else:
        raise ResearchError("STATE_TOO_LARGE: production revision limit exceeded")
    committed = {**state, "revision": revision}
    report = json_bytes(summary(committed))
    index = json_bytes(committed)
    if len(index) > MAX_INDEX_BYTES:
        raise ResearchError("STATE_TOO_LARGE: production index exceeds the size limit")
    with TemporaryDirectory(prefix=".staging-", dir=run) as staging:
        stage = Path(staging)
        draft = stage / "revision"
        draft.mkdir()
        pointer = json_bytes({
            "schema_version": 1, "run_id": state["run_id"], "revision": revision,
            "index_sha256": sha256(index).hexdigest(), "report_sha256": sha256(report).hexdigest(),
        })
        for path, content in ((draft / INDEX, index), (draft / REPORT, report), (stage / CURRENT, pointer)):
            with path.open("xb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
        publish_directory(draft, destination)
        os.replace(stage / CURRENT, run / CURRENT)
    state["revision"] = revision
