"""Publish immutable local revisions of the Production Package v1."""

import os
import re
import sqlite3
import stat
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from ..qa.evidence import parse_json
from ..research.engine import publish_directory
from ..research.package import run_identity
from ..research.providers import ensure_directory, local_directory, plain_stat, read_local
from ..research.validation import ResearchError, record
from ..subtitles.package import json_bytes
from .manifest import DEPENDENCIES, technical_pass, validate_manifest

INDEX = "production-index.json"
REPORT = "production-report.json"
REGISTRY = "production-state.sqlite3"
MAX_INDEX_BYTES = 16 * 1024**2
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


@contextmanager
def registry(run: Path, *, initialize=False):
    local_directory(run, "production run")
    path = run / REGISTRY
    try:
        info = plain_stat(path, REGISTRY)
    except FileNotFoundError:
        raise ResearchError("INVALID_STATE: missing production registry; earlier runs require a new Run ID") from None
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ResearchError("INVALID_STATE: production registry must be a regular local file")
    try:
        # A read/write open permits recovery of a rollback journal and never creates a missing registry.
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, autocommit=True)) as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA synchronous = FULL")
            if not initialize and (connection.execute("PRAGMA user_version").fetchone() != (1,)
                                   or connection.execute("PRAGMA quick_check(1)").fetchall() != [("ok",)]):
                raise ResearchError("INVALID_STATE: invalid production registry")
            yield connection
    except sqlite3.Error:
        raise ResearchError("INVALID_STATE: production registry could not be read or committed") from None


def current_revision(connection, run: Path) -> tuple:
    rows = connection.execute(
        """SELECT head.run_id, head.revision, revisions.index_sha256, revisions.report_sha256,
                  (SELECT MAX(revision) FROM revisions)
           FROM head LEFT JOIN revisions ON head.revision = revisions.revision
           WHERE head.singleton = 1"""
    ).fetchall()
    if len(rows) != 1:
        raise ResearchError("INVALID_STATE: missing production registry head")
    run_id, revision, index_digest, report_digest, newest = rows[0]
    if run_id != run.name or type(revision) is not int or not 1 <= revision <= MAX_REVISION or revision != newest:
        raise ResearchError("INVALID_STATE: production registry head is inconsistent")
    for digest in (index_digest, report_digest):
        if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise ResearchError("INVALID_STATE: invalid production registry digest")
    return revision, index_digest, report_digest


def load_revision(run: Path, revision: int, index_digest: str, report_digest: str) -> dict:
    current = run / f"{revision:012d}"
    index = read_local(current, INDEX, ".json", MAX_INDEX_BYTES, INDEX)
    report = read_local(current, REPORT, ".json", MAX_INDEX_BYTES, REPORT)
    if sha256(index).hexdigest() != index_digest or sha256(report).hexdigest() != report_digest:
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
    if report != expected_report:
        raise ResearchError("INVALID_STATE: production report is inconsistent")
    return document


def load(run: Path) -> dict:
    with registry(run) as connection:
        connection.execute("BEGIN")
        return load_revision(run, *current_revision(connection, run))


def initialize(run: Path, state: dict) -> None:
    with TemporaryDirectory(prefix=".staging-", dir=run.parent) as staging:
        draft = Path(staging) / run.name
        draft.mkdir()
        with (draft / REGISTRY).open("xb"):
            pass
        with registry(draft, initialize=True) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("PRAGMA user_version = 1")
            connection.execute(
                """CREATE TABLE revisions (
                    revision INTEGER PRIMARY KEY,
                    index_sha256 TEXT NOT NULL,
                    report_sha256 TEXT NOT NULL
                )"""
            )
            connection.execute(
                """CREATE TABLE head (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                    run_id TEXT NOT NULL,
                    revision INTEGER NOT NULL REFERENCES revisions(revision)
                )"""
            )
            revision = write_revision(draft, state, connection)
            connection.execute("INSERT INTO head VALUES (1, ?, ?)", (run.name, revision))
            connection.execute("COMMIT")
        try:
            run.lstat()
        except FileNotFoundError:
            publish_directory(draft, run)
        else:
            raise FileExistsError("Production run ID is already reserved")
    state["revision"] = revision


def summary(state: dict) -> dict:
    stages = state["stages"]
    qa = stages["qa"]
    final = stages["final_review"]
    validation = (qa.get("result") or {}).get("validation")
    passed = qa["status"] == "completed" and technical_pass(validation)
    ready = passed and final["status"] == "pending_manual_review"
    return {
        "schema_version": 1, "run_id": state["run_id"], "revision": state["revision"],
        **{key: state["manifest"][key] for key in ("project_id", "language", "purpose")},
        "stages": {name: {
            "status": stage["status"], "code": stage.get("code"),
            "entrypoint": (stage.get("result") or {}).get("entrypoint"),
        } for name, stage in stages.items()},
        "script_decision_sha256": (state["script_decision"] or {}).get("sha256"),
        "qa": validation,
        "qa_gate_passed": passed,
        "ready_for_manual_review": ready,
        "production_handoff_allowed": False,
    }


def write_revision(run: Path, state: dict, connection) -> int:
    # Keep directories from interrupted writes for diagnosis. The registry records commits.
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
        draft = Path(staging) / "revision"
        draft.mkdir()
        for name, content in ((INDEX, index), (REPORT, report)):
            with (draft / name).open("xb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
        publish_directory(draft, destination)
    connection.execute("INSERT INTO revisions VALUES (?, ?, ?)",
                       (revision, sha256(index).hexdigest(), sha256(report).hexdigest()))
    return revision


def save(run: Path, state: dict) -> None:
    with registry(run) as connection:
        connection.execute("BEGIN IMMEDIATE")
        previous = current_revision(connection, run)
        if state["run_id"] != run.name or state["revision"] != previous[0]:
            raise ResearchError("STALE_STATE: production run changed since it was read")
        load_revision(run, *previous)
        revision = write_revision(run, state, connection)
        connection.execute("UPDATE head SET revision = ? WHERE singleton = 1", (revision,))
        connection.execute("COMMIT")
    state["revision"] = revision
