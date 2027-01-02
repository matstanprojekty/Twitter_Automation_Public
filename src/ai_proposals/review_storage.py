"""Transactional local registry for review revisions and manual decisions."""

import sqlite3
import stat
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from ..research.engine import publish_directory
from ..research.package import run_identity
from ..research.providers import ensure_directory, local_workspace, plain_stat
from ..research.validation import ResearchError
from .review_contracts import (
    MAX_BYTES, PENDING, STALE, ReviewError, ReviewUnavailable, json_bytes, parse_document, validate_review,
)

NAMESPACE = "ai-proposal-reviews"
REGISTRY = "review-state.sqlite3"


def directory(workspace, proposal_id, *, create=False):
    run_identity(proposal_id)
    workspace = local_workspace(workspace)
    parent = workspace / "review" / NAMESPACE
    if create:
        ensure_directory(parent.parent, "review")
        ensure_directory(parent, NAMESPACE)
    return parent / proposal_id


def _check_file(path):
    info = plain_stat(path, REGISTRY)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ReviewError("INVALID_STATE: registry requires an ordinary local file")


@contextmanager
def transaction(run, *, initialize=False):
    try:
        path = local_workspace(run) / REGISTRY
        _check_file(path)
        # SQLite may need a rollback journal to recover an interrupted writer.
        try:
            _check_file(path.with_name(REGISTRY + "-journal"))
        except FileNotFoundError:
            pass
        for suffix in ("-wal", "-shm"):
            try:
                path.with_name(REGISTRY + suffix).lstat()
            except FileNotFoundError:
                continue
            raise ReviewError("INVALID_STATE: unexpected registry sidecar")
    except PermissionError:
        raise ReviewUnavailable("INVALID_STATE: review registry is unavailable") from None
    except OSError:
        raise ReviewError("INVALID_STATE: review registry is unavailable or could not commit") from None

    # Closing rolls back an uncommitted transaction. Filesystem failures in
    # the caller's locked work must reach that caller's own error handler.
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, autocommit=True)) as db:
            db.execute("PRAGMA trusted_schema = OFF")
            db.execute("PRAGMA synchronous = FULL")
            db.execute("BEGIN IMMEDIATE")
            if db.execute("PRAGMA journal_mode").fetchone() != ("delete",):
                raise ReviewError("INVALID_STATE: unexpected registry journal mode")
            if not initialize and (db.execute("PRAGMA user_version").fetchone() != (1,)
                                   or db.execute("PRAGMA quick_check(1)").fetchall() != [("ok",)]):
                raise ReviewError("INVALID_STATE: invalid review registry")
            yield db
            if db.in_transaction:
                db.execute("COMMIT")
    except sqlite3.Error as exc:
        code = getattr(exc, "sqlite_errorcode", 0) & 0xFF
        if code in (
            sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED, sqlite3.SQLITE_PERM, sqlite3.SQLITE_READONLY,
            sqlite3.SQLITE_CANTOPEN, sqlite3.SQLITE_IOERR,
        ):
            raise ReviewUnavailable("INVALID_STATE: review registry is unavailable") from None
        raise ReviewError("INVALID_STATE: review registry is unavailable or could not commit") from None


def _event_digest(previous, raw):
    return sha256(previous.encode("ascii") + b"\n" + raw).hexdigest()


def _event_identity(review):
    if review["status"] == PENDING:
        return "revision", review["revision"]["revision_id"]
    if review["status"] != STALE:
        return "decision", review["decision"]["decision_id"]
    return None


def read_history(db, proposal_id):
    head = db.execute("SELECT proposal_id, sequence, digest FROM head").fetchall()
    history = []
    identities = set()
    previous_review, previous_digest = None, ""
    try:
        for sequence, raw, event_digest in db.execute("SELECT * FROM events ORDER BY sequence"):
            if (sequence != len(history) + 1 or type(raw) is not bytes or len(raw) > MAX_BYTES
                    or event_digest != _event_digest(previous_digest, raw)):
                raise ReviewError("invalid event chain")
            review = parse_document(raw)
            validate_review(review, previous_review)
            if review["revision"]["proposal"]["proposal_id"] != proposal_id:
                raise ReviewError("wrong proposal")
            identity = _event_identity(review)
            if identity is not None:
                if identity in identities:
                    raise ReviewError("duplicate revision or decision identity")
                identities.add(identity)
            history.append({"state_sha256": event_digest, "review": review})
            previous_review, previous_digest = review, event_digest
        if not history or head != [(proposal_id, len(history), previous_digest)]:
            raise ReviewError("invalid head")
    except ResearchError:
        raise ReviewError("INVALID_STATE: inconsistent review history or head") from None
    return history


def append(db, proposal_id, history, review):
    previous = history[-1] if history else {"state_sha256": "", "review": None}
    validate_review(review, previous["review"])
    identity = _event_identity(review)
    if identity is not None and any(_event_identity(event["review"]) == identity for event in history):
        raise ReviewError("INVALID_STATE: duplicate revision or decision identity")
    raw = json_bytes(review)
    if len(raw) > MAX_BYTES:
        raise ReviewError("INVALID_CONTRACT: review exceeds the size limit")
    parse_document(raw)
    sequence = len(history) + 1
    state_sha256 = _event_digest(previous["state_sha256"], raw)
    db.execute("INSERT INTO events VALUES (?, ?, ?)", (sequence, raw, state_sha256))
    db.execute("INSERT OR REPLACE INTO head VALUES (1, ?, ?, ?)", (proposal_id, sequence, state_sha256))
    return {"state_sha256": state_sha256, "review": review}


def initialize(run: Path, review):
    try:
        with TemporaryDirectory(prefix=".staging-", dir=run.parent) as staging:
            draft = Path(staging) / run.name
            draft.mkdir()
            (draft / REGISTRY).touch(exist_ok=False)
            with transaction(draft, initialize=True) as db:
                db.execute("PRAGMA user_version = 1")
                db.execute("""CREATE TABLE events (
                    sequence INTEGER PRIMARY KEY,
                    document BLOB NOT NULL,
                    digest TEXT NOT NULL
                ) STRICT""")
                db.execute("""CREATE TABLE head (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                    proposal_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    digest TEXT NOT NULL
                ) STRICT""")
                current = append(db, run.name, [], review)
                read_history(db, run.name)
            try:
                publish_directory(draft, run)
            except ResearchError:
                raise ReviewError("INVALID_STATE: review is already registered") from None
    except OSError:
        raise ReviewError("INVALID_STATE: cannot register proposal or registry already exists") from None
    return current
