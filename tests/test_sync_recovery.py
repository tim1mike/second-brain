import unittest
from unittest.mock import patch, MagicMock

from brain.connectors.notion import NotionAPI, API_BASE
from brain.summarize import relevant_topics


class SyncRecoveryTests(unittest.TestCase):
    def test_topic_budget(self):
        prompt = "Владелец базы — Тим\n" + "- Архив\n" * 2000 + "- Монтаж клипов"
        selected = relevant_topics(prompt, "монтаж клипов")
        self.assertLessEqual(len(selected), 6000)
        self.assertIn("Владелец базы — Тим", selected)
        self.assertIn("- Монтаж клипов", selected)
        self.assertEqual(relevant_topics("short", ""), "short")

    @patch("brain.connectors.notion.time.sleep")
    def test_transient_disconnect(self, sleep):
        api = NotionAPI(API_BASE, "fake")
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"results":[]}'
        with patch.object(api.opener, "open", side_effect=[TimeoutError(), response]) as request:
            self.assertEqual(api.request("POST", "/search"), {"results": []})
            self.assertEqual(request.call_count, 2)
