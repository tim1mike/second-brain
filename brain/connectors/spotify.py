"""Импорт персональной библиотеки Spotify из архива данных аккаунта."""
from __future__ import annotations

import hashlib
import json
import re
import time
import zipfile
from pathlib import Path
from typing import Iterable, List

from ..timeutil import to_iso
from .base import ApiConnector, Batch, FileConnector, Field, Record

EXPORT_FILE = re.compile(r"^(?:playlist\d*|yourlibrary)\.json$", re.I)
URI = re.compile(r"^spotify:(track|album|artist|episode|show|audiobook|playlist):([A-Za-z0-9]+)$")
LABELS = {"track": "Любимые треки", "album": "Альбомы", "artist": "Исполнители",
          "episode": "Эпизоды", "show": "Подкасты", "audiobook": "Аудиокниги", "playlist": "Плейлисты"}


def spotify_url(uri: str):
    match = URI.fullmatch(uri or "")
    return f"https://open.spotify.com/{match[1]}/{match[2]}" if match else None


def identity(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def item_text(item: dict) -> str:
    parts = []
    for key in ("artist", "artistName", "name", "track", "trackName", "episode", "episodeName",
                "album", "albumName", "showName", "localTrackName"):
        value = item.get(key)
        if isinstance(value, str) and value and value not in parts:
            parts.append(value)
    return " — ".join(parts)


def item_uri(item: dict) -> str:
    for key in ("uri", "trackUri", "episodeUri", "albumUri", "artistUri", "showUri", "playlistUri"):
        value = item.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def playlist_records(data: dict, stamp: str) -> Iterable[Record]:
    playlists = data.get("playlists")
    if not isinstance(playlists, list):
        raise ValueError("Spotify: не найден список playlists")
    for playlist in playlists:
        if not isinstance(playlist, dict):
            raise ValueError("Spotify: повреждён элемент playlists")
        name = playlist.get("name") or "Без названия"
        uri = item_uri(playlist)
        lines = ["Плейлист Spotify: " + name]
        if playlist.get("partial"):
            lines.append("Состав: доступная часть плейлиста")
        if playlist.get("description"):
            lines.append("Описание: " + str(playlist["description"]))
        items = playlist.get("items")
        if not isinstance(items, list):
            raise ValueError("Spotify: нет списка композиций плейлиста")
        for entry in items:
            if not isinstance(entry, dict):
                raise ValueError("Spotify: повреждён элемент плейлиста")
            item = entry.get("track") or entry.get("episode") or entry
            if not isinstance(item, dict):
                item = entry
            text = item_text(item) or item_text(entry)
            url = spotify_url(item_uri(item))
            line = " — ".join(filter(None, (text, url, str(entry.get("addedDate") or ""))))
            lines.append(line or "(элемент недоступен в экспорте)")
        body = "\n".join(lines)
        key = uri or name
        yield Record("spotify", "playlist:" + identity(key + "\0" + body), name, body,
                     to_iso(playlist.get("lastModifiedDate")) or stamp,
                     location=spotify_url(uri), kind="document")


def library_records(data: dict, stamp: str) -> Iterable[Record]:
    found = False
    for kind, label in LABELS.items():
        items = data.get(kind + "s")
        if items is None:
            continue
        if not isinstance(items, list):
            raise ValueError("Spotify: повреждён список " + kind)
        found = True
        for item in items:
            if not isinstance(item, dict):
                raise ValueError("Spotify: повреждён элемент библиотеки")
            uri = item_uri(item)
            title = item_text(item) or uri
            if not title:
                continue
            url = spotify_url(uri)
            added = item.get("addedAt") or item.get("added_at") or item.get("addedDate")
            body = "\n".join(filter(None, (f"Spotify · {label}", title, url,
                                          f"Добавлено: {added}" if added else None)))
            yield Record("spotify", "library:" + kind + ":" + identity(uri or title),
                         title, body, to_iso(added) or stamp, location=url, kind="document")
    if not found:
        raise ValueError("Spotify: не найдено ни одного раздела Your Library")


class SpotifyExport(FileConnector):
    name = source = "spotify"
    title = "Spotify"
    about = "личные плейлисты и сохранённая библиотека Spotify из экспорта"
    empty_hint = "Положи архив данных аккаунта Spotify в папку inbox/spotify."
    setup_help = ("Закажи Account data в настройках приватности Spotify. "
                  "Положи ZIP или Playlist*.json и YourLibrary.json в inbox/spotify.")
    one_record_per_file = False
    detect_forms = ("архив", "архива", "архивов")

    def roots(self) -> List[str]:
        return [str(Path(self.cfg["inbox"]).expanduser() / "spotify")]

    def files(self) -> Iterable[Path]:
        root = Path(self.roots()[0])
        if root.is_dir():
            yield from sorted((p for p in root.rglob("*") if p.is_file() and
                               (p.suffix.lower() == ".zip" or EXPORT_FILE.fullmatch(p.name))),
                              key=lambda p: (p.stat().st_mtime, str(p)))

    def parse(self, path: Path) -> List[Record]:
        stamp = to_iso(path.stat().st_mtime)
        if path.suffix.lower() == ".zip":
            with zipfile.ZipFile(path) as archive:
                documents = [(Path(name).name, json.loads(archive.read(name).decode("utf-8-sig")))
                             for name in archive.namelist() if EXPORT_FILE.fullmatch(Path(name).name)]
        else:
            documents = [(path.name, json.loads(path.read_text(encoding="utf-8-sig")))]
        if not documents:
            raise ValueError("Spotify: в архиве нет Playlist*.json или YourLibrary.json")
        records = []
        for name, data in documents:
            if not isinstance(data, dict):
                raise ValueError("Spotify: ожидался объект JSON")
            parser = library_records if name.lower() == "yourlibrary.json" else playlist_records
            records.extend(parser(data, stamp))
        return records


class SpotifyConnector(ApiConnector):
    name = source = "spotify"
    title = "Spotify"
    about = "личные плейлисты и сохранённая библиотека Spotify"
    empty_hint = "Подключи Spotify через brain spotify-auth или положи архив данных аккаунта в inbox/spotify."
    setup_help = ("Для автоматического чтения: Spotify Developer Dashboard, затем brain spotify-auth CLIENT_ID. "
                  "Если API недоступен, архив Account data импортируется из inbox/spotify.")
    setup_fields = (Field("client_id", "Spotify Client ID"),)

    def detect(self):
        from .spotify_api import connected
        if connected(self.settings):
            return "Spotify авторизован"
        return SpotifyExport(self.cfg).detect()

    def check(self):
        from .spotify_api import SpotifyAPI, connected
        if connected(self.settings):
            with_token = SpotifyAPI.from_settings(self.settings)
            with_token.get("/me/playlists?limit=1")
            return "Библиотека Spotify доступна"
        return SpotifyExport(self.cfg).check()

    def fetch(self, cursor):
        from .spotify_api import SpotifyAPI, connected
        export = SpotifyExport(self.cfg)
        state = json.loads(cursor) if cursor else {}
        files = state.setdefault("files", {})
        for path in export.files():
            st = path.stat()
            if time.time() - st.st_mtime < export.idle_seconds:
                continue
            key = str(path)
            signature = [st.st_mtime_ns, st.st_size]
            if files.get(key) == signature:
                continue
            records = export.parse(path)
            files[key] = signature
            yield Batch(records, json.dumps(state, ensure_ascii=False))
        if not connected(self.settings):
            if self.settings.get("client_id"):
                raise RuntimeError("Spotify: выполни brain spotify-auth CLIENT_ID для фонового доступа")
            return
        api = SpotifyAPI.from_settings(self.settings)
        yield from api.fetch(state)
