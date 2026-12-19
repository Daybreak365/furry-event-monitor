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


def reply(text, *, searched=True, references=None, query="국내 퍼리 컨벤션 event schedule"):
    candidate = {"content": {"role": "model", "parts": [{"text": text}]}}
    if searched:
        candidate["groundingMetadata"] = {"webSearchQueries": [query]}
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
        self.direct_kr = self.enterContext(patch("kr_source.collect", return_value=[]))
        self.direct_jp = self.enterContext(patch("kemoket_source.collect", return_value=[]))
        self.enterContext(patch("kr_source.poster", return_value=("", [])))
        self.enterContext(patch("notice_media.discover_images", return_value=[]))
        self.enterContext(patch("monitor.time.sleep"))
        self.discord.return_value.json.side_effect = lambda: {
            "id": "123", "attachments": [{"filename": f[0], "size": len(f[1])}
                for f in self.discord.call_args.kwargs["files"].values()]}
        self.render = self.enterContext(patch("monitor.render_ticket_stub_card", return_value=b"png"))
        self.pages = self.enterContext(patch("official_pages.fetch_pages", return_value={}))
        self.organizer_sources = self.enterContext(patch("post_sources.organizer_sources", return_value=(None, [])))
        self.mirror = self.enterContext(patch("x_mirror.read_post", return_value=None))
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
                 "source_type": "organizer", "country_code": "KR", "event_type": "convention",
                 "source_url": "https://example.org/registration", "price": "20,000원",
                 "booking_url": "javascript:example"}
        sources = [{"web": {"title": "Search result", "uri": "https://example.org/news"}},
                   {"web": {"title": "등록", "uri": event["source_url"]}}]
        self.vertex.side_effect = self.batch(other=reply(result(event), references=sources),
                                             kemoket=reply(result(), references=sources))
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
        self.discord.return_value.json.side_effect = None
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

    def test_same_day_notices_retry_independently_and_keep_query_ids(self):
        os.environ["DISCORD_WEBHOOK_URL"] = "https://example.invalid/hook"
        url = self.item["source_url"]
        notice = {"kind": "merch", "title": "공식 굿즈", "source_url": url,
                  "published_iso": "2026-12-18", "products": [{"name": "키링", "price": "5,000원"}]}
        event = {**self.item, "ticket_start_iso": "", "notices": [
            {**notice, "source_url": url + "&utm_source=test", "title": "같은 공지"},
            {**notice, "source_url": url.replace("705", "706"), "title": "추가 상품"},
            {**notice, "source_url": "https://x.com/unofficial/status/1"},
            {**notice, "source_url": "https://x.com/HowlSoup/status/98", "published_iso": "2027-01-01"},
        ]}
        self.direct_kr.return_value = [notice]
        self.vertex.side_effect = self.batch(howlsoup=reply(result(event))) * 3
        self.discord.side_effect = [self.discord.return_value, requests.HTTPError("failure")]
        with self.assertRaises(SystemExit):
            self.invoke()
        self.assertEqual(self.discord.call_count, 2)
        self.assertEqual(len(monitor.load_state()["kr_furry"]["notice_ids"]), 1)
        self.direct_kr.return_value = []
        self.discord.side_effect = None
        self.invoke()
        self.invoke()
        self.assertEqual(self.discord.call_count, 3)
        self.assertIn("uid=706", self.discord.call_args.kwargs["data"]["payload_json"])
        self.assertEqual(len(monitor.load_state()["kr_furry"]["notice_ids"]), 2)

    def test_map_keeps_one_id_across_direct_and_search_only_runs(self):
        os.environ["DISCORD_WEBHOOK_URL"] = "https://example.invalid/hook"
        url = "https://skypalette.jp/kemoket/list.html"
        note = {"kind": "map", "title": "배치도", "source_url": url}
        self.direct_jp.return_value = [{**note, "published_iso": "2026-12-03",
                                       "image_urls": ["https://skypalette.jp/kemoket/img/map_2027.jpg"]}]
        item = {"event_name": "신춘 케모켓", "event_date_iso": "2027-01-24",
                "source_url": url, "notices": [note]}
        self.vertex.side_effect = self.batch(kemoket=reply(result(item))) * 2
        with patch("notice_media.get_media", return_value=[]):
            self.invoke()
            self.direct_jp.return_value = []
            self.invoke()
        self.discord.assert_called_once()

    def test_archive_demo_only_in_preview_and_never_replaces_real_merch(self):
        os.environ["DISCORD_WEBHOOK_URL"] = "https://example.invalid/hook"
        with self.assertRaises(SystemExit):
            self.invoke("--merch-demo")
        note = {"kind": "merch", "title": "굿즈 공개", "source_url": "https://x.com/HowlSoup/status/1234"}
        self.mirror.return_value = {"url": note["source_url"], "images": [], "published_iso": "2026-12-18"}
        item = {**self.item, "notices": [note, {**note, "source_url": "https://twitter.com/howlsoup/status/1234/photo/1"}]}
        self.vertex.side_effect = self.batch(howlsoup=reply(result(self.item))) + self.batch(howlsoup=reply(result(item)))
        with patch("monitor.materials", return_value=[]), patch("monitor.save_state") as save:
            self.invoke("--send-preview", "--merch-demo")
            self.assertEqual(self.discord.call_count, 2)
            self.assertIn("과거 자료", self.discord.call_args.kwargs["data"]["payload_json"])
            self.discord.reset_mock()
            self.invoke("--send-preview", "--merch-demo")
            self.assertEqual(self.discord.call_count, 2)
            self.assertIn("굿즈 공개", self.discord.call_args_list[0].kwargs["data"]["payload_json"])
            self.assertNotIn("과거 자료", str(self.discord.call_args_list))
            save.assert_not_called()
        self.assertFalse(self.state.exists())

    def test_long_merchandise_list_keeps_source_and_checked_attachments(self):
        url = "https://example.org/" + "a" * 795
        note = {"products": [{"name": "키링" * 20, "price": "5,000원"}] * 40, "summary": "안내" * 240}
        event = {**self.item, "notice": note, "source_url": url}
        count = monitor.send_discord_card("https://example.invalid", {}, event, b"abc",
                                          originals=[("poster", b"jpeg")], verify=True)
        self.assertEqual(count, 1)
        sent, media = [call.kwargs for call in self.discord.call_args_list]
        self.assertEqual(sent["files"], {"files[0]": ("ticket_sample.png", b"abc", "image/png")})
        self.assertEqual(media["files"], {"files[0]": ("official_1.jpeg", b"jpeg", "image/jpeg")})
        self.assertEqual(json.loads(media["data"]["payload_json"])["flags"], 4096)
        content = json.loads(sent["data"]["payload_json"])["content"]
        self.assertLessEqual(len(content), 1950)
        self.assertTrue(content.endswith(url + ">)"))

    def test_multiple_originals_retry_only_the_silent_gallery(self):
        limited = requests.Response()
        limited.status_code = 429
        limited._content = b'{"retry_after": 2}'
        self.discord.side_effect = [self.discord.return_value, limited, self.discord.return_value]
        originals = [("a", b"jpeg"), ("b", b"\x89PNGdata"), ("c", b"RIFFdata")]
        count = monitor.send_discord_card("https://example.invalid", {}, self.item, b"card",
                                          originals=originals, verify=True)
        self.assertEqual(count, 3)
        ticket, gallery, retry = [call.kwargs for call in self.discord.call_args_list]
        self.assertEqual(ticket["files"], {"files[0]": ("ticket_sample.png", b"card", "image/png")})
        self.assertEqual(gallery["files"], {
            "files[0]": ("official_1.jpeg", b"jpeg", "image/jpeg"),
            "files[1]": ("official_2.png", b"\x89PNGdata", "image/png"),
            "files[2]": ("official_3.webp", b"RIFFdata", "image/webp"),
        })
        self.assertEqual(gallery["params"], {"wait": "true"})
        self.assertEqual(json.loads(gallery["data"]["payload_json"])["flags"], 4096)
        self.assertEqual(retry["files"], gallery["files"])
        self.assertEqual(retry["data"], gallery["data"])

    def test_missing_original_confirmation_does_not_resend_the_ticket(self):
        self.discord.return_value.json.side_effect = [
            {"id": "1", "attachments": [{"filename": "ticket_sample.png", "size": 4}]},
            {"id": "2", "attachments": []},
        ]
        count = monitor.send_discord_card("https://example.invalid", {}, self.item, b"card",
                                          originals=[("a", b"jpeg")], verify=True)
        self.assertEqual(count, 0)
        self.assertEqual(self.discord.call_count, 2)

    def test_unconfirmed_ticket_stops_before_originals(self):
        self.discord.return_value.json.side_effect = [{"id": "1", "attachments": []}]
        with self.assertRaises(RuntimeError):
            monitor.send_discord_card("https://example.invalid", {}, self.item, b"card",
                                      originals=[("a", b"jpeg")], verify=True)
        self.discord.assert_called_once()

    def test_new_series_from_lead_to_launch_and_repeat(self):
        os.environ["DISCORD_WEBHOOK_URL"] = "https://example.invalid/hook"
        name = "국내 예시 컨벤션 1회"
        link = "https://example.org/first"
        candidate = {"event_name": name, "source_url": link, "country_code": "KR"}
        event = {**candidate, "event_date_iso":"2027-03-08", "event_type":"convention",
                 "source_type":"organizer", "venue":"부산"}
        sources = [{"web":{"title":"example.org","uri":link}}]
        self.vertex.side_effect = self.batch(other=reply(json.dumps({"events": [], "candidates":[candidate]})))
        self.invoke()
        self.discord.assert_not_called()
        self.assertEqual(monitor.load_state()["domestic_watch"][0]["event_name"], name)
        for _ in range(2):
            self.vertex.side_effect = self.batch(other=reply(result(event), references=sources))
            self.invoke()
        self.discord.assert_called_once()
        self.assertIn("신규 국내 행사 공개", self.discord.call_args.kwargs["data"]["payload_json"])
        body = self.vertex.call_args_list[len(events.TARGETS) + list(events.TARGETS).index("other")].args[0]
        self.assertIn(name, json.loads(body.content)["contents"][0]["parts"][0]["text"])
        self.assertEqual(monitor.load_state()["domestic_watch"][0]["until"], "2027-03-08")

    def test_local_queries_trigger_independent_nationwide_search(self):
        summary = Path(self.tmp) / "summary.md"
        os.environ["GITHUB_STEP_SUMMARY"] = str(summary)
        url = "https://example.org/con"
        event = {"event_name": "예시 행사 1회", "country_code":"KR", "event_type":"convention",
                 "source_type":"organizer", "source_url":url,"event_date_iso":"2027-05-10","venue":"강릉"}
        sources = [{"web":{"title":"행사 첫 공지", "uri":url}}]
        batch = self.batch(other=reply(result(),query="광주 발자국단"))
        batch.insert(list(events.TARGETS).index("other")+1, reply(result(event), references=sources))
        self.vertex.side_effect = batch
        self.invoke("--collect-only")
        self.assertEqual(self.vertex.call_count, len(events.TARGETS)+1)
        self.assertIn("예시 행사 1회", summary.read_text())
        self.assertIn("광주 발자국단 / 국내 퍼리", summary.read_text())
        self.assertFalse(self.state.exists())
        self.discord.assert_not_called()
