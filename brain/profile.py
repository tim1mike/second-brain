"""Explicit user preferences and outcomes, versioned independently of inferred facts."""
from __future__ import annotations

import argparse
import fcntl
import json
import os
from pathlib import Path
from .config import STATE
import re
import tempfile

from .timeutil import now_iso

LOCAL = STATE / "data" / "profile.json"
KINDS = {"rule":"Правило", "goal":"Цель", "setup":"Настройка", "done":"Уже сделано",
         "works":"Помогло", "failed":"Не сработало", "rejected":"Отклонено", "retired":"Отключено"}


def tokens(value):
    return re.findall(r"[\w]+", value.casefold().replace("ё", "е"))


def matches(query, tags):
    words = tokens(query)
    for tag in tags:
        pattern = tokens(tag)
        if not pattern:
            continue
        if tag.endswith("*") and len(pattern)==1 and len(pattern[0])>=4:
            if any(w.startswith(pattern[0]) for w in words):
                return True
        elif any(words[i:i+len(pattern)] == pattern for i in range(len(words))):
            return True
    return False


def validate(events):
    if not isinstance(events, list):
        raise ValueError("Неверный формат профиля")
    current = {}
    for event in events:
        key = event["key"]
        if not re.fullmatch(r"[a-z][a-z0-9_.-]{1,63}", key) or event["kind"] not in KINDS:
            raise ValueError("Неверный ключ или тип")
        if event["version"] != current.get(key, 0)+1:
            raise ValueError("Конфликт версий " + key)
        for name in ("text","source","date"):
            if not isinstance(event[name],str) or not event[name].strip() or len(event[name])>650:
                raise ValueError("Проверь поле " + name)
        if not isinstance(event["tags"],list) or not all(isinstance(t,str) and tokens(t) for t in event["tags"]):
            raise ValueError("Проверь ключевые слова")
        if not event["tags"] and not key.startswith("general."):
            raise ValueError("Для тематической записи нужны ключевые слова")
        current[key] = event["version"]
    return events


def read(path):
    return validate(json.loads(Path(path).read_text(encoding="utf-8")))


def change(path, key, expected, *, kind=None, text=None, tags=None, source=None, restore=None):
    """Append one revision. An old client cannot overwrite a newer correction."""
    path = Path(path)
    path.parent.mkdir(exist_ok=True, mode=0o700, parents=True)
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        raw = path.read_bytes() if path.exists() else None
        events = validate(json.loads(raw)) if raw is not None else []
        previous = [e for e in events if e["key"] == key]
        if len(previous) != expected:
            raise ValueError(f"Версия изменилась. Текущая версия {len(previous)}")
        old = previous[-1] if previous else {}
        if restore is not None:
            if not 1 <= restore <= len(previous):
                raise ValueError("Нет такой версии")
            old = previous[restore-1]
            text, kind, tags = old["text"], old["kind"], old["tags"]
        event = dict(key=key, version=expected+1, kind=kind or old.get("kind","rule"),
                     text=text, tags=tags if tags is not None else old.get("tags",[]),
                     source=source, date=now_iso())
        validate(events+[event])
        if previous and all(event[k] == previous[-1][k] for k in ("text","kind","tags")):
            return expected
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf8") as f:
            temp = Path(f.name)
            try:
                json.dump(events+[event], f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
                if (path.read_bytes() if path.exists() else None) != raw:
                    raise ValueError("Профиль изменен другим клиентом")
                os.replace(temp,path)
            finally:
                temp.unlink(missing_ok=True)
        return expected+1


def select(cfg, query="", key="", history=False, detailed=False):
    path = cfg.get("profile_file")
    if not path:
        return None
    try:
        events = read(path)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return ["Профиль недоступен. Не используй старые предпочтения без проверки."]
    if not history:
        events = list({e["key"]:e for e in events}.values())
    lines = []
    for e in events:
        if not history and e["kind"] == "retired":
            continue
        if key:
            if key != e["key"]:
                continue
        elif query:
            if not matches(query,e["tags"]):
                continue
        elif e["tags"] and not detailed:
            continue
        line = f'{KINDS[e["kind"]]} · {e["text"]}'
        if detailed:
            line += f' [{e["key"]} v{e["version"]}, {e["date"][:10]}, {e["source"]}]'
        lines.append(line)
    return lines


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("key")
    p.add_argument("--expected", type=int)
    p.add_argument("--source")
    p.add_argument("--kind", choices=KINDS)
    p.add_argument("--text")
    p.add_argument("--tags", nargs="+")
    p.add_argument("--restore", type=int)
    args = vars(p.parse_args())
    if args["expected"] is None:
        print(*select({"profile_file":LOCAL},key=args["key"],history=True,detailed=True),sep="\n")
    else:
        print("Версия", change(LOCAL,**args))
