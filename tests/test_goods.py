"""Run real thumbnail extraction against memory-only product sheets and a mocked model."""
import io
import json
import unittest
from unittest.mock import Mock

from PIL import Image

import goods


def image(color):
    buf = io.BytesIO()
    Image.new("RGB", (400, 200), color).save(buf, format="PNG")
    return buf.getvalue()


def match(product, source=0, box=(0, 250, 250, 750), **fields):
    return {"product": product, "image": source, "box_2d": box, **fields}


class GoodsTest(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.generate = self.client.models.generate_content
        self.item = {"notice": {"products": [{"name": name} for name in ("키링", "스티커", "에코백")]}}
        self.images = [("first", image("red")), ("second", image("blue"))]

    def run_matches(self, *matches):
        self.generate.return_value.text = json.dumps({"matches": matches})
        return goods.crops(self.client, "mock-model", self.item, self.images)

    def assert_crop(self, data, color, size=(220, 53)):
        with Image.open(io.BytesIO(data)) as crop:
            self.assertEqual(crop.size, size)
            self.assertEqual(crop.convert("RGB").getpixel((0, 0)), color)

    def test_coordinate_crop_keeps_source_and_product_indices(self):
        # [0, 250, 250, 750] yields 200x50, padded 5% and clipped at the top edge.
        thumbs = self.run_matches(match(2), match(0, 1, name="not the supplied title"))
        self.assert_crop(thumbs[0], (0, 0, 255))
        self.assertIsNone(thumbs[1])
        self.assert_crop(thumbs[2], (255, 0, 0))
        self.assertEqual(self.item["notice"]["products"][0]["name"], "키링")
        self.generate.assert_called_once()
        parts = self.generate.call_args.kwargs["contents"]
        self.assertEqual(parts[1].inline_data.mime_type, "image/png")
        self.assertEqual(parts[2].inline_data.data, self.images[1][1])

    def test_overlapping_boxes_only_rejected_on_same_sheet(self):
        thumbs = self.run_matches(match(0), match(1, box=[5, 300, 255, 780]), match(2, 1))
        self.assert_crop(thumbs[0], (255, 0, 0))
        self.assertIsNone(thumbs[1])
        self.assert_crop(thumbs[2], (0, 0, 255))

    def test_untrusted_match_fields_do_not_supply_a_photo(self):
        for invalid in (None, "bad", {}, match(-1), match(3), match(True), match(1, -1),
                        match(1, "0"), match(1, True), match(1, 2), match(0, box=[0, 0, 20, 1005])):
            with self.subTest(invalid=invalid):
                self.assertEqual(self.run_matches(invalid), [None] * 3)

    def test_unlabelled_products_require_both_a_valid_crop_and_name(self):
        self.item["notice"]["products"] = []
        thumbs = self.run_matches(match(0, name=" "), match(1, name="스트랩", price="500엔"),
                                  match(2, box=[0, 0, 1, 2], name="스티커"))
        self.assertEqual(self.item["notice"]["products"], [{"name": "스트랩", "price": "500엔"}])
        self.assertEqual(len(thumbs), 1)
        self.assert_crop(thumbs[0], (255, 0, 0))

    def test_missing_images_skip_model(self):
        self.assertEqual(goods.crops(self.client, "mock-model", self.item, []), [])
        self.generate.assert_not_called()

    def test_archive_matches_exact_url_despite_missing_and_extra_sources(self):
        item = goods.archive_preview()
        first, missing, last = item["notice"]["image_urls"]
        images = [(last, image("red")), (missing + ".other", image("white")), (first, image("blue"))]
        thumbs = goods.crops(self.client, "mock-model", item, images)
        self.assertTrue(item["_preview"])
        self.generate.assert_not_called()
        self.assert_crop(thumbs[0], (0, 0, 255), (400, 200))
        self.assertIsNone(thumbs[1])
        self.assert_crop(thumbs[2], (255, 0, 0), (400, 200))
