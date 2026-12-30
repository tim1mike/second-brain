"""Check operational language independently from localised UI strings."""
import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from brain import __build__, __version__, cli, config, diagnostics, server, sync
from tests.test_views import fresh_db


class ReleaseLanguageTests(unittest.TestCase):
    def test_version(self):
        output = io.StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit) as exit_code:
            cli.main(["--version"])
        self.assertEqual(exit_code.exception.code, 0)
        with patch.object(config, "PACKAGED", True):
            self.assertEqual(server.installed_version(), f"v{__version__} · Build {__build__}")
            self.assertIn(server.installed_version(), output.getvalue())

    def test_log_and_ui(self):
        cfg, conn = fresh_db()
        self.addCleanup(conn.close)
        cfg["sources"]["apple_calendar"]["enabled"] = True
        lines = []
        with patch("brain.connectors.apple.Calendar.read", side_effect=RuntimeError(
                "Apple Calendar: Проверь доступ в System Settings > Privacy & Security > Calendars.")):
            sync.sync(cfg, conn, only="apple_calendar", log=lines.append)
        log = "\n".join(lines)
        self.assertIn("Calendar access denied", log)
        self.assertNotRegex(log, "[А-Яа-яЁё]")
        self.assertIn("Проверь доступ", conn.execute("SELECT last_error FROM sync_state WHERE source='apple_calendar'").fetchone()[0])

    def test_localised_errors(self):
        self.assertIn("timed out", diagnostics.reason("Таймаут (-1712)"))
        self.assertIn("403", diagnostics.reason("Ошибка 403"))
