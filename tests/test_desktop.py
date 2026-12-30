import fcntl, tempfile, unittest, plistlib
from pathlib import Path
from unittest.mock import patch
from subprocess import CompletedProcess
from brain import autostart as a, cli


class Desktop(unittest.TestCase):
    def test_schedule_rollback(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(a, "AGENTS", Path(tmp)), patch.object(a,"LOG",Path(tmp)/"log"), patch.object(a,"BOOTSTRAP_TRIES",1):
            path=a.plist_path()
            path.write_bytes(b"original")
            calls=[]
            def launch(*args):
                if args[0]=="bootstrap":
                    calls.append(path.read_bytes())
                return CompletedProcess(args, int(args[0]=="print" or (args[0]=="bootstrap" and len(calls)==1)), "", "test")
            with patch.object(a,"_launchctl",launch), self.assertRaises(RuntimeError):
                a.enable()
            self.assertEqual(path.read_bytes(),b"original")
            self.assertEqual(len(calls),2)
            self.assertEqual(calls[-1],b"original")

    def test_single_binary(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(a.config,"PACKAGED",True):
            path=Path(tmp)/"MacOS/SecondBrain"
            path.parent.mkdir()
            path.touch(mode=0o700)
            self.assertEqual(plistlib.loads(a.render(Path(tmp)/"Resources"))["ProgramArguments"],[str(path),"--scheduled-sync"])

    def test_sync_exclusive(self):
        with tempfile.TemporaryDirectory() as tmp, (Path(tmp)/"brain.db.sync.lock").open("w") as lock, patch.object(cli,"_sync_locked") as sync:
            fcntl.flock(lock,fcntl.LOCK_EX)
            cli.cmd_sync(None,{"db_path":str(Path(tmp)/"brain.db")})
            sync.assert_not_called()
