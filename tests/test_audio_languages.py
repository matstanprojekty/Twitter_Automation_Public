import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from test_audio_engine import AudioEngineFixture
from src.audio.demo import SCENE_IDS, produce as render_demo
from src.audio.engine import produce
from src.audio.manifest import load_manifest
from src.audio.processing import ffmpeg_audio
from src.audio.pronunciation import load_dictionary
from src.audio.providers import PiperProvider
from src.graphics.engine import produce as render_graphics
from src.video.engine import write_json
from src.video.manifest import ProductionError
from src.video.render import run_tool


class BilingualAudioTests(AudioEngineFixture):
    def dictionary(self, profiles):
        path = self.input / "pronunciation.json"
        path.write_text(json.dumps({"schema_version": 1, "profiles": profiles}), encoding="utf-8")
        self.manifest["tts"]["pronunciation_dictionary"] = path.name
        self.save_manifest()
        return path

    def configuration(self, language, espeak):
        voices = self.input / "voices"
        voices.mkdir(exist_ok=True)
        name = f"{language}-fixture"
        (voices / f"{name}.onnx").write_bytes(b"fixture")
        (voices / f"{name}.onnx.json").write_text(json.dumps({
            "language": {"code": language},
            "phoneme_type": "espeak",
            "espeak": {"voice": espeak},
            "num_speakers": 1,
        }), encoding="utf-8")
        return name

    def test_select_independent_piper_models_for_all_locales(self):
        provider = PiperProvider(Path(sys.executable))
        example = load_manifest(self.input, "narration.json")
        for language, espeak in (("pl-PL", "pl"), ("en-US", "en-us"), ("en-GB", "en")):
            with self.subTest(language=language):
                voice = self.configuration(language.replace("-", "_"), espeak)
                manifest = replace(example, language=language, voice=voice, provider="piper")
                with patch.object(provider, "_run") as call:
                    provider.prepare(manifest, self.input)
                    call.assert_called_once_with(["--help"], self.input, timeout=30)
                self.assertIn(str(self.input / "voices" / f"{voice}.onnx"), provider.voice_args)
                legacy = replace(manifest, language=language.split("-")[0])
                with patch.object(provider, "_run"):
                    provider.prepare(legacy, self.input)

    def test_piper_rejects_mismatched_region_and_explicit_opposite_phonemizer(self):
        provider = PiperProvider(Path(sys.executable))
        example = replace(load_manifest(self.input, "narration.json"), provider="piper", language="en-GB")
        voice = self.configuration("en_US", "en-us")
        with patch.object(provider, "_run") as call:
            with self.assertRaisesRegex(ProductionError, "nie pasuje do języka en-GB"):
                provider.prepare(replace(example, voice=voice), self.input)
            voice = self.configuration("en_GB", "en-us")
            with self.assertRaisesRegex(ProductionError, "fonemizator"):
                provider.prepare(replace(example, voice=voice), self.input)
            call.assert_not_called()

    def test_missing_model_reports_regional_language(self):
        for language, voice in (("en-US", "en_US-joe-medium"), ("en-GB", "en_GB-cori-high")):
            with self.subTest(language=language):
                self.manifest.update(language=language)
                self.manifest["tts"].update(provider="piper", voice=voice)
                self.save_manifest()
                with patch.object(PiperProvider, "_run") as call:
                    with self.assertRaisesRegex(ProductionError, rf"{voice}.*{language}.*Brak pliku"):
                        produce(self.workspace, "narration.json")
                    call.assert_not_called()

    def test_example_rules_cover_audit_terms_and_leave_polish_homographs(self):
        source = Path("templates/audio/pronunciation/nas-san.json")
        (self.input / source.name).write_bytes(source.read_bytes())
        manifest = replace(
            load_manifest(self.input, "narration.json"), provider="piper", language="pl-PL",
            voice="pl_PL-darkman-medium", pronunciation_dictionary=source.name,
        )
        pronunciation = load_dictionary(self.input, manifest)
        input_text = "NAS, SAN, SMB, NFS, LUN, Fibre Channel, Ethernet, iSCSI, LAN, IP, FCP, SCSI i I/O."
        transformed, count = pronunciation.apply(input_text)
        self.assertEqual(count, 13)
        self.assertIn("[[ fˈaɪbɝ tʃˈænəl ]]", transformed)
        self.assertIn("es em be, en ef es", transformed)
        protected = "Dla nas rzeka San. ANAS SAN2 MiSCSI."
        self.assertEqual(pronunciation.apply(protected), (protected, 0))

    def test_scope_precedence_and_no_cascade(self):
        def profile(language, text, voice=None):
            scope = {"language": language, "rules": [{"term": "NAS", "replacement": text}]}
            if voice is not None:
                scope["voice"] = voice
            return scope

        self.dictionary([
            profile("en-US", "US"),
            profile("en", "en"),
            profile("en-GB", "GB"),
            profile("en", "voice", "tone"),
            profile("en-US", "US voice", "tone"),
            {"language": "pl", "rules": [
                {"term": "NAS", "replacement": "SAN"},
                {"term": "SAN", "replacement": "san"},
                {"term": "NAS vs. SAN", "replacement": "dwie architektury"},
                {"term": "I/O", "replacement": "wejście i wyjście"},
            ]},
        ])
        manifest = load_manifest(self.input, "narration.json")
        self.assertEqual(load_dictionary(self.input, manifest).apply("NAS vs. SAN, NAS i I/O"),
                         ("dwie architektury, SAN i wejście i wyjście", 3))
        for locale, voice, expected in (
            ("EN-us", "tone", "US voice"), ("en-GB", "tone", "voice"),
            ("en-GB", "other", "GB"), ("en-US", "other", "US"), ("en", "other", "en"),
        ):
            with self.subTest(locale=locale, voice=voice):
                scoped = replace(manifest, language=locale, voice=voice)
                self.assertEqual(load_dictionary(self.input, scoped).apply("NAS"), (expected, 1))

    def test_only_provider_input_is_transformed(self):
        self.manifest["scenes"][0]["narration"] = "Dla nas: NAS.\nUżytkownik odczytuje plik."
        self.dictionary([{"language": "pl", "rules": [{"term": "NAS", "replacement": "nes"}]}])
        path = self.input / "narration.json"
        original = path.read_bytes()
        with patch.object(self.provider, "synthesize", wraps=self.provider.synthesize) as called:
            index = self.run_audio()
        self.assertEqual(called.call_args_list[0].args[0], "Dla nas: nes.\nUżytkownik odczytuje plik.")
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(load_manifest(self.input, path.name).scenes[0].narration,
                         self.manifest["scenes"][0]["narration"])
        report = self.read(self.workspace / "output" / index.parent.name / "technical-report.json")
        self.assertEqual([scene["pronunciation_replacements"] for scene in report["scenes"]], [1, 0, 0])

    def test_invalid_profiles_and_rules(self):
        rule = {"term": "NAS", "replacement": "nass"}
        valid = {"language": "en-US", "rules": [rule]}
        variants = [
            [valid, {**valid, "language": "en-us"}],
            [{**valid, "rules": [rule, rule]}],
            [{**valid, "language": "en_US"}],
            [{**valid, "rules": [{"term": "NAS", "replacement": "[[ x ]]"}]}],
            [{**valid, "rules": [{"term": "NAS", "piper_ipa": "næs"}]}],
            [{**valid, "voice": "tone", "rules": [{"term": "NAS", "piper_ipa": "næs\0"}]}],
            [{**valid, "rules": [{"term": "NAS", "replacement": "nass", "piper_ipa": "næs"}]}],
        ]
        for profiles in variants:
            with self.subTest(profiles=profiles):
                self.dictionary(profiles)
                with self.assertRaises(ProductionError):
                    load_dictionary(self.input, load_manifest(self.input, "narration.json"))
        path = self.dictionary([valid])
        path.write_text('{"schema_version":1,"schema_version":1,"profiles":[]}', encoding="utf-8")
        with self.assertRaisesRegex(ProductionError, "powtórzone pole"):
            load_dictionary(self.input, load_manifest(self.input, "narration.json"))

    def test_dictionary_path_is_rejected_before_provider_runs(self):
        self.manifest["tts"]["pronunciation_dictionary"] = "../outside.json"
        self.save_manifest()
        with patch.object(self.provider, "prepare") as call:
            self.assert_failure("Niedozwolona ścieżka", "pronunciation")
            call.assert_not_called()

    def test_legacy_graphics_index_is_polish_in_demo(self):
        write_json(self.input / "images.json", {
            "schema_version": 1,
            "images": [{"id": scene, "image": {}} for scene in SCENE_IDS],
        })
        for language in ("pl-PL", "en-US"):
            with self.subTest(language=language), patch("src.audio.demo.render_video") as render:
                audio_index = self.input / f"audio-{language}.json"
                write_json(audio_index, {
                    "schema_version": 1,
                    "project": {"id": "nas-san", "title": "NAS vs. SAN", "language": language},
                    "scenes": [{"id": scene, "audio": {}} for scene in SCENE_IDS],
                })
                if language == "pl-PL":
                    render_demo(self.workspace, "images.json", audio_index.name)
                    render.assert_called_once()
                    manifest = self.read(self.input / render.call_args.args[1])
                    self.assertEqual(manifest["language"], "pl-PL")
                else:
                    with self.assertRaisesRegex(ProductionError, "Niezgodny język"):
                        render_demo(self.workspace, "images.json", audio_index.name)
                    render.assert_not_called()

    def test_english_graphics_join_only_compatible_audio(self):
        images = render_graphics(self.workspace, Path("templates/infographics/nas-san-en.json"))
        self.assertEqual(self.read(images)["language"], "en-US")
        self.manifest["language"] = "en-GB"
        self.save_manifest()
        wrong_audio = self.run_audio()
        with self.assertRaisesRegex(ProductionError, "Niezgodny język"):
            render_demo(
                self.workspace, images.relative_to(self.input).as_posix(), wrong_audio.relative_to(self.input).as_posix(),
            )
        self.manifest["language"] = "en-US"
        self.save_manifest()
        audio = self.run_audio()
        film = render_demo(
            self.workspace, images.relative_to(self.input).as_posix(), audio.relative_to(self.input).as_posix(),
        )
        self.assertEqual(self.read(film.with_name("technical-report.json"))["project"]["language"], "en-US")

    def test_media_processes_do_not_inherit_elevenlabs_key(self):
        fake_key = "synthetic-credential-for-isolation-test"
        adapter = PiperProvider(Path(sys.executable))
        with patch.dict(os.environ, {"ELEVENLABS_API_KEY": fake_key, "SystemRoot": r"C:\Windows"}):
            with patch("subprocess.run", return_value=Mock(returncode=0, stderr="", stdout="")) as run:
                ffmpeg_audio("ffmpeg", self.input / "fixture.wav", ["-f", "null", "-"])
                run_tool("ffprobe", [], self.input, timeout=30)
                adapter._run(["--help"], self.input, timeout=30)
            self.assertEqual(os.environ["ELEVENLABS_API_KEY"], fake_key)
        self.assertEqual(run.call_count, 3)
        for args, kwargs in run.call_args_list:
            self.assertNotIn(fake_key, args[0])
            child_env = {name.upper(): value for name, value in kwargs["env"].items()}
            self.assertNotIn("ELEVENLABS_API_KEY", child_env)
            self.assertEqual(child_env["SYSTEMROOT"], r"C:\Windows")

    def test_process_limits_and_piper_passes_text_via_file(self):
        adapter = PiperProvider(Path(sys.executable))
        adapter.voice_args = ["-m", "fixture"]
        text = 'Zapis: --help, $(polecenie) i "cudzysłów".'
        output = self.input / "scene.wav"
        failure = subprocess.TimeoutExpired("test", 300)
        with patch("src.audio.providers.subprocess.run", side_effect=failure) as call:
            with self.assertRaisesRegex(ProductionError, "Piper CLI"):
                adapter.synthesize(text, output)
            args, kwargs = call.call_args
            self.assertNotIn(text, args[0])
            self.assertEqual(kwargs["timeout"], 300)
            self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
            self.assertFalse(kwargs.get("shell", False))
        self.assertEqual(output.with_suffix(".txt").read_text(encoding="utf-8"), text)
        with patch("src.video.render.subprocess.run", side_effect=failure):
            with self.assertRaisesRegex(ProductionError, "ffprobe.*limit czasu 30 s"):
                run_tool("ffprobe", [], self.input, timeout=30)
