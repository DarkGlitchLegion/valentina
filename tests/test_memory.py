import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from src.services.memory import MemoryStore, new_assessment_id


class MemoryStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        self.root = base / "memories"
        self.store = MemoryStore(self.root, base / "cache" / "index.sqlite3", (self.root,))

    def tearDown(self):
        self.temp.cleanup()

    def test_memory_crud_and_index_refresh(self):
        memory_id = self.store.remember("Prefers concise answers")
        self.assertTrue(self.store.search("concise"))
        self.store = MemoryStore(self.root, self.store.index_path, (self.root,))
        self.assertTrue(self.store.search("concise"))
        with self.assertRaises(ValueError):
            self.store.remember("  Prefers concise answers  ")
        self.store.edit(memory_id, "Prefers detailed examples")
        self.assertTrue(self.store.search("detailed"))
        self.assertEqual([], self.store.search("concise"))
        self.store.forget(memory_id)
        self.assertEqual([], self.store.search("detailed"))

    def test_conversation_survives_new_store_instance_and_redacts_secrets(self):
        self.store.append_conversation_turn('Remember {"api_key":"abc123"}', "Authorization: Bearer secret")
        second_instance = MemoryStore(self.root, self.store.index_path, (self.root,))
        history = second_instance.load_conversation()
        self.assertEqual(2, len(history))
        self.assertNotIn("abc123", json.dumps(history))
        self.assertNotIn("Bearer secret", json.dumps(history))

    def test_reindex_updates_deleted_and_unapproved_sources(self):
        outside = Path(self.temp.name) / "outside"
        outside.mkdir()
        source = self.root / "knowledge.md"
        source.write_text("# Alpha\n\ninitial retrieval phrase", encoding="utf-8")
        (outside / "private.md").write_text("forbidden retrieval phrase", encoding="utf-8")
        self.assertTrue(self.store.search("initial retrieval"))
        self.assertEqual([], self.store.search("forbidden"))
        source.write_text("# Beta\n\nupdated retrieval phrase", encoding="utf-8")
        self.assertTrue(self.store.search("updated retrieval"))
        source.unlink()
        self.assertEqual([], self.store.search("updated retrieval"))

    def test_corrupt_index_is_rebuilt_from_sources(self):
        self.store.remember("rebuildable index phrase")
        self.store.reindex()
        self.store.index_path.write_bytes(b"not a sqlite database")
        self.assertTrue(self.store.search("rebuildable"))

    def test_each_pentest_gets_a_unique_markdown_record(self):
        target = SimpleNamespace(normalized="https://example.com", is_ip=False, resolved_ips=("203.0.113.10",))
        plan = SimpleNamespace(target=target, missing_tools=(), steps=())
        report = SimpleNamespace(
            completed_at="2026-10-09T00:00:00+00:00",
            results=(SimpleNamespace(name="Nmap", status="completed", return_code=0, note="", argv=("nmap", "-sV")),),
            findings=("Open TCP port 443/https",),
            cancelled=False,
        )
        first_id, started = new_assessment_id()
        second_id, _ = new_assessment_id()
        first = self.store.write_pentest(plan, report, first_id, started)
        second = self.store.write_pentest(plan, report, second_id, started)
        self.assertNotEqual(first, second)
        self.assertTrue(first.exists() and second.exists())
        self.assertEqual(2, len(self.store.search_pentests(target="example.com")))
        self.assertIn("historical assessment record", first.read_text(encoding="utf-8"))
        with self.assertRaises(FileExistsError):
            self.store.write_pentest(plan, report, first_id, started)
        self.assertEqual([], self.store.search_pentests(target="example.com.attacker"))

    def test_pentest_failure_status_and_legacy_read_are_preserved(self):
        legacy_path = self.root / "pentest_scans.jsonl"
        legacy_path.write_text(json.dumps({
            "target": "https://example.com",
            "completed_at": "2026-10-01T00:00:00+00:00",
            "status": "partial",
            "authorization_confirmed": True,
            "tools": [],
            "summary": "No findings",
        }) + "\n", encoding="utf-8")
        target = SimpleNamespace(normalized="https://example.com", is_ip=False, resolved_ips=("203.0.113.10",))
        plan = SimpleNamespace(target=target, missing_tools=(), steps=())
        failed = SimpleNamespace(completed_at="2026-10-09T00:00:00+00:00", results=(), findings=(), cancelled=False)
        assessment_id, started = new_assessment_id()
        path = self.store.write_pentest(plan, failed, assessment_id, started, status="failed", failure_note="offline")
        records = self.store.search_pentests(target="example.com")
        self.assertIn("Status: Failed", path.read_text(encoding="utf-8"))
        self.assertEqual(2, len(records))
        self.assertTrue(any(item.get("legacy") for item in records))
        comparison = self.store.compare_pentests(records[-1]["assessment_id"], records[0]["assessment_id"])
        self.assertTrue(comparison["inconclusive"])

    def test_cancelled_assessment_is_recorded_as_cancelled(self):
        target = SimpleNamespace(normalized="https://lab.example", is_ip=False, resolved_ips=("198.51.100.8",))
        plan = SimpleNamespace(target=target, missing_tools=(), steps=())
        report = SimpleNamespace(
            completed_at="2026-10-09T00:00:00+00:00",
            results=(
                SimpleNamespace(name="Nmap", status="cancelled", return_code=-15, note="Stopped", argv=("nmap",)),
                SimpleNamespace(name="Nuclei", status="not-run", return_code=None, note="Cancelled", argv=("nuclei",)),
            ),
            findings=("Open TCP port 443/https",),
            cancelled=True,
        )
        assessment_id, started = new_assessment_id()
        path = self.store.write_pentest(plan, report, assessment_id, started)
        record = self.store.find_pentest(assessment_id)
        self.assertEqual("cancelled", record["status"])
        self.assertIn("Status: Cancelled", path.read_text(encoding="utf-8"))

    def test_symlinked_source_is_not_indexed(self):
        outside = Path(self.temp.name) / "outside-secret.md"
        outside.write_text("symlink-only private phrase", encoding="utf-8")
        link = self.root / "linked.md"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("Symlinks are unavailable")
        self.assertEqual([], self.store.search("symlink-only"))


if __name__ == "__main__":
    unittest.main()
