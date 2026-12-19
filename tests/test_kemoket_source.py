import unittest
from unittest.mock import patch

import requests

import kemoket_source as source


HOME = """
<li>2026/12/11：■新春けもケット結 着ぐるみ参加キャラクターリスト公開</li>
<li>2026/12/07：■新春けもケット結 参加サークルリストを公開</li>
<li>2026/11/16：■新春けもケット結 着ぐるみエリア参加案内を公開</li>
<a href="kgrm2.html">着ぐるみ参加キャラクターリスト</a>
"""
LAYOUT = """
<a data-text="【2027年1月24日】「新春けもケット結」">share</a>
<img src="./img/top/icon.png">
<a href="./img/map_d.jpg"><img src="./img/map_ds.jpg"></a>
<a href="./img/map_d.jpg" onclick="something()"> 配置全体図</a>
下は分断させた会場図です
<a href="./img/map_d1.jpg">配 置 図</a>
参加サークル：670サークル
"""
SUITS = """
新春けもケット 結　着ぐるみ交流エリア参加案内
着ぐるみ参加<br>可能時間 <b>13:00～16:00</b>
着ぐるみ参加費（更衣室利用料込み）：4,500円
入場料、撮影登録は特にありません
着ぐるみ交流エリアは第二展示室2階（F室）にて展開予定
"""


class KemoketTest(unittest.TestCase):
    @patch("kemoket_source._page", side_effect={source.BASE: HOME, source.LIST: LAYOUT,
                                                source.SUITS: SUITS}.get)
    def test_only_full_map_and_verified_publication_dates(self, read):
        layout, guide, characters = source.collect()
        self.assertEqual(read.call_count, 3)
        self.assertEqual(layout["image_urls"], [source.BASE + "img/map_d.jpg"])
        self.assertEqual(layout["published_iso"], "2026-12-07")
        self.assertEqual(layout["side"][0], {"label": "참가 서클", "value": "670팀"})
        self.assertEqual(guide["published_iso"], "2026-11-16")
        for phrase in ("추가 요금 없음", "4,500엔", "13:00–16:00", "2층 F실"):
            self.assertIn(phrase, guide["summary"])
        self.assertEqual(characters["published_iso"], "2026-12-11")
        self.assertEqual(characters["source_url"], source.BASE + "kgrm2.html")

    @patch("notice_media._read")
    def test_skips_other_editions_and_unrelated_links(self, read):
        for wrong in (LAYOUT.replace("2027", "2028"), LAYOUT.replace("結", "12")):
            read.return_value = ("text/html", wrong.encode())
            self.assertEqual(source._page(source.LIST), "")
        for bad in (LAYOUT.replace("./img/", "https://example.org/img/"),
                    LAYOUT.replace("配置全体図", "広告")):
            self.assertIsNone(source._layout(bad, ""))
        self.assertIsNone(source._fursuit(SUITS.replace("結", "12"), ""))

    @patch("notice_media.requests.get")
    def test_comment_is_not_an_announcement_and_failure_is_local(self, get):
        def response(url, **kwargs):
            if url != source.LIST:
                raise requests.Timeout()
            self.assertFalse(kwargs["allow_redirects"])
            res = requests.Response()
            res.status_code = 200
            res.headers["Content-Type"] = "text/html; charset=shift_jis"
            noise = '<!--<a href="./img/map_old.jpg">配置全体図</a>-->'
            res._content = (noise + LAYOUT).encode()
            res._content_consumed = True
            return res
        get.side_effect = response
        layout, = source.collect()
        self.assertEqual(layout["image_urls"], [source.BASE + "img/map_d.jpg"])
        self.assertEqual(layout["published_iso"], "")


class SearchResultsTest(unittest.TestCase):
    def test_placeholder_cannot_be_used_as_booking_page(self):
        info = source.BASE + "general.html"
        event = {"booking_url": info + "?utm_source=google", "source_url": info,
                 "ticket_start": "판매처 확인", "price": "카탈로그 구매", "sale_notice": "2026-12-01"}
        source.check_admission(event, {info: "調整中です しばらくお待ちください"})
        self.assertEqual(event, {"source_url": info, "ticket_start": "일정 미확인"})
        future = {**event, "booking_url": "https://tickets.example.org/spring"}
        source.check_admission(future, {info: "調整中です"})
        self.assertIn("booking_url", future)

    def test_prefer_organizer_character_list_over_guessed_alias(self):
        direct = [{"source_url": source.BASE + "kgrm2.html"}]
        duplicate = {"title":"퍼슈트 참가 캐릭터 목록", "source_url":source.BASE + "kigurumi.html"}
        self.assertTrue(source.same_list(duplicate, direct))
        self.assertFalse(source.same_list({**duplicate,"source_url":source.SUITS}, direct))
