"""Strict, bounded interpretation of simulated LLM Response v1 content."""

import json
from enum import StrEnum

from ..llm.contracts import FinishReason, LLMResponse, MAX_OUTPUT_CHARS, Status
from ..research.manifest import check_depth, no_duplicate_members, reject_non_integer
from ..research.validation import ResearchError, record

VERSION = 1
MAX_JSON_NODES = 2048
MAX_JSON_BYTES = 4 * MAX_OUTPUT_CHARS


class Code(StrEnum):
    LLM = "llm_execution"
    TRUNCATED = "truncated"
    JSON = "invalid_json"
    CONTRACT = "invalid_contract"
    REFERENCE = "invalid_reference"
    STALE = "stale_dependencies"
    INTEGRITY = "package_integrity"
    STORAGE = "storage_error"


class ProposalError(ValueError):
    """Report only fixed codes and contract-defined LLM errors."""

    def __init__(self, code: Code, *, llm_error=None):
        self.code = code
        self.llm_error = llm_error
        super().__init__(f"{code}/{llm_error}" if llm_error is not None else str(code))


def _integer(value: str) -> int:
    if len(value) > 20:
        raise ValueError
    return int(value)


def _check_nodes(value: object) -> None:
    pending = [value]
    count = 0
    while pending:
        node = pending.pop()
        count += 1
        if isinstance(node, dict):
            pending.extend(node.keys())
            pending.extend(node.values())
        elif isinstance(node, list):
            pending.extend(node)
        if count + len(pending) > MAX_JSON_NODES:
            raise ValueError


def parse_response(response: LLMResponse, *, kind: str) -> dict:
    if response.status is Status.ERROR:
        raise ProposalError(Code.LLM, llm_error=response.error)
    if response.finish_reason is FinishReason.LENGTH:
        raise ProposalError(Code.TRUNCATED)
    try:
        content = response.content
        if len(content) > MAX_OUTPUT_CHARS or len(content.encode("utf-8")) > MAX_JSON_BYTES:
            raise ValueError
        check_depth(content)
        value = json.loads(
            content, object_pairs_hook=no_duplicate_members, parse_int=_integer,
            parse_constant=reject_non_integer, parse_float=reject_non_integer,
        )
        _check_nodes(value)
    except (ValueError, RecursionError, ResearchError):
        raise ProposalError(Code.JSON) from None
    try:
        record(value, "proposal_response", "schema_version kind content")
        if type(value["schema_version"]) is not int or value["schema_version"] != VERSION or value["kind"] != kind:
            raise ResearchError("proposal_response: incompatible schema")
    except ResearchError:
        raise ProposalError(Code.CONTRACT) from None
    return value["content"]
