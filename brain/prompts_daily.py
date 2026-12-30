"""Read-only local briefing. No delivery or external calls here."""
import argparse
from contextlib import closing
from datetime import datetime, timedelta
import json
from pathlib import Path

import sqlite3
from . import planning as p, twitch_reports


def brief(plan, now, mode, topics, streams=()):
    risks, details = [], []
    today = now.date()
    groups = plan["groups"]
    if "sync" in topics:
        for warning in plan["warnings"]:
            source=warning.split(" · ")[0]
            name={"apple_calendar":"Calendar","notion":"Notion","apple_reminders":"Reminders"}.get(source)
            risks.append(f"{name} · данные могут быть устаревшими" if name else warning)
    for day,(events,pairs,_) in plan["days"].items():
        if "calendar" not in topics:
            continue
        names={rid:title for a,b,title,whole,rid in events if b>now}
        for x,y in pairs:
            if x in names and y in names:
                risks.append(f"{day:%d.%m} пересекаются {names[x]} и {names[y]}")
        for a,b,title,whole,rid in events:
            if b<=now or whole:
                continue
            details.append(f"{day:%d.%m} {a:%H:%M} · {title}")
    if "tasks" in topics:
        for task in groups["due"]:
            if task["end"]==today or task["priority"] in (1,2):
                risks.append(f"Срок {task['end']:%d.%m} · {task['title']}")
            else:
                details.append(f"{task['end']:%d.%m} · {task['title']}")
        for task in groups["blocked"]:
            if task["end"] and today<=task["end"]<=today+p.DAY:
                risks.append(f"{task['title']} · зависит от {', '.join(task['blocked'])}")
        urgent=[t for t in groups["late"] if t["priority"] in (1,2) and today-t["end"]<=timedelta(days=7)]
        if urgent:
            risks.append(f"Сверить просроченное P1/P2 · {urgent[0]['title']}")
        for t in groups["optional"]:
            details.append("Если останется время · "+t["title"])
    if "streams" in topics and streams:
        last=max(streams,key=lambda s:s["received"])
        if timedelta(0)<=now-p.local(last["received"])<timedelta(days=1):
            details.append(f"Twitch · {last['title']} · средний онлайн {last['average']}, чат {last['chatters']}")
    lines=risks + (details if mode=="daily" else [])
    return list(dict.fromkeys(" ".join(s.split())[:160] for s in lines))[:3]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=["daily","important"])
    parser.add_argument("topics")
    parser.add_argument("folder",type=Path,nargs="?",default=p.ROOT/"data")
    args=parser.parse_args()
    now=datetime.now(p.TZ)
    path=args.folder/"planning.json"
    rules=json.loads(path.read_text()) if path.is_file() else {}
    from .config import live_database
    uri=live_database().resolve().as_uri()+"?mode=ro"
    with closing(sqlite3.connect(uri,uri=True)) as conn:
        conn.execute("BEGIN")
        result=p.plan(conn,now.date(),"day",now,rules)
        tomorrow=p.plan(conn,now.date()+p.DAY,"day",now,rules)
        result["days"].update(tomorrow["days"])
        for key in ("due","optional","blocked"):
            present={r["id"] for r in result["groups"][key]}
            result["groups"][key].extend(r for r in tomorrow["groups"][key] if r["id"] not in present)
    lines=brief(result,now,args.mode,args.topics.split(","),twitch_reports.load(args.folder/"twitch-reports.json"))
    print("\n".join(lines))


if __name__=="__main__":
    main()
