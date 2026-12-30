"""Local analytics, no writes to source databases or calls to paid services."""
import argparse
import json
import re
import unicodedata
from collections import defaultdict, Counter
from contextlib import closing
from pathlib import Path
from .config import STATE, local_rules
from statistics import median
from decimal import Decimal
from . import db, notion_tasks as nt, planning, projects, twitch_reports
from .timeutil import parse

DATA = STATE/"data"/"analytics"
AGES = (24,168,720)


def normal(text):
    return " ".join(unicodedata.normalize("NFKC",text or "").casefold().replace("’","'").split())


def number(text):
    m = re.fullmatch(r"(?:около )?([0-9]+(?:[.,][0-9]+)?)\s*(тыс\.|млн)?",text.strip())
    if m:
        return int(Decimal(m[1].replace(",","."))*{None:1,"тыс.":1000,"млн":1000000}[m[2]])


def youtube(row):
    fields = nt.properties(row["body"])
    length = fields.get("Опубликовано","").split(" · ")[-1]
    seconds = None
    if re.fullmatch(r"\d+(?::\d\d){1,2}",length):
        seconds = 0
        for x in length.split(":"):
            seconds = seconds*60+int(x)
    post = dict(platform="YouTube",id=row["external_id"],record=row["id"],title=row["title"],
                published=row["started_at"] or row["updated_at"],seconds=seconds,
                channel=fields.get("Канал"),approximate=True)
    for piece in fields.get("Статистика","").split(" · "):
        for root,key in (("просмотр","views"),("лайк","likes"),("комментари","comments")):
            if root in piece:
                post[key]=number(piece.split(root)[0])
    return post


def files(folder):
    result = defaultdict(list)
    for path in sorted(folder.glob("*.json")):
        obj=json.loads(path.read_text())
        for key in ("posts","metrics","ledger","decisions","experiments"):
            result[key].extend(obj.get(key,[]))
    return result


def content(rows, extra, warnings):
    pages = {nt.key(r["external_id"]):r for r in rows if r["source"]=="notion"}
    captions = defaultdict(list)
    links = defaultdict(list)
    clips = {}
    edits = defaultdict(list)
    for r in pages.values():
        f=nt.properties(r["body"])
        edit=re.search(r"^Клипы: (.+?)\s*-\s*(\d+) выпуск\s*-\s*монтаж",r["title"],re.I)
        if edit:
            edits[game(edit[1]),int(edit[2])].append(dict(id=r["id"],status=f.get("Статус") or f.get("Status")))
        if f.get("Формат")!="Короткое видео":
            continue
        src = pages.get(nt.relation(f,"Оригинал"))
        origin = nt.properties(src["body"]) if src else {}
        episode = origin.get("Эпизод","")
        clip = dict(id=r["id"],title=r["title"],game=game(src["title"]) if src else None,
                    stream=src["id"] if src else None,episode=int(episode) if episode.isdigit() else None,
                    planned=f.get("Релиз"),status=f.get("Статус"),posts=[])
        clips[r["id"]] = clip
        for platform,pattern in (
            ("YouTube",r"https?://(?:www\.)?(?:youtube\.com/(?:shorts/|watch\?v=)|youtu\.be/)([\w-]{11})(?![\w-])"),
            ("TikTok",r"https?://(?:www\.)?tiktok\.com/@[^/ ]+/video/(\d+)")):
            for pid in set(re.findall(pattern,f.get("Ссылка",""))):
                links[platform,pid].append(clip)
        for cap in set(normal(x) for x in re.findall(r"```(?:txt|text)?\s*\n([^`]+)```",r["body"])):
            if cap:
                captions[cap].append(clip)
    for c in clips.values():
        c["edit_candidates"]=edits.get((c["game"],c["episode"]),[])
    posts={}
    measures = defaultdict(dict)
    def add(key,hours,views,estimated,delta=0):
        if hours not in AGES or not isinstance(views,int) or views<0:
            return
        old=measures[key].get(str(hours))
        if not old or (estimated,abs(delta)) < (old["estimated"],abs(old["offset_minutes"])):
            measures[key][str(hours)]=dict(views=views,estimated=estimated,offset_minutes=delta)
    for item in extra["metrics"]:
        add((item["platform"],item["id"]),item["hours"],item["views"],item.get("estimated",False))
    for post in [youtube(r) for r in rows if r["source"]=="youtube"]+extra["posts"]:
        key=(post["platform"],post["id"])
        for snap in post.get("history",[]):
            if snap.get("recordedAt") and post.get("published"):
                age=(parse(snap["recordedAt"])-parse(post["published"])).total_seconds()/60
                for h in AGES:
                    if abs(age-h*60)<=60:
                        add(key,h,snap.get("views"),False,round(age-h*60,1))
        if key not in posts or post.get("asof","")>posts[key].get("asof",""):
            posts[key]=dict(posts.get(key,{}),**post)
    linked=defaultdict(list)
    for key,post in posts.items():
        post["milestones"]=measures[key]
        candidates=captions.get(normal(post["title"]),[])
        if key in links:
            candidates=links[key]
        if post.get("clip"):
            candidates=[clips[post["clip"]]] if post["clip"] in clips else []
        if len(candidates)>1 and post.get("published") and key not in links:
            candidates=[c for c in candidates if c["planned"] and c["planned"][:10]==str(planning.local(post["published"]).date())]
        if len(candidates)>1:
            warnings.append(f"Неоднозначная карточка {key[0]} {key[1]}")
        if len(candidates)==1:
            linked[candidates[0]["id"],key[0]].append(post)
    for (cid,platform),matches in linked.items():
        exact = [p for p in matches if (platform,p["id"]) in links or p.get("clip")]
        matches = exact or matches
        if len(matches)!=1:
            warnings.append(f"Неоднозначные публикации {platform} для #{cid}")
            continue
        post=matches[0]
        post["link"]="id" if post.get("clip") or (platform,post["id"]) in links else "caption"
        clips[cid]["posts"].append(post)
    return list(clips.values()),list(posts.values())


GAME_ALIASES = local_rules().get("game_aliases", {})


def game(title):
    key = normal(title)
    for name, aliases in GAME_ALIASES.items():
        if any(normal(alias) in key for alias in aliases):
            return name
    return title.strip().replace("’","'")


def aggregate(clips):
    buckets=defaultdict(list)
    for c in clips:
        for p in c["posts"]:
            if p.get("views") is None or not c["game"]:
                continue
            title=p["title"].split("#")[0]
            duration=p.get("seconds")
            for facet,value in (("игра",c["game"]),("выпуск",f"{c['game']} #{c['episode']}"),
                                ("заголовок","вопрос" if "?" in title else "без вопроса"),
                                ("длина",None if not duration else "до 30 с" if duration<=30 else "31–60 с" if duration<=60 else "более 60 с")):
                if value:
                    buckets[p["platform"],facet,value].append(p)
    return [dict(platform=k[0],facet=k[1],group=k[2],n=len(group),
                 views_median=median(p["views"] for p in group),
                 clips=[p["id"] for p in group]) for k,group in sorted(buckets.items())]


def finances(rows,ledger):
    budgets=[]
    for r in rows:
        if r["source"]!="notion":
            continue
        f=nt.properties(r["body"])
        if all(k in f for k in ("Доход","Жизнь и обязательства","Валюта")):
            income,cost=number(f["Доход"]),number(f["Жизнь и обязательства"])
            if None not in (income,cost):
                budgets.append(dict(id=r["id"],title=r["title"],date=f.get("Обновлено") or r["updated_at"],
                                    income=income,cost=cost,balance=income-cost,currency=f["Валюта"],
                                    note=r["body"].partition("\n\n")[2][:1000]))
    clients=defaultdict(lambda:dict(received=0,expected=0,expenses=0,minutes=0,documents=[]))
    unique={}
    for item in ledger:
        if item["id"] in unique and unique[item["id"]]!=item:
            raise ValueError("Конфликт записей финансового журнала")
        unique[item["id"]]=item
    for x in unique.values():
        account=clients[x["client"],x["currency"],x["month"]]
        account["documents"].append(x)
        if x["kind"] in ("received","expected","expenses","minutes"):
            if x["amount"]<0:
                raise ValueError("Отрицательное значение")
            account[x["kind"]]+=x["amount"]
    for (client,currency,month),v in clients.items():
        v.update(client=client,currency=currency,month=month)
        v["received_per_hour"]=round(v["received"]*60/v["minutes"],2) if v["minutes"] and v["received"] else None
    contracts = []
    for r in rows:
        if r["source"]=="notion" and re.search(r"продлени[еяи](?! стрима)|подписк[аиу]|\bУПД\b|\bсч[её]т №",r["title"],re.I):
            task=nt.task(r["body"])
            if task:
                contracts.append(dict(id=r["id"],title=r["title"],task_status=task["status"],
                                      latest_note=r["body"].split("\n\n")[-1][:260] if "\n\n" in r["body"] else ""))
    return dict(budget=max(budgets,key=lambda b:b["date"],default=None),clients=list(clients.values()),contracts=contracts)


def analyse(conn,folder=DATA):
    extra=files(folder)
    warnings=[]
    rows=conn.execute("""SELECT id,external_id,title,body,source,started_at,updated_at FROM records
                         WHERE source IN ('notion','youtube') ORDER BY updated_at DESC,id DESC""").fetchall()
    clips,posts=content(rows,extra,warnings)
    cards=defaultdict(lambda:dict(done=[],opened=[],cancelled=[],other=[]))
    pages=nt.titles(conn)
    for r in rows:
        info=nt.task(r["body"]) if r["source"]=="notion" else None
        if not info:
            continue
        name=pages.get(info["project_id"],("Без проекта",))[0]
        name=projects.identity(name)[1]
        state=info["status"]
        key="done" if state in planning.DONE else "opened" if state in nt.OPEN else "cancelled" if state in nt.CLOSED else "other"
        cards[name][key].append(dict(id=r["id"],title=r["title"],status=state,due=info["due"],priority=info["priority"]))
    for card in cards.values():
        card["opened"].sort(key=lambda r:(r["due"] or "9999",r["priority"] or "zzz"))
    evidence=defaultdict(list)
    for topic,kind,text,rid,stamp in conn.execute("""
            SELECT t.name,f.type,f.text,s.record_id,r.updated_at FROM facts f
            JOIN topics t ON t.id=f.topic_id JOIN fact_sources s ON s.fact_id=f.id
            JOIN records r ON r.id=s.record_id WHERE f.status='active'
            AND r.source IN ('github','codex','claude_code','chatgpt','notion')
            ORDER BY r.updated_at DESC,f.id DESC"""):
        name=projects.identity(topic)[1]
        if name not in cards:
            continue
        label=None
        for tag,pattern in (("отклонено",r"отклон|отказал|не принят"),
                            ("проверка",r"\bтест|проверен|проверка|tests? passed"),
                            ("проблема",r"слом|не работа|не запуска|ошибк|сбой"),
                            ("версия",r"\bv?\d+\.\d+\.\d+\b")):
            if re.search(pattern,text,re.I):
                label=tag
                break
        if label and not any(e["text"]==text for e in evidence[name]):
            evidence[name].append(dict(kind="Из архива · "+label,text=text,
                                       source=f"#{rid}, {stamp[:10]}"))
    for item in extra["decisions"]:
        evidence[item["project"]].insert(0,item)
    stamps={s:dict(last=t,error=bool(e)) for s,t,e in conn.execute("SELECT source,last_success_at,last_error FROM sync_state WHERE source in ('notion','github','youtube')")}
    twitch=twitch_reports.report(twitch_reports.load(folder.parent/"twitch-reports.json"))
    by_title=defaultdict(list)
    for post in posts:
        if post["platform"]=="YouTube" and (post.get("seconds") or 0)>180:
            by_title[normal(post["title"])].append(post)
    for stream in twitch["streams"]:
        options=by_title[normal(stream["title"])]
        if len(options)==1:
            stream["possible_youtube"]=options[0]["record"] if "record" in options[0] else options[0]["id"]
    return dict(twitch=twitch,clips=clips,groups=aggregate(clips),counts=dict(Counter(p["platform"] for p in posts)),
                finance=finances(rows,extra["ledger"]),projects=cards,evidence=evidence,
                experiments=experiment_results(clips,extra["experiments"]),pairs=compare(clips),warnings=warnings,sources=stamps,
                snapshots={k:max((p.get("asof","") for p in posts if p["platform"]==k),default="") for k in set(p["platform"] for p in posts)})


def compare(clips):
    """Same pair of publications, on each platform separately. Never pool views."""
    pairs=[]
    for clip in clips:
        posts={p["platform"]:p for p in clip["posts"] if p.get("views") is not None}
        if len(posts)>1:
            pairs.append(dict(clip=clip["id"],title=clip["title"],game=clip["game"],
                              totals={k:v["views"] for k,v in posts.items()}))
    return pairs


def experiment_results(clips,experiments):
    lookup={(p["platform"],p["id"]):p for c in clips for p in c["posts"]}
    results=[]
    for test in experiments:
        age=str(test["hours"])
        def cohort(ids):
            return [lookup.get((test["platform"],i),{}).get("milestones",{}).get(age,{}).get("views") for i in ids]
        a,b=cohort(test["control"]),cohort(test["variant"])
        row=dict(test,delta_percent=None)
        if set(test["control"]) & set(test["variant"]) or len(set(test["control"]+test["variant"]))!=len(a+b):
            raise ValueError("Повтор публикации в эксперименте")
        if a and b and None not in a+b and median(a)>0:
            row.update(delta_percent=round((median(b)/median(a)-1)*100,1))
        results.append(row)
    return results


def display(x,section,project=None,clip=None):
    out=[]
    if clip is not None:
        c=next((c for c in x["clips"] if c["id"]==clip),None)
        if not c:
            raise ValueError("Карточка клипа не найдена")
        out.append(f"#{clip} · {c['title']} · {c['status']}")
        if c["stream"]:
            out.append(f"Источник #{c['stream']} · {c['game']} · выпуск {c['episode']}")
        for e in c["edit_candidates"]:
            out.append(f"Возможная задача монтажа #{e['id']} · {e['status']}")
        for p in c["posts"]:
            method = "по ID" if p["link"]=="id" else "по совпадению подписи"
            out.append(f"{p['platform']} · {p['published'][:10]} · {p['title'].strip()} · {method}")
            prefix = "≈" if p.get("approximate") else ""
            out.append(f"Просмотры {prefix}{p.get('views','нет данных')} · лайки {p.get('likes','нет данных')}")
            for h,item in p["milestones"].items():
                out.append(f"{h} ч · {item['views']} · "+("оценка" if item["estimated"] else f"смещение {item['offset_minutes']} мин"))
            for field in ("retention_pct","first3_pct","hook","theme"):
                if field in p:
                    out.append(f"{field} · {p[field]}")
        if not c["posts"]:
            out.append("Не найдено подтверждения публикации на площадке.")
        return "\n".join(out)
    if section in ("all","content"):
        pairs=compare(x["clips"])
        out.append(f"КОНТЕНТ   Карточек {len(x['clips'])} · с публикациями {sum(bool(c['posts']) for c in x['clips'])} · на нескольких площадках {len(pairs)}")
        out.append("Медиана накопленных просмотров · разный возраст публикаций, YouTube округлен")
        for r in x["groups"]:
            if r["facet"]=="игра" or section=="content":
                out.append(f"{r['platform']} · {r['group']} · {r['views_median']:g} · роликов {r['n']}")
        out.append("Возраст публикаций · оценки vidIQ отмечены ≈, допуск снимков ±60 мин")
        for h in AGES:
            samples=[(c,p,p["milestones"][str(h)]) for c in x["clips"] for p in c["posts"] if str(h) in p["milestones"]]
            out.append(f"{h//24} дн. · замеров {len(samples)}")
            for c,p,m in samples[:8]:
                out.append(f"  {p['platform']} #{c['id']} · {p['title'].split('#')[0].strip()} · {'≈' if m['estimated'] else ''}{m['views']}")
        if section=="content":
            for r in pairs:
                out.append(f"#{r['clip']} · {r['title']} · "+", ".join(f"{k} {v}" for k,v in r["totals"].items()))
        for test in x["experiments"]:
            out.append(test["name"]+" · "+(f"{test['delta_percent']:+g}% по медиане" if test["delta_percent"] is not None else "недостаточно данных"))
        out.append("Снимки площадок · "+", ".join(f"{k} {v}" for k,v in x["counts"].items()))
        for field,label in (("retention_pct","Удержание"),("first3_pct","Первые 3 с")):
            out.append(label+" · замеров "+str(sum(p.get(field) is not None for c in x["clips"] for p in c["posts"])))
    if section in ("all","twitch"):
        out.extend(twitch_reports.lines(x["twitch"]))
        if section=="twitch":
            for r in reversed(x["twitch"]["streams"]):
                match=f" · возможная запись YouTube #{r['possible_youtube']}" if "possible_youtube" in r else ""
                out.append(f"{r['received'][:10]} · {r['title']} · онлайн {r['average']} · чат {r['chatters']} · +{r['followers']}{match}")
    if section in ("all","finance"):
        out.append("\nФИНАНСЫ")
        b=x["finance"]["budget"]
        if b:
            out.append(f"Оценка #{b['id']} · {b['date'][:10]} · {b['currency']}")
            out.append(f"Доход {b['income']} · расходы и обязательства {b['cost']} · разница {b['balance']:+}")
            if b["note"]:
                out.append(b["note"] if section=="finance" else "Оценка может включать старые значения. Пояснения в finance.")
        else:
            out.append("Оценки бюджета нет")
        if x["finance"]["contracts"]:
            out.append("Связанные задачи · статус задачи не подтверждает оплату или продление")
        for doc in x["finance"]["contracts"][:5]:
            out.append(f"  #{doc['id']} {doc['title']} · задача {doc['task_status']}")
            if doc["latest_note"]:
                out.append("  "+doc["latest_note"])
        if not x["finance"]["clients"]:
            out.append("Нет реестра фактических оплат и часов. Доходность не рассчитана.")
        for v in x["finance"]["clients"]:
            out.append(f"{v['client']} · {v['month']} · {v['currency']} · поступило {v['received']} · ожидается {v['expected']} · расходы {v['expenses']} · поступления в час {v['received_per_hour'] or 'н/д'}")
            for doc in v["documents"]:
                if doc["kind"] not in ("received","expected","expenses","minutes"):
                    out.append(f"  {doc['kind']} · {doc['id']} · {doc.get('date','')} · {doc.get('status','')}")
    if section in ("all","projects"):
        out.append("\nПРОЕКТЫ · статусы карточек Notion за все время")
        names=sorted(x["projects"],key=lambda n:-len(x["projects"][n]["opened"]))
        if project:
            names=[n for n in names if normal(project) in normal(n) or projects.identity(project)[0]==projects.identity(n)[0]]
            if not names:
                raise ValueError("Проект не найден")
        elif section=="all":
            names=names[:5]
        for n in names:
            card=x["projects"][n]
            out.append(f"{n} · готово {len(card['done'])} · открыто {len(card['opened'])} · отменено или архив {len(card['cancelled'])}")
            if section=="projects":
                if card["done"]:
                    recent=card["done"][0]
                    out.append(f"  Последняя измененная закрытая карточка #{recent['id']} · {recent['title']}")
                for item in x["evidence"].get(n,[])[:10]:
                    out.append(f"  {item['kind']} · {item['text']} [{item['source']}]")
                if card["opened"]:
                    out.append("  Следующие открытые задачи")
                for t in card["opened"][:3]:
                    out.append(f"  #{t['id']} {t['title']} · {t['due'] or 'без срока'}")
    out.extend("! "+s for s in x["warnings"])
    out.append("\nСинхронизация UTC · "+" · ".join(f"{k} {v['last'] or '?'}"+(" (ошибка)" if v["error"] else "") for k,v in x["sources"].items()))
    out.extend(f"{k} · снимок {v}" for k,v in x["snapshots"].items() if v)
    return "\n".join(out)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("section",nargs="?",default="all",choices=["all","content","finance","projects","twitch"])
    parser.add_argument("--clip",type=int)
    parser.add_argument("--project")
    parser.add_argument("--json",action="store_true")
    args=parser.parse_args()
    from .config import live_database
    with closing(db.connect_readonly(str(live_database()))) as conn:
        conn.execute("BEGIN")
        result=analyse(conn)
    try:
        print(json.dumps(result,ensure_ascii=False) if args.json else display(result,"projects" if args.project else args.section,args.project,args.clip))
    except ValueError as error:
        parser.error(str(error))


if __name__=="__main__":
    main()
