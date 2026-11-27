"""Import the local Second Brain v4 archive without activating any connectors."""

from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from . import db
from .connectors import MIGRATED_SOURCE
from .connectors.base import Record
from .redact import redact
from .timeutil import to_iso


CONTEXT = (
    ("projects", "Проект", "title", "id", "created_at",
     {"goal": "Цель", "stage": "Этап", "status": "Статус"}),
    ("decisions", "Решение", "decision", "id", "created_at",
     {"rationale": "Обоснование", "evidence": "Свидетельство", "superseded_by": "Заменено решением №"}),
    ("execution_events", "Журнал", "operation", "id", "created_at",
     {"requested_outcome": "Запрос", "stage": "Этап", "status": "Статус", "result": "Результат",
      "evidence": "Свидетельство", "failure_reason": "Ошибка", "next_action": "Следующий шаг на момент события"}),
    ("next_actions", "Следующий шаг", "action", "project_id", "updated_at",
     {"done_when": "Критерий готовности"}),
)


def records(source, imported):
    rows = source.execute(
        """SELECT s.*, p.slug, i.provider, i.status, i.source_updated_at
           FROM sources s JOIN projects p ON p.id = s.project_id
           LEFT JOIN sync_items i ON i.source_id = s.id
           ORDER BY s.id"""
    )
    seen = set()
    for row in rows:
        if row["id"] in imported:
            continue
        if row["id"] in seen:
            raise ValueError(f"Source {row['id']} has multiple sync bindings")
        seen.add(row["id"])
        details = f"Источник: {row['provider'] or row['kind']}\nЗапись прежней базы: {row['id']}"
        if row["status"]:
            details += f"\nСтатус снимка: {row['status']}"
        yield Record(MIGRATED_SOURCE, f"v4:sources:{row['id']}", row["title"], f"{details}\n\n{row['body']}",
                     to_iso(row["source_updated_at"]) or to_iso(row["indexed_at"]), location=row["location"],
                     project=row["slug"], kind="document"), None

    for table, label, title_key, id_key, time_key, fields in CONTEXT:
        query = "SELECT id, slug, title, goal, stage, status, created_at FROM projects"
        if table != "projects":
            query = f"SELECT t.*, p.slug FROM {table} t JOIN projects p ON p.id = t.project_id"
        for row in source.execute(query):
            title = f"{label}: {row[title_key]}"
            lines = [title, f"Запись прежней базы: {table}/{row[id_key]}"]
            lines.extend(f"{name}: {row[key]}" for key, name in fields.items() if row[key] is not None)
            atom = ""
            if table == "decisions" and row["superseded_by"] is None:
                atom = "[decision] " + " ".join(row["decision"].split())
            if table == "next_actions":
                atom = "[todo] " + " ".join(row["action"].split())
            yield Record(MIGRATED_SOURCE, f"v4:{table}:{row[id_key]}", title, "\n\n".join(lines),
                         to_iso(row[time_key]), project=row["slug"], kind="document"), redact(atom)


def migrate(source_path: Path, target_path: Path) -> dict:
    source_path = source_path.resolve(strict=True)
    target_path = target_path.resolve(strict=True)
    if source_path.samefile(target_path):
        raise ValueError("Source and target must be different SQLite databases")

    counts = {"new": 0, "changed": 0, "same": 0}
    with closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as source:
        source.row_factory = sqlite3.Row
        if source.execute("PRAGMA user_version").fetchone()[0] != 4:
            raise ValueError("A local Second Brain v4 source database is required")
        chatgpt = source.execute(
            """SELECT i.source_id, i.external_id FROM sync_items i JOIN projects p ON p.id = i.project_id
               WHERE i.provider = 'chatgpt' AND i.source_id IS NOT NULL AND p.slug = 'workspace'"""
        ).fetchall()
        expected_ids = {row["external_id"] for row in chatgpt}
        if len(expected_ids) != len(chatgpt):
            raise ValueError("The original ChatGPT snapshots contain duplicate external IDs")
        imported = {row["source_id"] for row in chatgpt}
        with closing(db.connect(str(target_path))) as target, target:
            native_ids = {row[0] for row in target.execute("SELECT external_id FROM records WHERE source = 'chatgpt'")}
            if expected_ids - native_ids:
                raise ValueError("Import the original ChatGPT snapshots before running the archive migration")
            for record, atom in records(source, imported):
                counts[db.upsert(target, record)] += 1
                if atom is not None:
                    changed = target.execute(
                        """UPDATE records SET atoms = ?, summarized_hash = content_hash
                           WHERE source = ? AND external_id = ?
                             AND (atoms IS NOT ? OR summarized_hash IS NOT content_hash)""",
                        (atom or None, record.source, record.external_id, atom or None),
                    ).rowcount
                    if changed:
                        row = target.execute("SELECT id FROM records WHERE source = ? AND external_id = ?",
                                             (record.source, record.external_id)).fetchone()
                        db.reindex(target, row["id"])
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    print(json.dumps(migrate(args.source, args.target)))


if __name__ == "__main__":
    main()
