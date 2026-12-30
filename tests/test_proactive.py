import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from brain import twitch_reports as tw, prompts_daily as pd


class Proactive(unittest.TestCase):
    row = dict(id="a", received="2026-12-30T06:00:00Z",
               summary="Игра Длительность: 1 ч. Просмотреть 51 Макс. число зрителей 10 Среднее количество зрителей 5,6 Уникальные участники чата 13 Новые подписчики 0 Новые фолловеры 2")

    def test_import(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"reports"
            self.assertEqual(tw.ingest([self.row]*2, path), 1)
            before = path.read_bytes()
            with self.assertRaises(ValueError):
                tw.ingest([dict(self.row,id="b"),dict(self.row,summary=self.row["summary"]+"1")],path)
            self.assertEqual(path.read_bytes(), before)

    def test_weight(self):
        r = tw.extract(self.row)
        self.assertEqual(tw.stats([r,dict(r,minutes=180,average=4)])["average"],4.4)
        self.assertEqual(r["chatters"],13)
        with self.assertRaises(ValueError):
            tw.extract(dict(self.row,summary="missing"))

    def test_selection(self):
        now = datetime(2026,12,30,10,tzinfo=pd.p.TZ)
        plan = dict(days={},groups={},warnings=["apple_calendar · error"]*2)
        def show(mode, topics, at=now):
            return pd.brief(plan, at, mode, topics, [tw.extract(self.row)])
        self.assertEqual(show("daily",[]),[])
        self.assertEqual(len(show("important",["sync","streams"])),1)
        self.assertEqual(len(show("daily",["sync","streams"])),2)
        self.assertEqual(show("daily",["streams"],now+timedelta(days=1)),[])
