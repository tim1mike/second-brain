import sqlite3
import unittest
from datetime import date, datetime
from brain import planning as p

DAY = date(2026,12,30)
NOW = datetime(2026,12,29,22,0,tzinfo=p.TZ)


class Planning(unittest.TestCase):
    def setUp(self):
        self.c = sqlite3.connect(":memory:")
        self.addCleanup(self.c.close)
        self.c.executescript("""CREATE TABLE records(id INTEGER PRIMARY KEY,source,external_id,title,body);
            CREATE TABLE sync_state(source,last_success_at,last_error);""")
        for s in p.SOURCES:
            self.c.execute("INSERT INTO sync_state VALUES(?,?,NULL)",(s,NOW.isoformat()))

    def add(self,source,uid,title,body):
        return self.c.execute("INSERT INTO records VALUES(NULL,?,?,?,?)",(source,uid,title,body)).lastrowid

    def task(self,k,extra="",due="2026-12-30",state="В планах"):
        return self.add("notion",k,k,f"Статус: {state}\nПорядок: 1\nAssignee: T\nDue: {due}\n"+extra)

    def plan(self,rules=None,**kwargs):
        return p.plan(self.c,DAY,"day",NOW,rules or {},**kwargs)

    def event(self,name,start,end,meta=""):
        return self.add("apple_calendar",name,name,f"Cal\n{meta}Начало: {start}Z\nКонец: {end}Z")

    def test_dates(self):
        self.assertEqual(p.period(DAY,"week")[1],date(2027,1,5))
        self.assertEqual(p.period(date(2028,2,10),"month")[1],date(2028,2,29))
        self.task("jan","Priority: P1","2027-01-01 — 2027-01-31")
        self.task("old",due="2026-11-30")
        self.task("done",state="Готово")
        self.task("undated",due="")
        self.task("later","Priority: P4")
        g=self.plan({"later":{"optional":True}})["groups"]
        self.assertEqual({k:v[0]["title"] for k,v in g.items() if v},
                         {"future":"jan","late":"old","optional":"later","backlog":"undated"})

    def test_calendar(self):
        self.event("night","2026-12-29T20:00","2026-12-29T22:00")
        self.event("holiday","2026-12-29T21:00","2026-12-30T21:00","Весь день\n")
        self.event("A","2026-12-30T08:00","2026-12-30T10:00")
        self.event("B","2026-12-30T09:00","2026-12-30T11:00")
        self.event("B","2026-12-30T09:00","2026-12-30T11:00")
        self.event("X","2026-12-30T07:00","2026-12-30T11:00","Статус: cancelled\n")
        events,pairs,slots=self.plan(window="09:00-17:00",protected=["14:00-15:00"])["days"][DAY]
        self.assertEqual((len(events),len(pairs)),(4,1))
        self.assertEqual([(a.hour,b.hour) for a,b in slots],[(9,11),(15,17)])

    def test_reminders(self):
        for state in ("Не выполнено","Выполнено"):
            self.add("apple_reminders",state,state,f"To Do\n{state}\nСрок: 2026-12-29T22:00:00Z")
        self.assertEqual(len(self.plan()["groups"]["due"]),1)

    def test_history(self):
        for value in (10,20,90):
            self.task(str(value),f"Work type: Edit\nФакт, мин: {value}",state="Готово")
        self.task("new","Work type: Edit\nPriority: P1")
        self.task("unknown","Work type: Record")
        self.task("long","Оценка, мин: 55")
        result=self.plan(window="09:00-10:00")
        self.assertEqual(len(result["schedule"]),1)
        self.assertEqual(result["schedule"][0][1].minute,20)
        self.assertEqual(len(result["unfitted"]),1)
        self.assertIn("без оценки времени 1",p.render(result))

    def test_dependency(self):
        self.task("a")
        self.task("b")
        self.task("c",state="Отмена")
        self.task("d")
        g=self.plan({"b":{"after":["a"]},"d":{"after":["c"]}})["groups"]
        self.assertEqual(len(g["blocked"]),2)
        self.assertEqual(len(g["due"]),1)

    def test_stale(self):
        self.c.execute("DELETE FROM sync_state")
        self.assertEqual(len(self.plan()["warnings"]),3)

    def test_priority(self):
        self.task("a","Priority: P1")
        self.task("b","Priority: P1")
        self.task("c","Priority: P2")
        self.assertEqual(self.plan({"b":{"income":True}})["groups"]["due"][0]["title"],"b")
