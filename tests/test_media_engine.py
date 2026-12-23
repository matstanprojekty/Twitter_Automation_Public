import json
import shutil
import struct
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from generate_media_fixtures import COLORS, create_fixtures, tone
from src.video.engine import main, produce, write_json
from src.video.manifest import ProductionError, load_manifest
from src.video.render import output_errors, probe_film, render_film, tool_path


class MediaEngineTests(unittest.TestCase):
    def setUp(self):
        processing = Path("workspace/processing")
        processing.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=processing, prefix="media-engine-test-")
        self.addCleanup(temporary.cleanup)
        self.workspace = Path(temporary.name).resolve()
        self.input = self.workspace / "input"
        self.manifest_path = create_fixtures(self.input)
        self.manifest_name = self.manifest_path.relative_to(self.input).as_posix()

    def read_json(self, path):
        return json.loads(path.read_text(encoding="utf-8"))

    def edit_manifest(self, change):
        data = self.read_json(self.manifest_path)
        change(data)
        self.manifest_path.write_text(json.dumps(data), encoding="utf-8")

    def check_failure(self, error, stage):
        with self.assertRaisesRegex(ProductionError, error):
            produce(self.workspace, self.manifest_name)
        for name in ("output", "review"):
            self.assertEqual(list((self.workspace / name).glob("*")), [])
        (diagnostic,) = (self.workspace / "processing").glob("*/technical-report.json")
        report = self.read_json(diagnostic)
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["failed_stage"], stage)
        self.assertTrue(report["errors"])
        return report

    def test_incomplete_manifest(self):
        self.edit_manifest(lambda data: data.pop("title"))
        self.check_failure(r"manifest\.title", "manifest")

    def test_missing_input(self):
        (self.manifest_path.parent / "tone-2.wav").unlink()
        self.check_failure("Brak pliku wejściowego.*tone-2", "manifest")

    def test_zero_sample_rate_wav_reports_manifest_error(self):
        audio = self.manifest_path.parent / "tone-2.wav"
        header_and_pcm = bytearray(audio.read_bytes())
        # The fixture has a PCM fmt chunk at byte 12 and a sample rate at byte 24.
        self.assertEqual(header_and_pcm[12:16], b"fmt ")
        struct.pack_into("<I", header_and_pcm, 24, 0)
        audio.write_bytes(header_and_pcm)

        report = self.check_failure("częstotliwość próbkowania.*tone-2.wav", "manifest")
        self.assertIsNone(report["probe"])

    def test_path_outside_input(self):
        outside = self.workspace / "outside.png"
        shutil.copyfile(self.manifest_path.parent / "board-1.png", outside)
        for path in ("../outside.png", str(outside), r"..\outside.png", "C:/outside.png"):
            with self.subTest(path=path):
                self.edit_manifest(lambda data: data["scenes"][0]["image"].update(path=path))
                with self.assertRaisesRegex(ProductionError, "Niedozwolona ścieżka"):
                    produce(self.workspace, self.manifest_name)
        reports = list((self.workspace / "processing").glob("*/technical-report.json"))
        self.assertEqual(len(reports), 4)
        self.assertEqual(list((self.workspace / "output").glob("*")), [])

    def test_successful_run(self):
        self.assertEqual(main([self.manifest_name, "--workspace", str(self.workspace)]), 0)
        (film,) = (self.workspace / "output").glob("*/film.mp4")
        report = self.read_json(film.with_name("technical-report.json"))
        review = self.read_json(self.workspace / "review" / film.parent.name / "review.json")
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["errors"], [])
        self.assertEqual([scene["frames"] for scene in report["scenes"]], [17, 23, 31])
        self.assertEqual(review["status"], "pending_manual_review")
        self.assertEqual(self.workspace / review["film"], film)
        self.assertEqual(
            self.workspace / review["technical_report"], film.with_name("technical-report.json")
        )
        self.assertEqual(review["run_id"], report["run_id"])
        video, audio = report["probe"]["streams"]
        self.assertEqual((video["codec_name"], audio["codec_name"]), ("h264", "aac"))
        self.assertEqual((video["width"], video["height"], video["avg_frame_rate"]), (1920, 1080, "30/1"))
        pixels = subprocess.check_output([
            "ffmpeg", "-v", "error", "-i", str(film), "-vf",
            "select='eq(n,0)+eq(n,16)+eq(n,17)+eq(n,39)+eq(n,40)+eq(n,70)',"
            "crop=2:2:0:0,format=rgb24", "-fps_mode", "passthrough", "-f", "rawvideo", "-",
        ])
        self.assertEqual(len(pixels), 72)
        for index, color in enumerate(COLORS):
            for offset in (index * 24, index * 24 + 12):
                self.assertTrue(all(abs(actual - expected) < 8 for actual, expected in
                                    zip(pixels[offset:offset + 3], color, strict=True)))

    def test_filter_graph_stays_in_processing(self):
        film = produce(self.workspace, self.manifest_name)
        graph = self.workspace / "processing" / film.parent.name / "filters.txt"

        self.assertIn("concat=n=3", graph.read_text(encoding="utf-8"))
        self.assertEqual(
            {artifact.name for artifact in film.parent.iterdir()},
            {"film.mp4", "technical-report.json"},
        )

    def test_renderer_accepts_independent_directories_and_relative_paths(self):
        manifest = load_manifest(self.input, self.manifest_name)
        caller_directory = Path.cwd().resolve()
        scenes = tuple(
            replace(
                scene,
                image=scene.image.relative_to(caller_directory),
                audio=scene.audio.relative_to(caller_directory),
            )
            for scene in manifest.scenes
        )
        work = self.workspace / "custom work directory"
        target = self.workspace / "custom destination"
        work.mkdir()
        target.mkdir()
        film = target / "demo.mp4"

        render_film(
            tool_path("ffmpeg"),
            replace(manifest, scenes=scenes),
            film.relative_to(caller_directory),
            working_directory=work.relative_to(caller_directory),
        )

        self.assertTrue((work / "filters.txt").is_file())
        self.assertEqual(list(target.iterdir()), [film])
        probe = probe_film(tool_path("ffprobe"), film)
        self.assertEqual(output_errors(probe, sum(scene.frames for scene in scenes)), [])

    def test_wrong_output_parameters(self):
        scratch = self.workspace / "processing"
        scratch.mkdir()
        bad_film = scratch / "wrong-resolution.mp4"
        subprocess.run([
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=320x180:r=30",
            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "1",
            "-c:v", "libx264", "-c:a", "aac", "-brand", "mp42", str(bad_film),
        ], check=True)
        def copy_bad_film(_, __, path, *, working_directory):
            shutil.copyfile(bad_film, path)

        with patch("src.video.engine.render_film", side_effect=copy_bad_film):
            report = self.check_failure("Wymagana rozdzielczość", "probe")
        self.assertEqual(report["probe"]["streams"][0]["width"], 320)

    def test_repeated_run_preserves_previous_output(self):
        # A one-frame scene exercises the shortest possible transition.
        tone(self.manifest_path.parent / "tone-2.wav", period=80, samples=53)
        first = produce(self.workspace, self.manifest_name)
        first_files = [
            first, first.with_name("technical-report.json"),
            self.workspace / "review" / first.parent.name / "review.json",
        ]
        original = [path.read_bytes() for path in first_files]
        second = produce(self.workspace, self.manifest_name)
        self.assertNotEqual(first.parent.name, second.parent.name)
        self.assertEqual([path.read_bytes() for path in first_files], original)
        self.assertEqual(self.read_json(second.with_name("technical-report.json"))["expected"]["frames"], 49)
        self.assertEqual(len(list((self.workspace / "output").glob("*/film.mp4"))), 2)
        self.assertEqual(len(list((self.workspace / "review").glob("*/review.json"))), 2)

    def test_render_error_keeps_partial_film_in_processing(self):
        def partial_render(_, __, film, *, working_directory):
            film.write_bytes(b"partial")
            raise ProductionError("przerwany render")

        with patch("src.video.engine.render_film", side_effect=partial_render):
            self.check_failure("przerwany render", "render")
        (partial,) = (self.workspace / "processing").glob("*/output/film.mp4")
        self.assertEqual(partial.read_bytes(), b"partial")

    def test_missing_handoff_artifact_blocks_review(self):
        for artifact in ("film.mp4", "technical-report.json"):
            with self.subTest(artifact=artifact):
                def write_without_artifact(path, data):
                    write_json(path, data)
                    if path.name == "review.json":
                        (path.parent.parent / "output" / artifact).unlink()

                with patch("src.video.engine.write_json", side_effect=write_without_artifact):
                    with self.assertRaisesRegex(ProductionError, artifact.replace(".", r"\.")):
                        produce(self.workspace, self.manifest_name)

                self.assertEqual(list((self.workspace / "output").iterdir()), [])
                self.assertEqual(list((self.workspace / "review").iterdir()), [])

    def test_interruption_before_either_handoff_rename(self):
        rename = Path.rename
        first = produce(self.workspace, self.manifest_name)
        first_review = self.workspace / "review" / first.parent.name / "review.json"
        originals = first.read_bytes(), first_review.read_bytes()

        for stop_at in ("output", "review"):
            with self.subTest(stop_at=stop_at):
                def interrupt_rename(source, target):
                    if target.parent.name == stop_at:
                        raise KeyboardInterrupt
                    return rename(source, target)

                with patch.object(Path, "rename", interrupt_rename):
                    with self.assertRaises(KeyboardInterrupt):
                        produce(self.workspace, self.manifest_name)

                self.assertEqual(list((self.workspace / "review").glob("*/review.json")), [first_review])
                self.assertEqual((first.read_bytes(), first_review.read_bytes()), originals)
                other_outputs = set((self.workspace / "output").iterdir()) - {first.parent}
                if stop_at == "output":
                    self.assertEqual(other_outputs, set())
                else:
                    (unreviewed,) = other_outputs
                    self.assertTrue((unreviewed / "film.mp4").is_file())
                    report = self.read_json(unreviewed / "technical-report.json")
                    self.assertEqual(report["status"], "passed")

    def test_review_rename_error_keeps_validated_output_and_diagnostic(self):
        rename = Path.rename

        def fail_review_rename(source, target):
            if target.parent.name == "review":
                raise OSError("błąd przeniesienia rekordu przeglądu")
            return rename(source, target)

        with patch.object(Path, "rename", fail_review_rename):
            with self.assertRaisesRegex(ProductionError, "błąd przeniesienia rekordu przeglądu"):
                produce(self.workspace, self.manifest_name)

        self.assertEqual(list((self.workspace / "review").iterdir()), [])
        (film,) = (self.workspace / "output").glob("*/film.mp4")
        report = self.read_json(film.with_name("technical-report.json"))
        diagnostic = self.read_json(
            self.workspace / "processing" / film.parent.name / "technical-report.json"
        )
        self.assertEqual(report["status"], "passed")
        self.assertEqual(diagnostic["status"], "failed")
        self.assertEqual(diagnostic["failed_stage"], "handoff")


if __name__ == "__main__":
    unittest.main()
