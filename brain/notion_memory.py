"""Границы между архивом Notion и текущей памятью. Исходные записи остаются в поиске."""
from __future__ import annotations

import re

from . import notion_tasks, reliability
from datetime import timedelta, timezone

MONTHS = "январь февраль март апрель май июнь июль август сентябрь октябрь ноябрь декабрь".split()
PLAN = re.compile(r"^главные цели\s*[·:–—-]\s*(" + "|".join(MONTHS) + r")\s+(\d{4})$", re.I)
START = re.compile(r"^#{1,4}\s+Актуальный план\b[^\n]*", re.I | re.M)
HISTORY = re.compile(r"^(?:Ниже первоначальный план для истории\b|#{1,4}\s+(?:История|Архив|Первоначальный план)\b)", re.I | re.M)


def plan_text(row):
    if row["source"] != "notion" or not PLAN.fullmatch(row["title"].strip()):
        return ""
    body = row["body"]
    start = START.search(body)
    if not start:
        return ""
    end = HISTORY.search(body, start.end())
    return body[start.start():end.start() if end else None].strip()


def policy(row):
    if row["source"] != "notion":
        return ""
    # Коннектор отделяет свойства от markdown пустой строкой.
    header = row["body"].split("\n\n", 1)[0].splitlines()
    if "Формат: Короткое видео" in header and any(x.startswith("Канал: ") for x in header):
        return "short"
    if plan_text(row):
        return "plan"
    info = notion_tasks.task(row["body"])
    if info and info["status"] in notion_tasks.OPEN | notion_tasks.CLOSED:
        return "completed" if info["status"] in notion_tasks.CLOSED else "linked"
    if "Статус: Готово" in header and any(x.startswith("Проект: https://") for x in header):
        return "completed"
    return ""


def excludes(rule, kind, text=""):
    if reliability.link_only(kind, text):
        return True
    # Свойства карточки меняются, а старые пересказы продолжают жить в индексе.
    if rule in ("completed", "linked") and kind == "state" and re.match(
            r"^(?:статус|порядок|дедлайн|срок выполнения|приоритет|фокус)\b.{0,60}?(?:[—:]| - )", text, re.I):
        return True
    return rule in ("short", "plan") or (rule in ("completed", "linked") and kind in ("task", "priority"))


def current_plan(conn, now):
    local = now.astimezone(timezone(timedelta(hours=3)))
    tasks = notion_tasks.items(conn, now)
    if tasks:
        return [f"\n## Задачи Notion на {local:%m.%Y}", *tasks]
    for row in conn.execute("""SELECT id,source,title,body FROM records
            WHERE source='notion' AND title LIKE 'Главные цели%' ORDER BY updated_at DESC,id DESC"""):
        match = PLAN.fullmatch(row["title"].strip())
        if not match or (match[1].lower(), int(match[2])) != (MONTHS[local.month-1], local.year):
            continue
        text = plan_text(row)
        if text:
            return [f"\n## {row['title']} (Notion, id {row['id']})", re.sub(r"</?b>", "", text)]
    return []


def strategic_priorities(conn):
    """Только явные P1 из свойств стратегических целей, без догадок о сроках."""
    lines = []
    for row in conn.execute("""SELECT id,title,body FROM records WHERE source='notion'
            AND body LIKE '%P1%' AND body LIKE '%Ценности:%' ORDER BY updated_at DESC,id DESC"""):
        fields = {}
        for line in row["body"].split("\n\n", 1)[0].splitlines():
            key, _, value = line.partition(": ")
            fields[key] = value.strip()
        if (fields.get("Статус") in ("В процессе", "В планах")
                and fields.get("Период") and fields.get("Сфера") and fields.get("Ценности")
                and re.search(r"\bP1\b", fields.get("Приоритет", ""))):
            lines.append(f"- P1 · {row['title']} ({fields['Статус']}, {fields['Период']}, Notion id {row['id']})")
    return lines


def on_change(conn, rid):
    """Пересмотр только однозначных выводов из одной обновленной карточки, в транзакции импорта."""
    from . import facts

    row = conn.execute("SELECT source,title,body FROM records WHERE id=?", (rid,)).fetchone()
    rule = policy(row)
    if not rule:
        return
    for fid, kind, text in conn.execute("""
        SELECT f.id,f.type,f.text FROM facts f JOIN fact_sources s ON s.fact_id=f.id
        WHERE s.record_id=? AND f.author='model' AND f.status='active' AND f.conflict_note IS NULL
          AND NOT EXISTS (SELECT 1 FROM fact_sources other
                          WHERE other.fact_id=f.id AND other.record_id<>s.record_id)
        """, (rid,)).fetchall():
        if excludes(rule, kind, text):
            facts.change_status(conn, fid, "dropped")


def contradictions(active):
    """Пары для проверки. Разные темы и неоднозначные фразы не объединяем."""
    groups = {}
    for f in active:
        if f["type"] not in ("state", "task", "agreement"):
            continue
        text = " ".join(f["text"].lower().replace("ё", "е").split()).strip(" .!")
        key = (f["topic_id"], f["type"])
        match = re.fullmatch(
            r"(.+?) (не )?(опубликован[аыо]?|готов[аыо]?|завершен[аыо]?|сделан[аыо]?|"
            r"закрыт[аыо]?|работает|работают|доступ[е]?н[аыо]?|подключен[аыо]?|отменен[аыо]?)", text)
        if match:
            subject, negation, predicate = match.groups()
            groups.setdefault((*key, subject, predicate), {})[bool(negation)] = f
        if f["due"]:
            groups.setdefault((*key, text, "due"), {})[f["due"]] = f
        field = re.fullmatch(r"(статус|срок|дедлайн|приоритет) (.+?)\s*[:—–]\s*(.+)", text)
        if field:
            name, subject, value = field.groups()
            groups.setdefault((*key, subject, name), {})[value] = f
    return [list(values.values()) for values in groups.values() if len(values) > 1]
