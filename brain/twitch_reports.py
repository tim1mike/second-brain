"""Twitch stream summary snapshots, one record per Gmail message."""
import argparse
import html
import json
import os
import re
import tempfile
from pathlib import Path
from .config import STATE
from statistics import median
from .timeutil import parse

PATH=STATE/"data"/"twitch-reports.json"


def extract(row):
    s=" ".join(html.unescape(row["summary"]).split())
    s=s.split("ОБЗОР ТРАНСЛЯЦИИ ")[-1]
    title,sep,body=s.partition(" Длительность: ")
    if not sep or not title or not row["id"] or not parse(row["received"]):
        raise ValueError("Некорректный заголовок или дата")
    duration=body.split("Просмотреть")[0]
    hours=re.search(r"(\d+) ч\.",duration)
    minutes=re.search(r"(\d+) мин\.",duration)
    total=(int(hours[1])*60 if hours else 0)+(int(minutes[1]) if minutes else 0)
    if not total:
        raise ValueError("Нет длительности")
    def metric(label,decimal=False):
        match=re.search(r"(\d+(?:[.,]\d+)?) "+label,body)
        if not match:
            raise ValueError("Нет значения перед "+label)
        return float(match[1].replace(",",".")) if decimal else int(match[1])
    followers=re.search(r"Новые фолловеры (\d+)",body)
    if not followers:
        raise ValueError("Нет числа фолловеров")
    return dict(id=row["id"],received=row["received"],title=title,minutes=total,
                unique=metric(r"Макс\. число"),peak=metric("Среднее количество"),
                average=metric("Уникальные участники",True),chatters=metric("Новые подписчики"),
                subscriptions=metric("Новые фолловеры"),followers=int(followers[1]))


def load(path=PATH):
    return json.loads(path.read_text()) if path.exists() else []


def ingest(rows,path=PATH):
    records={r["id"]:r for r in load(path)}
    for row in rows:
        r=extract(row)
        if records.get(r["id"],r)!=r:
            raise ValueError("Конфликт ID отчета")
        records[r["id"]]=r
    with tempfile.NamedTemporaryFile(mode="w",dir=path.parent,delete=False) as tmp:
        json.dump(sorted(records.values(),key=lambda r:r["received"]),tmp,ensure_ascii=False)
    os.replace(tmp.name,path)
    return len(records)


def stats(rows):
    if not rows:
        return {}
    return dict(count=len(rows),minutes=sum(x["minutes"] for x in rows),
                average=round(sum(x["minutes"]*x["average"] for x in rows)/sum(x["minutes"] for x in rows),2),
                peak=max(x["peak"] for x in rows),median_chatters=median(x["chatters"] for x in rows),
                median_unique=median(x["unique"] for x in rows),followers=sum(x["followers"] for x in rows),
                subscriptions=sum(x["subscriptions"] for x in rows))


def report(rows):
    groups=sorted({r["received"][:7] for r in rows})
    return dict(total=stats(rows),months={g:stats([r for r in rows if r["received"].startswith(g)]) for g in groups},
                last=max((r["received"] for r in rows),default=None),streams=rows)


def lines(data):
    if not data["total"]:
        return ["Нет отчетов Twitch"]
    out=["TWITCH · по дате получения отчета UTC · последний "+data["last"][:10]]
    for name,r in [("Всего",data["total"]),*data["months"].items()]:
        out.append(f"{name} · эфиров {r['count']} · {r['minutes']//60} ч {r['minutes']%60} мин · средний онлайн ≈{r['average']:g} · пик {r['peak']} · медиана участников чата {r['median_chatters']:g} · новых фолловеров {r['followers']}")
    return out


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--import-file",type=Path)
    args=parser.parse_args()
    if args.import_file:
        ingest(json.loads(args.import_file.read_text()))
    print("\n".join(lines(report(load()))))
