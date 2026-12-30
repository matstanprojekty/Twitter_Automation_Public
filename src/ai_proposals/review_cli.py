"""Explicit operator commands for AI Proposal Review & Import."""

import argparse
import json
import sys
from pathlib import Path

from ..research.providers import local_workspace, read_local
from ..research.validation import ResearchError
from . import review
from .review_contracts import MAX_BYTES, parse_document
from .structured import ProposalError

READ_COMMANDS = {"show": review.show, "register": review.register, "status": review.status, "history": review.history}


def _operator_arguments(parser):
    parser.add_argument("--operator-id", required=True, help="Declared operator identifier")
    parser.add_argument("--date", required=True, help="Operator date (YYYY-MM-DD)")
    parser.add_argument("--rationale", required=True)
    parser.add_argument("--simulated", action="store_true", help="Mark a simulated operator action")


def _operator(args):
    return {key: getattr(args, key) for key in ("operator_id", "date", "rationale", "simulated")}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Review simulated AI proposals in a local workspace.")
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    commands = parser.add_subparsers(dest="command", required=True)
    for name in (*READ_COMMANDS, "validate-revision", "revise", "approve", "reject", "revoke",
                 "prepare-import", "validate-import"):
        command = commands.add_parser(name)
        command.add_argument("proposal_id")
        if name not in READ_COMMANDS and name != "validate-import":
            command.add_argument("--state-sha256", required=True)
        if name in ("validate-revision", "revise"):
            command.add_argument("content", type=Path, help="JSON file containing only the edited content object")
        if name in ("approve", "reject", "revoke"):
            command.add_argument("--revision-id", required=True)
            command.add_argument("--content-sha256", required=True)
        if name in ("revise", "approve", "reject", "revoke"):
            _operator_arguments(command)
        if name == "validate-import":
            command.add_argument("package", type=Path, help="Reviewed Import Package JSON")
    args = parser.parse_args(argv)
    target = (args.workspace, args.proposal_id)
    try:
        if args.command in READ_COMMANDS:
            result = READ_COMMANDS[args.command](*target)
        elif args.command in ("validate-revision", "revise"):
            parent = local_workspace(args.content.parent)
            content = parse_document(read_local(parent, args.content.name, ".json", MAX_BYTES, "content"))
            if args.command == "revise":
                result = review.revise(*target, content, expected_state_sha256=args.state_sha256,
                                       operator=_operator(args))
            else:
                result = review.validate_revision(*target, content, expected_state_sha256=args.state_sha256)
        elif args.command in ("approve", "reject", "revoke"):
            result = review.decide(
                *target, expected_state_sha256=args.state_sha256, revision_id=args.revision_id,
                content_sha256=args.content_sha256, action=args.command, operator=_operator(args),
            )
        elif args.command == "prepare-import":
            path = review.prepare_import(*target, expected_state_sha256=args.state_sha256)
            result = {"package": str(path)}
        else:
            result = review.validate_import(*target, args.package)
        print(json.dumps(result, indent=2))
    except (ResearchError, ProposalError) as exc:
        print(exc, file=sys.stderr)
        return 1
    except OSError:
        print("Local workspace or file is unavailable.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
