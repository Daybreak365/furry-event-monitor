"""Offline checks using the real SDK and simulated HTTP responses."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import requests
from google.oauth2.credentials import Credentials

import monitor


def result(*items):
    return json.dumps({"has_updates": bool(items), "updates": list(items)})


def reply(text, *, searched=True):
    candidate = {"content": {"role": "model", "parts": [{"text": text}]}}
    if searched:
        candidate["groundingMetadata"] = {"webSearchQueries": ["event schedule"]}
    return httpx.Response(200, json={"candidates": [candidate]})


class MonitorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.state = Path(self.tmp) / "state.json"
        self.enterContext(patch.object(monitor, "STATE_FILE", self.state))
        self.enterContext(patch.dict(os.environ, {
            "GOOGLE_CLOUD_PROJECT": "test-project",
            "GEMINI_API_KEY": "unused-legacy-key",
        }, clear=True))
        self.adc = self.enterContext(patch("google.auth.default",
            return_value=(Credentials("test-token"), "test-project")))
        self.vertex = self.enterContext(patch("httpx.Client.send"))
        self.discord = self.enterContext(patch("requests.post"))
        self.render = self.enterContext(patch("monitor.render_ticket_stub_card", return_value=b"png"))
        self.item = {"event_name": "Example", "title": "Registration opens"}

    def invoke(self, *args):
        with patch.object(sys, "argv", ["monitor.py", *args]):
            monitor.main()

    def test_dry_run_uses_vertex_and_search_without_writes(self):
        self.vertex.side_effect = [reply(result(self.item)), reply(result())]
        self.invoke("--dry-run")
        self.assertEqual(self.vertex.call_count, 2)
        for call in self.vertex.call_args_list:
            req = call.args[0]
            self.assertEqual(str(req.url), "https://aiplatform.googleapis.com/v1/projects/"
                             "test-project/locations/global/publishers/google/models/"
                             "gemini-3.5-flash-lite:generateContent")
            self.assertEqual(req.headers["authorization"], "Bearer test-token")
            self.assertNotIn("x-goog-api-key", req.headers)
            self.assertIn("googleSearch", json.loads(req.content)["tools"][0])
        self.discord.assert_not_called()
        self.render.assert_not_called()
        self.assertFalse(self.state.exists())

    def test_partial_failure_keeps_success_and_suppresses_duplicates(self):
        os.environ["DISCORD_WEBHOOK_URL"] = "https://example.invalid/hook"
        self.vertex.side_effect = [
            reply(result(self.item, self.item)),
            httpx.Response(403, json={"error": {"code": 403, "message": "denied"}}),
            reply(result(self.item)), reply(result()),
        ]
        with self.assertRaises(SystemExit) as exc:
            self.invoke()
        self.assertTrue(exc.exception.code)
        self.assertEqual(len(monitor.load_state()["kr_furry"]["sent_hashes"]), 1)
        self.invoke()
        self.discord.assert_called_once()

    def test_unverified_or_corrupt_results_are_failures(self):
        for response in [reply(result(), searched=False), reply(""), reply("not json"),
                         reply("{}"), reply('{"has_updates":false,"updates":[{}]}')]:
            with self.subTest(response=response):
                self.vertex.return_value = response
                with self.assertRaises(ValueError), monitor.vertex_client() as client:
                    monitor.check_task(client, monitor.TASKS[0], {})
        self.discord.assert_not_called()

    def test_failed_webhook_does_not_leak_or_persist(self):
        os.environ["DISCORD_WEBHOOK_URL"] = "https://example.invalid/hidden"
        self.vertex.side_effect = [reply(result(self.item)), reply(result())]
        self.discord.side_effect = requests.HTTPError("sensitive URL /hidden")
        with patch("builtins.print") as log, self.assertRaises(SystemExit):
            self.invoke()
        self.assertNotIn("hidden", str(log.call_args_list))
        self.assertFalse(self.state.exists())

    def test_sample_mode_does_not_need_cloud(self):
        os.environ.clear()
        os.environ["DISCORD_WEBHOOK_URL"] = "https://example.invalid/hook"
        with patch("monitor.time.sleep"):
            self.invoke("--test-card")
        self.vertex.assert_not_called()
        self.adc.assert_not_called()
        self.assertEqual(self.discord.call_count, 2)
        self.assertFalse(self.state.exists())

    def test_no_project_never_falls_back_to_api_key(self):
        del os.environ["GOOGLE_CLOUD_PROJECT"]
        with self.assertRaises(SystemExit):
            self.invoke("--dry-run")
        self.vertex.assert_not_called()
