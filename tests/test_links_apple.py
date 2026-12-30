import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch, Mock
from brain import config, context, db, facts, projects, search, sync, topic_views
from brain.connectors.apple import Calendar, Journal, Notes, Reminders
from brain.connectors.base import Record


class Links(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = config._merge(config.DEFAULTS, {"inbox": tmp.name})
        self.c = db.connect(str(self.root / "test.db"))
        self.addCleanup(self.c.close)
        self.cfg["project_families"] = {"Маяк":["Beacon","beacon-telegram","beacon-discord"],"Atlas":[]}
        projects.configure(self.cfg)
        self.addCleanup(projects.configure, None)

    def add(self, source, ext, title, path=None, body="тест"):
        db.upsert(self.c, Record(source, ext, title, body, "2026-12-26T12:00:00Z", project=path))

    def test_search_and_graph(self):
        facts.get_or_create_topic(self.c, "Маяк")
        self.add("github", "1", "Сборка", "owner/beacon-discord")
        self.add("chatgpt", "2", "Маяк и роли")
        self.add("dropbox", "3", "Beacon и Atlas")
        self.add("chatgpt", "4", "Маяк", "/other")
        p = projects.find(self.c, "beacon-telegram")
        self.assertEqual(p["ids"], [2, 1])
        self.assertEqual([r["id"] for r in search.search(self.c, "Маяк", project_ids=p["ids"])], [2])
        self.assertEqual(topic_views.record_ids(self.c, "Маяк"), {1, 2})
        self.assertIn("предположительно", context.project(self.c, "Beacon"))
        self.c.execute("INSERT INTO topic_folders VALUES ('beacon-discord',NULL,'2026-12-26')")
        self.assertEqual(topic_views.record_ids(self.c, "Маяк"), {2})

    def test_one_hop(self):
        facts.get_or_create_topic(self.c, "Маяк")
        self.add("notion", "a"*32, "Beacon")
        self.add("notion", "b"*32, "Общая цель")
        self.add("notion", "c"*32, "Другая задача", "other")
        self.add("notion", "d"*32, "Выпуск", "notion://abc/Beacon",
                 "Статус: Готово\nПроект: https://www.notion.so/"+"a"*32+"\nЦель: https://www.notion.so/"+"b"*32)
        self.assertEqual(topic_views.record_ids(self.c, "Маяк"), {1,2,4})
        self.assertEqual(topic_views.record_topics(self.c)[2], ["Маяк"])
        self.assertIn("Общая цель", context.project(self.c, "Beacon"))

    def test_history(self):
        for i in range(13):
            self.add("github", str(i), str(i), "a/beacon-telegram")
        self.assertIn("offset=10", context.project(self.c, "Маяк"))
        self.assertIn("[id 1]", context.project(self.c, "Beacon", 10))
        with self.assertRaises(ValueError):
            context.project(self.c, "Beacon", 13)

    def test_journal(self):
        root = self.root / "Journal"
        root.mkdir()
        html = "<head><style>bad</style></head><p>Личный текст</p><p>Запись</p>"
        name = "2026-12-28_1.html"
        (root/"index.html").write_text("<p>Оглавление</p>")
        (root/name).write_text(html)
        with zipfile.ZipFile(root/"export.zip", "w") as z:
            z.writestr("AppleJournalEntries/index.html", "<p>Index</p>")
            z.writestr("Entries/"+name, html)
            z.writestr("Resources/photo.jpg", b"bad")
        rec, = next(Journal(self.cfg).fetch(None)).records
        self.assertEqual(rec.body, "Личный текст\nЗапись")
        self.assertEqual(rec.updated_at, "2026-12-28T00:00:00Z")
        (root/name).write_text("<p>Другая запись</p>")
        with self.assertRaises(RuntimeError):
            next(Journal(self.cfg).fetch(None))

    @patch("brain.connectors.apple.subprocess.run")
    def test_native(self, run):
        row = dict(id="a", title="Beacon", started="2026-12-24T22:00:00+03:00", done=False)
        for cls in (Calendar, Reminders, Notes):
            self.assertFalse(self.cfg["sources"][cls.name]["summarize"])
            connector = cls(self.cfg)
            run.return_value = Mock(stdout=json.dumps([row]))
            for expected in (1, 0):
                totals, error = sync._sync_api(self.c, connector, [], False)
                self.assertIsNone(error)
                self.assertEqual(totals["new"], expected)
        row["done"] = True
        run.return_value = Mock(stdout=json.dumps([row]))
        self.assertEqual(sync._sync_api(self.c, Reminders(self.cfg), [], False)[0]["changed"], 1)
        self.assertIn("Выполнено", self.c.execute("SELECT body FROM records WHERE source='apple_reminders'").fetchone()[0])
        run.return_value = Mock(stdout="broken")
        self.assertTrue(sync._sync_api(self.c, Notes(self.cfg), [], False)[1])
        self.assertEqual(projects.find(self.c, "Beacon")["count"], 3)
