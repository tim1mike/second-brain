"""Проверка памяти Notion. По умолчанию только отчет. Исправления всегда в новой копии."""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
from pathlib import Path

from . import backup, db, facts, notion_memory, notion_tasks, reliability
from .timeutil import now_iso


def review(conn):
    rules = {r["id"]: notion_memory.policy(r) for r in conn.execute(
        "SELECT id,source,title,body FROM records WHERE source='notion'")}
    grouped = {}
    for fid, kind, rid, text in conn.execute("""
        SELECT f.id,f.type,s.record_id,f.text FROM facts f JOIN fact_sources s ON s.fact_id=f.id
        WHERE f.status='active' AND f.author='model' AND f.conflict_note IS NULL ORDER BY f.id
    """):
        rule = rules.get(rid, "")
        grouped.setdefault(fid, []).append(rule if notion_memory.excludes(rule, kind, text) else "")
    # Пропускаем даже один независимый или недоступный источник.
    candidates = {fid: "+".join(sorted(set(tags))) for fid, tags in grouped.items() if all(tags)}
    for fid, kind, text in conn.execute("SELECT id,type,text FROM facts WHERE status='active' AND author='model' AND conflict_note IS NULL AND type IN ('task','agreement')"):
        if reliability.link_only(kind, text):
            candidates[fid] = "reference"
    candidates.update({fid: "duplicate" for fid in reliability.duplicate_events(conn)})
    return candidates


def quarantine(conn):
    """Транзакцией управляет вызывающая сторона. Исходные факты и связи не удаляются."""
    reliability.restore_decisions(conn)
    rows = review(conn)
    now = now_iso()
    for fid in rows:
        facts.change_status(conn, fid, "dropped", now=now)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--copy", type=Path, help="Новый файл для проверки изменений")
    args = parser.parse_args()
    if args.copy:
        backup.copy_database(args.source, args.copy)
        with closing(db.connect(str(args.copy))) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            print("Привязки задач", notion_tasks.refresh(conn))
            rows = quarantine(conn)
            conn.execute("INSERT INTO facts_fts(facts_fts) VALUES('integrity-check')")
            if review(conn) or conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise RuntimeError("Проверка копии не пройдена")
    else:
        with closing(db.connect_readonly(str(args.source))) as conn:
            conn.execute("BEGIN")
            rows = review(conn)
    print("Копия" if args.copy else "Предпросмотр", len(rows), dict(Counter(rows.values())))


if __name__ == "__main__":
    main()
