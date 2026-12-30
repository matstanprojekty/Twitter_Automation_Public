"""Deterministic NAS vs. SAN fixtures with no inference or I/O."""

from enum import StrEnum

from .contracts import (
    ContractError,
    ErrorCode,
    ExecutionMetadata,
    FinishReason,
    Language,
    LLMRequest,
    LLMResponse,
    Metric,
    MetricStatus,
    Origin,
    ProviderConfiguration,
    ProviderKind,
    Purpose,
    Status,
)


class Scenario(StrEnum):
    SUCCESS = "success"
    INVALID_RESULT = "invalid_result"
    UNAVAILABLE = "unavailable"
    TIMEOUT = "timeout"
    LIMIT = "limit"
    MISSING_USAGE = "missing_usage"
    EXECUTION_ERROR = "execution_error"


_ERRORS = {
    Scenario.UNAVAILABLE: ErrorCode.UNAVAILABLE,
    Scenario.TIMEOUT: ErrorCode.TIMEOUT,
    Scenario.LIMIT: ErrorCode.LIMIT_EXCEEDED,
    Scenario.EXECUTION_ERROR: ErrorCode.EXECUTION_FAILED,
}

_TEXT = {
    (Language.POLISH, Purpose.RESEARCH_PROPOSAL):
        "Do sprawdzenia w źródłach: NAS udostępnia pliki, a SAN zapewnia dostęp blokowy.",
    (Language.ENGLISH, Purpose.RESEARCH_PROPOSAL):
        "Verify with sources: NAS shares files and SAN provides block-level access.",
    (Language.POLISH, Purpose.SCRIPT_PROPOSAL):
        "Scena demonstracyjna: porównaj folder współdzielony przez NAS z woluminem blokowym w SAN.",
    (Language.ENGLISH, Purpose.SCRIPT_PROPOSAL):
        "Demo scene: compare a folder shared by NAS with a block volume on a SAN.",
}


class MockProvider:
    configuration = ProviderConfiguration(
        schema_version=1,
        provider_id="mock",
        kind=ProviderKind.TEST,
        model_ids=("mock-nas-san-v1",),
        languages=tuple(Language),
        purposes=tuple(Purpose),
        requires_network=False,
        paid=False,
        supports_generation_parameters=False,
    )

    def __init__(self, scenario: Scenario = Scenario.SUCCESS) -> None:
        if type(scenario) is not Scenario:
            raise ContractError("scenario")
        self._scenario = scenario

    def generate(self, request: LLMRequest) -> LLMResponse:
        model_id = "unexpected-model" if self._scenario is Scenario.INVALID_RESULT else request.model_id
        error = _ERRORS.get(self._scenario)
        content = None
        metadata = ExecutionMetadata()
        if error is None:
            content = _TEXT[request.language, request.purpose]
            if self._scenario is not Scenario.MISSING_USAGE:
                # Illustrative word-count estimates from synthetic fixtures, not a tokenizer.
                metadata = ExecutionMetadata(
                    input_tokens=Metric(status=MetricStatus.ESTIMATED, value=sum(
                        len(message.content.split()) for message in request.messages
                    )),
                    output_tokens=Metric(status=MetricStatus.ESTIMATED, value=len(content.split())),
                )
        return LLMResponse(
            schema_version=1,
            request_id=request.request_id,
            provider_id=request.provider_id,
            model_id=model_id,
            origin=Origin.SIMULATED,
            status=Status.ERROR if error is not None else Status.SUCCESS,
            error=error,
            content=content,
            finish_reason=FinishReason.STOP if error is None else None,
            metadata=metadata,
        )
