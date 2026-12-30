import copy
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from brain import config, db, mcp_server, profile


class ProfileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p = Path(tmp.name)/"profile.json"
        self.cfg = copy.deepcopy(config.DEFAULTS)
        self.cfg.update(profile_file=str(self.p),db_path=str(self.p.with_suffix(".db")),mcp_allow_writes=False)
        db.connect(self.cfg["db_path"]).close()
        profile.change(self.p,"general.test",0,text="Писать кратко",source="Чат")
        profile.change(self.p,"audio.device",0,text="Устройство A",kind="setup",source="Чат",tags=["микрофон*","audio interface"])

    def call(self, tool="profile", **args):
        return mcp_server.call_tool(tool,args,self.cfg)["content"][0]["text"]

    def test_split_topics_and_general(self):
        self.assertIn("Писать кратко",self.call("overview"))
        self.assertNotIn("Устройство",self.call("overview"))
        for q in ("обработка МИКРОФОНА","audio interface"):
            self.assertIn("Устройство A",self.call("search",query=q))
        self.assertNotIn("Устройство",self.call(query="аудиокнига"))
        self.assertNotIn("Устройство",self.call(query="interface"))
        self.assertNotIn("Устройство",self.call("search",query="микрофон",source="notion"))

    def test_revision_history_and_undo(self):
        args = dict(text="Устройство B",source="Поправка")
        self.assertEqual(profile.change(self.p,"audio.device",1,**args),2)
        self.assertEqual(profile.change(self.p,"audio.device",2,**args),2)
        self.assertNotIn("Устройство A",self.call(query="микрофон"))
        self.assertIn("Устройство B",self.call(query="микрофон"))
        self.assertIn("Устройство A",self.call(key="audio.device",history=True))
        profile.change(self.p,"audio.device",2,source="Возврат",restore=1)
        self.assertIn("Устройство A",self.call(query="микрофон"))
        profile.change(self.p,"audio.device",3,kind="retired",text="Отключено",source="Чат")
        self.assertNotIn("Устройство",self.call())
        self.assertIn("v4",self.call(key="audio.device",history=True))

    def test_stale_writer(self):
        profile.change(self.p,"audio.device",1,text="Изменение",source="Чат")
        with self.assertRaises(ValueError):
            profile.change(self.p,"audio.device",1,text="Старое",source="Чат")
        self.assertIn("Изменение",self.call(query="микрофон"))

    def test_failed_save(self):
        before=self.p.read_bytes()
        with patch.object(os,"replace",side_effect=OSError), self.assertRaises(OSError):
            profile.change(self.p,"general.test",1,text="Новое",source="Чат")
        self.assertEqual(before,self.p.read_bytes())

    def test_broken_file(self):
        self.p.write_text("[]invalid")
        self.assertIn("недоступен",self.call())
        self.assertIn("недоступен",self.call("overview"))
        with self.assertRaises(ValueError):
            profile.change(self.p,"general.test",1,text="Новое",source="Чат")
        self.assertEqual(self.p.read_text(),"[]invalid")

    def test_read_only(self):
        tools = mcp_server.handle({"method":"tools/list"},self.cfg)["tools"]
        self.assertIn("profile",[t["name"] for t in tools])
        self.assertTrue(all(t["annotations"]["readOnlyHint"] for t in tools))
        self.assertIn("отключена",self.call("remember"))
        self.assertIn("нужен ключ",self.call(history=True))

    def test_outcomes(self):
        for i,value in enumerate(["done","works","rejected","failed"],1):
            profile.change(self.p,"stream.test",i-1,text="Сценарий",kind=value,source="Опыт",tags=["стрим*"])
            self.assertIn(profile.KINDS[value],self.call(query="стримы"))
        self.assertNotIn("Помогло",self.call(query="стримы"))
