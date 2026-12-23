"""Audio Production Engine CLI and run lifecycle."""

import argparse
import shutil
import sys
from pathlib import Path
from uuid import uuid4

from ..video.engine import workspace_directory, write_json
from ..video.manifest import SAMPLE_RATE, ProductionError
from ..video.render import tool_path
from .elevenlabs import (
    OUTPUT_FORMAT, RIGHTS_ERROR, ElevenLabsHTTPError, ElevenLabsProvider, rights_diagnostic,
)
from .manifest import load_manifest
from .processing import TARGET_LUFS, measure, normalize
from .pronunciation import load_dictionary
from .providers import PiperProvider, TTSProvider
from .quality import LUFS_TOLERANCE, MAX_PEAK_DBTP, MIN_DURATION, check_signal, pcm_duration, verify
from .report import write_handoff


def produce(
    workspace: Path,
    manifest_name: str,
    *,
    piper_python: Path | None = None,
    providers: dict[str, TTSProvider] | None = None,
    local_provider_names: frozenset[str] = frozenset(),
    dry_run: bool = False,
    allow_elevenlabs: bool = False,
) -> Path:
    workspace = workspace.resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    run_id = uuid4().hex
    work = workspace_directory(workspace, "processing") / run_id
    work.mkdir()
    report = {
        "schema_version": 1,
        "run_id": run_id,
        "manifest": manifest_name,
        "status": "failed",
        "expected": {
            "format": "wav", "codec": "pcm_s16le", "bits_per_sample": 16,
            "sample_rate": SAMPLE_RATE, "channels": 1, "integrated_lufs": TARGET_LUFS,
            "lufs_tolerance": LUFS_TOLERANCE, "max_true_peak_dbtp": MAX_PEAK_DBTP,
            "min_duration_seconds": MIN_DURATION,
        },
        "audio_validation": "not_run",
        "handoff_status": "not_run",
        "scenes": [],
        "errors": [],
    }
    stage = "manifest"
    active_scene = None
    output_report = None
    try:
        input_root = workspace_directory(workspace, "input")
        manifest = load_manifest(input_root, manifest_name)
        report["project"] = {
            "id": manifest.project_id, "title": manifest.title, "language": manifest.language,
        }
        report["tts"] = {
            "provider": manifest.provider, "voice": manifest.voice,
        }
        is_elevenlabs = manifest.provider == "elevenlabs"
        if is_elevenlabs:
            report["tts"].update(rights_diagnostic(manifest.rights))
        else:
            report["tts"]["parameters"] = manifest.parameters
        stage = "pronunciation"
        if manifest.pronunciation_dictionary is not None:
            report["tts"]["pronunciation_dictionary"] = manifest.pronunciation_dictionary
        pronunciation = load_dictionary(input_root, manifest)

        stage = "provider"
        registry = providers if providers is not None else {
            "piper": PiperProvider(piper_python or Path(sys.executable)),
            "elevenlabs": ElevenLabsProvider(),
        }
        provider = registry.get(manifest.provider)
        if provider is None:
            raise ProductionError(f"Niedostępny dostawca TTS: {manifest.provider}")
        if is_elevenlabs != isinstance(provider, ElevenLabsProvider):
            raise ProductionError("Nazwa elevenlabs jest zarezerwowana dla adapterów ElevenLabsProvider")
        if is_elevenlabs:
            if not dry_run and allow_elevenlabs is not True:
                raise ProductionError("ElevenLabs: użyj --dry-run lub potwierdź syntezę przez --allow-elevenlabs")
            if report["tts"]["rights_validation"] != "accepted":
                raise ProductionError(RIGHTS_ERROR)
            if dry_run:
                # The supplied adapter is irrelevant to offline planning and receives no callbacks.
                provider = ElevenLabsProvider()
            provider.prepare(manifest, input_root, allow_elevenlabs=not dry_run and allow_elevenlabs is True)
        elif dry_run:
            raise ProductionError("Tryb dry-run jest dostępny dla dostawcy ElevenLabs")
        else:
            if type(provider) is not PiperProvider and manifest.provider not in local_provider_names:
                raise ProductionError("Dostawca TTS nie ma jawnej deklaracji trybu lokalnego")
            provider.prepare(manifest, input_root)
        speech = [pronunciation.apply(scene.narration) for scene in manifest.scenes]
        provenance = {
            "source": f"Synteza TTS {manifest.provider}, głos {manifest.voice}",
            "rights": manifest.rights,
        }
        if isinstance(provider, ElevenLabsProvider):
            provenance.update(
                source=f"Synteza TTS ElevenLabs, model {provider.model}, głos {provider.voice}",
            )
            report["tts"].update(
                model=provider.model, voice_settings=provider.settings, output_format=OUTPUT_FORMAT,
            )
            report.update(credits=provider.usage, dry_run=dry_run)
            stage = "credit_plan"
            provider.plan([text for text, _ in speech])
            if dry_run:
                report["scenes"] = [
                    {"id": scene.scene_id, "status": "planned", "characters": len(text),
                     "pronunciation_replacements": replacements}
                    for scene, (text, replacements) in zip(manifest.scenes, speech, strict=True)
                ]
                report["status"] = "dry_run"
                diagnostic = work / "technical-report.json"
                write_json(diagnostic, report)
                return diagnostic
        stage = "tools"
        ffmpeg, ffprobe = tool_path("ffmpeg"), tool_path("ffprobe")

        raw = workspace_directory(work, "raw")
        staged_output = workspace_directory(work, "output")
        assets = []
        report["audio_validation"] = "incomplete"
        for scene, (speech_text, replacements) in zip(manifest.scenes, speech, strict=True):
            active_scene = scene.scene_id
            # A fixed prefix also makes Windows device names safe as scene IDs.
            filename = f"scene-{scene.scene_id}.wav"
            source, track = raw / filename, staged_output / filename
            details = {"id": active_scene, "status": "failed"}
            report["scenes"].append(details)
            stage = "synthesis"
            details["pronunciation_replacements"] = replacements
            provider.synthesize(speech_text, source)
            stage = "source_audio"
            source_duration = pcm_duration(source)
            measured = measure(ffmpeg, source)
            check_signal(measured, source)
            stage = "normalize"
            normalize(ffmpeg, source, track, measured)
            stage = "quality"
            verify(ffmpeg, ffprobe, track, details)
            if abs(details["duration_seconds"] - source_duration) > 1 / SAMPLE_RATE:
                raise ProductionError(f"Konwersja zmieniła czas nagrania: {filename}")
            details.update(status="passed", file=filename)
            assets.append({
                "id": active_scene,
                "audio": {
                    "path": f"audio/{run_id}/{filename}",
                    "provenance": provenance,
                },
            })

        report.update(audio_validation="passed", handoff_status="pending", status="pending")
        stage = "handoff"
        active_scene = None
        output = workspace_directory(workspace, "output") / run_id
        review = workspace_directory(workspace, "review") / run_id
        video_input = workspace_directory(input_root, "audio") / run_id
        for destination in (output, review, video_input):
            if destination.exists() or destination.is_symlink() or destination.is_junction():
                raise ProductionError(f"Zajęta ścieżka przebiegu: {destination}")
        staged_input = workspace_directory(work, "video-input")
        staged_review = workspace_directory(work, "review")
        for details in report["scenes"]:
            filename = details["file"]
            shutil.copyfile(staged_output / filename, staged_input / filename)
        write_handoff(staged_input / "video-audio.json", staged_review / "review.json", report, assets)
        write_json(staged_output / "technical-report.json", report)
        # Expose the montage index only after output and review are in place.
        staged_output.rename(output)
        output_report = output / "technical-report.json"
        staged_review.rename(review)
        staged_input.rename(video_input)
        report.update(handoff_status="passed", status="passed")
        final_report = work / "completed-report.json"
        write_json(final_report, report)
        final_report.replace(output_report)
    except (ProductionError, OSError, ValueError, RuntimeError) as exc:
        report.update(status="failed", failed_stage=stage)
        if report["handoff_status"] == "pending":
            report["handoff_status"] = "failed"
        if active_scene is not None:
            report["failed_scene"] = active_scene
        report["errors"].append(str(exc))
        if isinstance(exc, ElevenLabsHTTPError):
            report["api_error"] = exc.diagnostic
        diagnostic = work / "technical-report.json"
        try:
            write_json(diagnostic, report)
        except OSError as report_error:
            raise ProductionError(f"{exc}. Zapis raportu nie powiódł się: {report_error}") from exc
        if output_report is not None:
            try:
                replacement = work / "output-failure.json"
                shutil.copyfile(diagnostic, replacement)
                replacement.replace(output_report)
            except OSError:
                # The archived report stays pending. The diagnostic records the failure.
                pass
        scene_message = f", scena {active_scene}" if active_scene else ""
        raise ProductionError(f"{stage}{scene_message}: {exc}\nRaport: {diagnostic}") from exc
    return video_input / "video-audio.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Przygotuj ścieżki lektorskie z manifestu.")
    parser.add_argument("manifest", help="Ścieżka JSON względem katalogu workspace/input")
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    parser.add_argument("--piper-python", type=Path, help="Interpreter środowiska Piper")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--dry-run", action="store_true", help="Zaplanuj ElevenLabs bez klucza i sieci")
    modes.add_argument("--allow-elevenlabs", action="store_true", help="Zezwól na naliczane zapytania ElevenLabs")
    args = parser.parse_args(argv)
    try:
        result = produce(
            args.workspace, args.manifest, piper_python=args.piper_python,
            dry_run=args.dry_run, allow_elevenlabs=args.allow_elevenlabs,
        )
    except (OSError, ProductionError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
