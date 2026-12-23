import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

from PIL import Image, ImageDraw

from generate_media_fixtures import tone
from src.graphics.engine import main, produce
from src.graphics.manifest import load_manifest
from src.graphics.render import fit_text, font
from src.video.engine import produce as produce_video
from src.video.manifest import ProductionError, load_manifest as load_video_manifest


DEMO = Path("templates/infographics/nas-san.json")


class GraphicEngineTests(unittest.TestCase):
    def setUp(self):
        processing = Path("workspace/processing")
        processing.mkdir(parents=True, exist_ok=True)
        directory = tempfile.TemporaryDirectory(dir=processing, prefix="graphic-engine-test-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.workspace = self.root / "workspace"
        self.graphics = self.workspace / "input" / "graphics"
        self.data = self.read_json(DEMO)

    def read_json(self, path):
        return json.loads(path.read_text(encoding="utf-8"))

    def write_manifest(self, data):
        path = self.root / "manifest.json"
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return path

    def test_png_rgb_dimensions_and_index(self):
        self.assertNotIn("language", self.data)
        index = produce(self.workspace, DEMO)
        self.assertEqual(index.parent.parent, self.graphics)
        data = self.read_json(index)
        self.assertNotIn("language", data)
        self.assertEqual(data["run_id"], index.parent.name)
        self.assertEqual(
            [entry["id"] for entry in data["images"]],
            ["nas-architecture", "san-architecture", "nas-vs-san"],
        )
        for entry in data["images"]:
            with self.subTest(board=entry["id"]):
                path = self.workspace / "input" / entry["image"]["path"]
                self.assertEqual(path.parent, index.parent)
                with Image.open(path) as image:
                    self.assertEqual((image.format, image.mode, image.size), ("PNG", "RGB", (1920, 1080)))
                    image.verify()
                with Image.open(path) as image:
                    image.load()
                    self.assertTrue(all(low < high for low, high in image.getextrema()))

    def test_invalid_manifest_is_rejected(self):
        samples = [
            ("schema_version", lambda d: d.update(schema_version=True)),
            ("resolution.width", lambda d: d["resolution"].update(width=1280)),
            ("branding.theme", lambda d: d["branding"].update(theme="unknown")),
            ("template", lambda d: d["boards"][0].update(template="unknown")),
            ("subtitle", lambda d: d["boards"][0]["text"].pop("subtitle")),
            ("subtitle", lambda d: d["boards"][0]["text"].update(subtitle=" ")),
            ("powtórzony", lambda d: d["boards"][1].update(id="NAS-ARCHITECTURE")),
            ("powtórzony", lambda d: d["boards"][0]["nodes"][1].update(id="client")),
            ("sąsiednich", lambda d: d["boards"][0]["connections"][0].update(to="missing")),
            ("sąsiednich", lambda d: d["boards"][0]["connections"][0].update(to="disks")),
            ("direction", lambda d: d["boards"][0]["connections"][0].update(direction="other")),
            ("subjects", lambda d: d["boards"][2]["subjects"].pop()),
            ("rows", lambda d: d["boards"][2]["rows"].clear()),
            ("https|HTTPS", lambda d: d["boards"][0]["sources"][0].update(url="file:///C:/test")),
            ("nieznane pola", lambda d: d["boards"][0].update(output="outside.png")),
        ]
        for expected, mutate in samples:
            with self.subTest(expected=expected):
                data = self.read_json(DEMO)
                mutate(data)
                with self.assertRaisesRegex(ProductionError, expected):
                    produce(self.workspace, self.write_manifest(data))
        invalid = self.root / "duplicate.json"
        invalid.write_text('{"schema_version": 1, "schema_version": 2}', encoding="utf-8")
        with self.assertRaisesRegex(ProductionError, "Powtórzone pole JSON"):
            load_manifest(invalid)
        self.assertFalse(self.graphics.exists())

    def test_manifest_accepts_explicit_language(self):
        for language in ("pl-PL", "en-US", "en-GB"):
            with self.subTest(language=language):
                manifest = self.write_manifest({**self.data, "language": language})
                self.assertEqual(load_manifest(manifest)["language"], language)

    def test_manifest_rejects_malformed_language(self):
        for language in (None, 42, False, "", " ", "en_US", "en--GB", "en-GB!"):
            with self.subTest(language=language):
                manifest = self.write_manifest({**self.data, "language": language})
                with self.assertRaisesRegex(ProductionError, r"manifest\.language"):
                    load_manifest(manifest)

    def test_invalid_source_ports_are_rejected(self):
        source = self.data["boards"][0]["sources"][0]
        for port in ("abc", "0", "99999"):
            with self.subTest(port=port):
                source["url"] = f"https://example.test:{port}/reference"
                with self.assertRaisesRegex(ProductionError, r"sources\[0\]\.url"):
                    load_manifest(self.write_manifest(self.data))
        source["url"] = "https://example.test:8443/reference"
        self.assertEqual(
            load_manifest(self.write_manifest(self.data))["boards"][0]["sources"][0], source
        )

    def test_diagram_orders_connections_and_preserves_direction(self):
        connections = self.data["boards"][0]["connections"]
        connections[0].update({"from": "nas", "to": "client", "direction": "forward"})
        connections.reverse()
        diagram = load_manifest(self.write_manifest(self.data))["boards"][0]
        self.assertEqual(
            [(edge["left"], edge["right"]) for edge in diagram["connections"]],
            [(True, False), (True, True)],
        )

    def test_long_text_wraps_inside_a_bounded_region(self):
        value = "Zażółć gęślą jaźń. " * 4
        box = (21, 20, 349, 141)
        with Image.new("L", (380, 165)) as image:
            draw = ImageDraw.Draw(image)
            point, wrapped, options = fit_text(draw, value, box, "description", "demo")
            self.assertIn("\n", wrapped)
            self.assertEqual(wrapped.split(), value.split())
            face = options["font"]
            missing = bytes(face.getmask("\U0010ffff"))
            for letter in "ąćęłńóśźżĄĆĘŁŃÓŚŹŻ":
                with self.subTest(letter=letter):
                    self.assertNotEqual(bytes(face.getmask(letter)), missing)
            draw.multiline_text(point, wrapped, fill=255, **options)
            x0, y0, x1, y1 = image.getbbox()
            self.assertTrue(box[0] <= x0 < x1 <= box[2])
            self.assertTrue(box[1] <= y0 < y1 <= box[3])
        self.data["boards"][0]["nodes"][0]["description"] = value.strip()
        self.assertTrue(produce(self.workspace, self.write_manifest(self.data)).is_file())

    def test_unfittable_text_leaves_no_run(self):
        self.data["boards"][2]["rows"][0]["right"] = "W" * 300
        with self.assertRaisesRegex(ProductionError, r"nas-vs-san\.rows\[0\]\.right"):
            produce(self.workspace, self.write_manifest(self.data))
        self.assertEqual(list(self.graphics.glob("*")), [])

    def test_unavailable_fonts_report_error_instead_of_missing_glyphs(self):
        font.cache_clear()
        self.addCleanup(font.cache_clear)
        with patch("src.graphics.render.FONT_PAIRS", ()):
            with self.assertRaisesRegex(ProductionError, "fontu z polskimi znakami"):
                produce(self.workspace, DEMO)
        self.assertEqual(list(self.graphics.glob("*")), [])

    def test_png_encoder_failure_names_board_and_leaves_no_partial_run(self):
        save = Image.Image.save
        first_stream = []

        def fail_second(image, stream, **options):
            if first_stream:
                raise OSError("błąd kodera PNG")
            first_stream.append(stream)
            return save(image, stream, **options)

        stdout, stderr = StringIO(), StringIO()
        with (
            patch.object(Image.Image, "save", fail_second),
            redirect_stdout(stdout),
            redirect_stderr(stderr),
        ):
            result = main([str(DEMO), "--workspace", str(self.workspace)])
        self.assertEqual(result, 1)
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("san-architecture.png: błąd kodera PNG", stderr.getvalue())
        self.assertEqual(list(self.graphics.glob("*")), [])

    def test_new_run_and_collision_preserve_previous_run(self):
        first = produce(self.workspace, DEMO)
        snapshot = {path.name: path.read_bytes() for path in first.parent.iterdir()}
        second = produce(self.workspace, DEMO)
        self.assertNotEqual(first.parent, second.parent)
        with patch("src.graphics.engine.uuid4", return_value=UUID(hex=first.parent.name)):
            with self.assertRaisesRegex(ProductionError, "Zajęta ścieżka"):
                produce(self.workspace, DEMO)
        self.assertEqual({path.name: path.read_bytes() for path in first.parent.iterdir()}, snapshot)

    def test_failed_write_leaves_no_partial_run(self):
        path_open = Path.open

        def fail_second_png(path, *args, **kwargs):
            if path.name == "san-architecture.png":
                raise OSError("błąd zapisu")
            return path_open(path, *args, **kwargs)

        with patch.object(Path, "open", fail_second_png):
            with self.assertRaisesRegex(OSError, "błąd zapisu"):
                produce(self.workspace, DEMO)
        self.assertEqual(list(self.graphics.iterdir()), [])

    def test_path_like_and_reserved_board_ids_are_rejected(self):
        for board_id in ("../escape", "/absolute", "C:outside", r"a\b", "CON", "LPT1"):
            with self.subTest(board_id=board_id):
                self.data["boards"][0]["id"] = board_id
                with self.assertRaisesRegex(ProductionError, r"boards\[0\]\.id"):
                    produce(self.workspace, self.write_manifest(self.data))
        self.assertFalse(self.graphics.exists())

    def test_redirected_input_and_graphics_directories_are_rejected(self):
        outside = self.root / "outside"
        outside.mkdir()
        for path in (self.graphics, self.graphics.parent):
            with self.subTest(path=path):
                path.parent.mkdir(parents=True, exist_ok=True)
                if os.name == "nt":
                    from _winapi import CreateJunction

                    CreateJunction(str(outside), str(path))
                else:
                    path.symlink_to(outside, target_is_directory=True)
                try:
                    with self.assertRaisesRegex(ProductionError, "przekierowany"):
                        produce(self.workspace, DEMO)
                    self.assertEqual(list(outside.iterdir()), [])
                finally:
                    if os.name == "nt":
                        path.rmdir()
                    else:
                        path.unlink()
                if path == self.graphics:
                    path.parent.rmdir()

    def test_graphics_are_mounted_by_media_engine(self):
        index = produce(self.workspace, DEMO)
        input_root = self.workspace / "input"
        # 0.1 s at the fixture's 24 kHz gives three video frames per scene.
        tone(input_root / "demo.wav", period=80, samples=2400)
        audio = {"path": "demo.wav", "provenance": {"source": "Sygnał testowy", "rights": "Własny"}}
        data = {
            "schema_version": 1, "project_id": "graphics-demo", "title": "Grafika edu",
            "language": "pl", "video": {"width": 1920, "height": 1080, "fps": 30},
            "scenes": [
                {"id": entry["id"], "image": entry["image"], "audio": audio}
                for entry in self.read_json(index)["images"]
            ],
        }
        name = "media.json"
        (input_root / name).write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(len(load_video_manifest(input_root, name).scenes), 3)
        film = produce_video(self.workspace, name)
        report = self.read_json(film.with_name("technical-report.json"))
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["expected"]["frames"], 9)
        self.assertEqual(
            [scene["image"] for scene in report["scenes"]],
            [scene["image"] for scene in data["scenes"]],
        )
