from collections import defaultdict
import unittest
from brain import analytics as a


def clip(i, title="Клип"):
    return dict(id=i,external_id=str(i),source="notion",title=title,
                body="Формат: Короткое видео\nСтатус: Планы\n\n```txt\n"+title+"\n```")


def video(i, title="Клип"):
    return dict(id=str(i),platform="TikTok",title=title,published="2026-12-01T00:00:00Z",views=200)


class Analytics(unittest.TestCase):
    def test_rounded(self):
        self.assertEqual(a.number("около 1,7 тыс."),1700)
        self.assertIsNone(a.number("—"))
        self.assertEqual(a.number("0"),0)

    def test_ambiguous(self):
        extra=defaultdict(list,posts=[video(1)])
        rows,_=a.content([clip(1),clip(2)],extra,[])
        self.assertFalse(any(c["posts"] for c in rows))

    def test_url_priority(self):
        c=clip(1)
        c["body"]="Ссылка: https://youtube.com/shorts/abcdefghijk?feature=share\n"+c["body"]
        extra=defaultdict(list,posts=[dict(video("abcdefghijk","Другой"),platform="YouTube")])
        rows,_=a.content([c,clip(2,"Другой")],extra,[])
        self.assertEqual(rows[0]["posts"][0]["link"],"id")
        self.assertEqual(rows[1]["posts"],[])

    def test_observation_windows(self):
        post=video(1)
        post["history"]=[dict(recordedAt="2026-12-02T00:19:00Z",views=33),
                         dict(recordedAt="2026-12-08T01:01:00Z",views=80)]
        extra=defaultdict(list,posts=[post,post])
        rows,posts=a.content([clip(1)],extra,[])
        self.assertEqual(len(posts),1)
        self.assertEqual(list(posts[0]["milestones"]),["24"])
        self.assertEqual(posts[0]["milestones"]["24"]["views"],33)
        self.assertFalse(a.compare(rows))

    def test_finance(self):
        row=dict(client="A",currency="RUB",month="2026-12",amount=90)
        received=dict(row,kind="received",id="1")
        items=[received,received,dict(row,kind="invoice",id="2"),dict(row,kind="minutes",id="3"),
               dict(row,kind="expected",id="4"),dict(row,kind="received",currency="EUR",id="5")]
        result=a.finances([],items)["clients"]
        self.assertEqual(len(result),2)
        self.assertEqual(result[0]["received"],90)
        self.assertEqual(result[0]["received_per_hour"],60)
        self.assertIsNone(result[1]["received_per_hour"])
        with self.assertRaises(ValueError):
            a.finances([],items+[dict(received,amount=22)])

    def test_test_groups(self):
        group=dict(platform="YouTube",hours=24,control=["a"],variant=["b"])
        self.assertIsNone(a.experiment_results([], [group])[0]["delta_percent"])
        with self.assertRaises(ValueError):
            a.experiment_results([], [dict(group,variant=["a"])])
        posts=[dict(platform="YouTube",id=k,milestones={"24":{"views":n}}) for k,n in (("a",100),("b",120))]
        self.assertEqual(a.experiment_results([{"posts":posts}],[group])[0]["delta_percent"],20)
