"""ElevenLabs contract tests. Replace the HTTPS connection for every run."""

import http.client
import json
import os
import wave
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest.mock import MagicMock, patch

from generate_media_fixtures import create_fixtures, tone
from test_audio_engine import AudioEngineFixture
from src.audio.demo import produce as render_demo
from src.audio.elevenlabs import FREE_RIGHTS, ElevenLabsProvider
from src.audio.engine import main, produce
from src.audio.manifest import load_manifest
from src.audio.providers import PiperProvider
from src.video.engine import write_json
from src.video.manifest import ProductionError
from src.video.render import run_tool, tool_path


class ElevenLabsTests(AudioEngineFixture):
    KEY = "mock-elevenlabs-secret"

    def setUp(self):
        super().setUp()
        self.parameters = {}
        self.manifest["tts"].update(
            provider="elevenlabs", voice="testVoiceABC123", parameters=self.parameters,
            rights=FREE_RIGHTS,
        )
        self.save_manifest()
        self.https = self.enterContext(patch("src.audio.elevenlabs.http.client.HTTPSConnection"))
        self.connection = self.https.return_value
        self.enterContext(patch.dict(os.environ, {"ELEVENLABS_API_KEY": self.KEY}))

    def run_audio(self):
        return produce(self.workspace, "narration.json", allow_elevenlabs=True)

    def cli(self, *args):
        stdout, stderr = StringIO(), StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(["narration.json", "--workspace", str(self.workspace), *args])
        return code, stdout.getvalue().strip(), stderr.getvalue()

    def response(self, status, body, **headers):
        response = MagicMock(status=status)
        response.__enter__.return_value = response
        response.read.return_value = body
        response.getheader.side_effect = lambda name, default=None: headers.get(name, default)
        self.connection.getresponse.return_value = response
        return response

    def test_select_provider_and_produce_dry_run_without_key_or_tools(self):
        del os.environ["ELEVENLABS_API_KEY"]
        self.parameters["model_id"] = "eleven_flash_v2_5"
        dictionary = self.input / "pronunciation.json"
        write_json(dictionary, {
            "schema_version": 1,
            "profiles": [{"language": "pl", "rules": [{"term": "NAS", "replacement": "en a es"}]}],
        })
        self.manifest["tts"]["pronunciation_dictionary"] = dictionary.name
        self.manifest["scenes"][0]["narration"] = "NAS. Żółć."
        self.save_manifest()
        with patch("src.audio.engine.tool_path") as tools, patch("src.audio.engine.PiperProvider.prepare") as piper:
            code, path, errors = self.cli("--dry-run")
        self.assertEqual((code, errors), (0, ""))
        (report_path,) = (self.workspace / "processing").glob("*/technical-report.json")
        self.assertEqual(path, str(report_path))
        report = self.read(report_path)
        self.assertEqual(report["status"], "dry_run")
        self.assertEqual(report["tts"]["model"], "eleven_flash_v2_5")
        self.assertEqual(report["tts"]["rights_validation"], "accepted")
        self.assertEqual(report["tts"]["requested_rights"], FREE_RIGHTS)
        self.assertEqual(report["scenes"][0]["characters"], len("en a es. Żółć."))
        self.assertEqual(report["scenes"][0]["pronunciation_replacements"], 1)
        usage = report["credits"]
        self.assertEqual(usage["planned_requests"], 3)
        self.assertEqual(usage["estimated_credits"], usage["planned_characters"] / 2)
        self.assertEqual(usage["reserved_credits"], usage["planned_characters"])
        self.assertEqual(usage["attempted_requests"], 0)
        self.assertEqual(usage["reported_credits"], 0)
        self.assertFalse((self.input / "audio").exists())
        self.https.assert_not_called()
        piper.assert_not_called()
        tools.assert_not_called()

    def test_requires_explicit_live_flag_even_with_key(self):
        code, stdout, stderr = self.cli()
        self.assertEqual((code, stdout), (1, ""))
        self.assertIn("--allow-elevenlabs", stderr)
        self.https.assert_not_called()

    def test_reserved_provider_name_rejects_replacement_with_or_without_consent(self):
        for allowed in (False, True):
            with self.subTest(allowed=allowed):
                replacement = MagicMock(is_local=True)
                replacement.synthesize.side_effect = ProductionError("Wywołano zastępczy adapter")
                with self.assertRaisesRegex(ProductionError, "zarezerwowana"):
                    produce(self.workspace, "narration.json", providers={"elevenlabs": replacement},
                            allow_elevenlabs=allowed, local_provider_names=frozenset({"elevenlabs"}))
                replacement.prepare.assert_not_called()
                replacement.synthesize.assert_not_called()
        self.https.assert_not_called()

    def test_unknown_adapter_must_explicitly_run_locally(self):
        self.manifest["tts"]["provider"] = "custom"
        self.save_manifest()
        with patch.object(self.provider, "prepare") as prepare, patch.object(self.provider, "synthesize") as synth:
            self.provider.is_local = True
            with self.assertRaisesRegex(ProductionError, "trybu lokalnego"):
                produce(self.workspace, "narration.json", providers={"custom": self.provider},
                        allow_elevenlabs=True)
            prepare.assert_not_called()
            synth.assert_not_called()

        class CustomPiper(PiperProvider):
            pass

        adapter = CustomPiper(self.input / "python.exe")
        with patch.object(adapter, "prepare") as prepare, patch.object(adapter, "synthesize") as synth:
            with self.assertRaisesRegex(ProductionError, "trybu lokalnego"):
                produce(self.workspace, "narration.json", providers={"custom": adapter})
            prepare.assert_not_called()
            synth.assert_not_called()
        self.https.assert_not_called()

    def test_elevenlabs_subclass_requires_consent_before_prepare(self):
        class TimedProvider(ElevenLabsProvider):
            pass

        adapter = TimedProvider()
        with patch.object(adapter, "prepare", wraps=adapter.prepare) as prepare:
            with self.assertRaisesRegex(ProductionError, "--allow-elevenlabs"):
                produce(self.workspace, "narration.json", providers={"elevenlabs": adapter})
            prepare.assert_not_called()
            self.response(400, b"{}")
            with self.assertRaisesRegex(ProductionError, "HTTP 400"):
                produce(self.workspace, "narration.json", providers={"elevenlabs": adapter},
                        allow_elevenlabs=True)
            prepare.assert_called_once()
            self.connection.request.assert_called_once()

    def test_elevenlabs_cannot_use_an_alias_for_local_adapters(self):
        self.manifest["tts"]["provider"] = "alias"
        self.save_manifest()
        adapter = ElevenLabsProvider()
        with patch.object(adapter, "prepare", wraps=adapter.prepare) as prepare:
            with self.assertRaisesRegex(ProductionError, "zarezerwowan"):
                produce(self.workspace, "narration.json", providers={"alias": adapter},
                        allow_elevenlabs=True)
            prepare.assert_not_called()
        self.https.assert_not_called()

    def test_rejects_commercial_or_ambiguous_rights_before_request(self):
        self.response(400, b"{}")
        for rights in ("Wymagane wykorzystanie komercyjne", "Do ustalenia"):
            with self.subTest(rights=rights):
                self.manifest["tts"]["rights"] = rights
                self.save_manifest()
                before = set((self.workspace / "processing").glob("*/technical-report.json"))
                with self.assertRaisesRegex(ProductionError, "tts.rights"):
                    self.run_audio()
                (diagnostic,) = set((self.workspace / "processing").glob("*/technical-report.json")) - before
                tts = self.read(diagnostic)["tts"]
                self.assertEqual(tts["rights"], FREE_RIGHTS)
                self.assertEqual(tts["rights_validation"], "rejected")
                self.assertEqual(tts["requested_rights"], rights)
                self.assertIn("tts.rights", tts["rights_rejection_reason"])
        self.https.assert_not_called()

    def test_adapter_requires_consent_at_synthesis_and_transport(self):
        manifest = load_manifest(self.input, "narration.json")
        provider = ElevenLabsProvider()
        provider.prepare(manifest, self.input)
        provider.plan(["tekst"])
        for request in (
            lambda: provider.synthesize("tekst", self.input / "test.wav"),
            lambda: provider._request("tekst", self.KEY),
        ):
            with self.assertRaisesRegex(ProductionError, "jawnej zgody"):
                request()
        self.assertEqual(provider.usage["attempted_requests"], 0)
        self.https.assert_not_called()

    def test_adapter_rejects_invalid_rights_and_clears_previous_consent(self):
        provider = ElevenLabsProvider()
        manifest = load_manifest(self.input, "narration.json")
        provider.prepare(manifest, self.input, allow_elevenlabs=True)
        provider.plan(["tekst"])
        self.manifest["tts"]["rights"] = "Do ustalenia"
        self.save_manifest()
        with self.assertRaisesRegex(ProductionError, "tts.rights"):
            provider.prepare(load_manifest(self.input, "narration.json"), self.input, allow_elevenlabs=True)
        with self.assertRaisesRegex(ProductionError, "tts.rights"):
            provider.synthesize("tekst", self.input / "test.wav")
        self.https.assert_not_called()

    def test_dry_run_ignores_subclass_hooks_and_handles_supported_locales(self):
        class CustomAdapter(ElevenLabsProvider):
            prepare = MagicMock(side_effect=AssertionError("prepare"))
            plan = MagicMock(side_effect=AssertionError("plan"))

        adapter = CustomAdapter()
        for locale in ("pl-PL", "en-US", "en-GB"):
            with self.subTest(locale=locale):
                self.manifest["language"] = locale
                self.save_manifest()
                report = self.read(produce(
                    self.workspace, "narration.json", dry_run=True, providers={"elevenlabs": adapter},
                ))
                self.assertEqual(report["project"]["language"], locale)
                self.assertEqual(report["tts"]["rights_validation"], "accepted")
                self.assertIsNone(report["tts"]["rights_rejection_reason"])
                self.assertEqual(report["credits"]["attempted_requests"], 0)
        adapter.prepare.assert_not_called()
        adapter.plan.assert_not_called()
        self.https.assert_not_called()

    def test_rights_report_bounds_preview_and_redacts_credentials(self):
        for rights, expected in (("x" * 300, "x" * 256), ("sk_fictional_token", None)):
            with self.subTest(expected=expected):
                self.manifest["tts"]["rights"] = rights
                self.save_manifest()
                before = set((self.workspace / "processing").glob("*/technical-report.json"))
                with self.assertRaisesRegex(ProductionError, "tts.rights"):
                    produce(self.workspace, "narration.json", dry_run=True)
                (path,) = set((self.workspace / "processing").glob("*/technical-report.json")) - before
                tts = self.read(path)["tts"]
                self.assertEqual(tts["requested_rights"], expected)
                self.assertEqual(tts["requested_rights_truncated"], expected is not None)
                self.assertEqual(tts["requested_rights_redacted"], expected is None)
        self.https.assert_not_called()

    def test_budget_boundary_with_unknown_maximum_rate(self):
        self.parameters["max_credits"] = 1
        self.save_manifest()
        provider = ElevenLabsProvider()
        provider.prepare(load_manifest(self.input, "narration.json"), self.input, allow_elevenlabs=True)
        with self.assertRaisesRegex(ProductionError, "przekracza budżet"):
            provider.plan(["ab"])
        self.https.assert_not_called()
        provider.plan(["a"])
        self.response(200, b"ID3", **{"Content-Type": "audio/mpeg", "character-cost": "1"})
        self.assertEqual(provider._request("a", self.KEY), b"ID3")
        self.assertIsNone(provider.usage["verified_max_credits_per_character"])
        self.assertFalse(provider.usage["provider_credit_quota_verified"])
        self.assertEqual(provider.usage["budget_scope"], "local_run")
        with self.assertRaisesRegex(ProductionError, "limit zapytań"):
            provider._request("a", self.KEY)
        self.connection.request.assert_called_once()

    def test_zero_reported_cost_cannot_fund_another_request(self):
        self.parameters["max_credits"] = 30
        self.save_manifest()
        provider = ElevenLabsProvider()
        provider.prepare(
            load_manifest(self.input, "narration.json"), self.input, allow_elevenlabs=True,
        )
        text = "a" * 10
        provider.plan([text] * 3)
        for cost in ("0", "20"):
            self.response(200, b"ID3", **{"Content-Type": "audio/mpeg", "character-cost": cost})
            provider._request(text, self.KEY)
        with self.assertRaisesRegex(ProductionError, "kolejne zapytanie przekroczyłoby budżet"):
            provider._request(text, self.KEY)
        self.assertEqual(provider.usage["reported_credits"], 20)
        self.assertEqual(provider.usage["credits_counted_against_budget"], 30)
        self.assertEqual(provider.usage["requests_without_reported_cost"], 0)
        self.assertEqual(self.connection.request.call_count, 2)

    def test_unreliable_or_discounted_cost_preserves_reservation(self):
        for cost in (None, "-1", "unknown", "5"):
            with self.subTest(cost=cost):
                provider = ElevenLabsProvider()
                provider.prepare(
                    load_manifest(self.input, "narration.json"), self.input, allow_elevenlabs=True,
                )
                text = "a" * 10
                provider.plan([text])
                headers = {"Content-Type": "audio/mpeg"}
                if cost is not None:
                    headers["character-cost"] = cost
                self.response(200, b"ID3", **headers)
                provider._request(text, self.KEY)
                self.assertEqual(provider.usage["credits_counted_against_budget"], 10)
                self.assertEqual(provider.usage["reported_credits"], 5 if cost == "5" else 0)
                self.assertEqual(provider.usage["requests_without_reported_cost"], 0 if cost == "5" else 1)

    def test_interrupted_request_does_not_release_reservation(self):
        provider = ElevenLabsProvider()
        provider.prepare(
            load_manifest(self.input, "narration.json"), self.input, allow_elevenlabs=True,
        )
        text = "a" * 10
        provider.plan([text])
        self.connection.getresponse.side_effect = http.client.RemoteDisconnected()
        with self.assertRaisesRegex(ProductionError, "przerwano pobieranie"):
            provider._request(text, self.KEY)
        self.assertEqual(provider.usage["credits_counted_against_budget"], 10)
        self.assertEqual(provider.usage["requests_without_reported_cost"], 1)
        self.connection.request.assert_called_once()

    def test_missing_key_stops_before_request(self):
        del os.environ["ELEVENLABS_API_KEY"]
        report = self.assert_failure("ELEVENLABS_API_KEY", "synthesis")
        self.assertEqual(report["credits"]["attempted_requests"], 0)
        self.https.assert_not_called()

    def test_rejects_secret_in_voice_settings_without_reporting_it(self):
        self.parameters["voice_settings"] = {"api_key": self.KEY}
        self.save_manifest()
        report = self.assert_failure("nieznane pole w voice_settings", "provider")
        self.assertNotIn(self.KEY, json.dumps(report))
        self.https.assert_not_called()

    def test_credit_budget_preflight_reserves_full_rate(self):
        self.parameters.update(model_id="eleven_flash_v2_5", max_credits=40)
        self.save_manifest()
        # The sum for all three scenes fits the discounted estimate but not the reservation.
        report = self.assert_failure("plan przekracza budżet", "credit_plan")
        self.assertLessEqual(report["credits"]["estimated_credits"], 40)
        self.assertGreater(report["credits"]["reserved_credits"], 40)
        self.https.assert_not_called()

    def test_request_limit_preflight_counts_all_scenes(self):
        self.parameters["max_requests"] = 2
        self.save_manifest()
        report = self.assert_failure("plan przekracza limit zapytań", "credit_plan")
        self.assertEqual(report["credits"]["planned_requests"], 3)
        self.https.assert_not_called()

    def test_reports_over_budget_and_stops_without_another_request(self):
        self.parameters["max_credits"] = 60
        self.save_manifest()
        self.response(200, b"ID3", **{"Content-Type": "audio/mpeg", "character-cost": "61"})
        report = self.assert_failure("raportowany koszt przekroczył budżet", "synthesis")
        self.assertEqual(report["credits"]["reported_credits"], 61)
        self.connection.request.assert_called_once()

    def test_http_errors_are_classified_with_no_retry(self):
        cases = [
            (400, "quota_exceeded", "wyczerpano limit"),
            (400, "bad_input", "odrzucił parametry"),
            (401, "invalid_api_key", "nieprawidłowy"),
            (403, "unknown", "brak uprawnień"),
            (404, "model_not_found", "model jest niedostępny"),
            (422, "unknown", "dane wejściowe"),
            (429, "unknown", "przekroczono limit"),
            (503, "unknown", "awaria usługi"),
            (302, "unknown", "nieoczekiwana odpowiedź"),
        ]
        for status, code, message in cases:
            with self.subTest(status=status, code=code):
                self.connection.reset_mock()
                raw_error = json.dumps({"detail": {"status": code, "message": self.KEY}}).encode()
                if status == 422:
                    raw_error = b"[" * 1500 + b"]" * 1500
                self.response(status, raw_error, Location="https://elsewhere.invalid/")
                with self.assertRaisesRegex(ProductionError, rf"HTTP {status}: .*{message}"):
                    self.run_audio()
                self.connection.request.assert_called_once()

    def test_current_error_schema_records_code_description_and_parameter(self):
        message = f"Authorization: {self.KEY}\\nKomentarz z serwera"
        self.response(400, json.dumps({"detail": {
            "code": "unsupported_model", "status": "quota_exceeded", "param": "model_id",
            "message": message, "request_id": self.KEY,
        }}).encode())
        report = self.assert_failure(r"HTTP 400: model nie obsługuje tej operacji \[unsupported_model\]", "synthesis")
        self.assertEqual(report["api_error"], {
            "http_status": 400, "code": "unsupported_model",
            "description": "model nie obsługuje tej operacji", "parameter": "model_id",
        })
        serialized = json.dumps(report)
        self.assertNotIn(self.KEY, serialized)
        self.assertNotIn("Komentarz", serialized)
        self.connection.request.assert_called_once()
        method, endpoint, body, _ = self.connection.request.call_args.args
        self.assertEqual(method, "POST")
        self.assertIn("?output_format=mp3_44100_128", endpoint)
        self.assertEqual(json.loads(body), {
            "model_id": "eleven_multilingual_v2", "text": self.manifest["scenes"][0]["narration"],
        })

    def test_legacy_error_code_is_available_in_report(self):
        self.response(400, b'{"detail":{"status":"voice_not_found","message":"Unknown voice"}}')
        report = self.assert_failure("voice_not_found", "synthesis")
        self.assertEqual(report["api_error"]["code"], "voice_not_found")
        self.assertEqual(report["api_error"]["http_status"], 400)
        self.assertNotIn("Unknown voice", json.dumps(report))

    def test_bad_error_bodies_preserve_http_status(self):
        for body in (b"<html>Bad Gateway</html>", b'{"detail":[]}', b"x" * 8193,
                     b"[" * 1500 + b"]" * 1500):
            with self.subTest(length=len(body)):
                response = self.response(502, body)
                with self.assertRaisesRegex(ProductionError, "HTTP 502: awaria usługi"):
                    self.run_audio()
                response.read.assert_called_once_with(8193)

    def test_http_body_and_exceptions_do_not_expose_secret(self):
        self.response(401, json.dumps({"detail": {
            "code": self.KEY, "status": self.KEY, "param": self.KEY,
            "message": self.KEY, "request_id": self.KEY,
        }}).encode(), Authorization=self.KEY)
        code, stdout, stderr = self.cli("--allow-elevenlabs")
        self.assertEqual((code, stdout), (1, ""))
        self.assertIn("HTTP 401", stderr)
        self.assertNotIn(self.KEY, stderr)
        (report,) = (self.workspace / "processing").glob("*/technical-report.json")
        self.assertNotIn(self.KEY, report.read_text(encoding="utf-8"))
        data = self.read(report)
        self.assertEqual(data["credits"]["requests_without_reported_cost"], 1)
        self.assertIsNone(data["api_error"]["code"])
        self.assertNotIn("parameter", data["api_error"])

    def test_rejects_invalid_or_incomplete_audio_and_preserves_known_cost(self):
        cases = [
            (b'{"error":"unexpected"}', "application/json", "22", "audio/mpeg"),
            (b"ID3", "audio/mpeg", "100", "niekompletna"),
            (b"bad format", "audio/mpeg", "10", "danych MP3"),
            (b"ID3", "audio/mpeg", "999999999", "rozmiar odpowiedzi"),
            (b"ID3", "audio/mpeg", "3", "nie zdekodował odpowiedzi MP3"),
        ]
        for body, media_type, length, message in cases:
            with self.subTest(message=message):
                self.response(200, body, **{
                    "Content-Type": media_type, "Content-Length": length, "character-cost": "7",
                })
                with self.assertRaisesRegex(ProductionError, message):
                    self.run_audio()
        for path in (self.workspace / "processing").glob("*/technical-report.json"):
            self.assertEqual(self.read(path)["credits"]["reported_credits"], 7)
        self.assertFalse((self.input / "audio").exists())

    def test_timeout_and_interrupted_download_hide_transport_details(self):
        errors = [
            (TimeoutError(self.KEY), "limit czasu"),
            (http.client.IncompleteRead(self.KEY.encode()), "przerwano pobieranie"),
            (http.client.BadStatusLine(self.KEY), "uszkodzona odpowiedź"),
        ]
        for original, message in errors:
            with self.subTest(message=message):
                self.connection.reset_mock()
                response = self.response(200, b"", **{"Content-Type": "audio/mpeg"})
                response.read.side_effect = original
                with self.assertRaisesRegex(ProductionError, message) as caught:
                    self.run_audio()
                self.assertNotIn(self.KEY, str(caught.exception))
                self.connection.request.assert_called_once()

    def test_mp3_request_normalizes_and_hands_off_to_media_engine(self):
        ffmpeg = tool_path("ffmpeg")
        source, mp3 = self.workspace / "tone.wav", self.workspace / "tone.mp3"
        tone(source, 54, 24_000)
        run_tool(ffmpeg, [
            "-nostdin", "-v", "error", "-i", str(source), "-ar", "44100", "-b:a", "128k", str(mp3),
        ], self.workspace, timeout=30)
        body = mp3.read_bytes()
        self.response(200, body, **{
            "Content-Type": "audio/mpeg", "Content-Length": str(len(body)), "character-cost": "9",
        })
        settings = {"speed": 0.94, "stability": 0.6, "use_speaker_boost": False}
        self.parameters.update(model_id="eleven_multilingual_v2", voice_settings=settings, timeout_seconds=27)
        self.save_manifest()

        index = self.run_audio()

        self.assertEqual(self.https.call_count, 3)
        self.https.assert_called_with("api.elevenlabs.io", timeout=27)
        for scene, request in zip(self.manifest["scenes"], self.connection.request.call_args_list, strict=True):
            method, endpoint, payload, headers = request.args
            self.assertEqual(method, "POST")
            self.assertEqual(endpoint, "/v1/text-to-speech/testVoiceABC123?output_format=mp3_44100_128")
            self.assertEqual(headers, {
                "xi-api-key": self.KEY, "Content-Type": "application/json", "Accept": "audio/mpeg",
            })
            self.assertEqual(json.loads(payload), {
                "text": scene["narration"], "model_id": "eleven_multilingual_v2", "voice_settings": settings,
            })

        handoff = self.read(index)
        for scene in handoff["scenes"]:
            asset = scene["audio"]
            self.assertEqual(asset["provenance"]["rights"], FREE_RIGHTS)
            self.assertIn("eleven_multilingual_v2", asset["provenance"]["source"])
            self.assertIn("testVoiceABC123", asset["provenance"]["source"])
            with wave.open(str(self.input / asset["path"]), "rb") as track:
                self.assertEqual((track.getframerate(), track.getsampwidth(), track.getnchannels()), (48000, 2, 1))
        report = self.read(self.workspace / "output" / handoff["run_id"] / "technical-report.json")
        self.assertEqual(report["credits"]["attempted_requests"], 3)
        self.assertEqual(report["credits"]["reported_credits"], 27)
        self.assertEqual(report["credits"]["requests_without_reported_cost"], 0)
        self.assertEqual(report["status"], "passed")
        self.assertNotIn(self.KEY, json.dumps(report))

        fixtures = self.read(create_fixtures(self.input))
        images_index = self.input / "images.json"
        write_json(images_index, {
            "schema_version": 1, "language": "pl",
            "images": [
                {"id": scene["id"], "image": fixture["image"]}
                for scene, fixture in zip(handoff["scenes"], fixtures["scenes"], strict=True)
            ],
        })
        film = render_demo(self.workspace, images_index.name, index.relative_to(self.input).as_posix())
        self.assertTrue(film.is_file())
