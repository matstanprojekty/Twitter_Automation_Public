import json
import unittest
import wave
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zlib import compress, crc32

import test_script_engine
from src.audio.report import write_handoff
from src.research.validation import ResearchError
from src.subtitles.demo import run_demo
from src.subtitles.engine import produce
from src.subtitles.manifest import DEFAULT_READABILITY
from src.subtitles.package import validate_directory, validate_package
from src.subtitles.timing import estimated_segments, sentence_end
from src.video.manifest import FPS, HEIGHT, WIDTH, ProductionError, load_manifest as load_video


class SubtitleEngineTests(unittest.TestCase):
    def setUp(self):
        self.workspace = Path(self.enterContext(TemporaryDirectory())).resolve() / "workspace"
        self.input = self.workspace / "input"
        self.input.mkdir(parents=True)
        self.output = self.workspace / "output" / "subtitles"

    def wav(self, name="track.wav", samples=144_048, rate=48_000):
        with wave.open(str(self.input / name), "wb") as track:
            track.setparams((1, 2, rate, 0, "NONE", "not compressed"))
            track.writeframes(bytes(samples * 2))
        return {
            "path": name,
            "sha256": sha256((self.input / name).read_bytes()).hexdigest(),
            "provenance": {"source": "Silent test data", "rights": "Test use"},
        }

    def manifest(self, *, mode="estimated", language="pl-PL"):
        text = "Zażółć gęślą jaźń."
        scene = {"id": "intro", "narration": text, "audio": self.wav()}
        if mode == "manual":
            scene["cues"] = [{"start_ms": 150, "end_ms": 2750, "text": text}]
        return {
            "schema_version": 1, "project_id": "test-subtitles", "title": "Fixture subtitles",
            "purpose": "draft", "language": language,
            "provenance": {"kind": "operator", "script_run_id": None},
            "timing_mode": mode, "readability": dict(DEFAULT_READABILITY),
            "audio_index": None, "video_manifest": None, "scenes": [scene],
        }

    def save(self, data, name="manifest.json"):
        (self.input / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def produce(self, data):
        self.save(data)
        return produce(self.workspace, "manifest.json").parent

    @staticmethod
    def read(directory, name):
        return json.loads((directory / name).read_text(encoding="utf-8"))

    @staticmethod
    def entries(data):
        return [
            {"id": scene["id"], "audio": {key: scene["audio"][key] for key in ("path", "provenance")}}
            for scene in data["scenes"]
        ]

    def video_manifest(self, data):
        data["video_manifest"] = "video.json"
        (self.input / "slide.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        entries = self.entries(data)
        for entry in entries:
            entry["image"] = {"path": "slide.png", "provenance": entry["audio"]["provenance"]}
        return {
            "schema_version": 1, "project_id": data["project_id"], "title": data["title"],
            "language": "pl", "video": {"width": WIDTH, "height": HEIGHT, "fps": FPS}, "scenes": entries,
        }

    def test_exact_formats_unicode_and_timing_modes(self):
        for mode, interval, language in (
            ("estimated", "00:00:00,000 --> 00:00:03,001", "pl-PL"),
            ("manual", "00:00:00,150 --> 00:00:02,750", "en-GB"),
        ):
            with self.subTest(mode=mode):
                directory = self.produce(self.manifest(mode=mode, language=language))
                text = "1\n" + interval + "\nZażółć gęślą jaźń.\n\n"
                vtt = "WEBVTT\n\n" + text.replace(",", ".")
                self.assertEqual((directory / "subtitles.srt").read_bytes(), text.encode("utf-8"))
                self.assertEqual((directory / "subtitles.vtt").read_bytes(), vtt.encode("utf-8"))
                package = validate_package(self.workspace, directory.name)
                self.assertEqual((package["timing_mode"], package["language"]), (mode, language))
                self.assertEqual(package["review_status"], "pending_manual_review")
                report = self.read(directory, "technical-report.json")
                self.assertEqual(report["speech_match_status"], "unverified")
                self.assertIn("target_video_timeline_unconfirmed", report["limitations"])
                self.assertEqual("estimated_cue_timing" in report["limitations"], mode == "estimated")

    def test_sentence_boundaries_long_text_and_word_preservation(self):
        limits = DEFAULT_READABILITY | {"max_line_chars": 25}
        self.assertTrue(sentence_end("NVMe.”"))
        for token in ("e.g.", "m.in.", "np.", "iSCSI", "v2.1", "U.S."):
            self.assertFalse(sentence_end(token))
        self.assertEqual(
            estimated_segments("Share files. A SAN gives hosts access to block storage.", limits)[0],
            ["Share files."],
        )
        data = self.manifest()
        text = ("NAS udostępnia pliki, np. przez SMB lub NFS. Więcej szczegółów podaje slajd. " * 34).strip()
        data["scenes"][0]["narration"] = text
        data["readability"] = limits
        one = self.produce(data)
        two = self.produce(data)
        self.assertEqual((one / "subtitles.srt").read_bytes(), (two / "subtitles.srt").read_bytes())
        cues = self.read(one, "subtitle-index.json")["cues"]
        self.assertGreater(len(cues), 40)
        self.assertEqual(" ".join(line for cue in cues for line in cue["lines"]), text)
        self.assertTrue(all(0 < cue["end_ms"] - cue["start_ms"] and len(cue["lines"]) <= 2 for cue in cues))
        self.assertTrue(all(a["end_ms"] <= b["start_ms"] for a, b in zip(cues, cues[1:])))
        warnings = self.read(one, "technical-report.json")["warnings"]
        self.assertIn("duration_too_short", {item["code"] for item in warnings})
        self.assertIn("reading_speed_too_high", {item["code"] for item in warnings})

    def test_literal_markup_and_timing_text(self):
        data = self.manifest()
        text = "<b> &lt; -->\r\n\r\n9\n00:00:00.010 --> 00:00:02.000 {\\an8}"
        data["scenes"][0]["narration"] = text
        directory = self.produce(data)
        for name in ("subtitles.srt", "subtitles.vtt"):
            contents = (directory / name).read_text(encoding="utf-8")
            self.assertEqual(contents.count("-->"), 1)
            self.assertIn("&lt;b&gt; &amp;lt; --&gt;", contents)
        srt = (directory / "subtitles.srt").read_text(encoding="utf-8")
        self.assertIn("&#123;&#92;an8&#125;", srt)
        self.assertNotIn("{\\an8}", srt)
        index = self.read(directory, "subtitle-index.json")
        self.assertEqual(" ".join(index["cues"][0]["lines"]), " ".join(text.split()))

    def test_manual_rejects_bad_intervals_and_changed_words(self):
        data = self.manifest(mode="manual")
        for times in (
            [(0, 1000), (999, 2000)], [(1000, 2000), (0, 1000)], [(0, 0)], [(-1, 1000)],
            [(0, 3002)], [(False, 1000)], [(0, 1.5)], [(1000, 500)],
        ):
            with self.subTest(times=times), self.assertRaises(ResearchError):
                pieces = ["Zażółć", "gęślą jaźń."] if len(times) == 2 else ["Zażółć gęślą jaźń."]
                data["scenes"][0]["cues"] = [
                    {"start_ms": start, "end_ms": end, "text": text}
                    for (start, end), text in zip(times, pieces, strict=True)
                ]
                self.produce(data)
        data["scenes"][0]["cues"] = [{"start_ms": 0, "end_ms": 3001, "text": "Pomijam słowa."}]
        with self.assertRaisesRegex(ResearchError, "różni się od narracji"):
            self.produce(data)
        self.assertFalse(self.output.exists())

    def test_short_audio_and_long_word_do_not_drop_content(self):
        data = self.manifest()
        data["scenes"][0].update(narration="Z" * 100, audio=self.wav("short.wav", samples=48))
        directory = self.produce(data)
        cue, = self.read(directory, "subtitle-index.json")["cues"]
        self.assertEqual(cue["lines"], ["Z" * 100])
        report = self.read(directory, "technical-report.json")
        self.assertIn("line_too_long", {item["code"] for item in report["warnings"]})
        data["scenes"][0]["audio"] = self.wav("short.wav", samples=47)
        with self.assertRaisesRegex(ResearchError, "za krótki WAV"):
            self.produce(data)

    def test_rounding_frames_match_existing_media_parser(self):
        data = self.manifest(mode="manual")
        data["scenes"][0]["cues"][0].update(start_ms=0, end_ms=3001)
        data["scenes"] = [deepcopy(data["scenes"][0]) for _ in range(32)]
        for number, scene in enumerate(data["scenes"]):
            scene["id"] = f"scene-{number}"
        self.save(self.video_manifest(data), "video.json")
        media = load_video(self.input, "video.json")
        directory = self.produce(data)
        report = self.read(directory, "technical-report.json")
        cues = self.read(directory, "subtitle-index.json")["cues"]
        self.assertEqual(report["timeline_status"], "matched_video_manifest")
        expected = 0
        for actual, rendered, cue in zip(report["scenes"], media.scenes, cues, strict=True):
            self.assertEqual((actual["start_frame"], actual["frame_count"]), (expected, rendered.frames))
            self.assertEqual(cue["start_ms"], (expected * 1000 + FPS - 1) // FPS)
            self.assertEqual(cue["end_ms"], expected * 1000 // FPS + 3001)
            expected += rendered.frames
            self.assertLessEqual(cue["end_ms"], expected * 1000 // FPS)
        self.assertEqual(report["total_frames"], expected)
        self.assertGreater(cues[-1]["start_ms"] - 31 * 3001, 1000)
        video = self.read(self.input, "video.json")
        video["scenes"].reverse()
        self.save(video, "video.json")
        with self.assertRaisesRegex(ResearchError, "video_manifest.scenes.*id"):
            self.produce(data)

    def test_video_rejected_by_media_is_never_exposed_as_matched(self):
        data = self.manifest()
        video = self.video_manifest(data)
        variants = [
            ("null title", video | {"title": None}),
            ("blank title", video | {"title": " \t"}),
            ("title type", video | {"title": 25}),
            ("version", video | {"schema_version": 2}),
            ("project id", video | {"project_id": "bad id"}),
            ("locale", video | {"language": "pl_PL"}),
            ("resolution", video | {"video": video["video"] | {"width": 1280}}),
            ("frame rate", video | {"video": video["video"] | {"fps": 24}}),
        ]
        for label, variant in variants:
            with self.subTest(case=label):
                self.save(variant, "video.json")
                with self.assertRaises(ProductionError):
                    load_video(self.input, "video.json")
                with self.assertRaisesRegex(ResearchError, "odrzucony przez Media"):
                    self.produce(data)
                self.assertFalse(self.output.exists())

    def test_video_assets_must_pass_media_and_subtitle_checks(self):
        data = self.manifest()
        video = self.video_manifest(data)
        self.wav("other.wav")
        for asset, path, diagnostic in (
            ("image", "absent.png", "image.path"),
            ("image", "../slide.png", "image.path"),
            ("audio", "absent.wav", "scenes.*audio"),
            ("audio", "../track.wav", "scenes.*audio"),
            ("audio", "other.wav", "scenes.*audio"),
        ):
            with self.subTest(asset=asset, path=path):
                variant = deepcopy(video)
                variant["scenes"][0][asset]["path"] = path
                self.save(variant, "video.json")
                with self.assertRaisesRegex(ResearchError, diagnostic):
                    self.produce(data)
                self.assertFalse(self.output.exists())
        variant = deepcopy(video)
        variant["scenes"][0]["audio"]["provenance"]["source"] = "Unrelated audio provenance"
        self.save(variant, "video.json")
        load_video(self.input, "video.json")
        with self.assertRaisesRegex(ResearchError, "video_manifest.scenes.*audio"):
            self.produce(data)
        self.save(video, "video.json")
        (self.input / "slide.png").write_bytes(b"not a PNG")
        with self.assertRaisesRegex(ResearchError, "odrzucony przez Media"):
            self.produce(data)
        self.assertFalse(self.output.exists())

    def test_media_valid_manifest_must_match_subtitle_project_and_scenes(self):
        data = self.manifest()
        video = self.video_manifest(data)
        for field, value in (("project_id", "other"), ("language", "en-GB"), ("id", "other")):
            with self.subTest(field=field):
                variant = deepcopy(video)
                target = variant["scenes"][0] if field == "id" else variant
                target[field] = value
                self.save(variant, "video.json")
                load_video(self.input, "video.json")
                with self.assertRaisesRegex(ResearchError, f"video_manifest.*{field}"):
                    self.produce(data)
                self.assertFalse(self.output.exists())

    def test_video_manifest_digest_is_checked_between_and_after_reads(self):
        data = self.manifest()
        video = self.video_manifest(data)
        self.save(video, "video.json")
        path = self.input / "video.json"
        original = path.read_bytes()

        def change_during_validation(root, name):
            path.write_bytes(original + b"\n")
            return load_video(root, name)

        with patch("src.subtitles.sources.load_video_manifest", side_effect=change_during_validation):
            with self.assertRaisesRegex(ResearchError, "video_manifest.sha256"):
                self.produce(data)
        self.assertFalse(self.output.exists())

        directory = self.produce(data)
        package = validate_package(self.workspace, directory.name)
        self.assertEqual(package["sources"]["video_manifest"]["sha256"], sha256(path.read_bytes()).hexdigest())
        path.write_bytes(original)
        with self.assertRaisesRegex(ResearchError, "subtitle-package.json"):
            validate_package(self.workspace, directory.name)

    def test_media_frame_count_must_match_checked_audio_bytes(self):
        data = self.manifest()
        self.save(self.video_manifest(data), "video.json")

        def change_wav_during_validation(root, name):
            self.wav(samples=192_000)
            return load_video(root, name)

        with patch("src.subtitles.sources.load_video_manifest", side_effect=change_wav_during_validation):
            with self.assertRaisesRegex(ResearchError, "video_manifest.scenes.*frames"):
                self.produce(data)
        self.assertFalse(self.output.exists())

    def test_same_size_wav_change_during_second_media_validation_aborts(self):
        data = self.manifest()
        self.save(self.video_manifest(data), "video.json")
        path = self.input / "track.wav"
        original = path.read_bytes()
        changed = original[:-2] + b"\x01\x00"

        with patch("src.subtitles.sources.load_video_manifest") as media:
            def mutate_on_second_read(root, name):
                result = load_video(root, name)
                if media.call_count == 2:
                    path.write_bytes(changed)
                return result

            media.side_effect = mutate_on_second_read
            with self.assertRaisesRegex(ResearchError, "SHA-256 WAV"):
                self.produce(data)
            self.assertEqual(media.call_count, 2)

        self.assertEqual(len(path.read_bytes()), len(original))
        self.assertEqual(path.read_bytes()[:44], original[:44])
        self.assertEqual(list(self.output.iterdir()), [])
        path.write_bytes(original)
        directory = self.produce(data)
        self.assertEqual(validate_package(self.workspace, directory.name)["technical_status"], "passed")

    def test_wav_change_after_staging_preserves_previous_run(self):
        data = self.manifest()
        self.save(data, "previous.json")
        previous = produce(self.workspace, "previous.json").parent
        previous_bytes = {path.name: path.read_bytes() for path in previous.iterdir()}

        data["scenes"][0]["audio"] = self.wav("next.wav")
        self.save(self.video_manifest(data), "video.json")
        path = self.input / "next.wav"
        original = path.read_bytes()

        def mutate_after_staging(*args, **kwargs):
            package = validate_directory(*args, **kwargs)
            path.write_bytes(original[:-2] + b"\x01\x00")
            return package

        with patch("src.subtitles.engine.validate_directory", side_effect=mutate_after_staging) as validate:
            with self.assertRaisesRegex(ResearchError, "SHA-256 WAV"):
                self.produce(data)
            validate.assert_called_once()
        self.assertEqual(list(self.output.iterdir()), [previous])
        self.assertEqual({path.name: path.read_bytes() for path in previous.iterdir()}, previous_bytes)
        self.assertEqual(validate_package(self.workspace, previous.name)["technical_status"], "passed")

    def extensible_wav(
        self, data, *, cb_size=22, valid_bits=16, subtype=1, truncate=0, channels=1, alignment=None, partial_frame=False,
    ):
        alignment = channels * 2 if alignment is None else alignment
        pcm_guid = pack("<I", subtype) + bytes.fromhex("00001000800000aa00389b71")
        fmt = pack("<HHIIHHHHI", 0xFFFE, channels, 48_000, 48_000 * alignment, alignment, 16, cb_size,
                   valid_bits, 4 if channels == 1 else 3) + pcm_guid
        if truncate:
            fmt = fmt[:-truncate]
        samples = bytes(144_048 * channels * 2) + (b"\x00" if partial_frame else b"")
        chunks = (
            b"fmt " + pack("<I", len(fmt)) + fmt + bytes(len(fmt) % 2)
            + b"data" + pack("<I", len(samples)) + samples
        )
        content = b"RIFF" + pack("<I", 4 + len(chunks)) + b"WAVE" + chunks
        (self.input / "track.wav").write_bytes(content)
        data["scenes"][0]["audio"]["sha256"] = sha256(content).hexdigest()

    def test_valid_extensible_pcm_matches_media(self):
        for channels, valid_bits in ((1, 16), (2, 12)):
            with self.subTest(channels=channels, valid_bits=valid_bits):
                data = self.manifest()
                self.extensible_wav(data, channels=channels, valid_bits=valid_bits)
                self.save(self.video_manifest(data), "video.json")
                directory = self.produce(data)
                report = self.read(directory, "technical-report.json")
                self.assertEqual(report["timeline_status"], "matched_video_manifest")
                self.assertEqual(report["total_frames"], load_video(self.input, "video.json").scenes[0].frames)
                validate_package(self.workspace, directory.name)

    def test_invalid_extensible_pcm_does_not_produce_package(self):
        for options in (
            {"cb_size": 0, "valid_bits": 17}, {"cb_size": 21}, {"cb_size": 23},
            {"truncate": 1}, {"valid_bits": 0}, {"valid_bits": 17}, {"subtype": 3},
            {"channels": 3}, {"channels": 2, "alignment": 2}, {"partial_frame": True},
        ):
            with self.subTest(options=options):
                data = self.manifest()
                self.extensible_wav(data, **options)
                with self.assertRaisesRegex(ResearchError, "WAV PCM"):
                    self.produce(data)
                self.assertFalse(self.output.exists())
        data = self.manifest()
        self.extensible_wav(data, cb_size=0, valid_bits=17)
        with patch("src.subtitles.sources.pcm_alignment", return_value=2):
            legacy = self.produce(data)
        with self.assertRaisesRegex(ResearchError, "WAV PCM"):
            validate_package(self.workspace, legacy.name)

    def test_replacing_valid_png_does_not_change_subtitle_integrity(self):
        def png(pixel):
            def chunk(kind, data):
                body = kind + data
                return pack(">I", len(data)) + body + pack(">I", crc32(body))

            return (
                b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", pack(">2I5B", 1, 1, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", compress(b"\x00" + pixel)) + chunk(b"IEND", b"")
            )

        data = self.manifest()
        self.save(self.video_manifest(data), "video.json")
        path = self.input / "slide.png"
        original, replacement = png(b"\xff\x00\x00"), png(b"\x00\x00\xff")
        self.assertNotEqual(sha256(original).digest(), sha256(replacement).digest())
        path.write_bytes(original)
        directory = self.produce(data)
        original_package = validate_package(self.workspace, directory.name)
        path.write_bytes(replacement)
        self.assertEqual(validate_package(self.workspace, directory.name), original_package)
        self.assertEqual(self.read(directory, "technical-report.json")["timeline_status"], "matched_video_manifest")

    def test_audio_handoff_locale_order_and_provenance(self):
        data = self.manifest()
        data["scenes"].append({"id": "end", "narration": "Podsumowanie.", "audio": self.wav("end.wav")})
        data["audio_index"] = "video-audio.json"
        project = {"id": data["project_id"], "language": "pl", "title": "Audio working title"}
        report = {"run_id": "a" * 32, "project": project}
        index = self.input / data["audio_index"]
        entries = self.entries(data)
        write_handoff(index, self.input / "review.json", report, entries)
        directory = self.produce(data)
        self.assertTrue(validate_package(self.workspace, directory.name)["sources"]["audio_index"]["sha256"])
        for modified, expected in (
            (entries[::-1], "scenes.*id"),
            ([{"id": "intro", "audio": entries[1]["audio"]}, entries[1]], "scenes.*audio"),
        ):
            self.save({"schema_version": 1, **report, "scenes": modified}, data["audio_index"])
            with self.assertRaisesRegex(ResearchError, expected):
                self.produce(data)
        project["language"] = "en-GB"
        self.save({"schema_version": 1, **report, "scenes": entries}, data["audio_index"])
        with self.assertRaisesRegex(ResearchError, "project.language"):
            self.produce(data)

    def test_corrupt_missing_and_changed_wav(self):
        data = self.manifest()
        directory = self.produce(data)
        path = self.input / "track.wav"
        contents = path.read_bytes()
        path.write_bytes(contents[:-1] + b"\x01")
        with self.assertRaisesRegex(ResearchError, "SHA-256 WAV"):
            validate_package(self.workspace, directory.name)
        path.unlink()
        with self.assertRaisesRegex(ResearchError, "odczytać lokalnego pliku"):
            self.produce(data)
        contents = contents[:-1]
        path.write_bytes(contents)
        data["scenes"][0]["audio"]["sha256"] = sha256(contents).hexdigest()
        with self.assertRaisesRegex(ResearchError, "WAV PCM"):
            self.produce(data)

    def test_invalid_manifest_shape_and_references(self):
        data = self.manifest()
        for path, value in (("id", "../scene"), ("id", "invalid id"), ("path", "../track.wav")):
            modified = deepcopy(data)
            target = modified["scenes"][0] if path == "id" else modified["scenes"][0]["audio"]
            target[path] = value
            with self.subTest(path=path, value=value), self.assertRaises(ResearchError):
                self.produce(modified)
        data["language"] = "en"
        with self.assertRaisesRegex(ResearchError, "language"):
            self.produce(data)
        (self.input / "manifest.json").write_text('{"schema_version":1,"schema_version":1}', encoding="utf-8")
        with self.assertRaisesRegex(ResearchError, "powtórzona nazwa pola JSON"):
            produce(self.workspace, "manifest.json")

    def test_demo_matches_script_ids_and_refuses_production_relabel(self):
        for variant, language in (("pl", "pl-PL"), ("en", "en-US")):
            directory = run_demo(self.workspace, variant).parent
            package = validate_package(self.workspace, directory.name)
            template = Path(__file__).resolve().parents[1] / "templates" / "script" / f"nas-san-{variant}.json"
            script = json.loads(template.read_text(encoding="utf-8"))
            self.assertEqual([item["id"] for item in script["scenes"]], [item["id"] for item in package["sources"]["audio"]])
            self.assertEqual((package["purpose"], package["language"]), ("demonstration", language))
            report = self.read(directory, "technical-report.json")
            self.assertIn("synthetic_fixture", report["limitations"])
            data = self.read(self.input, package["sources"]["manifest"]["path"])
            for purpose in ("production", "draft"):
                data["purpose"] = purpose
                with self.assertRaisesRegex(ResearchError, "purpose"):
                    self.produce(data)
        self.assertEqual(len(list(self.output.iterdir())), 2)

    def test_real_script_validation_preserves_gate_and_checks_narration(self):
        fixture = test_script_engine.ScriptEngineTests()
        fixture.workspace, fixture.input = self.workspace, self.input
        research = fixture.research()
        fixture.approve(research)
        script = fixture.manifest(research)
        script_id = fixture.produce(script).parent.name
        data = self.manifest(language=script["language"])
        data.update(project_id="bench", title=script["title"], purpose="production",
                    provenance={"kind": "script_package", "script_run_id": script_id})
        data["scenes"][0].update({key: script["scenes"][0][key] for key in ("id", "narration")})
        directory = self.produce(data)
        package = validate_package(self.workspace, directory.name)
        self.assertEqual(package["sources"]["script"]["review_status"], "pending_manual_review")
        self.assertEqual(package["handoff_status"], "blocked_pending_script_review")
        data["scenes"][0]["narration"] = "Narration from an unrelated script."
        with self.assertRaisesRegex(ResearchError, "script.scenes"):
            self.produce(data)

    def test_tampering_detected_even_after_rehash(self):
        directory = self.produce(self.manifest())
        subtitle = directory / "subtitles.vtt"
        subtitle.write_bytes(subtitle.read_bytes().replace(b"WEBVTT", b"WEBVT!"))
        package = self.read(directory, "subtitle-package.json")
        package["artifacts"]["subtitles.vtt"] = sha256(subtitle.read_bytes()).hexdigest()
        (directory / "subtitle-package.json").write_text(json.dumps(package), encoding="utf-8")
        with self.assertRaisesRegex(ResearchError, "subtitles.vtt"):
            validate_package(self.workspace, directory.name)

    def test_write_and_rename_failures_leave_previous_run(self):
        data = self.manifest()
        directory = self.produce(data)
        for method in ("write_bytes", "rename"):
            with self.subTest(method=method), patch.object(Path, method, side_effect=OSError("test")):
                with self.assertRaisesRegex(ResearchError, "zapisać przebiegu"):
                    self.produce(data)
            self.assertEqual(list(self.output.iterdir()), [directory])
            validate_package(self.workspace, directory.name)

    def test_staged_bytes_and_source_changes_checked_before_rename(self):
        data = self.manifest()
        self.save(data)
        original_write = Path.write_bytes

        def faulty_write(path, content):
            if path.name == "subtitles.srt":
                content += b"extra"
            return original_write(path, content)

        with patch.object(Path, "write_bytes", faulty_write), self.assertRaisesRegex(ResearchError, "subtitles.srt"):
            produce(self.workspace, "manifest.json")
        self.assertEqual(list(self.output.iterdir()), [])

        def change_input(path, content):
            if path.name == "subtitles.srt":
                self.save(data | {"title": "Changed during staging"})
            return original_write(path, content)

        with patch.object(Path, "write_bytes", change_input), self.assertRaisesRegex(ResearchError, "źródła zmieniły"):
            produce(self.workspace, "manifest.json")
        self.assertEqual(list(self.output.iterdir()), [])
