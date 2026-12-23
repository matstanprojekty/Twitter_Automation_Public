"""Opt-in smoke tests using already installed Polish and English Piper models."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path

from src.audio.engine import produce


@unittest.skipUnless(os.environ.get("AUDIO_TEST_PIPER_PYTHON"), "Wymagany lokalny interpreter Piper")
class PiperSmokeTest(unittest.TestCase):
    def test_polish_narration(self):
        self.check_narration(
            "nas-san.json", "pl-PL", "To jest lokalna próba. Serwer NAS obsługuje SMB i NFS.", 3,
        )

    def test_english_narration(self):
        self.check_narration(
            "nas-san-en.json", "en-US", "A SAN can use Fibre Channel or carry SCSI commands with iSCSI.", 3,
        )

    def test_polish_cli_writes_exact_output_path(self):
        self.check_output_path(
            "pl_PL-darkman-medium", "Zażółć gęślą jaźń. Serwer [[ nˈæs ]] udostępnia pliki.",
        )

    def test_english_cli_writes_exact_output_path(self):
        self.check_output_path(
            "en_US-joe-medium", "A storage array can carry commands over Fibre Channel.",
        )

    def local_model(self, voice):
        model = Path("workspace/input/voices").resolve() / f"{voice}.onnx"
        if not model.is_file():
            self.skipTest(f"Wymagany zatwierdzony lokalny model {model.name}")
        return model

    def check_output_path(self, voice, text):
        model = self.local_model(voice)
        piper = Path(os.environ["AUDIO_TEST_PIPER_PYTHON"]).resolve()
        with tempfile.TemporaryDirectory(dir="workspace/processing", prefix="piper-cli-test-") as directory:
            root = Path(directory).resolve()
            narration = root / "tekst wejściowy.txt"
            requested = root / "wynik żądany.wav"
            narration.write_text(text, encoding="utf-8")
            completed = subprocess.run(
                [
                    str(piper), "-I", "-m", "piper_tts", "-m", str(model), "-c", str(model) + ".json",
                    "--input-file", str(narration), "-f", str(requested),
                ],
                cwd=root,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=300,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr.decode("utf-8", "replace"))
            self.assertCountEqual(root.iterdir(), [narration, requested])
            with wave.open(str(requested), "rb") as wav:
                self.assertEqual((wav.getframerate(), wav.getnchannels(), wav.getsampwidth()), (22050, 1, 2))
                frames = wav.getnframes()
                self.assertGreater(frames, wav.getframerate())
                self.assertEqual(len(wav.readframes(frames)), frames * wav.getsampwidth())

    def check_narration(self, template, language, narration, replacements):
        example = json.loads((Path("templates/audio") / template).read_text(encoding="utf-8"))
        model = self.local_model(example["tts"]["voice"])
        with tempfile.TemporaryDirectory(dir="workspace/processing", prefix="piper-test-") as directory:
            workspace = Path(directory)
            voices = workspace / "input" / "voices"
            voices.mkdir(parents=True)
            for path in (model, model.with_suffix(".onnx.json")):
                shutil.copyfile(path, voices / path.name)
            dictionary = Path("templates/audio/pronunciation/nas-san.json")
            shutil.copyfile(dictionary, voices.parent / "pronunciation.json")
            example["tts"]["pronunciation_dictionary"] = "pronunciation.json"
            example["scenes"] = [{"id": "test", "narration": narration}]
            manifest = voices.parent / "test.json"
            original = json.dumps(example)
            manifest.write_text(original, encoding="utf-8")
            index = produce(
                workspace, "test.json", piper_python=Path(os.environ["AUDIO_TEST_PIPER_PYTHON"]),
            )
            data = json.loads(index.read_text(encoding="utf-8"))
            self.assertEqual(data["project"]["language"], language)
            self.assertEqual(manifest.read_text(encoding="utf-8"), original)
            self.assertEqual([scene["id"] for scene in data["scenes"]], ["test"])
            self.assertTrue((voices.parent / data["scenes"][0]["audio"]["path"]).is_file())
            report_path = workspace / "output" / data["run_id"] / "technical-report.json"
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "passed")
            self.assertGreater(report["scenes"][0]["duration_seconds"], 1)
            self.assertTrue(report["scenes"][0]["decoded"])
            self.assertEqual(report["scenes"][0]["pronunciation_replacements"], replacements)
