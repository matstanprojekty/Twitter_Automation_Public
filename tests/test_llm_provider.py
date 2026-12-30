import contextlib
import io
import json
import os
import tempfile
import unittest
from concurrent.futures import Future
from dataclasses import fields, replace
from pathlib import Path
from threading import Barrier, Event, Thread
from unittest.mock import patch

from src.llm.contracts import (
    ContractError,
    ErrorCode,
    ExecutionMetadata,
    ExecutionScope,
    FinishReason,
    GenerationParameters,
    Language,
    LLMRequest,
    LLMResponse,
    Message,
    Metric,
    MetricStatus,
    Origin,
    ProviderKind,
    Purpose,
    Role,
    Sensitivity,
    Status,
)
from src.llm.demo import main, run_demo
from src.llm.mock import MockProvider, Scenario
from src.llm.provider import ProviderRegistry, execute


def restore_state(contract, **changes):
    contract.__setstate__([changes.get(field.name, getattr(contract, field.name)) for field in fields(contract)])


def request():
    return LLMRequest(
        schema_version=1,
        request_id="nas-san",
        provider_id="mock",
        model_id="mock-nas-san-v1",
        purpose=Purpose.RESEARCH_PROPOSAL,
        language=Language.ENGLISH,
        messages=(
            Message(role=Role.SYSTEM, content="Prepare an unverified proposal."),
            Message(role=Role.USER, content="Compare NAS and SAN."),
        ),
        timeout_ms=1000,
        max_output_chars=500,
        sensitivity=Sensitivity.SYNTHETIC,
        execution_scope=ExecutionScope.OFFLINE_TEST,
    )


class SpyProvider:
    def __init__(self, configuration=MockProvider.configuration, result=None, failure=None):
        self.configuration = configuration
        self.result = result
        self.failure = failure
        self.calls = []

    def generate(self, query):
        self.calls.append(query)
        if self.failure is not None:
            raise self.failure
        return self.result


class ContractTests(unittest.TestCase):
    def test_request_preserves_order_and_omits_contents_from_repr(self):
        query = request()
        self.assertEqual([message.role for message in query.messages], [Role.SYSTEM, Role.USER])
        self.assertNotIn(query.messages[1].content, repr(query))
        self.assertNotIn(query.messages[1].content, repr(query.messages[1]))
        with self.assertRaises(TypeError):
            replace(query, unexpected=True)

    def test_invalid_request_fields(self):
        query = request()
        for field, value in (
            ("schema_version", 2), ("schema_version", True), ("schema_version", 1.0),
            ("request_id", "../nas"), ("provider_id", ""), ("model_id", "x" * 65),
            ("purpose", "approve"), ("language", "en-US"), ("sensitivity", "unknown"),
            ("execution_scope", None), ("generation", {}), ("timeout_ms", True),
            ("timeout_ms", 0), ("timeout_ms", 60_001), ("max_output_chars", 16_001),
            ("max_output_chars", -1), ("messages", []), ("messages", ()),
            ("messages", (query.messages[0],)), ("messages", (query.messages[1],) * 33),
            ("messages", ("plain string",)),
        ):
            with self.subTest(field=field, value=value), self.assertRaises(ContractError):
                replace(query, **{field: value})

    def test_text_validation_and_aggregate_limit(self):
        for content in ("", " \n ", "a\x00b", "\ud800", "x" * 32_001, b"text"):
            with self.subTest(content_type=type(content)), self.assertRaises(ContractError):
                Message(role=Role.USER, content=content)
        long_message = Message(role=Role.USER, content="x" * 16_001)
        with self.assertRaises(ContractError):
            replace(request(), messages=(long_message, long_message))
        with self.assertRaises(ContractError):
            Message(role="tool", content="synthetic")

    def test_generation_parameters_are_strict_and_bounded(self):
        self.assertEqual(GenerationParameters(temperature=0, top_p=1).top_p, 1)
        for params in (
            {"temperature": True}, {"temperature": -1}, {"temperature": 2.1},
            {"temperature": float("nan")}, {"top_p": float("inf")}, {"top_p": 0},
            {"top_p": "1"}, {"top_p": 1.01},
        ):
            with self.subTest(params=params), self.assertRaises(ContractError):
                GenerationParameters(**params)

    def test_configuration_rejects_conflicting_flags_and_values(self):
        configuration = MockProvider.configuration
        for changes in (
            {"schema_version": 2}, {"kind": "test"}, {"paid": True}, {"requires_network": True},
            {"kind": ProviderKind.CLOUD}, {"requires_network": 0}, {"supports_generation_parameters": 1},
            {"model_ids": ()}, {"model_ids": ("same", "same")}, {"languages": ("en-US",)},
            {"purposes": []}, {"max_timeout_ms": 0}, {"max_output_chars": 16_001},
        ):
            with self.subTest(changes=changes), self.assertRaises(ContractError):
                replace(configuration, **changes)

    def test_success_and_error_response_invariants(self):
        success = MockProvider().generate(request())
        self.assertIs(success.finish_reason, FinishReason.STOP)
        self.assertNotIn(success.content, repr(success))
        failure = MockProvider(Scenario.UNAVAILABLE).generate(request())
        self.assertIs(failure.error, ErrorCode.UNAVAILABLE)
        with self.assertRaises(ContractError):
            replace(failure, error=None)
        with self.assertRaises(ContractError):
            replace(failure, content="partial")
        for changes in (
            {"schema_version": 2}, {"status": "success"}, {"content": ""},
            {"content": "x" * 16_001}, {"content": None}, {"finish_reason": None},
            {"error": ErrorCode.TIMEOUT}, {"origin": Origin.DISPATCHER}, {"metadata": {}},
        ):
            with self.subTest(changes=changes), self.assertRaises(ContractError):
                replace(success, **changes)

    def test_metadata_distinguishes_zero_unknown_and_estimated(self):
        measured = Metric(status=MetricStatus.MEASURED, value=0)
        estimated = Metric(status=MetricStatus.ESTIMATED, value=12)
        unknown = Metric()
        self.assertIsNone(unknown.value)
        self.assertNotEqual(unknown, measured)
        metadata = ExecutionMetadata(input_tokens=measured, output_tokens=estimated,
                                     cost_micros=measured, cost_currency="USD")
        response = replace(MockProvider().generate(request()), origin=Origin.INFERENCE, metadata=metadata)
        self.assertEqual(response.metadata.cost_micros.value, 0)
        with self.assertRaises(ContractError):
            replace(response, origin=Origin.SIMULATED)
        with self.assertRaises(ContractError):
            ExecutionMetadata(cost_currency="USD")
        with self.assertRaises(ContractError):
            ExecutionMetadata(cost_micros=estimated)
        with self.assertRaises(ContractError):
            ExecutionMetadata(cost_micros=estimated, cost_currency="usd")
        for metric in ({"value": 0}, {"status": MetricStatus.ESTIMATED},
                       {"status": MetricStatus.MEASURED, "value": False},
                       {"status": MetricStatus.MEASURED, "value": -1}):
            with self.subTest(metric=metric), self.assertRaises(ContractError):
                Metric(**metric)


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.registry = ProviderRegistry()
        self.query = request()
        self.response = MockProvider().generate(self.query)

    def test_explicit_registration_snapshots_config_without_execution(self):
        provider = SpyProvider(result=self.response)
        self.registry.register(provider)
        self.assertEqual(provider.calls, [])
        self.assertEqual(self.registry.configuration("mock"), MockProvider.configuration)
        provider.configuration = replace(provider.configuration, provider_id="other")
        self.assertEqual(self.registry.configuration("mock"), MockProvider.configuration)
        with self.assertRaises(ContractError):
            self.registry.configuration("other")
        with self.assertRaises(ContractError):
            self.registry.register(MockProvider())
        self.assertIs(execute(self.query, self.registry).status, Status.SUCCESS)
        self.assertEqual(provider.calls, [self.query])

    def test_concurrent_duplicate_preserves_the_winning_config_and_adapter(self):
        registry_lock = self.registry._lock
        contended = Event()
        ready = Barrier(2, action=contended.set, timeout=5)

        class ContendedLock:
            def __enter__(self):
                ready.wait()
                if not registry_lock.acquire(timeout=5):
                    raise TimeoutError("registry lock")

            def __exit__(self, *_):
                registry_lock.release()

        providers = tuple(
            SpyProvider(
                replace(MockProvider.configuration, max_output_chars=limit),
                result=replace(self.response, content=f"Synthetic result {limit}"),
            )
            for limit in (500, 600)
        )

        def register(provider):
            try:
                self.registry.register(provider)
            except ContractError as error:
                return provider, str(error)
            return provider, None

        with patch.object(self.registry, "_lock", ContendedLock()):
            results = self._run_concurrently(*(lambda provider=p: register(provider) for p in providers))
        self.assertTrue(contended.is_set())
        self.assertCountEqual([error for _, error in results], [None, "duplicate provider_id"])
        winner = next(provider for provider, error in results if error is None)
        loser = next(provider for provider, error in results if error is not None)
        self.assertEqual(self.registry.configuration("mock"), winner.configuration)
        self.assertEqual(execute(self.query, self.registry).content, winner.result.content)
        self.assertEqual(winner.calls, [self.query])
        self.assertEqual(loser.calls, [])

    def test_concurrent_distinct_registrations_allow_reads_and_adapter_callbacks(self):
        registry = self.registry
        registry.register(MockProvider())
        ready = Barrier(2, timeout=5)

        class LookupProvider:
            def __init__(self, provider_id):
                self.config = replace(MockProvider.configuration, provider_id=provider_id)

            @property
            def configuration(self):
                assert registry.configuration("mock") == MockProvider.configuration
                ready.wait()
                return self.config

            @property
            def generate(self):
                assert registry.configuration("mock") == MockProvider.configuration
                return self._generate

            def _generate(self, query):
                assert registry.configuration(query.provider_id) == self.config
                return MockProvider().generate(query)

        def register_and_execute(provider_id):
            provider = LookupProvider(provider_id)
            registry.register(provider)
            return provider.config, execute(replace(self.query, provider_id=provider_id), registry)

        results = self._run_concurrently(
            lambda: register_and_execute("first"),
            lambda: register_and_execute("second"),
        )
        self.assertEqual(registry.configuration("mock"), MockProvider.configuration)
        for config, response in results:
            self.assertEqual(registry.configuration(config.provider_id), config)
            self.assertIs(response.status, Status.SUCCESS)
            self.assertEqual(response.provider_id, config.provider_id)

    @staticmethod
    def _run_concurrently(*operations):
        def run(operation, future):
            try:
                future.set_result(operation())
            except BaseException as error:
                future.set_exception(error)

        futures = []
        for operation in operations:
            future = Future()
            Thread(target=run, args=(operation, future), daemon=True).start()
            futures.append(future)
        return [future.result(timeout=12) for future in futures]

    def test_rejects_untyped_config_and_noncallable_adapter(self):
        with self.assertRaises(ContractError):
            self.registry.register(SpyProvider(configuration={}))
        provider = SpyProvider()
        provider.generate = None
        with self.assertRaises(ContractError):
            self.registry.register(provider)

    def test_blocks_unsafe_requests_before_adapter(self):
        config = MockProvider.configuration
        providers = (
            SpyProvider(),
            SpyProvider(replace(config, provider_id="local", kind=ProviderKind.LOCAL)),
            SpyProvider(replace(config, provider_id="server", kind=ProviderKind.LOCAL, requires_network=True)),
            SpyProvider(replace(config, provider_id="cloud", kind=ProviderKind.CLOUD, requires_network=True)),
            SpyProvider(replace(config, provider_id="paid", kind=ProviderKind.CLOUD, requires_network=True, paid=True)),
        )
        for provider in providers:
            self.registry.register(provider)
        changes = [{"provider_id": provider.configuration.provider_id} for provider in providers[1:]]
        changes += [{"sensitivity": value} for value in Sensitivity if value is not Sensitivity.SYNTHETIC]
        changes += [{"execution_scope": scope} for scope in ExecutionScope if scope is not ExecutionScope.OFFLINE_TEST]
        changes.append({"execution_scope": ExecutionScope.LOCAL_INFERENCE, "provider_id": "local"})
        changes.append({"execution_scope": ExecutionScope.CLOUD_INFERENCE, "provider_id": "cloud"})
        for change in changes:
            with self.subTest(change=change):
                result = execute(replace(self.query, **change), self.registry)
                self.assertIs(result.error, ErrorCode.POLICY_DENIED)
                self.assertIs(result.origin, Origin.DISPATCHER)
                self.assertIs(result.metadata.duration_ns.status, MetricStatus.UNAVAILABLE)
        self.assertTrue(all(not provider.calls for provider in providers))

    def test_rejects_unsupported_model_language_purpose_parameters_and_limits(self):
        provider = SpyProvider(replace(
            MockProvider.configuration, languages=(Language.ENGLISH,),
            purposes=(Purpose.RESEARCH_PROPOSAL,), max_timeout_ms=1000, max_output_chars=500,
        ))
        self.registry.register(provider)
        for change, code in (
            ({"model_id": "unknown"}, ErrorCode.INVALID_REQUEST),
            ({"language": Language.POLISH}, ErrorCode.INVALID_REQUEST),
            ({"purpose": Purpose.SCRIPT_PROPOSAL}, ErrorCode.INVALID_REQUEST),
            ({"generation": GenerationParameters(temperature=0.2)}, ErrorCode.INVALID_REQUEST),
            ({"timeout_ms": 1001}, ErrorCode.LIMIT_EXCEEDED),
            ({"max_output_chars": 501}, ErrorCode.LIMIT_EXCEEDED),
        ):
            with self.subTest(change=change):
                self.assertIs(execute(replace(self.query, **change), self.registry).error, code)
        self.assertEqual(provider.calls, [])
        with self.assertRaises(ContractError):
            execute({}, self.registry)

    def test_no_retry_or_fallback_for_unknown_provider_or_provider_failure(self):
        selected = SpyProvider(result=MockProvider(Scenario.UNAVAILABLE).generate(self.query))
        other = SpyProvider(replace(MockProvider.configuration, provider_id="alternative"))
        self.registry.register(selected)
        self.registry.register(other)
        self.assertIs(execute(replace(self.query, provider_id="unknown"), self.registry).error,
                      ErrorCode.UNKNOWN_PROVIDER)
        self.assertEqual(selected.calls, [])
        self.assertIs(execute(self.query, self.registry).error, ErrorCode.UNAVAILABLE)
        self.assertEqual(selected.calls, [self.query])
        self.assertEqual(other.calls, [])

    def test_rejects_wrong_response_type_binding_origin_and_dispatcher_errors(self):
        for result in (
            None, {},
            replace(self.response, request_id="another-request"),
            replace(self.response, provider_id="another-provider"),
            replace(self.response, model_id="another-model"),
            replace(self.response, origin=Origin.INFERENCE),
            replace(self.response, status=Status.ERROR, content=None, finish_reason=None,
                    error=ErrorCode.POLICY_DENIED),
        ):
            with self.subTest(result=result):
                registry = ProviderRegistry()
                registry.register(SpyProvider(result=result))
                rejected = execute(self.query, registry)
                self.assertIs(rejected.error, ErrorCode.INVALID_RESPONSE)
                self.assertEqual(rejected.request_id, self.query.request_id)
                self.assertEqual(rejected.provider_id, self.query.provider_id)
                self.assertEqual(rejected.model_id, self.query.model_id)
                self.assertIsNone(rejected.content)

    def test_rejects_response_over_requested_output_limit(self):
        self.registry.register(MockProvider())
        result = execute(replace(self.query, max_output_chars=1), self.registry)
        self.assertIs(result.error, ErrorCode.LIMIT_EXCEEDED)
        self.assertIsNone(result.content)

    def test_measures_duration_and_discards_late_output(self):
        provider = SpyProvider(result=self.response)
        self.registry.register(provider)
        with patch("src.llm.provider.monotonic_ns", side_effect=[11, 42]):
            accepted = execute(self.query, self.registry)
        self.assertEqual(accepted.metadata.duration_ns, Metric(status=MetricStatus.MEASURED, value=31))
        with patch("src.llm.provider.monotonic_ns", side_effect=[0, 1_000_000_000]):
            rejected = execute(self.query, self.registry)
        self.assertIs(rejected.error, ErrorCode.TIMEOUT)
        self.assertIsNone(rejected.content)
        self.assertEqual(provider.calls, [self.query, self.query])

    def test_exceptions_are_normalized_without_logging_details(self):
        marker = "synthetic exception details"
        for exception, error in (
            (TimeoutError(marker), ErrorCode.TIMEOUT),
            (ContractError(marker), ErrorCode.INVALID_RESPONSE),
            (RuntimeError(marker), ErrorCode.EXECUTION_FAILED),
        ):
            with self.subTest(error=error):
                registry = ProviderRegistry()
                registry.register(SpyProvider(failure=exception))
                stdout, stderr = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                    result = execute(self.query, registry)
                self.assertIs(result.error, error)
                self.assertNotIn(marker, repr(result))
                self.assertEqual(stdout.getvalue() + stderr.getvalue(), "")


class IntegrityTests(unittest.TestCase):
    def test_registration_and_lookup_are_detached_and_validated(self):
        registry = ProviderRegistry()
        original = replace(MockProvider.configuration, max_output_chars=500)
        provider = SpyProvider(original, result=MockProvider().generate(request()))
        registry.register(provider)
        restore_state(original, max_output_chars=0)
        lookup = registry.configuration("mock")
        self.assertIsNot(lookup, original)
        self.assertEqual(lookup.max_output_chars, 500)
        restore_state(lookup, max_output_chars=900, kind=ProviderKind.CLOUD)
        self.assertEqual(registry.configuration("mock").max_output_chars, 500)
        self.assertIs(registry.configuration("mock").kind, ProviderKind.TEST)
        self.assertIs(execute(replace(request(), max_output_chars=600), registry).error, ErrorCode.LIMIT_EXCEEDED)
        self.assertEqual(provider.calls, [])
        self.assertIs(execute(request(), registry).status, Status.SUCCESS)
        with self.assertRaisesRegex(ContractError, "^max_output_chars$"):
            ProviderRegistry().register(provider)

    def test_invalid_nested_request_state_is_rejected_before_adapter(self):
        registry = ProviderRegistry()
        provider = SpyProvider()
        registry.register(provider)
        query = request()
        restore_state(query.messages[0], content="synthetic\x00")
        with self.assertRaisesRegex(ContractError, "messages.content"):
            execute(query, registry)
        query = replace(request(), generation=GenerationParameters(top_p=0.5))
        restore_state(query.generation, top_p=float("nan"))
        with self.assertRaisesRegex(ContractError, "top_p"):
            execute(query, registry)
        self.assertEqual(provider.calls, [])

    def test_restoring_adapter_request_ids_does_not_change_response_binding(self):
        for field in ("request_id", "provider_id", "model_id"):
            with self.subTest(field=field):
                registry = ProviderRegistry()
                query = request()
                expected = replace(query)
                calls = []

                class RewritingProvider(MockProvider):
                    def generate(self, adapter_request):
                        calls.append(adapter_request)
                        restore_state(adapter_request, **{field: "rewritten"})
                        return super().generate(adapter_request)

                registry.register(RewritingProvider())
                result = execute(query, registry)
                self.assertIs(result.error, ErrorCode.INVALID_RESPONSE)
                self.assertEqual(query, expected)
                self.assertEqual((result.request_id, result.provider_id, result.model_id),
                                 (expected.request_id, expected.provider_id, expected.model_id))
                self.assertEqual(len(calls), 1)

    def test_adapter_cannot_raise_approved_output_or_time_limits(self):
        for changes, clock, error in (
            ({"max_output_chars": 500}, [0, 100], ErrorCode.LIMIT_EXCEEDED),
            ({"timeout_ms": 1000}, [0, 10_000_000], ErrorCode.TIMEOUT),
        ):
            with self.subTest(changes=changes):
                registry = ProviderRegistry()
                query = replace(request(), max_output_chars=8, timeout_ms=10)

                class RewritingProvider(MockProvider):
                    def generate(self, adapter_request):
                        restore_state(adapter_request, **changes)
                        response = super().generate(adapter_request)
                        return replace(response, content="Synthetic" if "max_output_chars" in changes else "Demo")

                registry.register(RewritingProvider())
                with patch("src.llm.provider.monotonic_ns", side_effect=clock):
                    result = execute(query, registry)
                self.assertIs(result.error, error)
                self.assertIsNone(result.content)
                self.assertEqual((query.max_output_chars, query.timeout_ms), (8, 10))

    def test_response_snapshot_rejects_restored_invalid_state(self):
        marker = "synthetic input marker"
        for owner, changes in (
            ("response", {"schema_version": 2}),
            ("response", {"status": Status.ERROR}),
            ("response", {"finish_reason": None}),
            ("response", {"error": ErrorCode.UNAVAILABLE}),
            ("response", {"provider_id": "../untrusted"}),
            ("response", {"model_id": 3}),
            ("response", {"request_id": "with space"}),
            ("response", {"content": "x" * 16_001}),
            ("response", {"metadata": {}}),
            ("metadata", {"cost_currency": "USD"}),
            ("metadata", {"output_tokens": {"value": 2}}),
            ("input_tokens", {"value": -7}),
            ("input_tokens", {"value": float("inf")}),
            ("output_tokens", {"value": float("nan")}),
            ("output_tokens", {"status": MetricStatus.UNAVAILABLE}),
            ("duration_ns", {"status": MetricStatus.MEASURED, "value": -1}),
            ("cost_micros", {"value": 0}),
        ):
            with self.subTest(owner=owner, field=next(iter(changes))):
                query = request()
                response = replace(MockProvider().generate(query), content=marker)
                target = response if owner == "response" else response.metadata
                if owner not in ("response", "metadata"):
                    target = getattr(target, owner)
                restore_state(target, **changes)
                registry = ProviderRegistry()
                adapter = SpyProvider(result=response)
                registry.register(adapter)
                stdout, stderr = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                    result = execute(query, registry)
                self.assertIs(result.error, ErrorCode.INVALID_RESPONSE)
                self.assertIs(result.status, Status.ERROR)
                self.assertIs(result.origin, Origin.DISPATCHER)
                self.assertIsNone(result.content)
                self.assertNotIn(marker, repr(result))
                self.assertEqual(stdout.getvalue() + stderr.getvalue(), "")
                self.assertEqual(adapter.calls, [query])

    def test_response_with_uninitialized_slot_is_an_invalid_response(self):
        query = request()
        response = MockProvider().generate(query)
        object.__delattr__(response.metadata.input_tokens, "value")
        registry = ProviderRegistry()
        registry.register(SpyProvider(result=response))
        self.assertIs(execute(query, registry).error, ErrorCode.INVALID_RESPONSE)

    def test_valid_execution_copies_request_and_response_nested_objects(self):
        query = replace(request(), generation=GenerationParameters(temperature=1))
        response = MockProvider().generate(query)
        registry = ProviderRegistry()
        adapter = SpyProvider(replace(MockProvider.configuration, supports_generation_parameters=True), result=response)
        registry.register(adapter)
        result = execute(query, registry)
        self.assertIs(result.status, Status.SUCCESS)
        self.assertIs(result.origin, Origin.SIMULATED)
        received, = adapter.calls
        self.assertEqual(received, query)
        self.assertIsNot(received, query)
        self.assertIsNot(received.messages[0], query.messages[0])
        self.assertIsNot(received.generation, query.generation)
        restore_state(received.messages[0], content="another synthetic message")
        restore_state(received.generation, temperature=2)
        self.assertNotEqual(received.messages, query.messages)
        self.assertEqual(query.generation.temperature, 1)
        self.assertIsNot(result.metadata, response.metadata)
        original_tokens = result.metadata.input_tokens.value
        restore_state(response.metadata.input_tokens, value=-1)
        restore_state(response, content="changed")
        self.assertEqual(result.metadata.input_tokens.value, original_tokens)
        self.assertNotEqual(result.content, response.content)

    def test_defaults_do_not_share_metadata_across_responses_or_metrics(self):
        response = MockProvider(Scenario.UNAVAILABLE).generate(request())
        first = replace(response, metadata=ExecutionMetadata())
        second = replace(response, metadata=ExecutionMetadata())
        restore_state(first.metadata.input_tokens, value=-1)
        self.assertEqual(first.metadata.output_tokens, Metric())
        self.assertEqual(second.metadata, ExecutionMetadata())
        response_args = dict(
            schema_version=1, request_id="synthetic", provider_id="mock", model_id="mock-nas-san-v1",
            origin=Origin.SIMULATED, status=Status.ERROR, error=ErrorCode.UNAVAILABLE,
        )
        first = LLMResponse(**response_args)
        second = LLMResponse(**response_args)
        restore_state(first.metadata, cost_currency="USD")
        self.assertIsNone(second.metadata.cost_currency)


class OfflineIntegrationTests(unittest.TestCase):
    def test_all_scenarios_without_socket_or_dns(self):
        errors = {
            Scenario.SUCCESS: None,
            Scenario.MISSING_USAGE: None,
            Scenario.INVALID_RESULT: ErrorCode.INVALID_RESPONSE,
            Scenario.UNAVAILABLE: ErrorCode.UNAVAILABLE,
            Scenario.TIMEOUT: ErrorCode.TIMEOUT,
            Scenario.LIMIT: ErrorCode.LIMIT_EXCEEDED,
            Scenario.EXECUTION_ERROR: ErrorCode.EXECUTION_FAILED,
        }
        with (patch("socket.socket", side_effect=AssertionError) as socket,
              patch("socket.getaddrinfo", side_effect=AssertionError) as dns,
              patch("socket.gethostbyname", side_effect=AssertionError) as lookup):
            for scenario, error in errors.items():
                with self.subTest(scenario=scenario):
                    results = run_demo(scenario)
                    self.assertEqual(len(results), 4)
                    for result in results:
                        self.assertIs(result.error, error)
                        origin = Origin.DISPATCHER if scenario is Scenario.INVALID_RESULT else Origin.SIMULATED
                        self.assertIs(result.origin, origin)
                        self.assertIs(result.metadata.cost_micros.status, MetricStatus.UNAVAILABLE)
                        self.assertIsNone(result.metadata.cost_micros.value)
            socket.assert_not_called()
            dns.assert_not_called()
            lookup.assert_not_called()

    def test_mock_fixture_and_missing_usage_are_deterministic(self):
        mock = MockProvider()
        query = request()
        response = mock.generate(query)
        self.assertEqual(response, MockProvider().generate(query))
        self.assertIs(response.metadata.input_tokens.status, MetricStatus.ESTIMATED)
        self.assertIs(response.metadata.output_tokens.status, MetricStatus.ESTIMATED)
        self.assertIs(response.metadata.duration_ns.status, MetricStatus.UNAVAILABLE)
        missing = MockProvider(Scenario.MISSING_USAGE).generate(query)
        self.assertEqual(response.content, missing.content)
        self.assertEqual(missing.metadata, ExecutionMetadata())

    def test_bilingual_cli_outputs_detached_proposals_only(self):
        stdout = io.StringIO()
        original_dir = Path.cwd()
        with tempfile.TemporaryDirectory() as directory:
            try:
                os.chdir(directory)
                with contextlib.redirect_stdout(stdout):
                    self.assertEqual(main([]), 0)
                self.assertEqual(list(Path(directory).iterdir()), [])
            finally:
                os.chdir(original_dir)
        demo = json.loads(stdout.getvalue())
        self.assertIs(demo["simulation"], True)
        self.assertEqual(len(demo["responses"]), 4)
        for response, text in zip(demo["responses"],
                                  ("Do sprawdzenia", "Scena demonstracyjna", "Verify with sources", "Demo scene"),
                                  strict=True):
            self.assertTrue(response["content"].startswith(text))
            self.assertEqual(response["origin"], Origin.SIMULATED)
            self.assertNotIn("approval", response)
            self.assertNotIn("production_handoff_allowed", response)
