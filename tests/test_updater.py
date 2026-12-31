"""Offline checks. No repository access or changes to the installed application."""
import hashlib
import os
from pathlib import Path
import plistlib
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from brain import updater as u


def release():
    return {"draft": False, "prerelease": False, "tag_name": "v0.6.0",
            "assets": [{"name": "Second-Brain-0.6.0-macOS-arm64.zip",
                        "state": "uploaded", "size": 12, "id": 99,
                        "digest": "sha256:" + "b" * 64}]}


class Updates(unittest.TestCase):
    def test_stable_only(self):
        self.assertIsNone(u.select(release(), (0, 6, 0)))
        self.assertIsNone(u.select(release(), (0, 10, 0)))
        self.assertEqual(u.select(release(), (0, 5, 3))[0], "0.6.0")
        for tag in ("0.6.0", "v0.06.0", "v0.6.0-rc.1", "v1.0", "v1.2.3/other"):
            with self.assertRaises(u.Failure):
                u.select(dict(release(), tag_name=tag), (0, 1, 0))
        for field in ("draft", "prerelease"):
            with self.assertRaises(u.Failure):
                u.select(dict(release(), **{field: True}), (0, 1, 0))

    def test_wrong_repo(self):
        with patch.object(u, "github", return_value={"id": 42}) as request:
            with self.assertRaises(u.Failure):
                u.latest((0, 5, 0))
            request.assert_called_once_with("")

    def test_asset(self):
        for key, value in (("digest", None), ("name", "wrong.zip"), ("id", -1),
                           ("state", "open"), ("size", u.LIMIT + 1)):
            data = release()
            data["assets"][0][key] = value
            with self.assertRaises(u.Failure):
                u.select(data, (0, 1, 0))

    def test_traversal_link_and_checksum(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "sample.zip"
            for name in ("Second Brain.app/../escape", "/tmp/other", "Other.app/file",
                         "Second Brain.app/link", "Second Brain.app/file"):
                info = zipfile.ZipInfo(name)
                if name.endswith("/link"):
                    info.external_attr = 0o120777 << 16
                with zipfile.ZipFile(p, "w") as z:
                    z.writestr(info, "test")
                digest = hashlib.sha256(p.read_bytes()).hexdigest()
                with self.assertRaises(u.Failure):
                    u.archive_check(p, "0" * 64, p.stat().st_size)
                if name == "Second Brain.app/file":
                    u.archive_check(p, digest, p.stat().st_size)
                else:
                    with self.assertRaises(u.Failure):
                        u.archive_check(p, digest, p.stat().st_size)

    @unittest.skipUnless(sys.platform == "darwin", "macOS bundle exchange")
    def test_failure_restores_previous_bundle(self):
        with tempfile.TemporaryDirectory() as folder:
            a, b = Path(folder)/"installed.app", Path(folder)/"candidate.app"
            a.mkdir()
            b.mkdir()
            (a/"original").touch()
            (b/"replacement").touch()
            with patch.object(u, "verify", return_value=42), patch.object(
                    u, "launch_and_check", side_effect=u.Failure("startup")):
                with self.assertRaises(u.Failure):
                    u.exchange(a, b, 42)
            self.assertTrue((a/"original").exists())
            self.assertTrue((b/"replacement").exists())

    @unittest.skipUnless(os.environ.get("TEST_BUNDLE_ZIP"), "built archive required")
    def test_real_package(self):
        p = Path(os.environ["TEST_BUNDLE_ZIP"]).resolve()
        u.archive_check(p, hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_size)
        with tempfile.TemporaryDirectory() as folder:
            u.sp.run(["/usr/bin/ditto", "-x", "-k", p, folder], check=True)
            candidate = Path(folder)/u.APP.name
            from brain import __version__, __build__
            self.assertEqual(u.verify(candidate), (u.version(__version__), __build__))

    @unittest.skipUnless(os.environ.get("TEST_BUNDLE_ZIP") and sys.platform == "darwin",
                         "built macOS archive required")
    def test_update_in_isolated_home(self):
        archive = Path(os.environ["TEST_BUNDLE_ZIP"]).resolve()
        payload = archive.read_bytes()
        digest = hashlib.sha256(payload).hexdigest()
        from brain import __version__, __build__
        expected = (u.version(__version__), __build__)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            app = root/"Applications"/"Second Brain.app"
            app.parent.mkdir()
            support = root/"Support"
            (support/"data").mkdir(parents=True)
            database = support/"data/brain.db"
            database.write_bytes(b"unchanged")
            u.sp.run(["/usr/bin/ditto", "-x", "-k", archive, app.parent], check=True)
            info = app/"Contents/Info.plist"
            values = plistlib.loads(info.read_bytes())
            values.update(CFBundleShortVersionString="0.1.0", CFBundleVersion="1")
            info.write_bytes(plistlib.dumps(values))
            u.sp.run(["/usr/bin/codesign", "--force", "--sign", "-", app], check=True)
            old = u.verify(app)
            asset = (__version__, 42, digest, len(payload))

            def download(path, out):
                self.assertEqual(path, "/releases/assets/42")
                out.write(payload)

            with patch.object(u, "APP", app), patch.object(u, "SUPPORT", support), \
                    patch.object(u, "github", side_effect=download), \
                    patch.object(u, "wait_for_exit") as wait, \
                    patch.object(u, "launch_and_check") as launch:
                with database.with_name("brain.db.sync.lock").open("a") as lock:
                    u.fcntl.flock(lock, u.fcntl.LOCK_EX)
                    with self.assertRaisesRegex(u.Failure, "busy"):
                        u.perform(asset, old, 12345)
                self.assertEqual(u.verify(app), old)
                wait.assert_not_called()
                launch.assert_not_called()
                u.perform(asset, old, 12345)
                wait.assert_called_once_with(12345)
                launch.assert_called_once_with(app)
                self.assertEqual(u.verify(app), expected)
                backups = list((support/"recovery").glob("app-*.zip"))
                self.assertEqual(len(backups), 1)
                with zipfile.ZipFile(backups[0]) as backup:
                    original = plistlib.loads(backup.read("Second Brain.app/Contents/Info.plist"))
                    self.assertEqual(original["CFBundleVersion"], "1")
                self.assertEqual(database.read_bytes(), b"unchanged")
