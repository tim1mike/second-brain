import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from brain import db, facts
from brain.connectors.base import Record
from maintenance import memory_update as updater


@unittest.skipUnless(sys.platform == "darwin", "macOS directory swap")
class UpdateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.r = Path(tmp.name)
        (self.r/"brain").mkdir()
        self.path = self.r/"data/brain.db"
        c = db.connect(str(self.path))
        db.upsert(c, Record("notion", "1", "Видео", "Канал: YouTube\nФормат: Короткое видео", "2026-12-01"))
        topic = facts.get_or_create_topic(c, "Канал")
        facts.add_fact(c, topic["id"], "state", "Тест", "2026-12-01", "model", record_id=1)
        c.commit()
        c.close()
        mock = patch.object(updater, "FILES", {"profile.py": [None, updater.digest(updater.ROOT/"brain/profile.py")]})
        mock.start()
        self.addCleanup(mock.stop)

    def test_interrupted_swap(self):
        script = """from maintenance import memory_update as u
u.FILES = {"profile.py":[None,u.digest(u.ROOT/"brain/profile.py")]}
u.update(u.Path(u.sys.argv[1]), hook=lambda: u.os._exit(37))"""
        result = subprocess.run([sys.executable, "-B", "-c", script, str(self.r)], cwd=updater.ROOT)
        self.assertEqual(result.returncode, 37)
        updater.update(self.r, rollback=True)
        self.assertFalse((self.r/"brain/profile.py").exists())
        self.assertIn("Изменено строк 0", updater.update(self.r))
        self.assertIn("не требуются", updater.update(self.r))
        updater.update(self.r, rollback=True)
        c = db.connect_readonly(str(self.path))
        self.addCleanup(c.close)
        self.assertEqual(facts.get_fact(c, 1)["status"], "active")

    def test_rollback_preserves_changed_fact(self):
        updater.update(self.r)
        c = db.connect(str(self.path))
        facts.set_status(c, 1, "done")
        c.close()
        updater.update(self.r, rollback=True)
        with updater.closing(db.connect_readonly(str(self.path))) as reader:
            self.assertEqual(facts.get_fact(reader,1)["status"],"done")

    def test_sync_in_progress(self):
        (self.path.parent/"status.json").write_text('{"pid":%s}' % os.getpid())
        with self.assertRaisesRegex(RuntimeError, "синхронизация"):
            updater.update(self.r)

    def test_wait_releases_lock_and_resumes(self):
        status = self.path.parent/"status.json"
        status.write_text('{"pid":%s}' % os.getpid())

        def finish(_):
            with updater.closing(updater.sqlite3.connect(self.path, timeout=0)) as c:
                c.execute("BEGIN IMMEDIATE")
            status.write_text('{"finished_at":"done"}')

        with patch.object(updater.time, "sleep", side_effect=finish) as sleep:
            self.assertIn("Изменено строк 0", updater.wait_and_apply(self.r))
        sleep.assert_called_once()

    def test_wait_does_not_retry_other_errors(self):
        with patch.object(updater, "update", side_effect=PermissionError), patch.object(updater.time, "sleep") as sleep:
            with self.assertRaises(PermissionError):
                updater.wait_and_apply(self.r)
            sleep.assert_not_called()
