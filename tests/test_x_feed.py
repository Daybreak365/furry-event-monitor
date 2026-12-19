import json
import os
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

import events
import kr_source
import monitor
import post_sources
import x_feed
import x_mirror

NOW = datetime(2026, 12, 20, 8, 10, tzinfo=monitor.KST)
SALE = "2133940362322559039"
GOODS = "2133487381055472005"
OTHER = "2133887145727373319"


def post(pid, author, text, stamp="2026-12-19"):
    return {"handle": author, "url": f"https://x.com/{author}/status/{pid}",
            "text": text, "published_iso": stamp, "images": [], "id": pid}


class FeedTest(unittest.TestCase):
    @patch("x_mirror._fetch")
    def test_numeric_ids_only_and_author_check(self, get):
        for bad in ("evil/123", "", " " + SALE, SALE + "\n", 123, "9"*35):
            self.assertIsNone(x_mirror.read_id(bad))
        for payload in ("bad", "[]", '{"howlsoup":["../../","123"]}', '{"forged":["' + SALE + '"]}'):
            self.assertEqual(x_feed.read(payload, NOW.date()), ({}, {}))
        get.assert_not_called()
        get.return_value = post(SALE, "stranger", "하울수프 27 예매")
        self.assertEqual(x_feed.read(json.dumps({"howlsoup": [SALE]}), NOW.date()), ({}, {}))

    @patch("x_mirror._fetch")
    def test_original_author_dedup_and_separate_hints(self, get):
        get.side_effect = {SALE: post(SALE, "howlsoup", "하울수프 티켓 판매 시작"),
                           GOODS: post(GOODS, "fan", "@test 하울수프 굿즈 https://example.com/a"),
                           OTHER: post(OTHER, "booth", "부산 신규 퍼리 행사 부스 모집")}.get
        data = {"howlsoup": [SALE], "kr": [SALE, GOODS], "new": [OTHER]}
        verified, hints = x_feed.read(json.dumps(data), NOW.date())
        self.assertEqual(get.call_count, 3)
        self.assertEqual([p["id"] for p in verified["howlsoup"]], [SALE])
        self.assertEqual(hints, {"howlsoup": ["하울수프 굿즈"], "other": ["부산 신규 퍼리 행사 부스 모집"]})

    @patch("x_mirror._fetch")
    def test_kemoket_season_and_date(self, get):
        get.side_effect = {SALE: post(SALE, "kemoket", "新春けもケット結 カタログ"),
                           GOODS: post(GOODS, "kemoket", "けもケット 他のイベント"),
                           OTHER: post(OTHER, "fan", "新春けもケット 配置図", "2025-01-01")}.get
        official, hints = x_feed.read(json.dumps({"kemoket": [SALE, GOODS], "jp": [OTHER]}), NOW.date())
        self.assertEqual([p["id"] for p in official["kemoket"]], [SALE])
        self.assertFalse(hints)

    @patch("x_mirror.read_post")
    def test_no_individual_x_links_for_named_events(self, read):
        person = post(SALE, "fan", "하울수프 티켓")
        organizer = post(GOODS, "howlsoup", "하울수프 티켓")
        read.return_value = organizer
        records = [{"source_url": person["url"]},
                   {"source_url": organizer["url"], "booking_url": person["url"]}]
        self.assertEqual(x_feed.official_records("howlsoup", records), [{"source_url": organizer["url"]}])
        read.assert_called_once_with(organizer["url"])

    def test_sale_reminder_does_not_override_verified_ticket(self):
        ticket = kr_source.howlsoup_tickets()
        row = {**ticket, "source_url": f"https://x.com/HowlSoup/status/{SALE}",
               "sale_notice": "2026-12-19", "ticket_start_iso": "2026-01-05"}
        self.assertEqual(post_sources.apply_ticket([row], ticket, ticket), ticket)

    @patch.dict(os.environ, {"XFLUX_IDS": json.dumps({"howlsoup": [SALE], "new": [GOODS]})})
    @patch("official_pages.fetch_pages", return_value={})
    @patch("post_sources.organizer_sources", return_value=(None, []))
    @patch("monitor.search_json")
    @patch("x_mirror._fetch")
    def test_real_scan_passes_only_verified_posts_as_evidence(self, read, search, *unused):
        search.return_value = ({"events": []}, SimpleNamespace(web_search_queries=["국내 퍼리 컨벤션"]))
        read.side_effect = {SALE: post(SALE, "howlsoup", "하울수프 판매 시작"),
                            GOODS: post(GOODS, "fan", "제1회 퍼리 행사 모집")}.get
        results = list(monitor.scan(None, NOW))
        self.assertEqual(len(results), len(events.TARGETS))
        self.assertFalse(any(r[5] for r in results))
        prompts = dict(zip(events.TARGETS, [c.args[1] for c in search.call_args_list]))
        self.assertIn(SALE, prompts["howlsoup"])
        self.assertIn("제1회 퍼리 행사 모집", prompts["other"])
        self.assertNotIn(GOODS, prompts["other"])
        self.assertNotIn("제1회 퍼리 행사 모집", prompts["kemoket"])

    @patch("x_mirror._fetch")
    def test_probe_shows_counts_without_participant_content(self, get):
        photo = {"images": ["https://pbs.twimg.com/media/photo.png"]}
        get.side_effect = {SALE: post(SALE, "howlsoup", "티켓") | photo,
                           GOODS: post(GOODS, "howlsoup", "굿즈"),
                           OTHER: post(OTHER, "someone", "하울수프 굿즈 개인글")}.get
        with patch("builtins.print") as logged:
            x_feed.verify({"howlsoup": [SALE, GOODS], "kr": [SALE, OTHER]}, NOW.date())
        log = str(logged.call_args_list)
        for expected in ("원문 확인 3/3건", "검색 단서 1건", "티켓 관련 1건", "굿즈 관련 1건", "사진 포함 1건"):
            self.assertIn(expected, log)
        for hidden in ("개인글", SALE, OTHER, "someone", "photo.png"):
            self.assertNotIn(hidden, log)

    @patch("x_mirror._fetch")
    def test_short_query_excludes_chatter(self, get):
        get.return_value = post(SALE, "visitor", "하울수프 빨리 가고 싶다")
        self.assertEqual(x_feed.read(json.dumps({"kr": [SALE]}), NOW.date()), ({}, {}))
