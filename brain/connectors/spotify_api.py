"""Read-only Spotify Web API and local PKCE authorization."""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

from .. import config, secret_store
from ..timeutil import now_iso
from .base import Batch
from .spotify import library_records, playlist_records

API = "https://api.spotify.com/v1"
TOKEN = "https://accounts.spotify.com/api/token"
SERVICE = "brain-spotify"
SCOPES = "user-library-read playlist-read-private playlist-read-collaborative user-follow-read"
CALLBACK = "/spotify/callback"
REDIRECT = "http://127.0.0.1:8766" + CALLBACK


class HTTPFailure(RuntimeError):
    def __init__(self, code, reason=""):
        self.code = code
        detail = f" — {reason}" if reason else ""
        super().__init__(f"Spotify: HTTP {code}{detail}")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request(url, *, token=None, fields=None):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = urllib.parse.urlencode(fields).encode() if fields is not None else None
    if body is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=30) as result:
            data = json.load(result)
    except urllib.error.HTTPError as exc:
        code = exc.code
        body = exc.read(8192).decode("utf-8", "replace").casefold()
        exc.close()
        reason = ""
        if code == 403:
            if "not registered" in body or "allowlist" in body:
                reason = "аккаунт не зарегистрирован в User Management приложения"
            elif "premium" in body:
                reason = "Spotify требует Premium для владельца приложения"
            elif "scope" in body:
                reason = "не хватает разрешений OAuth"
            elif "country" in body or "region" in body:
                reason = "ограничение региона"
            else:
                reason = "доступ отклонён, проверь аккаунт владельца и настройки приложения"
        raise HTTPFailure(code, reason) from None
    if not isinstance(data, dict):
        raise RuntimeError("Spotify: неожиданный ответ API")
    return data


def connected(settings):
    client_id = settings.get("client_id")
    return bool(client_id and secret_store.exists(SERVICE, client_id))


def account_identity(profile):
    account_id = profile.get("account_id") or profile.get("id")
    if not account_id:
        raise RuntimeError("Spotify: API не вернул идентификатор аккаунта")
    return str(account_id)


def verify_account(profile, expected_name=None, expected_id=None):
    account_id = account_identity(profile)
    name = str(profile.get("display_name") or "")
    if expected_id and account_id != expected_id:
        raise RuntimeError("Spotify: авторизован другой аккаунт")
    if expected_name and expected_name.strip().casefold() not in (name.strip().casefold(), account_id.casefold()):
        raise RuntimeError(f"Spotify: авторизован профиль «{name}», ожидается «{expected_name}»")
    return account_id


def authorize(client_id, account=None):
    if not client_id.isalnum():
        raise ValueError("Spotify: неверный Client ID")
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    state = secrets.token_urlsafe(32)
    received = {}

    class Callback(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            url = urllib.parse.urlsplit(self.path)
            params = urllib.parse.parse_qs(url.query)
            if url.path != CALLBACK or params.get("state") != [state]:
                self.send_error(400)
                return
            received.update(params)
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write("Spotify: окно можно закрыть, проверка продолжается.".encode())

    url = "https://accounts.spotify.com/authorize?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": client_id, "scope": SCOPES,
        "redirect_uri": REDIRECT, "state": state,
        "code_challenge_method": "S256", "code_challenge": challenge, "show_dialog": "true",
    })
    with HTTPServer(("127.0.0.1", 8766), Callback) as server:
        print("Подтверди доступ в браузере.", flush=True)
        webbrowser.open(url)
        server.timeout = 1
        until = time.monotonic() + 300
        while not received and time.monotonic() < until:
            server.handle_request()
    if not received.get("code"):
        raise RuntimeError("Spotify: авторизация не завершена")
    data = request(TOKEN, fields={"grant_type": "authorization_code", "code": received["code"][0],
                                  "redirect_uri": REDIRECT, "client_id": client_id, "code_verifier": verifier})
    if not data.get("refresh_token") or not data.get("access_token"):
        raise RuntimeError("Spotify: не получен токен обновления")
    if not set(SCOPES.split()).issubset(set(data.get("scope", "").split())):
        raise RuntimeError("Spotify: разрешены не все запрошенные права чтения")
    api = SpotifyAPI(data["access_token"])
    profile = api.get("/me")
    old = config.load()["sources"]["spotify"]
    expected_id = old.get("account_id") if not account else None
    account_id = verify_account(profile, expected_name=account, expected_id=expected_id)
    api.get("/me/playlists?limit=1")
    secret_store.put(SERVICE, client_id, data["refresh_token"])
    config.save_sources({"spotify": {"enabled": True, "client_id": client_id, "summarize": False,
                                    "account_id": account_id, "account_name": profile.get("display_name") or ""}})
    print(f"Spotify авторизован: {profile.get('display_name') or account_id}.")


class SpotifyAPI:
    def __init__(self, token):
        self.token = token

    @classmethod
    def from_settings(cls, settings):
        client_id = settings["client_id"]
        previous = secret_store.get(SERVICE, client_id)
        result = request(TOKEN, fields={"grant_type": "refresh_token", "client_id": client_id,
                                        "refresh_token": previous})
        if result.get("refresh_token") and result["refresh_token"] != previous:
            secret_store.put(SERVICE, client_id, result["refresh_token"])
        if not result.get("access_token"):
            raise RuntimeError("Spotify: нет access token")
        api = cls(result["access_token"])
        if settings.get("account_id"):
            verify_account(api.get("/me"), expected_id=settings["account_id"])
        return api

    def get(self, path):
        url = API + path if path.startswith("/") else path
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != "https" or parsed.netloc != "api.spotify.com" or not parsed.path.startswith("/v1/"):
            raise RuntimeError("Spotify: неожиданный адрес страницы API")
        return request(url, token=self.token)

    def pages(self, path, wrapper=None):
        seen = set()
        while path:
            if path in seen:
                raise RuntimeError("Spotify: повтор страницы API")
            seen.add(path)
            data = self.get(path)
            if wrapper:
                data = data.get(wrapper) or {}
            items = data.get("items")
            if not isinstance(items, list):
                raise RuntimeError("Spotify: нет items в ответе API")
            yield from items
            path = data.get("next")
            if path is not None and not isinstance(path, str):
                raise RuntimeError("Spotify: неверный курсор API")

    @staticmethod
    def metadata(item, added=None):
        return {
            "name": item.get("name"), "uri": item.get("uri"),
            "artist": ", ".join(a.get("name", "") for a in item.get("artists") or []),
            "album": (item.get("album") or {}).get("name"),
            "showName": (item.get("show") or {}).get("name"), "addedDate": added,
        }

    def fetch(self, state):
        stamp = now_iso()
        for kind in ("tracks", "albums", "shows", "episodes", "audiobooks", "artists"):
            if kind == "artists":
                items = self.pages("/me/following?type=artist&limit=50", "artists")
            else:
                items = self.pages(f"/me/{kind}?limit=50")
            records = []
            for entry in items:
                if not isinstance(entry, dict):
                    continue
                item = entry.get(kind[:-1], entry)
                if isinstance(item, dict):
                    records.append(self.metadata(item, entry.get("added_at")))
            yield Batch(list(library_records({kind: records}, stamp)), json.dumps(state))
        incomplete = 0
        for playlist in self.pages("/me/playlists?limit=50"):
            if not isinstance(playlist, dict):
                continue
            uri = playlist.get("uri") or ""
            pid = playlist.get("id")
            if not isinstance(pid, str) or not pid.isalnum():
                continue
            try:
                items = []
                for entry in self.pages(f"/playlists/{pid}/items?limit=50"):
                    if not isinstance(entry, dict):
                        continue
                    item = entry.get("item") or entry.get("track")
                    items.append({"track": self.metadata(item), "addedDate": entry.get("added_at")}
                                 if isinstance(item, dict) else {})
            except HTTPFailure as exc:
                if exc.code not in (403, 404):
                    raise
                incomplete += 1
                saved = self.metadata(playlist)
                yield Batch(list(library_records({"playlists": [saved]}, stamp)), json.dumps(state))
                continue
            data = {"playlists": [{"name": playlist.get("name"), "uri": uri,
                                    "description": playlist.get("description"), "items": items}]}
            yield Batch(list(playlist_records(data, stamp)), json.dumps(state))
        if incomplete:
            print(f"Spotify: {incomplete} playlists saved with name and link only. The API did not return their tracks.")
