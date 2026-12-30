import copy
import json
import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from brain import config, consolidate, db, facts, memory_review, notion_memory, pages, summarize
from brain.connectors.base import Record
from brain.timeutil import now_iso

DATE = datetime(2026, 12, 26, tzinfo=timezone.utc)
PLAN = "## Актуальный план · 26 декабря\n- [ ] Запуск\nГотово: макеты\nПеренос на январь: каталог\n\nНиже первоначальный план для истории\n- [ ] Опубликовать макеты"
SHORT = "Канал: YouTube\nФормат: Короткое видео\n\nТекст публикации"
DONE = "Статус: Готово\nПроект: https://www.notion.so/example"


class MemoryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.c = db.connect(tmp.name + "/test.db")
        self.addCleanup(self.c.close)
        self.cfg = copy.deepcopy(config.DEFAULTS)
        self.cfg["knowledge"]["enabled"] = True
        self.cfg["llm"].update(min_chars=0, model="test", base_url="http://test.invalid")
        self.me = facts.get_or_create_topic(self.c, "Я", "self")["id"]

    def put(self, body, title="Запись", source="notion"):
        db.upsert(self.c, Record(source, title, title, body, now_iso(), kind="document"))
        return self.c.execute("SELECT id FROM records WHERE title=?", (title,)).fetchone()[0]

    def add(self, rid, kind="state", author="model", text="самолет"):
        return facts.add_fact(self.c, self.me, kind, text, now_iso(), author, record_id=rid)

    def test_calendar_and_history(self):
        self.put(PLAN, "Главные цели · Декабрь 2026")
        for fn in (pages.overview, pages.open_items_page):
            text = fn(self.c, self.cfg, now=DATE)
            for value in ("Запуск", "Готово: макеты", "Перенос на январь: каталог"):
                self.assertIn(value, text)
            self.assertNotIn("Опубликовать", text)
            self.assertNotIn("Запуск", fn(self.c, self.cfg, now=DATE.replace(day=31, hour=21)))
        self.assertIn("Опубликовать", self.c.execute("SELECT body FROM records").fetchone()[0])

    def test_profile_and_priorities(self):
        rid = self.put("Ценности: a\nСфера: b\nПериод: год\nПриоритет: 🔴 P1\nСтатус: В планах", "Доход")
        self.add(rid)
        self.add(None, author="human", text="Редактор")
        self.add(None, kind="priority", text="Старый срок")
        self.put(PLAN, "Главные цели · Декабрь 2026")
        text = pages.overview(self.c, self.cfg, now=DATE)
        self.assertIn("Редактор", text)
        self.assertIn("P1 · Доход", text)
        self.assertNotIn("самолет", text)
        self.assertNotIn("Старый срок", text)

    def test_quarantine_rollback_replay_and_search(self):
        rid = self.put(SHORT)
        target = self.add(rid)
        self.add(rid, author="human")
        shared = self.add(rid)
        facts.add_source(self.c, shared, self.put("Другое", "Чат", "codex"), now_iso())
        self.c.commit()
        self.assertEqual(memory_review.quarantine(self.c), {target: "short"})
        self.c.rollback()
        self.assertEqual(memory_review.review(self.c), {target: "short"})
        self.assertEqual(len(facts.search_facts(self.c, "самолет")), 3)
        memory_review.quarantine(self.c)
        self.c.commit()
        self.assertEqual(memory_review.quarantine(self.c), {})
        self.assertEqual(len(facts.search_facts(self.c, "самолет")), 2)
        facts.reopen(self.c, target)
        self.assertEqual(len(facts.search_facts(self.c, "самолет")), 3)

    def test_completed_and_false_matches(self):
        rid = self.put(DONE)
        target = self.add(rid, kind="task")
        self.add(rid, kind="decision")
        self.add(self.put("Цитата\n\n" + SHORT, "Пример"))
        self.add(self.put(SHORT, "Текст", "chatgpt"))
        self.assertEqual(memory_review.review(self.c), {target: "completed"})

    def test_extraction_and_old_queue(self):
        rid = self.put(SHORT)
        self.put(PLAN, "Главные цели · Декабрь 2026")
        self.put(DONE, "Завершено")
        items = [dict(topic="Видео", type=k, text="Проверка") for k in ("task", "decision")]
        facts.queue_candidates(self.c, rid, now_iso(), facts.clean_candidates(items))
        with patch.object(summarize, "chat", return_value=json.dumps(dict(facts=items, summary="Карточка"))) as chat:
            self.assertEqual(summarize.summarize_pending(self.c, self.cfg, log=lambda *_: None), (3, 0))
            self.assertNotIn("Опубликовать макеты", str(chat.call_args_list))
        groups = consolidate.pending_by_family(self.c)
        self.assertEqual([x["type"] for group in groups.values() for x in group], ["decision"])
        self.assertEqual(self.c.execute("SELECT count(*) FROM records WHERE summary IS NOT NULL").fetchone()[0], 3)

    def test_import_transition_is_atomic_even_for_short_records(self):
        rid = self.put("Статус: В процессе")
        target = self.add(rid, "task")
        manual = self.add(rid, "task", "human")
        shared = self.add(rid, "task")
        facts.add_source(self.c, shared, self.put("В работе", "Чат", "codex"), now_iso())
        self.c.commit()
        self.put(DONE)
        self.assertEqual(facts.get_fact(self.c, target)["status"], "dropped")
        self.c.rollback()
        self.assertEqual(facts.get_fact(self.c, target)["status"], "active")
        self.put(DONE)
        self.put(DONE)
        self.assertEqual(facts.get_fact(self.c, target)["status"], "dropped")
        for fid in (manual, shared):
            self.assertEqual(facts.get_fact(self.c, fid)["status"], "active")
        self.assertEqual(len(facts.search_facts(self.c, "самолет")), 2)

    def test_conflicting_status_and_deadlines(self):
        for text in ("Макеты опубликованы", "Макеты не опубликованы"):
            self.add(None, author="human", text=text)
        for day in ("2026-12-29", "2026-12-30"):
            facts.add_fact(self.c, self.me, "task", "Отчет", now_iso(), "model", due=day)
        report = pages.overview(self.c, self.cfg, now=DATE)
        self.assertIn("Возможные расхождения", report)
        self.assertNotIn("## Кто я", report)
        self.assertEqual(report.count("↔"), 2)
        self.assertEqual(pages.open_items_page(self.c, self.cfg).count("↔"), 1)
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM facts WHERE status='active'").fetchone()[0], 4)

    def test_separate_subject_and_topic(self):
        self.add(None, text="Карта готова")
        self.add(None, text="Программа не готова")
        other = facts.get_or_create_topic(self.c, "Другой")
        facts.add_fact(self.c, other["id"], "state", "Карта не готова", now_iso(), "model")
        self.assertNotIn("↔", pages.overview(self.c, self.cfg))

    def test_derived_metadata_not_decisions(self):
        rid = self.put(DONE)
        target = self.add(rid, text="Статус проекта — в процессе")
        self.add(rid, "decision", text="Статус проекта — в процессе")
        self.add(rid, text="Критерии проверки макета")
        self.assertEqual(memory_review.review(self.c), {target: "completed"})
