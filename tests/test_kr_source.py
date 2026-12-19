import unittest
from unittest.mock import patch

import kr_source
import official_pages

HOWL_IMAGE = "https://d70o0vfgysr3u.cloudfront.net/wp-content/uploads/kboard_thumbnails/3/202610/6ad04d279d45d7395421.jpg"
JOA_IMAGE = "https://www.funzinnu.com/cdn/furryjoaMedia/ss27/main_A4_WEB.jpg"
HOWL = f"""<img alt="행사" src="{HOWL_IMAGE}"><h2>하울수프 27</h2>
    개최기간 : 2027-01-16 ~ 2027-01-16 관람시간 : 11:00 ~ 16:00
    개최 장소 : HALL 2 입장료 : 사전ㆍ현장등록: 20,000원 (입장 마감: 15:30)"""
JOA = f"""FURRYJOA 2027 · SKYPUNK VOYAGE 2027년 2월 27–28일 고양 국제청소년문화센터
    <h3>2027 테마 : 스카이펑크 보야지</h3> 제6회 퍼리조아의 테마는 스카이펑크 보야지 입니다.
    테마 의상은 필수가 아니지만, 퍼슈트, 코스프레, 바운딩
    <img alt="퍼리조아 2027 포스터" src="{JOA_IMAGE}">"""


class KoreanPagesTest(unittest.TestCase):
    def setUp(self):
        official_pages.read_html.cache_clear()
        self.addCleanup(official_pages.read_html.cache_clear)

    @patch("official_pages.requests.get")
    def test_same_document_for_dates_notice_and_image(self, get):
        doc = get.return_value.__enter__.return_value
        doc.status_code = 200
        doc.headers = {"Content-Type": "text/html"}
        doc.iter_content.return_value = [HOWL.encode()]
        self.assertTrue(official_pages.fetch_pages("howlsoup"))
        notice, = kr_source.collect("howlsoup")
        self.assertEqual(notice["kind"], "entry")
        self.assertEqual(notice["published_iso"], "")
        self.assertIn("15:30", notice["summary"])
        self.assertEqual(kr_source.poster("howlsoup"), (notice["source_url"], [HOWL_IMAGE]))
        self.assertEqual(get.call_count, 1)
        self.assertFalse(official_pages.read_html("https://example.org/untrusted"))
        self.assertFalse(kr_source.collect("other"))
        self.assertEqual(get.call_count, 1)

    @patch("official_pages.read_html")
    def test_theme_and_poster(self, read):
        read.return_value = JOA
        notice, = kr_source.collect("furryjoa")
        self.assertEqual(notice["image_urls"], [JOA_IMAGE])
        self.assertIn("스카이펑크 보야지", notice["summary"])
        read.return_value = JOA.replace("필수가 아니지만", "필수입니다")
        self.assertEqual(kr_source.collect("furryjoa"), [])
        self.assertEqual(kr_source.poster("furryjoa")[1], [JOA_IMAGE])

    @patch("official_pages.read_html")
    def test_no_other_editions_or_unrelated_images(self, read):
        read.return_value = HOWL.replace("하울수프 27", "하울수프 26")
        self.assertEqual(kr_source.collect("howlsoup"), [])
        self.assertEqual(kr_source.poster("howlsoup"), ("", []))
        read.return_value = JOA.replace("2027", "2028")
        self.assertEqual(kr_source.collect("furryjoa"), [])
        for page in [JOA.replace("www.funzinnu.com", "example.org"), JOA.replace("포스터", "로고")]:
            read.return_value = page
            self.assertEqual(kr_source.collect("furryjoa")[0]["image_urls"], [])
