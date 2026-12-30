"""Реестр коннекторов. Новый источник = новый файл + строка в ALL + секция в config.

Отсюда же берут список источников и их названия CLI, MCP, панель и значок в строке меню."""
from __future__ import annotations

from typing import Dict, List, Set

from .apple import Calendar, Reminders, Notes, Journal
from .base import ApiConnector, Batch, Connector, FileConnector
from .chatgpt_export import ChatGPTExportConnector
from .claude_code import ClaudeCodeConnector
from .codex import CodexConnector
from .dropbox import DropboxConnector
from .github import GitHubConnector
from .gmail import GmailConnector
from .kimi import KimiConnector
from .notion import NotionConnector
from .spotify import SpotifyConnector
from .telegram import TelegramConnector
from .yandex_mail import YandexMailConnector
from .youtube import YouTubeConnector

MIGRATED_SOURCE = "legacy"
MIGRATED_TITLE = "Локальный архив"

ALL = {c.name: c for c in (ClaudeCodeConnector, CodexConnector, ChatGPTExportConnector, GitHubConnector,
                           GmailConnector, YandexMailConnector, KimiConnector, NotionConnector,
                           YouTubeConnector, TelegramConnector, DropboxConnector, SpotifyConnector,
                           Calendar, Reminders, Notes, Journal)}


def enabled(cfg: dict, only: str = None) -> List[Connector]:
    out = []
    for name, cls in ALL.items():
        if only and name != only:
            continue
        settings = cfg["sources"].get(name, {})
        if not settings.get("enabled"):
            continue
        out.append(cls(cfg))
        if cls is GmailConnector:
            primary = (settings.get("address") or "").strip().lower()
            accounts = dict.fromkeys(address.strip().lower()
                                     for address in settings.get("additional_accounts") or [])
            out.extend(GmailConnector(cfg, address) for address in accounts if address and address != primary)
    return out


def registry(include_migrated: bool = False) -> List[dict]:
    """Источники в порядке показа. source — ключ записей, connector — ключ настроек и sync_state."""
    items = [{"source": c.source, "connector": c.name, "title": c.title, "about": c.about,
              "type": "file" if issubclass(c, FileConnector) else "api", "hint": c.empty_hint}
             for c in ALL.values()]
    if include_migrated:
        items.append({"source": MIGRATED_SOURCE, "connector": MIGRATED_SOURCE, "title": MIGRATED_TITLE,
                      "about": "Перенесённые записи и история проектов", "type": "archive", "hint": ""})
    return items


def shown(cfg: dict, with_records: Set[str]) -> List[dict]:
    """Источники для панели: включённые в настройках и те, где уже есть записи. Выключенный пустой — не показываем."""
    return [m for m in registry()
            if cfg["sources"].get(m["connector"], {}).get("enabled") or m["source"] in with_records]


def source_names() -> Dict[str, str]:
    return {c.source: c.title for c in ALL.values()}
