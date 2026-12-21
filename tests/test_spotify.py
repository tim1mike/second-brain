import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from brain import config, connectors, db, sync
from brain.connectors.spotify_api import SpotifyAPI, verify_account


class SpotifyTests(unittest.TestCase):
    def test_export_sync_and_dedup(self):
        with tempfile.TemporaryDirectory() as folder:
            cfg = config.load()
            cfg["db_path"] = str(Path(folder) / "brain.db")
            cfg["inbox"] = folder
            cfg["exclude_projects"] = []
            cfg["sources"]["spotify"] = {"enabled": True, "idle_minutes": 0, "summarize": False}
            root = Path(folder) / "spotify"
            root.mkdir()
            path = root / "account.zip"
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("MyData/Playlist1.json", json.dumps({"playlists": [{
                    "name": "Mix", "items": [{"track": {"trackName": "Test song", "artistName": "Artist",
                                                       "trackUri": "spotify:track:ABC"}}]}]}))
                z.writestr("MyData/YourLibrary.json", json.dumps({"tracks": [
                    {"artist": "Artist", "album": "Album", "track": "Test song", "uri": "spotify:track:ABC"}]}))
            with db.connect(cfg["db_path"]) as conn:
                self.assertEqual(sync.sync(cfg, conn, only="spotify")["spotify"]["new"], 2)
                self.assertEqual(sync.sync(cfg, conn, only="spotify")["spotify"]["new"], 0)
                rows = conn.execute("SELECT title,body FROM records WHERE source='spotify'").fetchall()
                self.assertEqual(len(rows), 2)
                self.assertTrue(all("Test song" in row["body"] for row in rows))
                self.assertTrue(all("https://open.spotify.com/track/ABC" in row["body"] for row in rows))

    def test_api_pages_and_playlist(self):
        responses = {
            "/me/tracks?limit=50": {"items": [{"track": {"name": "Song", "uri": "spotify:track:A"}}],
                                    "next": "https://api.spotify.com/v1/me/tracks?offset=50"},
            "https://api.spotify.com/v1/me/tracks?offset=50": {"items": [{"track": {"name": "Song 2", "uri": "spotify:track:B"}}], "next": None},
            "/me/following?type=artist&limit=50": {"artists": {"items": [], "next": None}},
            "/me/playlists?limit=50": {"items": [{"name": "Mix", "id": "P", "uri": "spotify:playlist:P"}], "next": None},
            "/playlists/P/items?limit=50": {"items": [{"item": {"name": "Song", "uri": "spotify:track:A"}}], "next": None},
        }
        api = SpotifyAPI("test")
        with patch.object(api, "get", side_effect=lambda path: responses.get(path, {"items": [], "next": None})):
            records = [record for batch in api.fetch({}) for record in batch.records]
        self.assertEqual(len(records), 3)
        self.assertIn("Song", records[-1].body)
        self.assertEqual(records[-1].location, "https://open.spotify.com/playlist/P")

    def test_account_guard(self):
        profile = {"display_name": "Example", "account_id": "accountA", "id": "legacy"}
        self.assertEqual(verify_account(profile, expected_name="example"), "accountA")
        with self.assertRaises(RuntimeError):
            verify_account(profile, expected_name="other")
        with self.assertRaises(RuntimeError):
            verify_account(profile, expected_id="accountB")

    def test_registry(self):
        self.assertEqual(connectors.source_names()["spotify"], "Spotify")
