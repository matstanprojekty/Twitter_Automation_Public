"""Versioned, immutable contracts for the text-only LLM boundary."""

import math
import re
from dataclasses import dataclass, field, replace
from enum import StrEnum

MAX_MESSAGES = 32
MAX_INPUT_CHARS = 32_000
MAX_OUTPUT_CHARS = 16_000
MAX_TIMEOUT_MS = 60_000
MAX_METRIC = 2**63 - 1
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


class ContractError(ValueError):
    """A validation error containing a schema field name only."""


def _require(condition: bool, name: str) -> None:
    if not condition:
        raise ContractError(name)


def _version(version: int) -> None:
    _require(type(version) is int and version == 1, "schema_version")


def _identifier(value: str, name: str) -> None:
    _require(type(value) is str and IDENTIFIER.fullmatch(value) is not None, name)


def _integer(value: int, low: int, high: int, name: str) -> None:
    _require(type(value) is int and low <= value <= high, name)


def _text(value: str, limit: int, name: str) -> None:
    _require(type(value) is str and 0 < len(value) <= limit and bool(value.strip()), name)
    _require(all(char.isprintable() or char in "\t\n\r" for char in value), name)


class Purpose(StrEnum):
    RESEARCH_PROPOSAL = "research_proposal"
    SCRIPT_PROPOSAL = "script_proposal"


class Language(StrEnum):
    POLISH = "pl-PL"
    ENGLISH = "en-US"


class Role(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"


class Sensitivity(StrEnum):
    SYNTHETIC = "synthetic"
    PUBLIC = "public"
    INTERNAL = "internal"
    RESTRICTED = "restricted"


class ExecutionScope(StrEnum):
    OFFLINE_TEST = "offline_test"
    LOCAL_INFERENCE = "local_inference"
    CLOUD_INFERENCE = "cloud_inference"


class ProviderKind(StrEnum):
    TEST = "test"
    LOCAL = "local"
    CLOUD = "cloud"


class Origin(StrEnum):
    SIMULATED = "simulated"
    INFERENCE = "inference"
    DISPATCHER = "dispatcher"


class Status(StrEnum):
    SUCCESS = "success"
    ERROR = "error"


class FinishReason(StrEnum):
    STOP = "stop"
    LENGTH = "length"


class ErrorCode(StrEnum):
    INVALID_REQUEST = "invalid_request"
    UNKNOWN_PROVIDER = "unknown_provider"
    UNAVAILABLE = "unavailable"
    TIMEOUT = "timeout"
    LIMIT_EXCEEDED = "limit_exceeded"
    POLICY_DENIED = "policy_denied"
    INVALID_RESPONSE = "invalid_response"
    EXECUTION_FAILED = "execution_failed"


class MetricStatus(StrEnum):
    MEASURED = "measured"
    ESTIMATED = "estimated"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True, kw_only=True)
class Message:
    role: Role
    content: str = field(repr=False)

    def __post_init__(self) -> None:
        _require(type(self.role) is Role, "messages.role")
        _text(self.content, MAX_INPUT_CHARS, "messages.content")


@dataclass(frozen=True, slots=True, kw_only=True)
class GenerationParameters:
    temperature: float | None = None
    top_p: float | None = None

    def __post_init__(self) -> None:
        for name, value in (("temperature", self.temperature), ("top_p", self.top_p)):
            if value is not None:
                _require(type(value) in (float, int), name)
        if self.temperature is not None:
            _require(0 <= self.temperature <= 2 and math.isfinite(self.temperature), "temperature")
        if self.top_p is not None:
            _require(0 < self.top_p <= 1 and math.isfinite(self.top_p), "top_p")


@dataclass(frozen=True, slots=True, kw_only=True)
class LLMRequest:
    schema_version: int
    request_id: str
    provider_id: str
    model_id: str
    purpose: Purpose
    language: Language
    messages: tuple[Message, ...] = field(repr=False)
    timeout_ms: int
    max_output_chars: int
    sensitivity: Sensitivity
    execution_scope: ExecutionScope
    generation: GenerationParameters | None = None

    def __post_init__(self) -> None:
        _version(self.schema_version)
        _identifier(self.request_id, "request_id")
        _identifier(self.provider_id, "provider_id")
        _identifier(self.model_id, "model_id")
        _require(type(self.purpose) is Purpose, "purpose")
        _require(type(self.language) is Language, "language")
        _require(type(self.sensitivity) is Sensitivity, "sensitivity")
        _require(type(self.execution_scope) is ExecutionScope, "execution_scope")
        _require(self.generation is None or type(self.generation) is GenerationParameters, "generation")
        _integer(self.timeout_ms, 1, MAX_TIMEOUT_MS, "timeout_ms")
        _integer(self.max_output_chars, 1, MAX_OUTPUT_CHARS, "max_output_chars")
        _require(type(self.messages) is tuple and 1 <= len(self.messages) <= MAX_MESSAGES, "messages")
        _require(all(type(message) is Message for message in self.messages), "messages")
        _require(any(message.role is Role.USER for message in self.messages), "messages.user")
        _require(sum(len(message.content) for message in self.messages) <= MAX_INPUT_CHARS, "messages.content")


def _options(values: tuple, item_type: type, name: str) -> None:
    _require(type(values) is tuple and 1 <= len(values) <= 32, name)
    _require(all(type(value) is item_type for value in values), name)
    _require(len(set(values)) == len(values), name)


@dataclass(frozen=True, slots=True, kw_only=True)
class ProviderConfiguration:
    schema_version: int
    provider_id: str
    kind: ProviderKind
    model_ids: tuple[str, ...]
    languages: tuple[Language, ...]
    purposes: tuple[Purpose, ...]
    requires_network: bool
    paid: bool
    supports_generation_parameters: bool
    max_timeout_ms: int = MAX_TIMEOUT_MS
    max_output_chars: int = MAX_OUTPUT_CHARS

    def __post_init__(self) -> None:
        _version(self.schema_version)
        _identifier(self.provider_id, "provider_id")
        _require(type(self.kind) is ProviderKind, "kind")
        _options(self.model_ids, str, "model_ids")
        for model_id in self.model_ids:
            _identifier(model_id, "model_ids")
        _options(self.languages, Language, "languages")
        _options(self.purposes, Purpose, "purposes")
        _require(type(self.requires_network) is bool, "requires_network")
        _require(type(self.paid) is bool, "paid")
        _require(type(self.supports_generation_parameters) is bool, "supports_generation_parameters")
        _integer(self.max_timeout_ms, 1, MAX_TIMEOUT_MS, "max_timeout_ms")
        _integer(self.max_output_chars, 1, MAX_OUTPUT_CHARS, "max_output_chars")
        _require(self.kind is not ProviderKind.TEST or not (self.requires_network or self.paid), "kind")
        _require(self.kind is not ProviderKind.CLOUD or self.requires_network, "requires_network")


@dataclass(frozen=True, slots=True, kw_only=True)
class Metric:
    status: MetricStatus = MetricStatus.UNAVAILABLE
    value: int | None = None

    def __post_init__(self) -> None:
        _require(type(self.status) is MetricStatus, "metric.status")
        if self.status is MetricStatus.UNAVAILABLE:
            _require(self.value is None, "metric.value")
        else:
            _integer(self.value, 0, MAX_METRIC, "metric.value")


@dataclass(frozen=True, slots=True, kw_only=True)
class ExecutionMetadata:
    input_tokens: Metric = field(default_factory=Metric)
    output_tokens: Metric = field(default_factory=Metric)
    duration_ns: Metric = field(default_factory=Metric)
    cost_micros: Metric = field(default_factory=Metric)
    cost_currency: str | None = None

    def __post_init__(self) -> None:
        for name in ("input_tokens", "output_tokens", "duration_ns", "cost_micros"):
            _require(type(getattr(self, name)) is Metric, name)
        if self.cost_micros.status is MetricStatus.UNAVAILABLE:
            _require(self.cost_currency is None, "cost_currency")
        else:
            _require(type(self.cost_currency) is str and re.fullmatch(r"[A-Z]{3}", self.cost_currency)
                     is not None, "cost_currency")


@dataclass(frozen=True, slots=True, kw_only=True)
class LLMResponse:
    schema_version: int
    request_id: str
    provider_id: str
    model_id: str
    origin: Origin
    status: Status
    content: str | None = field(default=None, repr=False)
    finish_reason: FinishReason | None = None
    error: ErrorCode | None = None
    metadata: ExecutionMetadata = field(default_factory=ExecutionMetadata)

    def __post_init__(self) -> None:
        _version(self.schema_version)
        _identifier(self.request_id, "request_id")
        _identifier(self.provider_id, "provider_id")
        _identifier(self.model_id, "model_id")
        _require(type(self.origin) is Origin, "origin")
        _require(type(self.status) is Status, "status")
        _require(type(self.metadata) is ExecutionMetadata, "metadata")
        if self.status is Status.SUCCESS:
            _require(self.origin is not Origin.DISPATCHER, "origin")
            _text(self.content, MAX_OUTPUT_CHARS, "content")
            _require(type(self.finish_reason) is FinishReason, "finish_reason")
            _require(self.error is None, "error")
        else:
            _require(self.content is None and self.finish_reason is None, "content/finish_reason")
            _require(type(self.error) is ErrorCode, "error")
        if self.origin is not Origin.INFERENCE:
            _require(self.metadata.cost_micros.status is MetricStatus.UNAVAILABLE, "cost_micros")
            for metric in (self.metadata.input_tokens, self.metadata.output_tokens):
                _require(metric.status is not MetricStatus.MEASURED, "token usage")
                if self.origin is Origin.DISPATCHER:
                    _require(metric.status is MetricStatus.UNAVAILABLE, "token usage")


def snapshot_configuration(configuration: ProviderConfiguration) -> ProviderConfiguration:
    """Rebuild a declaration whose fields contain only scalar and tuple values."""
    _require(type(configuration) is ProviderConfiguration, "configuration")
    try:
        return replace(configuration)
    except AttributeError:
        raise ContractError("configuration") from None


def snapshot_request(request: LLMRequest) -> LLMRequest:
    """Rebuild and validate the request and its nested values before execution."""
    _require(type(request) is LLMRequest, "request")
    try:
        messages = request.messages
        generation = request.generation
        _require(type(messages) is tuple and 1 <= len(messages) <= MAX_MESSAGES, "messages")
        _require(all(type(message) is Message for message in messages), "messages")
        _require(generation is None or type(generation) is GenerationParameters, "generation")
        return replace(
            request,
            messages=tuple(replace(message) for message in messages),
            generation=replace(generation) if generation is not None else None,
        )
    except AttributeError:
        raise ContractError("request") from None


def snapshot_response(response: LLMResponse) -> LLMResponse:
    """Rebuild and validate adapter-owned data before using or normalizing it."""
    _require(type(response) is LLMResponse, "response")
    try:
        metadata = response.metadata
        _require(type(metadata) is ExecutionMetadata, "metadata")
        metrics = {}
        for name in ("input_tokens", "output_tokens", "duration_ns", "cost_micros"):
            metric = getattr(metadata, name)
            _require(type(metric) is Metric, name)
            metrics[name] = replace(metric)
        return replace(response, metadata=replace(metadata, **metrics))
    except AttributeError:
        raise ContractError("response") from None
