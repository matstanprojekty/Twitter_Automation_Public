import json
import struct
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

from generate_media_fixtures import create_fixtures, tone
from src.audio.demo import SCENE_IDS, produce as make_demo
from src.audio.engine import produce
from src.audio.manifest import load_manifest
from src.audio.quality import verify
from src.video.engine import write_json
from src.video.manifest import ProductionError
from src.video.render import tool_path


class FixtureProvider:
    def prepare(self, manifest, input_root):
        pass

    def synthesize(self, text, destination):
        tone(destination, 54, 24_000)


class AudioEngineFixture(unittest.TestCase):
    def setUp(self):
        processing = Path("workspace/processing")
        processing.mkdir(parents=True, exist_ok=True)
        directory = tempfile.TemporaryDirectory(dir=processing, prefix="audio-test-")
        self.addCleanup(directory.cleanup)
        self.workspace = Path(directory.name).resolve()
        self.input = self.workspace / "input"
        self.input.mkdir()
        self.manifest = {
            "schema_version": 1, "project_id": "nas-san", "title": "Próba", "language": "pl",
            "tts": {"provider": "fixture", "voice": "tone", "rights": "Dźwięk testowy"},
            "scenes": [{"id": scene, "narration": "Zażółć gęślą jaźń."} for scene in SCENE_IDS],
        }
        self.save_manifest()
        self.provider = FixtureProvider()
        self.providers = {"fixture": self.provider}

    def save_manifest(self):
        (self.input / "narration.json").write_text(json.dumps(self.manifest), encoding="utf-8")

    def run_audio(self):
        return produce(
            self.workspace, "narration.json", providers=self.providers, local_provider_names=frozenset({"fixture"}),
        )

    def read(self, path):
        return json.loads(path.read_text(encoding="utf-8"))

    def assert_failure(self, pattern, stage):
        with self.assertRaisesRegex(ProductionError, pattern):
            self.run_audio()
        (report,) = (self.workspace / "processing").glob("*/technical-report.json")
        diagnostic = self.read(report)
        self.assertEqual(diagnostic["failed_stage"], stage)
        self.assertEqual(diagnostic["status"], "failed")
        self.assertTrue(diagnostic["errors"])
        self.assertEqual(list((self.input / "audio").glob("*")), [])
        self.assertEqual(list((self.workspace / "output").glob("*")), [])
        self.assertEqual(list((self.workspace / "review").glob("*")), [])
        return diagnostic


class AudioEngineTests(AudioEngineFixture):
    def test_manifest(self):
        manifest = load_manifest(self.input, "narration.json")
        self.assertEqual(manifest.language, "pl")
        self.assertEqual(manifest.parameters, {})
        self.assertEqual([scene.scene_id for scene in manifest.scenes], list(SCENE_IDS))
        self.assertEqual(manifest.scenes[0].narration, "Zażółć gęślą jaźń.")

    def test_required_fields_and_version(self):
        for key in ("schema_version", "project_id", "title", "language", "tts", "scenes"):
            with self.subTest(key=key):
                value = self.manifest.pop(key)
                self.save_manifest()
                with self.assertRaises(ProductionError):
                    load_manifest(self.input, "narration.json")
                self.manifest[key] = value
        self.manifest["schema_version"] = True
        self.save_manifest()
        with self.assertRaisesRegex(ProductionError, "schema_version"):
            load_manifest(self.input, "narration.json")

    def test_invalid_scene_and_duplicate_windows_filename(self):
        first, second, _ = self.manifest["scenes"]
        second["id"] = first["id"].upper()
        self.save_manifest()
        with self.assertRaisesRegex(ProductionError, "powtórzony"):
            load_manifest(self.input, "narration.json")
        second.update(id="other", narration=" ")
        self.save_manifest()
        with self.assertRaisesRegex(ProductionError, "narration"):
            load_manifest(self.input, "narration.json")

    def test_disallowed_paths(self):
        for name in ("../narration.json", "C:/file.json", "/file.json", "a\\manifest.json",
                     "https://example.org/a.json", "NUL.json"):
            with self.subTest(name=name), self.assertRaisesRegex(ProductionError, "Niedozwolona"):
                load_manifest(self.input, name)
        for field in ("scene", "voice"):
            with self.subTest(field=field):
                entry, key = (
                    (self.manifest["scenes"][0], "id") if field == "scene"
                    else (self.manifest["tts"], "voice")
                )
                original = entry[key]
                entry[key] = "../outside"
                self.save_manifest()
                with self.assertRaisesRegex(ProductionError, "niedozwolony identyfikator"):
                    load_manifest(self.input, "narration.json")
                entry[key] = original

    def test_unavailable_provider(self):
        self.providers.clear()
        self.assert_failure("Niedostępny dostawca TTS", "provider")

    def test_missing_local_voice(self):
        self.manifest["tts"].update(provider="piper", voice="pl_PL-darkman-medium")
        self.save_manifest()
        with self.assertRaisesRegex(ProductionError, "Brak pliku wejściowego.*onnx"):
            produce(self.workspace, "narration.json")

    def test_synthesis_error(self):
        with patch.object(self.provider, "synthesize", side_effect=ProductionError("Błąd syntezy")):
            report = self.assert_failure("Błąd syntezy", "synthesis")
        self.assertEqual(report["failed_scene"], SCENE_IDS[0])

    def test_corrupt_second_scene_blocks_handoff(self):
        def broken(text, destination):
            if destination.stem == f"scene-{SCENE_IDS[1]}":
                destination.write_bytes(b"bad WAV")
            else:
                tone(destination, 54, 24_000)

        with patch.object(self.provider, "synthesize", side_effect=broken):
            report = self.assert_failure("Niepoprawny plik PCM WAV", "source_audio")
        self.assertEqual(report["failed_scene"], SCENE_IDS[1])
        self.assertEqual(report["scenes"][0]["status"], "passed")

    def test_empty_wav(self):
        with patch.object(self.provider, "synthesize", side_effect=lambda text, path: tone(path, 54, 0)):
            self.assert_failure("Pusty lub zbyt krótki", "source_audio")

    def test_silent_wav(self):
        def silence(text, path):
            with wave.open(str(path), "wb") as stream:
                stream.setparams((1, 2, 24_000, 0, "NONE", "not compressed"))
                stream.writeframes(bytes(48_000))

        with patch.object(self.provider, "synthesize", side_effect=silence):
            self.assert_failure("Cisza lub brak mierzalnego sygnału", "source_audio")

    def test_truncated_wav(self):
        def truncate(text, path):
            tone(path, 54, 24_000)
            path.write_bytes(path.read_bytes()[:-512])

        with patch.object(self.provider, "synthesize", side_effect=truncate):
            self.assert_failure("Niekompletny WAV", "source_audio")

    def test_quality_rejects_wrong_format_and_loudness(self):
        path = self.input / "wrong.wav"
        with wave.open(str(path), "wb") as stream:
            stream.setparams((2, 1, 22050, 0, "NONE", "not compressed"))
            stream.writeframes(bytes(44100))
        ffmpeg, ffprobe = tool_path("ffmpeg"), tool_path("ffprobe")
        with self.assertRaisesRegex(ProductionError, "Wymagany WAV PCM"):
            verify(ffmpeg, ffprobe, path, {})
        fixture = self.input / "tone.wav"
        tone(fixture, 108, 48_000)
        with wave.open(str(fixture), "rb") as stream:
            samples = struct.unpack("<48000h", stream.readframes(48_000))
        pcm = struct.pack("<48000h", *(sample * 4 for sample in samples))
        with wave.open(str(path), "wb") as stream:
            stream.setparams((1, 2, 48_000, 0, "NONE", "not compressed"))
            stream.writeframes(pcm)
        with self.assertRaisesRegex(ProductionError, "Głośność"):
            verify(ffmpeg, ffprobe, path, {})

    def test_output_collision_and_retry_preserve_prior_run(self):
        first = self.run_audio()
        payload = self.read(first)
        track = self.input / payload["scenes"][0]["audio"]["path"]
        original = track.read_bytes()
        with patch("src.audio.engine.uuid4", return_value=UUID(payload["run_id"])):
            with self.assertRaises(FileExistsError):
                self.run_audio()
        second = self.run_audio()
        self.assertNotEqual(first, second)
        self.assertEqual(track.read_bytes(), original)
        archive = self.workspace / "output" / payload["run_id"]
        self.assertEqual((archive / track.name).read_bytes(), original)
        self.assertEqual(self.read(archive / "technical-report.json")["status"], "passed")

    def test_failed_input_rename_does_not_expose_video_index(self):
        rename = Path.rename

        def fail_index(source, destination):
            if source.name == "video-input":
                raise OSError("błąd przekazania")
            return rename(source, destination)

        with patch.object(Path, "rename", fail_index):
            with self.assertRaisesRegex(ProductionError, "handoff.*błąd przekazania"):
                self.run_audio()
        self.assertEqual(list((self.input / "audio").glob("*")), [])
        (output,) = (self.workspace / "output").glob("*/technical-report.json")
        (diagnostic,) = (self.workspace / "processing").glob("*/technical-report.json")
        archived = self.read(output)
        self.assertEqual(archived["status"], "failed")
        self.assertEqual(archived["audio_validation"], "passed")
        self.assertEqual(archived["handoff_status"], "failed")
        self.assertEqual(archived, self.read(diagnostic))
        self.assertEqual(archived["failed_stage"], "handoff")
        self.assertTrue(list(output.parent.glob("*.wav")))

    def test_media_integration(self):
        audio = self.run_audio()
        video = self.read(create_fixtures(self.input))
        images = self.input / "images.json"
        write_json(images, {
            "schema_version": 1,
            "images": [
                {"id": scene_id, "image": scene["image"]}
                for scene_id, scene in reversed(list(zip(SCENE_IDS, video["scenes"], strict=True)))
            ],
        })
        film = make_demo(self.workspace, images.name, audio.relative_to(self.input).as_posix())
        report = self.read(film.with_name("technical-report.json"))
        self.assertEqual(report["status"], "passed")
        self.assertEqual([scene["id"] for scene in report["scenes"]], list(SCENE_IDS))
        self.assertEqual([scene["frames"] for scene in report["scenes"]], [30, 30, 30])
        stream_types = [stream["codec_type"] for stream in report["probe"]["streams"]]
        self.assertEqual(stream_types, ["video", "audio"])


if __name__ == "__main__":
    unittest.main()
