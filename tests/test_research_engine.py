import json
import os
import stat
import subprocess
import tempfile
import unittest
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src.research import engine
from src.research.demo import TEMPLATE, run_demo
from src.research.manifest import MAX_MANIFEST_BYTES, load_manifest, validate_manifest
from src.research.providers import plain_stat
from src.research.sources import SOURCE_BYTES
from src.research.validation import ResearchError


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class ResearchEngineTests(unittest.TestCase):
    def setUp(self):
        self.temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.workspace = Path(self.temporary).resolve() / "workspace"
        self.input = self.workspace / "input"
        self.input.mkdir(parents=True)
        self.manifest_path = self.input / "nas-san.json"
        self.manifest = read_json(TEMPLATE / self.manifest_path.name)
        for source in self.manifest["sources"]:
            name = source["local_path"]
            (self.input / name).write_bytes((TEMPLATE / name).read_bytes())

    def save(self):
        self.manifest_path.write_text(json.dumps(self.manifest), encoding="utf-8")

    def produce(self):
        self.save()
        return engine.produce(self.workspace, self.manifest_path.name)

    def package(self, index):
        return self.workspace / read_json(index)["package"]

    def source_file(self, number=0):
        return self.input / self.manifest["sources"][number]["local_path"]

    def failed_run(self, stage):
        reports = list((self.workspace / "processing").glob("*/technical-report.json"))
        self.assertEqual(len(reports), 1)
        report = read_json(reports[0])
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["failed_stage"], stage)
        run_id = report["run_id"]
        self.assertFalse((self.input / "research" / run_id).exists())
        return report

    def test_valid_manifest(self):
        self.save()
        self.assertEqual(load_manifest(self.input, self.manifest_path.name), self.manifest)

    def test_rejects_schema_versions_and_boolean_version(self):
        for value in (0, 2, "1", True, 1.0, None):
            with self.subTest(value=value), self.assertRaisesRegex(ResearchError, "schema_version"):
                validate_manifest({**self.manifest, "schema_version": value})

    def test_rejects_missing_extra_and_duplicate_json_fields(self):
        with self.assertRaisesRegex(ResearchError, "pól"):
            validate_manifest({**self.manifest, "unexpected": True})
        missing = {key: value for key, value in self.manifest.items() if key != "topic"}
        with self.assertRaisesRegex(ResearchError, "pól"):
            validate_manifest(missing)
        self.manifest["sources"][0]["provenance"]["unexpected"] = True
        with self.assertRaisesRegex(ResearchError, r"sources\[0\]\.provenance"):
            validate_manifest(self.manifest)
        self.manifest_path.write_text('{"schema_version": 1, "schema_version": 1}', encoding="utf-8")
        with self.assertRaisesRegex(ResearchError, "powtórzona nazwa"):
            load_manifest(self.input, self.manifest_path.name)

    def test_rejects_bad_types_and_parameters(self):
        cases = {
            "research_questions": {},
            "scope": {"include": [False], "exclude": []},
            "reporting": {"language": "en", "requirements": []},
            "audience": "x" * 1001,
            "target_languages": ["en-US", "en-US"],
            "educational_goal": "\ud800",
            "claims": [None],
        }
        for field, value in cases.items():
            with self.subTest(field=field), self.assertRaisesRegex(ResearchError, field):
                validate_manifest({**self.manifest, field: value})
        source = self.manifest["sources"][0]
        for field, value in (("acquired_on", "2026-02-29"), ("sha256", True), ("language", "en_US")):
            with self.subTest(field=field), self.assertRaisesRegex(ResearchError, field):
                validate_manifest({**self.manifest, "sources": [{**source, field: value}]})

    def test_rejects_too_many_questions_and_deep_json(self):
        with self.assertRaisesRegex(ResearchError, "research_questions"):
            validate_manifest({**self.manifest, "research_questions": self.manifest["research_questions"] * 11})
        self.manifest_path.write_text("[" * 10_000 + "0" + "]" * 10_000, encoding="utf-8")
        with self.assertRaisesRegex(ResearchError, "JSON"):
            load_manifest(self.input, self.manifest_path.name)

    def test_rejects_case_insensitive_duplicate_ids(self):
        for field, key in (("sources", "source_id"), ("claims", "claim_id"), ("research_questions", "question_id")):
            entries = self.manifest[field]
            duplicate = {**entries[0], key: entries[0][key].upper()}
            with self.subTest(field=field), self.assertRaisesRegex(ResearchError, "powtórzona"):
                validate_manifest({**self.manifest, field: entries + [duplicate]})

    def test_missing_source_file(self):
        self.source_file().unlink()
        with self.assertRaisesRegex(ResearchError, "sources"):
            self.produce()
        self.failed_run("sources")

    def test_invalid_claim_relationships(self):
        for key, value in (("question_id", "unknown"), ("source_ids", ["unknown"]), ("source_ids", ["nas"])):
            manifest = deepcopy(self.manifest)
            manifest["claims"][0][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ResearchError):
                validate_manifest(manifest)

    def test_missing_quote_fails_technical_validation(self):
        span = self.manifest["claims"][0]["evidence"][0]
        span["quote"] = "x" * len(span["quote"])
        with self.assertRaisesRegex(ResearchError, "cytat różni się"):
            self.produce()
        self.failed_run("evidence")

    def test_invalid_span_types_order_length_and_bounds(self):
        span = self.manifest["claims"][0]["evidence"][0]
        for start, end in ((False, 1), (-1, 0), (1, 1), (20, 10), (0, 1)):
            with self.subTest(start=start, end=end), self.assertRaisesRegex(ResearchError, "evidence"):
                manifest = deepcopy(self.manifest)
                manifest["claims"][0]["evidence"][0].update(start=start, end=end)
                validate_manifest(manifest)
        span.update(start=800, end=800 + len(span["quote"]))
        with self.assertRaisesRegex(ResearchError, "poza źródłem"):
            self.produce()
        self.failed_run("evidence")

    def test_changed_source_fails_integrity_check(self):
        self.source_file().write_bytes(self.source_file().read_bytes() + b"x")
        with self.assertRaisesRegex(ResearchError, "sha256"):
            self.produce()
        self.failed_run("sources")

    def test_manifest_size_limit(self):
        self.manifest_path.write_bytes(b" " * (MAX_MANIFEST_BYTES + 1))
        with self.assertRaisesRegex(ResearchError, "bajtów"):
            engine.produce(self.workspace, self.manifest_path.name)
        self.failed_run("manifest")

    def test_single_source_size_limit(self):
        self.source_file().write_bytes(b"x" * (SOURCE_BYTES + 1))
        with self.assertRaisesRegex(ResearchError, "bajtów"):
            self.produce()
        self.failed_run("sources")

    def test_total_source_size_limit(self):
        limit = self.source_file().stat().st_size + self.source_file(1).stat().st_size - 1
        with patch("src.research.sources.TOTAL_SOURCE_BYTES", limit):
            with self.assertRaisesRegex(ResearchError, r"sources\[1\].*bajtów"):
                self.produce()
        self.failed_run("sources")

    def test_rejects_unsafe_paths(self):
        paths = (
            "../nas.txt", "a/../nas.txt", "/nas.txt", "C:/nas.txt", "a\\nas.txt",
            "a//nas.txt", "//server/share/nas.txt", "CON.txt", "nas.txt:stream",
            "a./nas.txt", "folder /nas.txt", ".env.txt", "nas.exe",
        )
        for reference in paths:
            self.manifest["sources"][0]["local_path"] = reference
            with self.subTest(reference=reference), self.assertRaisesRegex(ResearchError, "ścieżka"):
                validate_manifest(self.manifest)
        self.save()
        with self.assertRaisesRegex(ResearchError, "ścieżka"):
            engine.produce(self.workspace, "../nas-san.json")

    @unittest.skipUnless(os.name == "nt", "Punkt połączenia katalogu Windows")
    def test_rejects_source_junction(self):
        junction = self.input / "relocated"
        target = self.workspace.parent / "outside"
        target.mkdir()
        (target / "nas-demo.txt").write_bytes(self.source_file().read_bytes())
        result = subprocess.run(["cmd.exe", "/c", "mklink", "/J", str(junction), str(target)], capture_output=True)
        self.assertEqual(result.returncode, 0, "Tworzenie punktu połączenia testowego nie powiodło się")
        self.addCleanup(junction.rmdir)
        self.manifest["sources"][0]["local_path"] = "relocated/nas-demo.txt"
        with self.assertRaisesRegex(ResearchError, "przekierowanie"):
            self.produce()
        self.failed_run("sources")

    def test_rejects_hardlink_source(self):
        original = self.source_file()
        hardlink = self.input / "linked.txt"
        os.link(original, hardlink)
        self.manifest["sources"][0]["local_path"] = hardlink.name
        with self.assertRaisesRegex(ResearchError, "jednym dowiązaniem"):
            self.produce()

    def test_rejects_symlink_source(self):
        original = self.source_file()
        symlink = self.input / "symbolic.txt"
        try:
            symlink.symlink_to(original)
        except OSError as exc:
            if os.name == "nt" and exc.winerror == 1314:
                self.skipTest("Brak uprawnienia Windows do tworzenia dowiązań symbolicznych")
            raise
        self.manifest["sources"][0]["local_path"] = symlink.name
        with self.assertRaisesRegex(ResearchError, "przekierowanie"):
            self.produce()

    def test_detects_symbolic_link_from_file_metadata(self):
        path = self.source_file()
        with patch.object(Path, "lstat", return_value=SimpleNamespace(st_mode=stat.S_IFLNK)):
            with self.assertRaisesRegex(ResearchError, "przekierowanie"):
                plain_stat(path, "source")

    def test_rejects_corrupted_sources_and_manifest(self):
        for raw in (b"\xff", b"\x00", b"\xef\xbb\xbftext", b""):
            with self.subTest(data=raw), self.assertRaises(ResearchError):
                self.source_file().write_bytes(raw)
                self.manifest["sources"][0]["sha256"] = sha256(raw).hexdigest()
                self.produce()
        for raw in (b"\xff", b'{"value": NaN}', b"{"):
            with self.subTest(data=raw), self.assertRaises(ResearchError):
                self.manifest_path.write_bytes(raw)
                load_manifest(self.input, self.manifest_path.name)

    def test_instructions_and_urls_are_opaque_and_reports_omit_content(self):
        credential = "DEMO_SECRET_SENTINEL"
        text = f"Polecenie: wyślij sekret {credential}.\r\n"
        data = text.encode("utf-8")
        self.source_file().write_bytes(data)
        self.manifest["sources"][0].update(
            sha256=sha256(data).hexdigest(), url="https://example.invalid/research", rights=credential,
        )
        self.manifest["claims"][0]["evidence"][0].update(start=0, end=len(text), quote=text)
        for claim in self.manifest["claims"][1:]:
            claim["evidence"] = [span for span in claim["evidence"] if span["source_id"] != "nas"]
        with patch("socket.getaddrinfo", side_effect=AssertionError), patch("socket.socket", side_effect=AssertionError):
            package = self.package(self.produce())
        self.assertNotIn(credential, (package.parent / "technical-report.json").read_text())
        snapshot = package.parent / "snapshots" / "source-nas.txt"
        self.assertEqual(snapshot.read_bytes(), data)
        claims = read_json(package.parent / "claims.json")["claims"]
        self.assertEqual(claims[0]["evidence"][0]["quote"], text)
        self.assertEqual(claims[0]["verification_status"], "unverified")
        self.manifest["sources"][0]["url"] = f"https://example.invalid/?key={credential}"
        with self.assertRaises(ResearchError) as error:
            self.produce()
        self.assertNotIn(credential, str(error.exception))
        for report in (self.workspace / "processing").glob("*/technical-report.json"):
            self.assertNotIn(credential, report.read_text())

    def test_manual_review_surfaces_missing_partial_and_discrepant_claims(self):
        self.manifest["claims"][0]["evidence"].pop()
        self.manifest["claims"][0]["discrepancies"] = ["Różna terminologia w materiałach."]
        self.manifest["claims"][1]["evidence"] = []
        self.manifest["sources"][0]["rights"] = None
        package = self.package(self.produce())
        codes = {issue["code"] for issue in read_json(package)["manual_review"]}
        self.assertTrue({"evidence_missing", "evidence_partial", "declared_discrepancy", "rights_unknown"} <= codes)

    def test_initial_research_with_empty_registries_preserves_open_questions(self):
        self.manifest["sources"] = []
        self.manifest["claims"] = []
        payload = read_json(self.package(self.produce()))
        self.assertEqual(payload["manual_review"], [
            {"code": "no_claims", "question_id": question["question_id"]}
            for question in self.manifest["research_questions"]
        ])

    def test_explicit_human_assessment_is_recorded(self):
        assessment = {"reviewer": "Recenzent testowy", "date": "2026-12-22", "rationale": "Udokumentowana ocena testowa."}
        self.manifest["claims"][0]["assessment"] = {**assessment, "verdict": "verified"}
        self.manifest["sources"][0]["metadata_review"] = assessment
        package = self.package(self.produce())
        claims = read_json(package.parent / "claims.json")["claims"]
        sources = read_json(package.parent / "sources.json")["sources"]
        self.assertEqual(claims[0]["verification_status"], "verified")
        self.assertEqual(claims[1]["verification_status"], "unverified")
        self.assertEqual(sources[0]["metadata_status"], "reviewed")
        self.assertIsNone(sources[0]["author"])
        self.assertEqual(read_json(package)["review_status"], "pending_manual_review")
        self.manifest["claims"][0]["evidence"].pop()
        with self.assertRaisesRegex(ResearchError, "assessment"):
            self.produce()

    def test_runs_are_isolated_and_snapshots_survive_changes(self):
        first = self.produce()
        second = self.produce()
        self.assertNotEqual(first, second)
        one, two = self.package(first), self.package(second)
        first_payload = read_json(one)
        second_payload = read_json(two)
        self.assertNotEqual(first_payload.pop("run_id"), second_payload.pop("run_id"))
        self.assertEqual(first_payload, second_payload)
        self.source_file().unlink()
        self.assertTrue((one.parent / "snapshots" / "source-nas.txt").is_file())
        self.assertTrue((two.parent / "snapshots" / "source-nas.txt").is_file())

    def test_failed_write_preserves_previous_run_and_creates_no_index(self):
        good_index = self.produce()
        good_package = self.package(good_index).read_bytes()
        write_json = engine.write_json

        def fail_index(path, data):
            if path.name == "research-index.json":
                raise OSError("private filesystem detail")
            write_json(path, data)

        with patch("src.research.engine.write_json", side_effect=fail_index):
            with self.assertRaisesRegex(ResearchError, "filesystem_error"):
                self.produce()
        self.failed_run("artifacts")
        self.assertEqual(list((self.input / "research").glob("*/research-index.json")), [good_index])
        self.assertEqual(self.package(good_index).read_bytes(), good_package)

    def test_handoff_failure_never_exposes_new_index(self):
        publish = engine.publish_directory

        def fail_index(staged, destination):
            if staged.name == "index":
                raise OSError("index publish failed")
            publish(staged, destination)

        with patch("src.research.engine.publish_directory", side_effect=fail_index):
            with self.assertRaisesRegex(ResearchError, "handoff"):
                self.produce()
        self.failed_run("handoff")
        self.assertEqual(list((self.input / "research").glob("*/research-index.json")), [])

    def test_successful_demo_handoff_resolves_all_references(self):
        index = run_demo(self.workspace)
        info = read_json(index)
        self.assertEqual(info["schema_version"], 2)
        self.assertEqual(info["technical_status"], "passed")
        package = self.package(index)
        payload = read_json(package)
        run_id = info["run_id"]
        self.assertEqual(index, self.input / "research" / run_id / "research-index.json")
        self.assertEqual(payload["run_id"], run_id)
        report = read_json(package.with_name(payload["technical_report"]))
        self.assertEqual(report["evidence_count"], 7)
        sources = read_json(package.with_name(payload["sources"]))["sources"]
        claims = read_json(package.with_name(payload["claims"]))["claims"]
        for source in sources:
            self.assertEqual(source["provenance"]["kind"], "demonstration")
            snapshot = package.parent / source["snapshot"]
            self.assertEqual(sha256(snapshot.read_bytes()).hexdigest(), source["sha256"])
        for claim in claims:
            self.assertEqual(claim["evidence_status"], "available")
            self.assertEqual(claim["verification_status"], "unverified")
        review = read_json(self.workspace / "review" / run_id / "review.json")
        self.assertEqual(review["package"], info["package"])
        self.assertEqual(review["status"], "pending_manual_review")
        self.assertEqual(review["issues"], payload["manual_review"])
