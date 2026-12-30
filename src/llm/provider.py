"""Explicit provider registration and one policy-checked call per request."""

from collections.abc import Callable
from dataclasses import replace
from threading import Lock
from time import monotonic_ns
from typing import Protocol

from .contracts import (
    ContractError,
    ErrorCode,
    ExecutionMetadata,
    ExecutionScope,
    LLMRequest,
    LLMResponse,
    Metric,
    MetricStatus,
    Origin,
    ProviderConfiguration,
    ProviderKind,
    Sensitivity,
    Status,
    snapshot_configuration,
    snapshot_request,
    snapshot_response,
)


class LLMProvider(Protocol):
    @property
    def configuration(self) -> ProviderConfiguration:
        """Return a static capability declaration without activating the provider."""
        ...

    def generate(self, request: LLMRequest) -> LLMResponse:
        """Generate a candidate response or return a normalized error."""
        ...


class ProviderRegistry:
    """Thread-safe registry for trusted, explicitly supplied in-process adapters."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._entries: dict[str, tuple[ProviderConfiguration, Callable[[LLMRequest], LLMResponse]]] = {}

    def register(self, provider: LLMProvider) -> None:
        config = snapshot_configuration(provider.configuration)
        generate = provider.generate
        if not callable(generate):
            raise ContractError("generate")
        with self._lock:
            if config.provider_id in self._entries:
                raise ContractError("duplicate provider_id")
            self._entries[config.provider_id] = (config, generate)

    def configuration(self, provider_id: str) -> ProviderConfiguration:
        return snapshot_configuration(self._resolve(provider_id)[0])

    def _resolve(self, provider_id: str) -> tuple[ProviderConfiguration, Callable[[LLMRequest], LLMResponse]]:
        if type(provider_id) is not str:
            raise ContractError("unknown provider_id")
        with self._lock:
            entry = self._entries.get(provider_id)
        if entry is None:
            raise ContractError("unknown provider_id")
        return entry


def _permitted(request: LLMRequest, config: ProviderConfiguration) -> bool:
    return (
        request.execution_scope is ExecutionScope.OFFLINE_TEST
        and request.sensitivity is Sensitivity.SYNTHETIC
        and config.kind is ProviderKind.TEST
        and not config.requires_network
        and not config.paid
    )


def _failure(request: LLMRequest, error: ErrorCode, duration: Metric | None = None) -> LLMResponse:
    return LLMResponse(
        schema_version=1,
        request_id=request.request_id,
        provider_id=request.provider_id,
        model_id=request.model_id,
        origin=Origin.DISPATCHER,
        status=Status.ERROR,
        error=error,
        metadata=ExecutionMetadata(duration_ns=duration if duration is not None else Metric()),
    )


def execute(request: LLMRequest, registry: ProviderRegistry) -> LLMResponse:
    """Return a checked proposal or a provider-independent failure."""
    request = snapshot_request(request)
    try:
        config, generate = registry._resolve(request.provider_id)
    except ContractError:
        return _failure(request, ErrorCode.UNKNOWN_PROVIDER)
    if not _permitted(request, config):
        return _failure(request, ErrorCode.POLICY_DENIED)
    if (request.model_id not in config.model_ids or request.purpose not in config.purposes
            or request.language not in config.languages
            or (request.generation is not None and not config.supports_generation_parameters)):
        return _failure(request, ErrorCode.INVALID_REQUEST)
    if request.timeout_ms > config.max_timeout_ms or request.max_output_chars > config.max_output_chars:
        return _failure(request, ErrorCode.LIMIT_EXCEEDED)

    adapter_request = snapshot_request(request)
    started = monotonic_ns()
    error = None
    response = None
    try:
        response = generate(adapter_request)
    except TimeoutError:
        error = ErrorCode.TIMEOUT
    except ContractError:
        error = ErrorCode.INVALID_RESPONSE
    except Exception:
        error = ErrorCode.EXECUTION_FAILED
    duration = Metric(status=MetricStatus.MEASURED, value=monotonic_ns() - started)
    if duration.value >= request.timeout_ms * 1_000_000:
        return _failure(request, ErrorCode.TIMEOUT, duration)
    if error is not None:
        return _failure(request, error, duration)
    try:
        response = snapshot_response(response)
        if (response.origin is not Origin.SIMULATED or response.request_id != request.request_id
                or response.provider_id != request.provider_id or response.model_id != request.model_id
                or response.error in (ErrorCode.POLICY_DENIED, ErrorCode.UNKNOWN_PROVIDER)):
            return _failure(request, ErrorCode.INVALID_RESPONSE, duration)
        if response.content is not None and len(response.content) > request.max_output_chars:
            return _failure(request, ErrorCode.LIMIT_EXCEEDED, duration)
        return replace(response, metadata=replace(response.metadata, duration_ns=duration))
    except ContractError:
        return _failure(request, ErrorCode.INVALID_RESPONSE, duration)
