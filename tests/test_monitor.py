"""Offline checks using the real SDK and simulated HTTP responses."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import httpx
import requests
from google.oauth2.credentials import Credentials

import monitor
import events
import official_pages


def result(*items):
    return json.dumps({"events": list(items)})


def reply(text, *, searched=True, references=None):
    candidate = {"content": {"role": "model", "parts": [{"text": text}]}}
    if searched:
        candidate["groundingMetadata"] = {"webSearchQueries": ["event schedule"]}
        if references:
            candidate["groundingMetadata"]["groundingChunks"] = references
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
        self.pages = self.enterContext(patch("official_pages.fetch_pages", return_value={}))
        clock = self.enterContext(patch("monitor.datetime"))
        clock.now.return_value = datetime(2026, 12, 19, 13, 41, tzinfo=monitor.KST)
        self.item = {"event_name": "하울수프 27", "event_date_iso": "2027-01-16",
                     "ticket_start_iso": "2026-12-25", "ticket_time": "20:00",
                     "source_url": "https://suwonmesse.com/event_document/?mod=document&uid=705"}

    def batch(self, **responses):
        return [responses.get(key, reply(result())) for key in events.TARGETS]


    def invoke(self, *args):
        with patch.object(sys, "argv", ["monitor.py", *args]):
            monitor.main()

    def test_dry_run_uses_vertex_and_search_without_writes(self):
        self.vertex.side_effect = self.batch(howlsoup=reply(result(self.item)))
        self.invoke("--dry-run")
        self.assertEqual(self.vertex.call_count, len(events.TARGETS))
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
        self.vertex.side_effect = self.batch(
            howlsoup=reply(result(self.item, self.item)),
            furraid=httpx.Response(403, json={"error": {"code": 403, "message": "denied"}}),
        ) + self.batch(howlsoup=reply(result(self.item)))
        with self.assertRaises(SystemExit) as exc:
            self.invoke()
        self.assertTrue(exc.exception.code)
        self.assertEqual(len(monitor.load_state()["kr_furry"]["sent_hashes"]), 1)
        self.invoke()
        self.discord.assert_called_once()

    def test_unverified_or_corrupt_results_are_failures(self):
        for response in [reply(result(), searched=False), reply(""), reply("not json"),
                         reply("{}"), reply('{"events":[{}]}')]:
            with self.subTest(response=response):
                self.vertex.side_effect = self.batch(furryjoa=response)
                with self.assertRaises(SystemExit):
                    self.invoke("--dry-run")
        self.discord.assert_not_called()

    def test_failed_webhook_does_not_leak_or_persist(self):
        os.environ["DISCORD_WEBHOOK_URL"] = "https://example.invalid/hidden"
        self.vertex.side_effect = self.batch(howlsoup=reply(result(self.item)))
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

    def test_collection_includes_existing_events_and_does_not_touch_state(self):
        summary = Path(self.tmp) / "summary.md"
        os.environ["GITHUB_STEP_SUMMARY"] = str(summary)
        os.environ["DISCORD_WEBHOOK_URL"] = "https://example.invalid/hook"
        self.state.write_text("should not be read or modified")
        event = {"event_name": "Example | Fest", "event_date_iso": "2027-01-02", "venue": "서울",
                 "source_url": "https://example.org/registration", "price": "20,000원",
                 "booking_url": "javascript:example"}
        sources = [{"web": {"title": "Search result", "uri": "https://example.org/news"}}]
        self.vertex.side_effect = self.batch(other=reply(result(event)), kemoket=reply(result(), references=sources))
        with patch("monitor.load_state") as load, patch("monitor.save_state") as save:
            self.invoke("--collect-only")
        load.assert_not_called()
        save.assert_not_called()
        self.assertEqual(self.state.read_text(), "should not be read or modified")
        self.discord.assert_not_called()
        self.render.assert_not_called()
        self.assertEqual(self.vertex.call_count, len(events.TARGETS))
        for call in self.vertex.call_args_list:
            body = json.loads(call.args[0].content)
            self.assertIn("googleSearch", body["tools"][0])
            prompt = body["contents"][0]["parts"][0]["text"]
            self.assertIn("공지 게시일에 관계없이", prompt)
            self.assertNotIn("has_updates", prompt)
            self.assertNotIn("sent_hashes", prompt)
        report = summary.read_text()
        for value in (r"Example \| Fest", "일정 미확인", "20,000원", "2027-01-02 · 서울",
                      "https://example.org/registration", "수집 0건", "event schedule",
                      "[Search result](<https://example.org/news>)"):
            self.assertIn(value, report)
        self.assertNotIn("javascript:", report)

    def test_collection_keeps_partial_results_on_failed_search(self):
        summary = Path(self.tmp) / "summary.md"
        os.environ["GITHUB_STEP_SUMMARY"] = str(summary)
        self.vertex.side_effect = self.batch(
            howlsoup=reply(result(), searched=False),
            kemoket=reply(result({"event_name": "Kemoket", "event_date_iso": "2027-01-24",
                                  "source_url": "https://skypalette.jp/kemoket/general.html"})))
        with self.assertRaises(SystemExit) as error:
            self.invoke("--collect-only")
        self.assertTrue(error.exception.code)
        report = summary.read_text()
        self.assertIn("조회 실패", report)
        self.assertNotIn("수집 0건", report.split("## 퍼리조아")[0])
        self.assertIn("Kemoket", report)
        self.assertFalse(self.state.exists())
        self.discord.assert_not_called()

    def test_baseline_then_changed_price_and_retry_webhook(self):
        os.environ["DISCORD_WEBHOOK_URL"] = "https://example.invalid/hook"
        base = {**self.item, "price": "20,000원"}
        del base["ticket_start_iso"]
        del base["ticket_time"]
        changed = {**base, "price": "25000원"}
        for item in [base, {**base, "details": "wording"}, changed, changed, changed, base]:
            self.vertex.side_effect = self.batch(howlsoup=reply(result(item)))
            if self.discord.call_count == 0 and item == changed:
                self.discord.side_effect = requests.HTTPError("sensitive URL")
                with self.assertRaises(SystemExit):
                    self.invoke()
                self.discord.side_effect = None
                state = monitor.load_state()["kr_furry"]
                self.assertEqual(state["snapshots"]["howlsoup:27"]["price"], "20,000원")
                self.assertEqual(state["history"], [])
            else:
                self.invoke()
        self.assertEqual(self.discord.call_count, 3)
        self.assertEqual(len(monitor.load_state()["kr_furry"]["history"]), 2)

    def test_official_recovery_and_expiry_apply_to_both_modes(self):
        os.environ["DISCORD_WEBHOOK_URL"] = "https://example.invalid/hook"
        summary = Path(self.tmp) / "summary.md"
        os.environ["GITHUB_STEP_SUMMARY"] = str(summary)
        self.pages.side_effect = lambda key: {official_pages.SOURCES[key][0]:
            "FURRYJOA 2027 · SKYPUNK VOYAGE 2027년 2월 27–28일 고양 국제청소년문화센터"
        } if key == "furryjoa" else {}
        expired = {**self.item, "event_name": "FURST CLASS 2026", "event_date_iso": "2026-11-28",
                   "event_end_date_iso": "2026-11-29"}
        self.vertex.side_effect = self.batch(furst=reply(result(expired))) * 2
        self.invoke("--collect-only")
        report = summary.read_text()
        self.assertIn("퍼리조아 2027", report)
        self.assertNotIn("FURST CLASS 2026", report)
        self.assertFalse(self.state.exists())
        self.invoke()
        self.assertEqual(list(monitor.load_state()["kr_furry"]["snapshots"]), ["furryjoa:2027"])
        self.discord.assert_not_called()

    def test_preview_only_verifies_discord_message_and_attachment(self):
        os.environ["DISCORD_WEBHOOK_URL"] = "https://example.invalid/hook"
        self.discord.return_value.json.return_value = {
            "id": "123", "attachments": [{"filename": "ticket_sample.png", "size": 321}]}
        self.vertex.side_effect = self.batch(howlsoup=reply(result(self.item)))
        with patch("monitor.load_state") as load, patch("monitor.save_state") as save:
            self.invoke("--send-preview")
        load.assert_not_called()
        save.assert_not_called()
        self.discord.assert_called_once()
        sent = self.discord.call_args.kwargs
        self.assertEqual(sent["params"], {"wait": "true"})
        self.assertIn("[테스트]", json.loads(sent["data"]["payload_json"])["content"])
        self.assertFalse(self.state.exists())
        self.discord.return_value.json.return_value = {"id": "123", "attachments": []}
        self.vertex.side_effect = self.batch(howlsoup=reply(result(self.item)))
        with self.assertRaises(SystemExit):
            self.invoke("--send-preview")

    def test_preview_incompatible_with_read_only_options(self):
        for option in ("--collect-only", "--dry-run", "--test-card"):
            with self.assertRaises(SystemExit):
                self.invoke("--send-preview", option)
        self.vertex.assert_not_called()
        self.discord.assert_not_called()
