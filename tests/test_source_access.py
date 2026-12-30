import copy
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from brain import access, config, connectors


class SourceAccessTests(unittest.TestCase):
    def setUp(self):
        self.cfg = copy.deepcopy(config.DEFAULTS)
        self.args = SimpleNamespace(name="apple_notes", folder=None, inbox=False)

    def test_native_coverage(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "menubar/SourceAccess.swift").read_text()
        self.assertCountEqual(re.findall(r'\.init\("([a-z_]+)",', source), connectors.ALL)
        self.assertIn("NSAppleEventsUsageDescription", (root / "menubar/Info.plist").read_text())
        self.assertEqual((root / "brain/app/dist/app.js").read_text().count("secondbrain://access/"), 2)

    @patch("brain.access.subprocess.run")
    def test_automation(self, run):
        for name in access.AUTOMATION:
            self.args.name = name
            run.return_value = SimpleNamespace(returncode=1, stderr=b"(-1743)")
            self.assertEqual(access.check(self.args, self.cfg), 77)
            run.return_value = SimpleNamespace(returncode=1, stderr=b"(-1712)")
            self.assertEqual(access.check(self.args, self.cfg), 1)
            run.return_value = SimpleNamespace(returncode=0)
            self.cfg["sources"][name]["enabled"] = False
            self.assertEqual(access.check(self.args, self.cfg), 3)
            self.cfg["sources"][name]["enabled"] = True
            self.assertEqual(access.check(self.args, self.cfg), 0)

    @patch("brain.access.config.save_sources")
    def test_only_add_matching_folder(self, save):
        with tempfile.TemporaryDirectory() as folder:
            self.args.folder = folder
            self.assertEqual(access.check(self.args, self.cfg), 64)
            self.args.name = "codex"
            self.assertEqual(access.check(self.args, self.cfg), 1)
            save.assert_not_called()
            (Path(folder) / "rollout-test.jsonl").write_text("{}")
            self.assertEqual(access.check(self.args, self.cfg), 0)
            roots = self.cfg["sources"]["codex"]["roots"]
            save.assert_called_once_with({"codex": {"roots": roots + [folder]}})
