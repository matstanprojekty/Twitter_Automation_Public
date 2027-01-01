"""Deterministic NAS vs. SAN proposal fixtures with explicit operator decisions."""

import argparse
import json
import sys
from pathlib import Path

from ..llm.contracts import (
    FinishReason, Language, LLMResponse, Origin, ProviderConfiguration, ProviderKind, Purpose, Status,
)
from ..llm.provider import ProviderRegistry
from ..research.demo import TEMPLATE
from ..research.validation import DependencyUnavailable
from ..script.demo import DEMO_VARIANTS, TEMPLATES
from .engine import CLAIM_FIELDS, SCRIPT_FIELDS, generate, load
from .structured import Code, ProposalError


class FixtureProvider:
    configuration = ProviderConfiguration(
        schema_version=1, provider_id="structured-fixture", model_ids=("nas-san-json-v1",),
        kind=ProviderKind.TEST, languages=tuple(Language), purposes=tuple(Purpose),
        requires_network=False, paid=False, supports_generation_parameters=False,
    )

    def __init__(self, content: str, finish_reason: FinishReason = FinishReason.STOP):
        self.content = content
        self.finish_reason = finish_reason

    def generate(self, request):
        return LLMResponse(
            schema_version=1, request_id=request.request_id, provider_id=request.provider_id,
            model_id=request.model_id, content=self.content, finish_reason=self.finish_reason,
            origin=Origin.SIMULATED, status=Status.SUCCESS,
        )


def fixture(purpose: Purpose, language: Language) -> dict:
    if purpose is Purpose.RESEARCH_PROPOSAL:
        template = json.loads((TEMPLATE / "nas-san.json").read_text(encoding="utf-8"))
        claim = {key: template["claims"][0][key] for key in CLAIM_FIELDS.split()}
        if language is Language.ENGLISH:
            claim["text"] = "NAS shares files while a SAN gives hosts access to block storage."
        content = {"claims": [claim]}
    else:
        name = dict(DEMO_VARIANTS)[language]
        template = json.loads((TEMPLATES / name).read_text(encoding="utf-8"))
        content = {key: template[key] for key in SCRIPT_FIELDS.split()}
        content["scenes"] = content["scenes"][:2]
        content["estimated_duration_seconds"] = 24
    return {"schema_version": 1, "kind": purpose, "content": content}


def submit(workspace, run_id, purpose, language, content, finish=FinishReason.STOP):
    registry = ProviderRegistry()
    registry.register(FixtureProvider(content, finish))
    return generate(
        workspace, run_id, purpose=purpose, language=language, registry=registry,
        provider_id="structured-fixture", model_id="nas-san-json-v1",
    )


def run_demo(workspace: Path, run_id: str) -> None:
    for purpose in Purpose:
        for language in Language:
            path = submit(workspace, run_id, purpose, language, json.dumps(fixture(purpose, language)))
            print(f"simulated {purpose} {language}: {path.parent.name}")
    language = Language.POLISH
    research_purpose = Purpose.RESEARCH_PROPOSAL
    script_purpose = Purpose.SCRIPT_PROPOSAL
    bad_quote = fixture(research_purpose, language)
    span = bad_quote["content"]["claims"][0]["evidence"][0]
    span["quote"] = "X" + span["quote"][1:]
    bad_source = fixture(research_purpose, language)
    bad_source["content"]["claims"][0]["source_ids"].append("invented")
    pending = fixture(script_purpose, language)
    pending["content"]["scenes"][1]["claim_ids"] = ["lun"]
    cases = (
        ("bad_quote", research_purpose, json.dumps(bad_quote), FinishReason.STOP, Code.REFERENCE),
        ("unknown_source", research_purpose, json.dumps(bad_source), FinishReason.STOP, Code.REFERENCE),
        ("unapproved_claim", script_purpose, json.dumps(pending), FinishReason.STOP, Code.REFERENCE),
        ("invalid_json", research_purpose, "{", FinishReason.STOP, Code.JSON),
        ("length_cutoff", research_purpose, '{"schema_version":', FinishReason.LENGTH, Code.TRUNCATED),
    )
    for name, purpose, content, finish, expected in cases:
        try:
            submit(workspace, run_id, purpose, language, content, finish)
        except ProposalError as exc:
            if exc.code is not expected:
                raise
            print(f"simulated {name}: {exc.code}")
        else:
            raise RuntimeError(f"Unexpected acceptance in demo case {name}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Uruchom lub sprawdź symulowane szkice NAS vs. SAN.")
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("run").add_argument("research_run_id")
    commands.add_parser("check").add_argument("proposal_id")
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            run_demo(args.workspace, args.research_run_id)
        else:
            proposal = load(args.workspace, args.proposal_id)["proposal"]
            print(f"simulated {proposal['proposal_id']}: {proposal['review_status']}")
    except (DependencyUnavailable, ProposalError) as exc:
        print(f"simulated: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
