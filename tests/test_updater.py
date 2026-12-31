"""Offline checks. No repository access or changes to the installed application."""
import hashlib
import os
from pathlib import Path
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
