import copy
import json
import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from brain import config, consolidate, context, db, facts, mcp_server, notion_memory, notion_tasks, summarize
from brain.connectors.base import Record
from brain.timeutil import now_iso

MONTH = datetime(2026, 12, 26, tzinfo=timezone.utc)
PID = "12345678-0000-0000-0000-000000000001"
URL = "https://www.notion.so/" + PID
BODY = "Project: " + URL + "\nStatus: In progress\nDue: 2026-12-30 — 2027-01-03\n\nСтатус: Готово"


class TaskTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = tmp.name + "/test.db"
        self.c = db.connect(self.path)
        self.addCleanup(self.c.close)
        self.cfg = copy.deepcopy(config.DEFAULTS)
        self.cfg["knowledge"]["enabled"] = True
        self.cfg["llm"].update(min_chars=0, model="test", base_url="http://test.invalid")

    def put(self, body=BODY, day=1, title="Проверка", uid="task"):
        return db.upsert(self.c, Record("notion", uid, title, body, f"2026-12-{day:02d}T00:00:00Z"))

    def test_reverse_order_rename_detach_and_replay(self):
        self.put()
        self.assertEqual(notion_tasks.refresh(self.c), 0)
        self.put("", title="Первый", uid=PID.replace("-", ""))
        self.assertEqual(notion_tasks.refresh(self.c), 1)
        self.assertEqual(notion_tasks.refresh(self.c), 0)
        self.c.commit()
        self.put("", 2, "Второй", PID.replace("-", ""))
        notion_tasks.refresh(self.c)
        self.assertIn("Проверка", context.project(self.c, "Второй"))
        self.c.rollback()
        self.assertIn("Открытые задачи Notion", context.project(self.c, "Первый"))
        self.put("Статус: Готово", 2)
        notion_tasks.refresh(self.c)
        self.assertIsNone(self.c.execute("SELECT project FROM records WHERE external_id='task'").fetchone()[0])

    def test_close_reopen_and_late_import(self):
        self.put()
        self.put(BODY.replace("In progress", "Done"), 2)
        self.assertFalse(notion_tasks.items(self.c))
        self.assertEqual(self.put(), "same")
        self.assertFalse(notion_tasks.items(self.c))
        self.put(day=3)
        self.put(day=4)
        self.put(BODY.replace("In progress", "Done"), 3)
        self.c.commit()
        with db.connect_readonly(self.path) as reader:
            self.assertEqual(len(notion_tasks.items(reader)), 1)
            self.assertIn("Проверка", "".join(notion_tasks.items(reader, MONTH.replace(year=2027, month=1))))
            self.assertNotIn("Проверка", "".join(notion_tasks.items(reader, MONTH.replace(month=11))))

    def test_closed_month_never_revives_old_plan(self):
        self.put(BODY.replace("In progress", "Done"))
        self.put("## Актуальный план\nСтарая цель", title="Главные цели · Декабрь 2026", uid="old")
        self.assertNotIn("Старая цель", "".join(notion_memory.current_plan(self.c, MONTH)))

    def test_no_project_and_references(self):
        self.put("Статус: В процессе\nAssignee: X\nПорядок: 1\nDue: 2026-12-04")
        self.put("Format: LP\nСтатус: В процессе\nDue: 2026-12-04", title="Альбом", uid="album")
        self.put("", title="Рост", uid=PID)
        self.put(BODY.split("\n\n")[0]+"\nЦель: "+URL, uid="second")
        lines = notion_tasks.items(self.c, MONTH)
        self.assertEqual(len(lines), 2)
        self.assertIn("Без проекта", lines[1])
        self.assertIn("срок прошел", lines[1])
        self.assertIn("цель Рост", lines[0])

    def test_replaced_during_summary(self):
        self.put()
        self.c.commit()
        def answer(*args):
            self.put("Обновлено", 2)
            self.c.commit()
            return json.dumps({"summary": "Устаревший ответ"})
        with patch.object(summarize, "chat", side_effect=answer):
            summarize.summarize_pending(self.c, self.cfg, log=lambda _: None)
        self.assertIsNone(self.c.execute("SELECT summary FROM records").fetchone()[0])

    def test_replaced_during_consolidation(self):
        self.put("Черновик")
        rid = self.c.execute("SELECT id FROM records").fetchone()[0]
        facts.queue_candidates(self.c, rid, now_iso(), facts.clean_candidates(
            [dict(topic="Проект", type="task", text="Старый запрос")]))
        self.c.commit()
        def answer(*args):
            self.put("Другая версия", 2)
            self.c.commit()
            return '{"ops":[{"candidate":1,"op":"add"}]}'
        with patch.object(summarize, "chat", side_effect=answer) as chat:
            consolidate.run(self.c, self.cfg, log=lambda _: None)
        chat.assert_called_once()
        self.assertEqual(self.c.execute("SELECT count(*) FROM facts").fetchone()[0], 0)

    def test_scoped_search_prefers_card_fields(self):
        self.put()
        self.put("", title="Каталог", uid=PID)
        notion_tasks.refresh(self.c)
        topic = facts.get_or_create_topic(self.c, "Другое")
        facts.add_fact(self.c, topic["id"], "state", "Проверка посторонняя", now_iso(), "model")
        self.c.commit()
        self.cfg["db_path"] = self.path
        answer = mcp_server.call_tool("search", {"query": "Проверка", "project": "Каталог"}, self.cfg)
        text = answer["content"][0]["text"]
        self.assertIn("In progress · 2026-12-30 — 2027-01-03", text)
        self.assertNotIn("посторонняя", text)
