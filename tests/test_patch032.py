import unittest
from tests.test_views import fresh_db, NOW
from brain import db, base_views, views, setup_views
from brain.db import Record


class PatchTests(unittest.TestCase):
    def setUp(self):
        self.cfg,self.conn=fresh_db()
        self.addCleanup(self.conn.close)
        db.upsert(self.conn, Record("apple_calendar","future","Future","text","2030-01-01T10:00:00Z"))
        self.conn.commit()

    def test_future(self):
        feed=lambda **kw: base_views.feed(self.conn,self.cfg,now=NOW,**kw)["items"]
        self.assertEqual(feed(),[])
        self.assertEqual(feed(days=7),[])
        self.assertEqual(len(feed(source="apple_calendar")),1)
        self.assertEqual(len(feed(q="Future")),1)
        for rows in (views.sources(self.conn,self.cfg,NOW),base_views.sources(self.conn,self.cfg,NOW)["items"]):
            self.assertEqual(next(r for r in rows if r["source"]=="apple_calendar")["week"],0)

    def test_source(self):
        self.conn.execute("INSERT INTO sync_state(source,last_run_at,last_success_at) VALUES ('apple_calendar','2026-12-28T11:00:00Z','2026-12-28T11:00:00Z')")
        self.conn.commit()
        state=lambda: setup_views.source_state("apple_calendar",self.cfg,{},None,False)
        self.assertIn("2026-12-28",state()["detect"])
        self.conn.execute("UPDATE sync_state SET last_error='denied'")
        self.conn.commit()
        self.assertIn("Ошибка",state()["need"])
