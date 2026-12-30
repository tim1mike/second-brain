"""Transactional memory update for the macOS installation."""
import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import time
from contextlib import closing

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from brain import backup, profile

FILES = json.loads(Path(__file__).with_name("memory_manifest_v3.json").read_text())
MARK = ".memory-update-v3"
TABLE = "memory_update_v3"


def check(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def verify(code, index):
    for name, hashes in FILES.items():
        check(not (code/name).is_symlink() and digest(code/name) == hashes[index], f"Изменен файл {name}")


def swap(a, b):
    # macOS RENAME_SWAP. Neither directory disappears between operations.
    if ctypes.CDLL(None, use_errno=True).renamex_np(os.fsencode(a), os.fsencode(b), 2):
        raise OSError(ctypes.get_errno(), "Не удалось обменять папки")


def migrate(c, token):
    # Only code and preferences change in this release.
    c.execute(f"CREATE TABLE {TABLE}(token TEXT PRIMARY KEY, changes TEXT NOT NULL)")
    c.execute(f"INSERT INTO {TABLE} VALUES (?,?)", (token, "[]"))
    return 0


def undo(c, changes):
    check(not changes, "Неожиданные изменения в журнале")
    c.execute(f"DROP TABLE {TABLE}")


def validate(c):
    check(c.execute("PRAGMA quick_check").fetchone()[0] == "ok", "Ошибка SQLite")
    c.execute("INSERT INTO facts_fts(facts_fts) VALUES('integrity-check')")
    active = "SELECT id FROM facts WHERE status='active'"
    idx = "SELECT rowid FROM facts_fts"
    for a,b in [(active,idx),(idx,active)]:
        check(not c.execute(a+" EXCEPT "+b+" LIMIT 1").fetchone(), "Нарушена связь фактов и индекса")


class SyncBusy(RuntimeError):
    pass


def wait_and_apply(root, timeout=1800):
    deadline = time.monotonic() + timeout
    notified = False
    while True:
        try:
            return update(root)
        except (SyncBusy, sqlite3.OperationalError) as exc:
            if isinstance(exc, sqlite3.OperationalError) and str(exc) != "database is locked":
                raise
            if time.monotonic() >= deadline:
                raise RuntimeError("Установка не завершена. База еще занята.") from exc
            if not notified:
                print("База занята. Жду окончания синхронизации, затем продолжу автоматически.", flush=True)
                notified = True
            time.sleep(5)


def update(root, rollback=False, hook=lambda: None):
    code = root/"brain"
    database = root/"data/brain.db"
    recovery = root/"recovery"
    check(database.is_file() and code.is_dir(), "Установка не найдена")
    check(not any(p.is_symlink() for p in (code, database, recovery, database.parent)), "Неожиданная ссылка")
    check(not any(p.is_symlink() for p in code.rglob("*")), "Ссылка внутри пакета")
    settings = root/"config.json"
    cfg = json.loads(settings.read_text()) if settings.exists() else {}
    check(not os.getenv("BRAIN_DB") and Path(cfg.get("db_path", database)).expanduser().resolve()
          == database.resolve(), "Проверь путь к рабочей базе")
    recovery.mkdir(mode=0o700, exist_ok=True)
    pointer = recovery/("memory-v6-current" if MARK == ".memory-update-v6" else
                        "memory-v5-current" if MARK == ".memory-update-v5" else "memory-v3-current")
    with (recovery/"memory.lock").open("a") as lock, closing(sqlite3.connect(
            database.as_uri()+"?mode=rw", uri=True, timeout=5)) as c:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        c.row_factory = sqlite3.Row
        c.execute("BEGIN IMMEDIATE")
        row = None
        if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (TABLE,)).fetchone():
            row = c.execute(f"SELECT token,changes FROM {TABLE}").fetchone()
            check(row, "Поврежден журнал")
        # A forced exit between swap and COMMIT leaves code one step ahead of SQLite.
        installed = (code/MARK).read_text() if (code/MARK).exists() else None
        expected = row[0] if row else None
        if installed != expected:
            token = installed or expected
            check(pointer.read_text() == token and Path(token).name == token, "Конфликт журнала")
            other = recovery/token/"brain"
            verify(code, int(bool(installed)))
            verify(other, int(bool(expected)))
            swap(code, other)
        verify(code, int(bool(row)))
        if bool(row) != rollback:
            return "Изменения не требуются"
        status = root/"data/status.json"
        if status.exists():
            state = json.loads(status.read_text())
            if state.get("pid") and not state.get("finished_at"):
                try:
                    os.kill(int(state["pid"]), 0)
                except ProcessLookupError:
                    pass
                else:
                    raise SyncBusy("Идет синхронизация")
        if rollback:
            token = row[0]
            check(Path(token).name == token and pointer.read_text() == token, "Конфликт журнала")
            dest = recovery/token
            verify(dest/"brain", 0)
            undo(c, json.loads(row[1]))
            count = len(json.loads(row[1]))
        else:
            verify(ROOT/"brain", 1)
            if "profile.location" in FILES:
                location = (ROOT/"brain/profile.location").read_text().strip()
                check(Path(location).resolve() == profile.LOCAL.resolve() and profile.read(location), "Профиль не найден")
            dest = Path(tempfile.mkdtemp(prefix="memory-", dir=recovery))
            token = dest.name
            backup.copy_database(database, dest/"before.db")
            staged = dest/"brain"
            shutil.copytree(code, staged, ignore=shutil.ignore_patterns("__pycache__"))
            for name in FILES:
                shutil.copy2(ROOT/"brain"/name, staged/name)
            verify(staged, 1)
            (staged/MARK).write_text(token)
            (dest/"pointer").write_text(token)
            (dest/"pointer").replace(pointer)
            count = migrate(c, token)
        validate(c)
        swap(code, dest/"brain")
        try:
            hook()
            c.commit()
        except BaseException:
            if c.in_transaction:
                swap(code, dest/"brain")
            raise
        return f"Изменено строк {count}. Резервная копия {dest}"


if __name__ == "__main__":
    check(sys.argv[1:] in (["apply"], ["rollback"]), "apply или rollback")
    root = Path.home()/"brain"
    print(update(root, rollback=True) if sys.argv[1] == "rollback" else wait_and_apply(root))
