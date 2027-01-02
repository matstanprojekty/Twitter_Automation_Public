"""Verify a published Research Package before consuming its contents."""

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from types import MappingProxyType

from .claims import resolve_claims
from .manifest import check_depth, no_duplicate_members, reject_non_integer, validate_manifest
from .providers import decode_text, local_directory, local_workspace, read_local
from .report import review_issues, technical_report
from .sources import SOURCE_BYTES, TOTAL_SOURCE_BYTES
from .validation import DependencyUnavailable, ResearchError, choice, iso_date, items, record, string

PACKAGE_VERSION = 2
AI_PACKAGE_VERSION = 3
APPROVAL_VERSION = 1
REVIEW_STATUS = "pending_manual_review"
HANDOFF_STATUS = "ready_for_review"
OUTPUT_FILES = ("research-package.json", "sources.json", "claims.json", "technical-report.json")
LIMITATIONS = (
    "local_utf8_text_only",
    "urls_are_metadata_only",
    "no_automated_fact_checking",
    "source_content_untrusted",
)
MAX_ARTIFACT_BYTES = 1024 * 1024
MAX_APPROVAL_BYTES = 16 * 1024


def _freeze_json(value):
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze_json(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze_json(item) for item in value)
    if value is None or type(value) in (str, int, bool):
        return value
    raise TypeError("ResearchPackage wymaga danych zgodnych z kontraktami JSON")


def _copy_json(value):
    if isinstance(value, Mapping):
        return {key: _copy_json(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_copy_json(item) for item in value]
    return value


def _approval_blocker(claim: Mapping) -> str | None:
    if claim["verification_status"] == "refuted":
        return "approval: refuted wymaga korekty twierdzenia lub oceny i utworzenia nowego pakietu"
    if claim["evidence_status"] != "available" or claim["discrepancies"]:
        return "approval: wymagane pełne dowody i rozstrzygnięte rozbieżności"
    return None


@dataclass(frozen=True, slots=True)
class ResearchPackage:
    """Immutable snapshot returned by validation of a local bundle."""

    brief: Mapping
    sources: Sequence[Mapping]
    claims: Sequence[Mapping]
    source_texts: Mapping[str, str]
    bundle_sha256: str
    approvals: Mapping[str, Mapping]

    def __post_init__(self) -> None:
        for field in ("brief", "sources", "claims", "source_texts", "approvals"):
            object.__setattr__(self, field, _freeze_json(getattr(self, field)))

    @property
    def approval_statuses(self) -> Mapping[str, str]:
        return MappingProxyType({
            claim["claim_id"]: self.approvals.get(claim["claim_id"], {}).get("decision", "pending")
            for claim in self.claims
        })

    @property
    def approved_for_production(self) -> tuple[Mapping, ...]:
        if self.brief["purpose"] != "production" or self.brief.get("production_handoff_allowed") is False:
            return ()
        return tuple(
            claim for claim in self.claims
            if self.approvals.get(claim["claim_id"], {}).get("decision") == "approved"
            and _approval_blocker(claim) is None
        )

    def claim_working_copy(self, claim_id: str) -> dict:
        """Return editable JSON data for drafting, without any validation or approval state."""
        for claim in self.claims:
            if claim["claim_id"] == claim_id:
                return _copy_json({
                    key: claim[key] for key in (
                        "claim_id", "text", "question_id", "source_ids", "evidence", "notes", "discrepancies",
                    )
                })
        raise ResearchError("claim_id: nieznane twierdzenie")


def package_purpose(sources: list[dict]) -> str:
    if any(source["provenance"]["kind"] == "demonstration" for source in sources):
        return "demonstration"
    return "production"


def package_payload(manifest: dict, identity: dict, sources: list[dict], issues: list[dict], *,
                    ai_provenance: dict | None = None) -> dict:
    return {
        **{key: value for key, value in manifest.items() if key not in {"sources", "claims"}},
        **identity,
        "technical_status": "passed",
        "review_status": REVIEW_STATUS,
        "handoff_status": HANDOFF_STATUS,
        "purpose": package_purpose(sources),
        "sources": "sources.json",
        "claims": "claims.json",
        "technical_report": "technical-report.json",
        "limitations": LIMITATIONS,
        "manual_review": issues,
        **({"ai_provenance": ai_provenance, "production_handoff_allowed": False}
           if ai_provenance is not None else {}),
    }


def run_identity(run_id: str, *, version: int = PACKAGE_VERSION) -> dict:
    if not isinstance(run_id, str) or not re.fullmatch(r"[a-f0-9]{32}", run_id):
        raise ResearchError("run_id: wymagany identyfikator przebiegu")
    return {"schema_version": version, "run_id": run_id}


def read_object(workspace: Path, name: str, field: str, limit: int = MAX_ARTIFACT_BYTES) -> tuple[dict, str]:
    data = read_local(workspace, name, ".json", limit, field)
    content = decode_text(data, field)
    check_depth(content)
    try:
        value = json.loads(
            content, object_pairs_hook=no_duplicate_members,
            parse_float=reject_non_integer, parse_constant=reject_non_integer,
        )
    except (ValueError, RecursionError):
        raise ResearchError(f"{field}: nieprawidłowy JSON") from None
    if not isinstance(value, dict):
        raise ResearchError(f"{field}: wymagany obiekt JSON")
    return value, sha256(data).hexdigest()


def require_identity(data: dict, identity: dict, field: str) -> None:
    if type(data.get("schema_version")) is not int or data["schema_version"] != identity["schema_version"]:
        raise ResearchError(f"{field}.schema_version: nieobsługiwana wersja")
    if data.get("run_id") != identity["run_id"]:
        raise ResearchError(f"{field}.run_id: niezgodny identyfikator przebiegu")


def require_match(actual, expected, field: str) -> None:
    # JSON comparison preserves the distinction between booleans and integers.
    if json.dumps(actual, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ResearchError(f"{field}: niespójny artefakt")


def validate_contents(
    snapshot_root: Path, identity: dict, documents: dict, *, reviewed_manifest: dict | None = None,
) -> tuple[dict, list, list, dict]:
    package = documents["research-package.json"]
    ai = identity["schema_version"] == AI_PACKAGE_VERSION
    record(package, "package", (
        "schema_version run_id project_id topic educational_goal audience target_languages "
        "research_questions scope reporting technical_status review_status handoff_status purpose "
        "sources claims technical_report limitations manual_review"
    ) + (" ai_provenance production_handoff_allowed" if ai else ""))
    sources = items(documents["sources.json"].get("sources"), "sources", 0, 32)
    claims = items(documents["claims.json"].get("claims"), "claims", 0, 128)
    source_metadata = []
    for source in sources:
        record(source, "source", (
            "source_id title author source_type language url published_on acquired_on sha256 "
            "rights provenance metadata_review snapshot bytes metadata_status"
        ))
        metadata = {key: value for key, value in source.items() if key not in {"snapshot", "bytes", "metadata_status"}}
        metadata["local_path"] = source["snapshot"]
        source_metadata.append(metadata)
    claim_metadata = []
    for claim in claims:
        record(claim, "claim", (
            "claim_id text question_id source_ids evidence assessment notes discrepancies evidence_status verification_status"
        ))
        claim_metadata.append({
            key: value for key, value in claim.items() if key not in {"evidence_status", "verification_status"}
        })
    manifest = validate_manifest({
        **{key: package[key] for key in (
            "project_id", "topic", "educational_goal", "audience", "target_languages",
            "research_questions", "scope", "reporting",
        )},
        "schema_version": 1, "sources": source_metadata, "claims": claim_metadata,
    })
    if ai:
        require_match(manifest, reviewed_manifest, "reviewed research manifest")
        require_match(package_purpose(sources), "demonstration", "ai research purpose")
    texts = {}
    total = 0
    for source in sources:
        source_id = source["source_id"]
        snapshot = f"snapshots/source-{source_id}.txt"
        require_match(source["snapshot"], snapshot, "source.snapshot")
        data = read_local(snapshot_root, snapshot, ".txt",
                          min(SOURCE_BYTES, TOTAL_SOURCE_BYTES - total), "source.snapshot")
        if not data or sha256(data).hexdigest() != source["sha256"]:
            raise ResearchError("source.snapshot: niezgodna suma kontrolna lub pusta kopia")
        require_match(source["bytes"], len(data), "source.bytes")
        require_match(source["metadata_status"], "reviewed" if source["metadata_review"] else "declared",
                      "source.metadata_status")
        texts[source_id] = decode_text(data, "source.snapshot")
        total += len(data)

    questions = manifest["research_questions"]
    require_match(claims, resolve_claims(claim_metadata, texts), "claims")
    issues = review_issues(questions, sources, claims)
    require_match(documents["sources.json"], {**identity, "sources": sources}, "sources")
    require_match(documents["claims.json"], {**identity, "claims": claims}, "claims")
    require_match(documents["technical-report.json"],
                  technical_report(identity, questions, sources, claims, issues), "technical-report")
    require_match(documents["review.json"], {
        **identity, "status": REVIEW_STATUS,
        "package": f"output/{identity['run_id']}/research-package.json", "issues": issues,
    }, "review")
    require_match(package, package_payload(
        manifest, identity, sources, issues, ai_provenance=package["ai_provenance"] if ai else None,
    ), "package")
    return package, sources, claims, texts


def validate_decision(decision: dict, package: ResearchPackage, claim: Mapping) -> None:
    record(decision, "approval", "schema_version run_id claim_id bundle_sha256 purpose reviewer decision date rationale")
    require_identity(decision, {"schema_version": APPROVAL_VERSION, "run_id": package.brief["run_id"]}, "approval")
    require_match(decision["claim_id"], claim["claim_id"], "approval.claim_id")
    require_match(decision["purpose"], package.brief["purpose"], "approval.purpose")
    if decision["bundle_sha256"] != package.bundle_sha256:
        raise ResearchError("approval.bundle_sha256: decyzja dotyczy innej wersji pakietu")
    string(decision["reviewer"], "approval.reviewer", 160)
    iso_date(decision["date"], "approval.date")
    string(decision["rationale"], "approval.rationale", 2000)
    choice(decision["decision"], "approval.decision", ("approved", "rejected"))
    if decision["decision"] == "approved":
        blocker = _approval_blocker(claim)
        if blocker is not None:
            raise ResearchError(blocker)


def _read_approvals(workspace: Path, run_id: str, claims: list[dict]) -> dict[str, dict]:
    relative = f"review/{run_id}/approvals"
    directory = workspace / relative
    try:
        local_directory(directory, "approvals")
    except FileNotFoundError:
        return {}
    claim_ids = {f"claim-{claim['claim_id']}.json": claim["claim_id"] for claim in claims}
    approvals = {}
    for path in directory.iterdir():
        if path.suffix != ".json":
            continue
        if path.name not in claim_ids:
            raise ResearchError("approval: rekord nieznanego twierdzenia")
        decision, _ = read_object(workspace, f"{relative}/{path.name}", "approval", MAX_APPROVAL_BYTES)
        approvals[claim_ids[path.name]] = decision
    return approvals


def validate_package(workspace: Path, run_id: str, *, required_version: int | None = None) -> ResearchPackage:
    """Load a completed bundle and check live provenance and approval records."""
    run_identity(run_id)
    try:
        workspace = local_workspace(workspace)
        index, digest = read_object(workspace, f"input/research/{run_id}/research-index.json", "index")
        version = index.get("schema_version")
        if type(version) is not int or version not in (PACKAGE_VERSION, AI_PACKAGE_VERSION) or (
            required_version is not None and version != required_version
        ):
            raise ResearchError("index.schema_version: nieobsługiwana wersja")
        identity = run_identity(run_id, version=version)
        require_identity(index, identity, "index")
        record(index, "index", "schema_version run_id package technical_status review_status handoff_status sha256")
        require_match(index["package"], f"output/{run_id}/research-package.json", "index.package")
        require_match(index["technical_status"], "passed", "index.technical_status")
        require_match(index["review_status"], REVIEW_STATUS, "index.review_status")
        require_match(index["handoff_status"], HANDOFF_STATUS, "index.handoff_status")
        hashes = record(index["sha256"], "index.sha256", " ".join((*OUTPUT_FILES, "review.json")))
        documents = {}
        for name in hashes:
            root = "review" if name == "review.json" else "output"
            document, actual = read_object(workspace, f"{root}/{run_id}/{name}", name)
            require_identity(document, identity, name)
            if actual != hashes[name]:
                raise ResearchError(f"{name}: niezgodna suma kontrolna")
            documents[name] = document
        reviewed_manifest = None
        if version == AI_PACKAGE_VERSION:
            from ..ai_proposals.handoff import RESEARCH, replay_input

            reviewed_manifest = replay_input(workspace, RESEARCH, documents["research-package.json"].get("ai_provenance"))
        brief, sources, claims, texts = validate_contents(
            local_workspace(workspace / "output" / run_id), identity, documents, reviewed_manifest=reviewed_manifest,
        )
        approvals = _read_approvals(workspace, run_id, claims)
        package = ResearchPackage(brief, sources, claims, texts, digest, approvals)
        for claim in package.claims:
            decision = approvals.get(claim["claim_id"])
            if decision is not None:
                validate_decision(decision, package, claim)
        return package
    except PermissionError:
        raise DependencyUnavailable("package: brak dostępu do artefaktów") from None
    except OSError:
        raise ResearchError("package: nie można bezpiecznie odczytać artefaktów") from None
