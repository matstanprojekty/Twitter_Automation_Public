"""TTS adapter contract and offline Piper CLI implementation."""

import json
import subprocess
from pathlib import Path
from typing import Protocol

from ..media_process import multimedia_env
from ..video.manifest import ProductionError, local_file, object_value
from .manifest import Manifest


class TTSProvider(Protocol):
    def prepare(self, manifest: Manifest, input_root: Path) -> None:
        """Validate provider parameters and prepare the selected voice."""

    def synthesize(self, text: str, destination: Path) -> None:
        """Write one complete PCM WAV containing the requested narration."""


class PiperProvider:
    def __init__(self, python: Path):
        self.command = [str(python.resolve()), "-I", "-m", "piper_tts"]
        self.voice_args: list[str] = []

    def _run(self, arguments: list[str], cwd: Path, timeout: int) -> None:
        try:
            result = subprocess.run(
                [*self.command, *arguments],
                cwd=cwd,
                stdin=subprocess.DEVNULL,
                env=multimedia_env(),
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ProductionError(f"Piper CLI: {exc}") from exc
        if result.returncode:
            detail = (result.stderr or result.stdout).strip()
            raise ProductionError(f"Piper CLI, kod {result.returncode}: {detail}")

    def prepare(self, manifest: Manifest, input_root: Path) -> None:
        self.voice_args = []
        arguments = []
        limits = {
            "length_scale": ("--length-scale", 0.5, 2.0),
            "sentence_silence": ("--sentence-silence", 0.0, 2.0),
            "speaker_id": ("-s", 0, None),
        }
        for key, value in manifest.parameters.items():
            if key not in limits:
                raise ProductionError(f"tts.parameters.{key}: parametr nieobsługiwany przez Piper")
            flag, lower, upper = limits[key]
            if upper is None:
                if type(value) is not int or value < lower:
                    raise ProductionError(f"tts.parameters.{key}: wymagana liczba całkowita >= {lower}")
            elif type(value) not in (int, float) or not lower <= value <= upper:
                raise ProductionError(f"tts.parameters.{key}: dozwolony zakres {lower}–{upper}")
            arguments.extend((flag, str(value)))

        language = manifest.language.lower()
        family = language.split("-")[0]
        if family not in {"pl", "en"}:
            raise ProductionError("Piper w MVP obsługuje języki pl i en")
        model_name = f"voices/{manifest.voice}.onnx"
        try:
            model = local_file(input_root, model_name, ".onnx")
            config = local_file(input_root, model_name + ".json", ".json")
        except ProductionError as exc:
            raise ProductionError(f"Głos {manifest.voice} ({manifest.language}): {exc}") from exc
        try:
            metadata = object_value(json.loads(config.read_text(encoding="utf-8")), config.name)
        except (ValueError, RecursionError) as exc:
            raise ProductionError(f"Niepoprawna konfiguracja głosu Piper: {config.name}") from exc
        voice_language = object_value(metadata.get("language"), "model.language").get("code")
        if isinstance(voice_language, str):
            voice_language = voice_language.replace("_", "-").lower()
        if voice_language != language and (
            not isinstance(voice_language, str) or voice_language.split("-")[0] != language
        ):
            raise ProductionError(f"Głos {manifest.voice} nie pasuje do języka {manifest.language}")
        espeak = object_value(metadata.get("espeak"), "model.espeak").get("voice")
        if (
            metadata.get("phoneme_type") != "espeak"
            or not isinstance(espeak, str)
            or espeak.lower().split("-")[0] != family
        ):
            raise ProductionError("Piper wymaga lokalnego głosu korzystającego z eSpeak NG")
        espeak = espeak.lower()
        opposite = {"en-us": "en-gb", "en-gb": "en-us"}.get(voice_language)
        if opposite and (espeak == opposite or espeak.startswith(opposite + "-")):
            raise ProductionError(f"Głos {manifest.voice}: fonemizator eSpeak {espeak!r} nie pasuje do {voice_language}")
        speaker = manifest.parameters.get("speaker_id")
        if speaker is not None:
            count = metadata.get("num_speakers")
            if type(count) is not int or speaker >= count:
                raise ProductionError("tts.parameters.speaker_id: głos nie zawiera tego mówcy")
        self._run(["--help"], input_root, timeout=30)
        self.voice_args = ["-m", str(model), "-c", str(config), *arguments]

    def synthesize(self, text: str, destination: Path) -> None:
        if not self.voice_args:
            raise ProductionError("Piper nie ma przygotowanego głosu")
        text_path = destination.with_suffix(".txt")
        with text_path.open("x", encoding="utf-8") as file:
            # Piper reads input files one utterance per line.
            file.write(" ".join(text.splitlines()))
        self._run(
            [*self.voice_args, "-f", str(destination), "--input-file", str(text_path)],
            destination.parent,
            timeout=300,
        )
