"""Production Manifest v1 and the local execution graph."""

import re
from hashlib import sha256

from ..research.package import run_identity
from ..research.providers import local_parts
from ..research.validation import ResearchError, choice, identifier, iso_date, record, string
from ..subtitles.package import json_bytes

VERSION = 1
ENGINES = ("research", "script", "graphics", "audio", "subtitles", "media", "qa")
APPROVALS = ("research_review", "script_review", "final_review")
DEPENDENCIES = {
    "research": (),
    "research_review": ("research",),
    "script": ("research_review",),
    "script_review": ("script",),
    "graphics": ("script_review",),
    "audio": ("script_review",),
    "assembly": ("graphics", "audio"),
    "subtitles": ("assembly",),
    "media": ("assembly", "subtitles"),
    "qa": ("media",),
    "final_review": ("qa",),
}


def technical_pass(validation):
    return (isinstance(validation, dict)
            and validation.get("technical_status") in ("PASS", "WARNING")
            and validation.get("full_scope_checked") is True
            and validation.get("required_checks_complete") is True
            and validation.get("production_handoff_allowed") is False)


def validate_manifest(document: dict) -> dict:
    record(document, "production_manifest",
           "schema_version project_id run_id topic language purpose audience target_format "
           "inputs required_stages required_approvals")
    if type(document["schema_version"]) is not int or document["schema_version"] != VERSION:
        raise ResearchError("production_manifest.schema_version: expected 1")
    identifier(document["project_id"], "project_id")
    run_identity(document["run_id"])
    choice(document["language"], "language", ("pl-PL", "en-US", "en-GB"))
    choice(document["purpose"], "purpose", ("production", "demonstration"))
    choice(document["target_format"], "target_format", ("educational_video",))
    for key in ("topic", "audience"):
        string(document[key], key, 500)
    if document["required_stages"] != list(ENGINES) or document["required_approvals"] != list(APPROVALS):
        raise ResearchError("Production Manifest v1 requires all stages and approval points in contract order")
    inputs = record(document["inputs"], "inputs", "research script graphics audio subtitles")
    research = inputs["research"]
    if isinstance(research, str):
        local_parts(research, ".json", "inputs.research")
    else:
        record(research, "inputs.research", "import_run_id")
        run_identity(research["import_run_id"])
    for key in ("script", "graphics", "audio", "subtitles"):
        local_parts(inputs[key], ".json", f"inputs.{key}")
    return document


def validate_script_approval(decision: object, expected: dict) -> dict:
    envelope = record(decision, "script_approval", "record sha256")
    payload = record(envelope["record"], "script_approval.record",
                     "schema_version run_id purpose script_run_id script_sha256 research_review_attempt "
                     "decision reviewer rationale date")
    if type(payload["schema_version"]) is not int or payload["schema_version"] != 1:
        raise ResearchError("SCRIPT_APPROVAL_VERSION: expected Script Approval v1")
    for key in ("run_id", "script_run_id", "research_review_attempt"):
        run_identity(payload[key])
    if not isinstance(payload["script_sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", payload["script_sha256"]):
        raise ResearchError("SCRIPT_APPROVAL_DIGEST: expected lowercase SHA-256")
    choice(payload["purpose"], "purpose", ("demonstration", "production"))
    choice(payload["decision"], "decision", ("approved", "rejected", "revoked"))
    string(payload["reviewer"], "reviewer", 150)
    string(payload["rationale"], "rationale", 2000)
    iso_date(payload["date"], "decision_date")
    if envelope["sha256"] != sha256(json_bytes(payload)).hexdigest():
        raise ResearchError("SCRIPT_APPROVAL_DIGEST: editorial record digest differs")
    if any(payload[key] != value for key, value in expected.items()):
        raise ResearchError("SCRIPT_APPROVAL_TARGET: editorial approval targets another version or run")
    return payload
