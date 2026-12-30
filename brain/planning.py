"""On-demand local planner. Read one SQLite snapshot, never modify source tasks."""
import argparse
import calendar
import json
import re
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, time, timedelta
from pathlib import Path
from .config import STATE
from statistics import median

from . import notion_tasks as nt
from .timeutil import parse

TZ = nt.MSK
DAY = timedelta(days=1)
DONE = {"Готово", "Завершено", "Done", "Completed"}
CLOSED = DONE | nt.CLOSED | {"Отменен", "Canceled"}
SOURCES = ("notion", "apple_calendar", "apple_reminders")
ROOT = STATE


def local(value):
    moment = parse(value)
    return moment.astimezone(TZ) if moment else None


def period(start, mode):
    if mode == "month":
        return start.replace(day=1), start.replace(day=calendar.monthrange(start.year, start.month)[1])
    return start, start + DAY * (6 if mode == "week" else 0)


def minutes(value):
    match = re.fullmatch(r"(\d{1,4})\s*(мин|минут|min|ч|h)?", str(value or "").strip())
    if match:
        return int(match[1]) * (60 if match[2] in ("ч", "h") else 1) or None


def interval(text, day):
    lo, hi = (datetime.combine(day, time.fromisoformat(s), TZ) for s in text.split("-"))
    if lo >= hi:
        raise ValueError("Начало окна должно быть раньше конца")
    return lo, hi


def openings(window, occupied):
    cursor, end = window
    result = []
    for a, b in sorted(occupied):
        if a >= end:
            break
        if cursor < a:
            result.append((cursor, a))
        cursor = max(cursor, b)
    if cursor < end:
        result.append((cursor, end))
    return result


def agenda(conn, first, last, now, window, protected):
    events = defaultdict(list)
    seen = set()
    warnings = []
    for rid, title, body in conn.execute("SELECT id,title,body FROM records WHERE source='apple_calendar'"):
        fields = nt.properties(body)
        if fields.get("Статус", "").lower() in {"canceled", "cancelled", "отменено"}:
            continue
        start, end = local(fields.get("Начало")), local(fields.get("Конец"))
        if not start or not end or end <= start:
            warnings.append(f"Событие #{rid} без корректного интервала")
            continue
        whole = body.splitlines()[1:2] == ["Весь день"]
        key = (start, end, whole, title.casefold().replace("’", "'"))
        if key in seen:
            continue
        seen.add(key)
        day = max(first, start.date())
        while day <= last and datetime.combine(day, time.min, TZ) < end:
            midnight = datetime.combine(day, time.min, TZ)
            events[day].append((max(start, midnight), min(end, midnight+DAY), title, whole, rid))
            day += DAY
    days = {}
    day = first
    while day <= last:
        items = sorted(events[day])
        busy = [(a,b) for a,b,_,whole,_ in items if not whole]
        conflicts = [(x[4], y[4]) for i,x in enumerate(items) for y in items[i+1:]
                     if not x[3] and not y[3] and x[1] > y[0]]
        slots = None
        if window:
            a,b = interval(window, day)
            cutoff = now.replace(second=0,microsecond=0)
            if cutoff < now:
                cutoff += timedelta(minutes=1)
            slots = openings((max(a,cutoff),b), busy + [interval(p,day) for p in protected])
        days[day] = (items, conflicts, slots)
        day += DAY
    return days, warnings


def read_tasks(conn, rules):
    pages = {}
    history = defaultdict(list)
    children = defaultdict(set)
    for rid,uid,title,body in conn.execute("SELECT id,external_id,title,body FROM records WHERE source='notion'"):
        uid = nt.key(uid)
        f = nt.properties(body)
        info = nt.task(body)
        state = f.get("Статус") or f.get("Status")
        opts = rules.get(uid, {})
        kind = (f.get("Work type"), f.get("Сложность"))
        pages[uid] = dict(id=rid, title=title, state=state, info=info, fields=f, opts=opts, kind=kind)
        if not info:
            continue
        if state in DONE:
            spent = minutes(opts.get("actual") or f.get("Факт, мин") or f.get("Actual minutes"))
            if spent and kind[0]:
                history[kind].append(spent)
        if info["parent"] and state in nt.OPEN:
            children[info["parent"]].add(uid)
    for uid, page in pages.items():
        info, f, opts = page["info"], page["fields"], page["opts"]
        if not info or page["state"] not in nt.OPEN:
            continue
        project = pages.get(info["project_id"], {})
        parent = pages.get(info["parent"], {})
        if project.get("state") in CLOSED or parent.get("state") in CLOSED:
            yield dict(id=page["id"], title=page["title"], review="закрытый проект или основная задача")
            continue
        deps = {nt.key(k) for k in opts.get("after", [])}
        for field in ("Зависит от", "Blocked by", "Depends on"):
            if f.get(field):
                for part in f[field].split(";"):
                    link = nt.LINK.fullmatch(part.strip())
                    deps.add(nt.key(link[1]) if link else "?")
        blocked = [pages.get(k, {}).get("title", "неизвестная зависимость")
                   for k in sorted(deps) if pages.get(k, {}).get("state") not in DONE]
        if children[uid]:
            blocked.append("есть открытые подзадачи")
        start, end = nt.period(info["due"])
        pri = re.search(r"\bP([1-4])\b", info["priority"])
        sample = history[page["kind"]]
        estimate = minutes(opts.get("minutes") or f.get("Оценка, мин") or f.get("Estimate minutes"))
        learned = not estimate and len(sample) >= 3
        if learned:
            estimate = round(median(sample))
        yield dict(id=page["id"], title=page["title"], source="Notion", project=project.get("title"),
                   state=page["state"], start=start, end=end, priority=int(pri[1]) if pri else None,
                   optional=bool(opts.get("optional")), blocked=blocked, minutes=estimate,
                   sample=len(sample) if learned else 0, energy=opts.get("energy") or f.get("Сложность"),
                   money=bool(opts.get("income")), goal=pages.get(info["goal"],{}).get("title"),
                   context=opts.get("context"), focus=f.get("Фокус"), review="неясная дата" if info["due"] and not end else None)
    for rid,title,body in conn.execute("SELECT id,title,body FROM records WHERE source='apple_reminders'"):
        if body.splitlines()[1:2] != ["Не выполнено"]:
            continue
        f = nt.properties(body)
        due = local(f.get("Срок") or f.get("Напоминание"))
        yield dict(id=rid, title=title, source="Reminders", end=due.date() if due else None,
                   start=None, priority=None, blocked=[], optional=False, minutes=None)


def plan(conn, start, mode, now, rules, window=None, protected=(), energy=None):
    first,last = period(start,mode)
    days,warnings = agenda(conn,first,last,now,window,protected)
    stamps = {s:(local(t),err) for s,t,err in conn.execute("SELECT source,last_success_at,last_error FROM sync_state")}
    for source in SOURCES:
        stamp,error = stamps.get(source,(None,None))
        if error or not stamp or now-stamp > timedelta(hours=2):
            warnings.append(source + " · проверь синхронизацию, сведения могут быть неполными")
    groups = defaultdict(list)
    for t in read_tasks(conn,rules):
        if t.get("review"):
            groups["review"].append(t)
            continue
        due,begin = t["end"],t["start"]
        if begin and begin != due and begin > last:
            group = "future"
        elif due and due > last and (not begin or begin == due):
            group = "future"
        elif t["blocked"]:
            group = "blocked"
        elif due and (due < first or due < now.date()):
            group = "late" if due < now.date() else "before"
        elif t["optional"]:
            group = "optional"
        elif due:
            group = "due" if due <= last else "active"
        else:
            group = "backlog"
        groups[group].append(t)
    def rank(t):
        return (t.get("end") or date.max, t.get("priority") or 5, not t.get("money"),
                bool(energy and t.get("energy") and t["energy"] != energy),
                t.get("state") != "В процессе", t["id"])
    for rows in groups.values():
        rows.sort(key=rank)
    # Explicit time windows only. Never place a task after its due date.
    free = {d:list(day[2] or []) for d,day in days.items()}
    schedule, unfitted = [], []
    for task in groups["due"] + groups["active"]:
        if not window or not task["minutes"]:
            continue
        length = timedelta(minutes=task["minutes"])
        begin = task["start"] if task["start"] != task["end"] else None
        placed = False
        for d,slots in free.items():
            if d > task["end"] or (begin and d < begin):
                continue
            for i,(a,b) in enumerate(slots):
                if a+length <= b:
                    schedule.append((a,a+length,task["id"],task["title"]))
                    slots[i] = (a+length,b)
                    placed = True
                    break
            if placed:
                break
        if not placed:
            unfitted.append(task["id"])
    return dict(first=first,last=last,days=days,groups=groups,warnings=warnings,stamps=stamps,
                schedule=sorted(schedule),unfitted=unfitted)


def line(t):
    tags = [t.get("project"), t.get("state") or t.get("source")]
    if t.get("priority"):
        tags.append("P"+str(t["priority"]))
    if t.get("end"):
        tags.append((str(t["start"])+" → " if t.get("start") and t["start"]!=t["end"] else "")+str(t["end"]))
    if t.get("money"):
        tags.append("доход")
    if t.get("minutes"):
        tags.append(str(t["minutes"])+" мин"+(f" по {t['sample']} похожим" if t.get("sample") else ""))
    tags += [t.get("context"),t.get("energy"),t.get("review"),", ".join(t.get("blocked",[]))]
    if t.get("goal"):
        tags.append("цель "+t["goal"])
    return f"• {t['title']}  [#{t['id']}]  " + " · ".join(filter(None,tags))


def render(p,full=False):
    out = [f"План  {p['first']}"+(f" / {p['last']}" if p['last']!=p['first'] else "")+"  МСК"]
    out += ["! "+s for s in p["warnings"]]
    g = p["groups"]
    load = g["due"]
    known = sum(t["minutes"] or 0 for t in load)
    unknown = sum(not t["minutes"] for t in load)
    out.append(f"К сроку {len(load)} · без оценки времени {unknown}" + (f" · оценено {known} мин" if known else ""))
    focus = (load + [t for t in g["active"] if t["start"] <= p["first"]])[:3]
    if focus:
        out.append("Предлагаемый фокус")
        out.extend(f"{n}. {t['title']} [#{t['id']}]" for n,t in enumerate(focus,1))
    capacity = 0
    for day,(events,conflicts,slots) in p["days"].items():
        if not events and slots is None and len(p["days"])>1:
            continue
        out.append("\n"+day.strftime("%d.%m"))
        for a,b,title,whole,rid in events:
            span = "Весь день" if whole else a.strftime("%H:%M")+"–"+("24:00" if b.date()!=day else b.strftime("%H:%M"))
            out.append(f"{span}  {title} [#{rid}]")
        if conflicts:
            out.append("Пересечения "+", ".join(f"#{a} и #{b}" for a,b in conflicts))
        if not events:
            out.append("В локальном календаре событий нет")
        if slots is not None:
            capacity += sum(int((b-a).total_seconds()//60) for a,b in slots)
            out.append("Окна "+(", ".join(f"{a:%H:%M}–{b:%H:%M}" for a,b in slots) or "отсутствуют"))
    if next(iter(p["days"].values()))[2] is not None:
        out.append(f"В заданных окнах {capacity} мин. События на весь день показаны отдельно.")
        if known > capacity:
            out.append(f"Не хватает как минимум {known-capacity} мин по оценкам.")
    else:
        out.append("Рабочие часы не заданы. Свободное время не рассчитано.")
    if p["schedule"]:
        out.append("Предложенные интервалы для задач с оценкой")
        out.extend(f"{a:%d.%m %H:%M}–{b:%H:%M}  {title} [#{rid}]" for a,b,rid,title in p["schedule"])
    if p["unfitted"]:
        out.append("Нет подходящего окна до срока для " + ", ".join(f"#{rid}" for rid in p["unfitted"]))
    for key,title in [("due","К сроку"),("active","Доступно в этом периоде, срок позже"),("optional","Если останется время"),
                      ("before","До начала периода"),("late","Просрочено · сверить статус"),("blocked","Зависимости"),
                      ("review","Проверка данных"),("backlog","Без срока"),("future","Позже")]:
        rows = g[key]
        if not rows:
            continue
        out.append(f"\n{title} ({len(rows)})")
        if full or key not in ("backlog","future","late","blocked"):
            out.extend(map(line,rows))
        elif key in ("late","blocked"):
            out.extend(map(line,rows[:3]))
            if len(rows)>3:
                out.append(f"Еще {len(rows)-3} · полный список с --full")
    out.append("\nПоследняя синхронизация · МСК")
    for src in SOURCES:
        stamp = p["stamps"].get(src,(None,None))[0]
        out.append(src+"  "+(stamp.strftime("%d.%m %H:%M") if stamp else "нет данных"))
    return "\n".join(out)


def main():
    from . import db
    parser = argparse.ArgumentParser(description="План по локальному снимку Second Brain")
    parser.add_argument("mode",choices=["day","week","month"],nargs="?",default="day")
    parser.add_argument("--date",type=date.fromisoformat)
    parser.add_argument("--window",help="09:00-18:00")
    parser.add_argument("--protect",action="append",default=[],help="перерыв или практика, например 13:00-14:00")
    parser.add_argument("--energy",choices=["Легко","Умеренно","Сложно"])
    parser.add_argument("--full",action="store_true")
    parser.add_argument("--json",action="store_true")
    args = parser.parse_args()
    now = datetime.now(TZ)

    settings = ROOT/"data/planning.json"
    rules = json.loads(settings.read_text()) if settings.is_file() else {}
    if args.protect and not args.window:
        parser.error("Для резерва нужен интервал --window")
    from .config import live_database
    with closing(db.connect_readonly(str(live_database()))) as c:
        c.execute("BEGIN")
        result = plan(c,args.date or now.date(),args.mode,now,rules,args.window,args.protect,args.energy)
    if args.json:
        result["days"] = {str(k):v for k,v in result["days"].items()}
        result["stamps"] = {k:v[0] for k,v in result["stamps"].items() if k in SOURCES}
        print(json.dumps(result,default=str,ensure_ascii=False))
    else:
        print(render(result,args.full))


if __name__ == "__main__":
    main()
