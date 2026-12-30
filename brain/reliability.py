"""Conservative checks on model output. Raw records are never merged."""
import re
from .config import local_rules

IGNORE = set(local_rules().get("comparison_ignore", []))

LINK = re.compile(r"(?:ссылк[аи](?: на [^:\n]{1,100})?|задачи|tasks|url|link|проект)?\s*[:—-]?\s*"
                  r"https?://\S+(?:[,; ]+https?://\S+)*", re.I)
META = re.compile(r"ответственн|исполнитель|инициатор|под руководством|assignee|owner\b", re.I)


def link_only(kind, text):
    return kind in ("task", "agreement") and bool(LINK.fullmatch(text.strip()))


def comparable(old, new):
    if old["type"] != new["type"]:
        return False
    a, b = (x["text"].casefold().replace("ё", "е") for x in (old, new))
    if bool(META.search(a)) != bool(META.search(b)):
        return False
    def words(text):
        return {w[:4] for w in re.findall(r"[а-яa-z]{3,}", text)
                if w not in IGNORE and w not in {"это", "для", "или", "как", "проект", "работа", "нужно"}}
    if re.search(r"\bцен[аы]\b|\bстоит\b", a) and re.search(r"\bцен[аы]\b|\bстоит\b", b):
        a, b = (re.sub(r"\bстоит\b|\bцен[аы]\b", "цена", t) for t in (a,b))
    x, y = words(a), words(b)
    return a == b or bool(x & y) and len(x & y) * 2 >= max(len(x), len(y))


def duplicate_events(conn):
    """Collapse repeated cancellation claims only within a single project and day."""
    from .notion_tasks import key, task
    groups = {}
    exact = set()
    for fid, text, when, ext, body, title, topic in conn.execute("""
        SELECT f.id,f.text,f.valid_from,r.external_id,r.body,r.title,f.topic_id
        FROM facts f JOIN fact_sources s ON s.fact_id=f.id JOIN records r ON r.id=s.record_id
        WHERE f.status='active' AND f.author='model' AND f.type='decision'
          AND f.conflict_note IS NULL AND r.source='notion'
          AND NOT EXISTS(SELECT 1 FROM fact_sources x WHERE x.fact_id=f.id AND x.record_id<>r.id)
        ORDER BY f.id"""):
        text = text.casefold().replace("ё", "е")
        signature = (key(ext), topic, when, " ".join(text.rstrip(".").split()))
        if signature in exact:
            yield fid
            continue
        exact.add(signature)
        match = re.fullmatch(r"([а-я]+) в (.+?) отменен(?: \d+ [а-я]+ \d{4} года)?\.?", text)
        short = re.fullmatch(r"(?:окончательное )?решение об отмене ([а-я]+) принято \d+ [а-я]+ \d{4} года\.?", text)
        if not (match or short) or re.search(r"\b(?:не|если|возможно|почему|или)\b|\?", text):
            continue
        event = match[1] if match else short[1].removesuffix("а")
        info = task(body)
        project = info["project_id"] if info else key(ext) if event in title.casefold() else None
        if project:
            groups.setdefault((project, when, event), []).append((fid, match, key(ext)))
    for group in groups.values():
        seen = set()
        for fid, match, source in group:
            if match:
                place = match[2]
                if place in seen:
                    yield fid
                seen.add(place)
            elif any(s == source and m for _, m, s in group):
                yield fid


def restore_decisions(conn):
    """A responsibility label does not supersede a personal goal."""
    from . import facts
    from .timeutil import now_iso
    for fid, old, new in conn.execute("""
        SELECT a.id,a.text,b.text FROM facts a JOIN facts b ON b.id=a.replaced_by
        WHERE a.status='replaced' AND a.type='decision' AND b.type='state'
          AND a.author='model' AND b.author='model' AND b.status='active'
          AND a.conflict_note IS NULL AND a.topic_id=b.topic_id""").fetchall():
        if META.search(new) and not META.search(old) and re.search(r"\b(хочет|хочу|цель|планирую)\b", old, re.I):
            conn.execute("""UPDATE facts SET status='active',closed_at=NULL,replaced_by=NULL,updated_at=?
                            WHERE id=?""", (now_iso(), fid))
            facts.reindex_fact(conn, fid)


def preferences(cfg, query=""):
    """Only explicit, local preferences. Never infer them from the archive."""
    import json
    from pathlib import Path
    from .profile import select
    result = select(cfg, query)
    if result is not None:
        return result
    path = cfg.get("preferences_file")
    if not path or not Path(path).is_file():
        return []
    profile = json.loads(Path(path).read_text(encoding="utf-8"))
    tokens = set(re.findall(r"[\w]+", query.casefold()))
    return [item["text"] for item in profile if isinstance(item.get("text"), str)
            and (not item.get("keywords") if not query else tokens.intersection(item.get("keywords", [])))]
