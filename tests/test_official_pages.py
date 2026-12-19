import unittest
from unittest.mock import patch

import requests

import official_pages as pages


JOA = "FURRYJOA 2027 · SKYPUNK VOYAGE 퍼리 팬덤의 창작과 교류의 축제 2027년 2월 27–28일 고양 국제청소년문화센터"
HOWL = ("하울수프 27 개최기간 : 2027-01-16 ~ 2027-01-16 관람시간 : 11:00 ~ 16:00 "
        "개최 장소 : HALL 2 입장료 : 사전ㆍ현장등록: 20,000원 (입장 마감: 15:30)")
KEMO = "名称 新春けもケット結 開催日 2027年1月24（日）12：00～16：00 会場 TRC 東京流通センター"


def parse(key, text):
    return pages.listed_event(key, {pages.SOURCES[key][0]: text})


class ListingTest(unittest.TestCase):
    def test_joa_uses_actual_edition_and_range(self):
        event = parse("furryjoa", JOA.replace("2027", "2028"))
        self.assertEqual(event["event_name"], "퍼리조아 2028")
        self.assertEqual(event["event_date_iso"], "2028-02-27")
        self.assertEqual(event["event_end_date_iso"], "2028-02-28")
        self.assertEqual(event["venue"], "고양 국제청소년문화센터")
        self.assertNotIn("price", event)
        self.assertIsNone(parse("furryjoa", JOA.replace("28일", "25일")))
        self.assertIsNone(parse("furryjoa", JOA.replace("28일", "30일")))

    def test_howl_uses_only_explicit_admission(self):
        event = parse("howlsoup", HOWL)
        self.assertEqual(event["event_name"], "하울수프 27")
        self.assertEqual(event["event_date_iso"], "2027-01-16")
        self.assertEqual(event["venue"], "수원메쎄 HALL 2")
        self.assertEqual(event["event_time"], "11:00-16:00")
        self.assertEqual(event["price"], "20,000원")
        self.assertNotIn("price", parse("howlsoup", HOWL.replace("사전ㆍ현장등록", "패키지")))

    def test_kemoket_uses_correct_edition_and_falls_back_to_overview(self):
        general, overview = pages.SOURCES["kemoket"]
        self.assertEqual(parse("kemoket", KEMO)["event_time"], "12:00-16:00")
        wrong = KEMO.replace("1月", "9月")
        self.assertIsNone(parse("kemoket", wrong))
        text = KEMO.replace("1月24（日）12：00～16：00", " 1月 24日（日）")
        event = pages.listed_event("kemoket", {general: wrong, overview: text})
        self.assertEqual(event["event_date_iso"], "2027-01-24")
        self.assertEqual(event["source_url"], overview)
        self.assertNotIn("event_time", event)

    def test_no_inference_from_unknown_or_missing_pages(self):
        self.assertIsNone(pages.listed_event("furryjoa", {"https://example.org/": JOA}))
        self.assertIsNone(parse("kemoket", "調整中です"))
        self.assertIsNone(parse("furst", "FURST CLASS_Trip X Howl Soup27 " + HOWL))


class FetchTest(unittest.TestCase):
    def setUp(self):
        pages.read_html.cache_clear()
        self.addCleanup(pages.read_html.cache_clear)

    @patch("official_pages.requests.get")
    def test_omits_hidden_text_and_bounds_prompt(self, get):
        response = get.return_value.__enter__.return_value
        response.status_code = 200
        response.headers = {"Content-Type": "text/html; charset=UTF-8"}
        response.iter_content.return_value = [
            f"<head><title>hidden</title></head><script>hidden</script><p>{JOA}</p>".encode(),
            b"x" * 4000,
        ]
        url, = pages.SOURCES["furryjoa"]
        text = pages.fetch_pages("furryjoa")[url]
        self.assertTrue(text.startswith(JOA))
        self.assertLessEqual(len(text), pages.MAX_CHARS)
        self.assertFalse(get.call_args.kwargs["allow_redirects"])
        self.assertIn("timeout", get.call_args.kwargs)

    @patch("official_pages.requests.get")
    def test_failures_do_not_supply_evidence(self, get):
        self.assertEqual(pages.fetch_pages("unknown"), {})
        get.assert_not_called()
        response = get.return_value.__enter__.return_value
        response.headers = {"Content-Type": "text/html"}
        for code, body in [(302, JOA.encode()), (200, b"<script>" + JOA.encode() + b"</script>"),
                           (200, b"x" * (pages.MAX_BYTES + 1))]:
            pages.read_html.cache_clear()
            response.status_code = code
            response.iter_content.return_value = [body]
            self.assertEqual(pages.fetch_pages("furryjoa"), {})
        get.side_effect = requests.Timeout()
        self.assertEqual(pages.fetch_pages("kemoket"), {})
