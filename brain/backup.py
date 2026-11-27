"""Проверенные однофайловые копии рабочей SQLite-базы."""

from contextlib import closing
import os
from pathlib import Path
import sqlite3
import tempfile


def copy_database(source: Path, destination: Path) -> dict:
    source = source.expanduser().resolve(strict=True)
    destination = destination.expanduser().absolute()
    if not source.is_file():
        raise ValueError("Источник должен быть файлом SQLite")
    if os.path.lexists(destination):
        raise FileExistsError(f"Файл назначения уже существует: {destination}")

    destination.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".brain-copy-", dir=destination.parent)
    os.close(fd)
    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=30)) as original:
            with closing(sqlite3.connect(temporary, timeout=30)) as copy:
                original.backup(copy)
                # Получатель сможет прочитать снимок без соседних файлов -wal и -shm.
                copy.execute("PRAGMA journal_mode = DELETE")
                if copy.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise ValueError("Проверка целостности SQLite не пройдена")
                copy.execute("INSERT INTO records_fts(records_fts) VALUES('integrity-check')")
                for table, other, id_column, other_id in (
                    ("records", "records_fts", "id", "rowid"),
                    ("records_fts", "records", "rowid", "id"),
                ):
                    unmatched = copy.execute(
                        f"SELECT {id_column} FROM {table} EXCEPT SELECT {other_id} FROM {other} LIMIT 1"
                    ).fetchone()
                    if unmatched:
                        raise ValueError("Записи и строки индекса FTS5 не совпадают")
                count = copy.execute("SELECT count(*) FROM records").fetchone()[0]
                copy.commit()
        # Атомарная публикация без перезаписи, даже если назначение появилось после начала копирования.
        os.link(temporary, destination)
    finally:
        for suffix in ("", "-wal", "-shm", "-journal"):
            Path(temporary + suffix).unlink(missing_ok=True)
    return {"database": str(destination), "records": count, "integrity": "ok", "fts5": "ok"}
