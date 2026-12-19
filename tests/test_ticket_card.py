"""Exercise the actual card renderer offline, including partially matched product photos."""
import io
import unittest
from datetime import datetime
from unittest.mock import patch

from PIL import Image, ImageDraw

import ticket_card as cards


EVENT = {
    "event_name": "퍼리조아 2027", "venue": "고양 국제청소년문화센터",
    "event_date_iso": "2027-02-27", "event_end_date_iso": "2027-02-28",
}
TASK = {"key": "kr_furry"}


def photo(color):
    out = io.BytesIO()
    Image.new("RGB", (150, 150), color).save(out, "PNG")
    return out.getvalue()


class CalendarTest(unittest.TestCase):
    def test_date_ranges_keep_the_weekday_and_distinct_years(self):
        self.assertEqual(cards._dates(EVENT), "2027. 2. 27. (토)–28. (일)")
        other = {**EVENT, "event_date_iso": "2026-12-31", "event_end_date_iso": "2027-01-01"}
        self.assertEqual(cards._dates(other), "2026. 12. 31. (목)–2027. 1. 1. (금)")
        self.assertEqual(cards._dates({}), "개최일 미확인")

    @patch("ticket_card.datetime")
    def test_ticket_countdown_then_event_countdown(self, clock):
        item = {**EVENT, "ticket_start_iso": "2027-02-02"}
        for day, expected in [(1, "예매 D-1"), (2, "오늘 예매 오픈"), (3, "개최 D-24"),
                              (27, "오늘 개최"), (28, "행사 진행 중")]:
            clock.now.return_value = datetime(2027, 2, day, tzinfo=cards.KST)
            self.assertEqual(cards.dday(item), expected)


class ArtTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cards._font_path(False)
            cards._font_path(True)
        except RuntimeError as exc:
            raise unittest.SkipTest(str(exc))

    def test_preview_and_theme_are_visible_and_notches_are_transparent(self):
        preview = cards.render(TASK, {**EVENT, "_preview": True}, "dark")
        self.assertNotEqual(preview, cards.render(TASK, EVENT, "dark"))
        image = Image.open(io.BytesIO(preview))
        self.assertEqual(image.format, "PNG")
        self.assertEqual(image.size, (1760, 770))
        for point in [(0, 0), (1214, 0), (1214, 769)]:
            self.assertEqual(image.getpixel(point)[3], 0)
        light = Image.open(io.BytesIO(cards.render(TASK, EVENT, "light")))
        self.assertNotEqual(image.getpixel((60, 100)), light.getpixel((60, 100)))

    def test_matching_photos_do_not_move_into_empty_slots(self):
        products = [{"name": n, "price": "1,000원"} for n in ("카드", "팔찌", "스티커")]
        event = {**EVENT, "notice": {"kind": "merch", "products": products}}
        raw = cards.render(TASK, event, "dark", [photo("red"), None, photo("lime")])
        image = Image.open(io.BytesIO(raw))
        self.assertEqual(image.getpixel((240, 410))[:3], (255, 0, 0))
        self.assertNotEqual(image.getpixel((610, 410))[:3], (0, 255, 0))
        self.assertEqual(image.getpixel((970, 410))[:3], (0, 255, 0))
        self.assertEqual(cards.render(TASK, event), cards.render(TASK, event, crops=[b"not an image"]))

    def test_non_ticket_layout_omits_ticket_prices_and_handles_long_fields(self):
        drawn = []
        original = ImageDraw.ImageDraw.text

        def record(draw, xy, text, *args, **kwargs):
            drawn.append(text)
            return original(draw, xy, text, *args, **kwargs)

        notice = {"kind": "map", "title": "부스 배치도 공개", "badge": "배치 변경",
                  "rows": [{"label": "변경", "value": "부스명" * 100}],
                  "side": [{"label": "부스 수", "value": "120개"}], "urgent": True}
        with patch.object(ImageDraw.ImageDraw, "text", record):
            cards.render(TASK, {**EVENT, "notice": notice, "price": "29,000원", "_preview": True})
        self.assertIn("테스트", drawn)
        self.assertIn("부스 배치도 공개", drawn)
        self.assertIn("120개", drawn)
        self.assertNotIn("29,000원", drawn)
        self.assertTrue(any(value.endswith("…") for value in drawn))
