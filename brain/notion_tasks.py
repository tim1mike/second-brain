"""Локальная проекция задач из заголовков, которые формирует NotionConnector."""
from __future__ import annotations

import re
from datetime import date, timedelta, timezone

LINK = re.compile(r"https://www\.notion\.so/([0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12})", re.I)
OPEN = {"В планах", "В процессе", "Не начато", "In progress", "Not started", "To-do"}
CLOSED = {"Готово", "Архив", "Отмена", "Отменено", "Done", "Cancelled", "Archived"}
PREFIX = "notion://"
MSK = timezone(timedelta(hours=3))


def key(value):
    return value.lower().replace("-", "")


def properties(body):
    return dict(line.split(": ", 1) for line in body.split("\n\n", 1)[0].splitlines() if ": " in line)


def relation(fields, *names):
    values = {fields[k] for k in names if fields.get(k)}
    if len(values) == 1:
        match = LINK.fullmatch(values.pop().strip())
        if match:
            return key(match[1])
    return None


def task(body):
    fields = properties(body)
    project = relation(fields, "Проект", "Project")
    status = fields.get("Статус") or fields.get("Status")
    standalone = ("Порядок" in fields and ("Assignee" in fields or "Ответственный" in fields)
                  and ("Due" in fields or "Дедлайн" in fields) and not {"Проект", "Project"}.intersection(fields))
    if not status or not (project or standalone):
        return None
    return dict(project_id=project, status=status,
                goal=relation(fields, "Цель", "Стратегическая цель", "Strategic goal"),
                parent=relation(fields, "Главная задача", "Parent task"),
                due=fields.get("Дедлайн") or fields.get("Due", ""),
                priority=fields.get("Приоритет") or fields.get("Priority", ""))


def titles(conn):
    return {key(row[0]): (row[1], row[2]) for row in conn.execute(
        "SELECT external_id,title,id FROM records WHERE source='notion'")}


def refresh(conn):
    """Пересчитать производные пути внутри транзакции пачки, включая переименования."""
    names = titles(conn)
    changes = []
    for rid, body, old in conn.execute("SELECT id,body,project FROM records WHERE source='notion'"):
        if old and not old.startswith(PREFIX):
            continue
        info = task(body)
        pid = info["project_id"] if info else None
        path = None
        if pid in names:
            title = names[pid][0].replace("/", "∕")
            path = f"{PREFIX}{pid}/{title}"
        if path != old:
            changes.append((path, rid))
    conn.executemany("UPDATE records SET project=? WHERE id=?", changes)
    return len(changes)


def period(value):
    parts = value.split(" — ")
    try:
        start, end = date.fromisoformat(parts[0][:10]), date.fromisoformat(parts[-1][:10])
        return (start, end) if start <= end else (None, None)
    except ValueError:
        return None, None


def items(conn, now=None, paths=None):
    """Без now возвращаются все открытые задачи, с now только текущий месяц."""
    names = titles(conn)
    local = now.astimezone(MSK).date() if now else None
    result = []
    has_tasks = False
    for rid, title, body, path in conn.execute(
            "SELECT id,title,body,project FROM records WHERE source='notion'"):
        if paths is not None and path not in paths:
            continue
        info = task(body)
        if not info:
            continue
        has_tasks = True
        if info["status"] not in OPEN:
            continue
        start, end = period(info["due"])
        if local and (not start or start.replace(day=1) > local or end < local.replace(day=1)):
            continue
        project = names.get(info["project_id"], ("Проект не загружен",))[0]
        if not info["project_id"]:
            project = "Без проекта"
        labels = [info["status"]]
        if local and end < local:
            labels.append("срок прошел")
        priority = re.search(r"\bP[1-4]\b", info["priority"])
        if priority:
            labels.append(priority[0])
        if info["due"]:
            labels.append(info["due"])
        for field, label in (("goal", "цель"), ("parent", "основная задача")):
            if info[field] in names:
                labels.append(f"{label} {names[info[field]][0]}")
        line = f"- {project} · {title} ({', '.join(labels)}, id {rid})"
        result.append((bool(local and end < local), end or date.max, priority[0] if priority else "P5", line))
    if local and has_tasks and not result:
        return ["В загруженных карточках нет открытых задач со сроком в этом месяце."]
    return [r[-1] for r in sorted(result)]
