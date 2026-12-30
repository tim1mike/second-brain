import json
from pathlib import Path
import tempfile
import unittest
from brain import reliability as r, db, facts, consolidate


class Reliability(unittest.TestCase):
    def test_links(self):
        self.assertTrue(r.link_only("task", "Ссылка на задачи поиска: https://www.notion.so/example"))
        self.assertFalse(r.link_only("task", "Проверить https://www.notion.so/example"))
        self.assertFalse(r.link_only("decision", "https://example.org"))

    def test_preference_routing(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/"prefs.json"
            p.write_text(json.dumps([{"text":"Общее"}, {"text":"Текст","keywords":["редактор"]}]))
            cfg = {"preferences_file":str(p)}
            self.assertEqual(r.preferences(cfg), ["Общее"])
            self.assertEqual(r.preferences(cfg, "Редактор 2"), ["Текст"])
            self.assertEqual(r.preferences(cfg, "Notion"), [])

    def test_preserve_independent_decision(self):
        with tempfile.TemporaryDirectory() as d:
            c = db.connect(str(Path(d)/"db"))
            try:
                topic = facts.get_or_create_topic(c, "Каталог")["id"]
                old = facts.add_fact(c, topic, "decision","Хочу создать каталог","2026-01-01","model")
                cand = dict(type="state",text="Ответственный за проект каталога назначен", valid_from="2026-12-01",record_id=1,due=None)
                action, new = consolidate.apply(c, topic, cand,"replace",old)
                self.assertEqual(action,"add")
                self.assertEqual(facts.get_fact(c,old)["status"], "active")
                facts.change_status(c,old,"replaced",replaced_by=new)
                r.restore_decisions(c)
                self.assertIsNone(facts.get_fact(c,old)["replaced_by"])
                self.assertEqual(facts.get_fact(c,new)["status"],"active")
            finally:
                c.close()

    def test_related_decisions_share_only_one_event(self):
        from brain.connectors.base import Record
        from brain import memory_review, pages, config
        from brain.timeutil import now_iso
        with tempfile.TemporaryDirectory() as d:
            c = db.connect(str(Path(d)/"db"))
            try:
                now = now_iso()
                pid = "a"*32
                db.upsert(c, Record("notion", pid, "Запуск", "Статус: Завершено", now))
                db.upsert(c, Record("notion", "b"*32, "Выбор версии",
                                    "Проект: https://www.notion.so/"+pid+"\nСтатус: Готово", now))
                def add(name, text, rid):
                    topic = facts.get_or_create_topic(c, name, "project")
                    return facts.add_fact(c, topic["id"], "decision", text, now, "model", record_id=rid)
                keep = add("Сборка", "Запуск в секторе А отменён.", 2)
                other = add("Отказ", "Решение об отмене запуска принято 10 марта 2020 года.", 2)
                repeat = add("Версия", "Запуск в секторе А отменён 10 марта 2020 года", 1)
                add("Другая цель", "Запуск в сектор Б не отменён", 1)
                add("Смена сектора", "Запуск в сектор В отменён", 1)
                self.assertEqual(set(memory_review.quarantine(c)), {other, repeat})
                self.assertEqual(memory_review.quarantine(c), {})
                self.assertEqual(pages.overview(c,config.DEFAULTS).count(f"№{keep}]"), 1)
            finally:
                c.close()
