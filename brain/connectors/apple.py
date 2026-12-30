"""Local read-only Apple sources. No iCloud credentials, no attachment uploads."""
import json
import re
import subprocess
import zipfile
from html.parser import HTMLParser
from pathlib import Path

from .base import ApiConnector, Batch, Record
from ..timeutil import now_iso, to_iso


class Apple(ApiConnector):
    default_every_minutes = 60
    setup_help = "Проверь доступ через меню Second Brain → Доступ к источникам."
    empty_hint = setup_help

    def read(self):
        native = self.app == "Calendar"
        command = ([str(Path(__file__).with_name("AppleReader")), self.app] if native else
                   ["/usr/bin/osascript", "-l", "JavaScript", str(Path(__file__).with_suffix(".js")), self.app])
        resources = Path(__file__).resolve().parents[2]
        if native and (resources / ".second-brain-runtime").is_file():
            command = [str(resources.parent / "MacOS/SecondBrain"), "--read-calendar"]
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=180, check=True)
            data = json.loads(result.stdout)
        except subprocess.CalledProcessError as exc:
            code = re.findall(r"\(-?\d+\)", exc.stderr or "")
            if exc.returncode == 77 or "(-1743)" in code:
                reason = self.setup_help
            elif "(-1712)" in code:
                reason = "Приложение не ответило вовремя (-1712)."
            else:
                reason = f"Ошибка чтения {code[-1] if code else exc.returncode}."
            raise RuntimeError(f"{self.title}: {reason}") from None
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"{self.title}: превышено время ожидания (180 с).") from None
        except (ValueError, OSError):
            raise RuntimeError(f"{self.title}: не удалось запустить или прочитать ответ.") from None
        if not isinstance(data, list):
            raise RuntimeError("Неполный ответ приложения")
        for item in data:
            if not item.get("id") or not to_iso(item.get("updated") or item.get("started")):
                raise RuntimeError(f"{self.title}: у записи нет идентификатора или даты")
            lines = [str(item.get("group") or "")]
            if self.app == "Reminders":
                lines.append("Выполнено" if item["done"] else "Не выполнено")
            if self.app == "Calendar" and item.get("allDay"):
                lines.append("Весь день")
            for field, label in (("started", "Начало" if self.app == "Calendar" else "Создано"),
                                 ("end", "Конец"), ("due", "Срок"), ("alert", "Напоминание"),
                                 ("completed", "Завершение"), ("status", "Статус"),
                                 ("recurrence", "Повтор"), ("excluded", "Исключения")):
                if item.get(field):
                    lines.append(f"{label}: {item[field]}")
            lines.append(item.get("body") or "")
            yield Record(self.source, str(item["id"]), item.get("title") or self.title,
                         "\n".join(lines), to_iso(item.get("updated") or item["started"]),
                         started_at=to_iso(item.get("started")), kind="document")

    def fetch(self, cursor):
        records = {}
        for rec in self.read():
            if rec.external_id in records and records[rec.external_id] != rec:
                raise RuntimeError(f"{self.title}: конфликт идентификаторов, импорт остановлен")
            records[rec.external_id] = rec
        yield Batch(list(records.values()), now_iso())

    def check(self):
        return f"Доступно записей: {len(next(self.fetch(None)).records)}"


class Calendar(Apple):
    name = source = "apple_calendar"
    app = "Calendar"
    setup_help = empty_hint = "Проверь доступ через меню Second Brain → Доступ к источникам → Apple Calendar"
    title = "Apple Calendar"
    about = "События календаря, включая повторы"


class Reminders(Apple):
    name = source = "apple_reminders"
    app = "Reminders"
    title = "Apple Reminders"
    about = "Напоминания, даты и отметки выполнения"


class Notes(Apple):
    name = source = "apple_notes"
    app = "Notes"
    title = "Apple Notes"
    about = "Текст личных незаблокированных заметок"


class EntryText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden = 0
        self.lines = []
        self.date = None

    def handle_starttag(self, tag, attrs):
        if tag in ("head", "script", "style"):
            self.hidden += 1
        if tag in ("p", "div", "br", "li", "h1", "h2", "hr"):
            self.lines.append("\n")
        if tag == "time" and not self.date:
            self.date = to_iso(dict(attrs).get("datetime"))

    def handle_endtag(self, tag):
        if tag in ("head", "script", "style"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, text):
        if not self.hidden:
            self.lines.append(text)


class Journal(Apple):
    name = source = "apple_journal"
    title = "Apple Journal"
    about = "Текст записей из локального экспорта Journal"
    setup_help = empty_hint = "Journal > File > Export в ~/Library/Application Support/Second Brain/inbox/Journal или ZIP в эту папку."
    limit = 8 * 1024 * 1024

    def exports(self):
        root = Path(self.cfg["inbox"]).expanduser() / "Journal"
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path.is_symlink() or root.resolve() not in path.resolve().parents:
                continue
            if path.suffix.lower() == ".html" and path.stat().st_size <= self.limit:
                yield path.name, path.read_bytes()
            elif path.suffix.lower() == ".zip":
                with zipfile.ZipFile(path) as z:
                    for info in z.infolist():
                        p = Path(info.filename)
                        if p.suffix.lower() != ".html" or "__MACOSX" in p.parts or p.name.startswith("."):
                            continue
                        if info.file_size > self.limit:
                            raise RuntimeError("Слишком большая запись Journal")
                        yield p.name, z.read(info)

    def read(self):
        found = False
        for name, raw in self.exports():
            if name.casefold() == "index.html":  # Apple export navigation, not a dated entry
                continue
            html = EntryText()
            html.feed(raw.decode("utf-8-sig"))
            html.close()
            text = "\n".join(s.strip() for s in "".join(html.lines).splitlines() if s.strip())
            if not text:
                continue
            match = re.search(r"(\d{4})[-_.](\d\d)[-_.](\d\d)", name)
            date = html.date or (to_iso("-".join(match.groups())) if match else None)
            if not date:
                raise RuntimeError("Не определена дата записи Journal. Проверь формат экспорта.")
            found = True
            yield Record(self.source, name, text.splitlines()[0][:160], text, date, started_at=date, kind="document")
        if not found:
            raise RuntimeError(self.setup_help)
