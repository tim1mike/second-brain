import sqlite3
import tempfile
from pathlib import Path
import unittest

from brain import backup, db
from brain.connectors.base import Record


class BackupTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.working = self.root / "brain.db"
        self.conn = db.connect(str(self.working))
        self.addCleanup(self.conn.close)
        db.upsert(self.conn, Record("codex", "one", "Восстановление", "Поисковая запись",
                                    "2026-11-27T00:00:00Z"))
        self.conn.commit()

    def test_backup_and_restore_to_new_files(self):
        snapshot = self.root / "copies" / "snapshot.db"
        recovered = self.root / "isolated" / "brain.db"
        self.assertEqual(backup.copy_database(self.working, snapshot)["records"], 1)
        self.assertEqual(backup.copy_database(snapshot, recovered)["fts5"], "ok")
        with sqlite3.connect(recovered) as conn:
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone(), ("delete",))
            self.assertEqual(conn.execute(
                "SELECT rowid FROM records_fts WHERE records_fts MATCH 'Поисковая'"
            ).fetchone(), (1,))
        snapshot_before = snapshot.read_bytes()
        with self.assertRaises(FileExistsError):
            backup.copy_database(recovered, snapshot)
        self.assertEqual(snapshot.read_bytes(), snapshot_before)

    def test_missing_fts_row_is_not_published(self):
        self.conn.execute("DELETE FROM records_fts WHERE rowid = 1")
        self.conn.commit()
        destination = self.root / "bad-copy.db"
        with self.assertRaisesRegex(ValueError, "FTS5"):
            backup.copy_database(self.working, destination)
        self.assertFalse(destination.exists())
        self.assertEqual(list(self.root.glob(".brain-copy-*")), [])
