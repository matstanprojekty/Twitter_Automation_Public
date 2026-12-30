"""Print synthetic PL and EN examples without creating production artifacts."""

import argparse
import json
from dataclasses import asdict

from .contracts import ExecutionScope, Language, LLMRequest, LLMResponse, Message, Purpose, Role, Sensitivity
from .mock import MockProvider, Scenario
from .provider import ProviderRegistry, execute

_PROMPTS = {
    Language.POLISH: "Przygotuj propozycję porównania NAS i SAN.",
    Language.ENGLISH: "Propose a comparison of NAS and SAN.",
}


def run_demo(scenario: Scenario = Scenario.SUCCESS) -> tuple[LLMResponse, ...]:
    provider = MockProvider(scenario)
    registry = ProviderRegistry()
    registry.register(provider)
    return tuple(
        execute(LLMRequest(
            schema_version=1,
            request_id=f"nas-san-{language}-{purpose}",
            provider_id=provider.configuration.provider_id,
            model_id=provider.configuration.model_ids[0],
            purpose=purpose,
            language=language,
            messages=(Message(role=Role.USER, content=prompt),),
            timeout_ms=1000,
            max_output_chars=500,
            sensitivity=Sensitivity.SYNTHETIC,
            execution_scope=ExecutionScope.OFFLINE_TEST,
        ), registry)
        for language, prompt in _PROMPTS.items()
        for purpose in Purpose
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=tuple(Scenario), default=Scenario.SUCCESS)
    args = parser.parse_args(argv)
    scenario = Scenario(args.scenario)
    print(json.dumps({
        "simulation": True,
        "scenario": scenario,
        "responses": [asdict(response) for response in run_demo(scenario)],
    }, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
