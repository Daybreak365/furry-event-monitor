import io
import unittest
from unittest.mock import MagicMock, patch

import requests
from PIL import Image

import notice_media as media

BASE = "https://skypalette.jp/kemoket/"
PAGE = BASE + "list.html"
PHOTO = BASE + "img/map_d.jpg"


def photo(color="white", size=(400, 200), fmt="JPEG"):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, fmt)
    return buf.getvalue()


def response(body, mime="image/jpeg", status=200):
    resp = MagicMock()
    resp.__enter__.return_value = resp
    resp.headers = {"Content-Type": mime}
    resp.iter_content.return_value = [body]
    resp.status_code = status
    return resp


class MediaTest(unittest.TestCase):
    def test_url_trust(self):
        self.assertTrue(media.is_official("kemoket", PAGE))
        self.assertTrue(media.is_official("howlsoup", "https://x.com/HowlSoup/status/1234"))
        for invalid in ["https://x.com/kemoket_RT/status/12", "https://x.com/kemoket/../attacker",
                        "https://skypalette.jp:9999/kemoket/", "https://skypalette.jp@fake.net/kemoket/",
                        "https://skypalette.jp/kemoket/%2e%2e/other", "http://skypalette.jp/kemoket/",
                        "https://skypalette.jp.example.net/kemoket/", "https://127.0.0.1/", None]:
            self.assertFalse(media.is_official("kemoket", invalid))
        self.assertFalse(media.is_official("other", PAGE))

    @patch("notice_media.requests.get")
    def test_actual_links_required(self, get):
        get.return_value = response(
            b'<img src="img/common/logo.jpg"><a href="./img/map_d.jpg">map</a>'
            b'<img src="https://attacker.invalid/poster.jpg">', "text/html; charset=UTF-8")
        candidates = [PHOTO, BASE + "other.jpg", BASE + "img/common/logo.jpg",
                      "https://attacker.invalid/poster.jpg"]
        self.assertEqual(media.discover_images("kemoket", PAGE, candidates, "map"), [PHOTO])
        self.assertEqual(media.get_media("kemoket", {"source_url": PAGE, "image_urls": candidates}, {}), [])
        get.assert_called_once()
        self.assertIs(get.call_args.kwargs["allow_redirects"], False)

    @patch("notice_media.requests.get")
    def test_cdn_from_same_source_only(self, get):
        src = "https://www.furryjoa.com/"
        pic = "https://www.funzinnu.com/cdn/furryjoaMedia/ss27/main_A4_WEB.jpg"
        raw = photo()
        get.side_effect = [response(f'<meta property="og:image" content="{pic}">'.encode(), "text/html"),
                           response(raw)]
        links = media.discover_images("furryjoa", src, [pic], "general")
        self.assertEqual(links, [pic])
        self.assertEqual(media.get_media("furryjoa", {"source_url": src}, {src: links}), [(pic, raw)])
        self.assertEqual(media.get_media("kemoket", {"source_url": PAGE}, {PAGE: links}), [])
        self.assertEqual(get.call_count, 2)

    @patch("notice_media.requests.get")
    def test_reject_bad_bytes_mime_oversized_and_redirects(self, get):
        data = photo()
        get.side_effect = [response(data, status=301), response(data, "image/png"), response(b"bogus"),
                           response(photo(size=(60, 60))), requests.Timeout(), requests.Timeout()]
        for _ in range(5):
            self.assertEqual(media.get_media("kemoket", {"source_url": PAGE}, {PAGE: [PHOTO]}), [])
        get.side_effect = [response(data)]
        with patch.object(media, "_MAX_TOTAL", len(data)-1):
            self.assertEqual(media.get_media("kemoket", {"source_url": PAGE}, {PAGE: [PHOTO]}), [])

    @patch("notice_media.requests.get")
    def test_social_images_need_canonical_post(self, get):
        post = "https://x.com/kemoket/status/123"
        pic = "https://pbs.twimg.com/media/photo.jpg"
        meta = f'<meta property="og:image" content="{pic}">'
        get.side_effect = [
            response((meta + f'<link rel="canonical" href="{url}">').encode(), "text/html")
            for url in ("https://x.com/other/status/123", post)
        ]
        self.assertFalse(media.discover_images("kemoket", post, [pic], "merch"))
        self.assertEqual(media.discover_images("kemoket", post, [pic], "merch"), [pic])

    @patch("notice_media.requests.get")
    def test_image_timeout_once_then_small_product_cover(self, get):
        data = photo(size=(179, 250), fmt="PNG")
        url = BASE + "img/top/anthology4.png"
        get.side_effect = [requests.Timeout(), response(data, "image/png")]
        files = media.get_media("kemoket", {"source_url": PAGE, "image_urls": [url]}, {PAGE: [PHOTO, url]})
        self.assertEqual(files, [(url, data)])
        self.assertEqual(get.call_args.args[0], url)

    @patch("notice_media.requests.get")
    def test_cap_and_dedupe(self, get):
        urls = [BASE + f"img/map{i}.jpg" for i in range(5)]
        get.side_effect = [response(photo(c)) for c in ["white", "white", "blue", "red"]]
        files = media.get_media("kemoket", {"source_url": PAGE}, {PAGE: [urls[0]] + urls})
        self.assertEqual([url for url, _ in files], [urls[0], urls[2], urls[3]])
        self.assertEqual(get.call_count, 4)

    @patch("notice_media.requests.get")
    def test_mirror_accepts_dynamic_handle_but_only_x_photo_paths(self, get):
        url = "https://pbs.twimg.com/media/abc123.jpg?name=orig"
        post = {"url": "https://x.com/New_Con/status/123", "id": "123", "handle": "new_con",
                "images": [None, "https://pbs.twimg.com/profile_images/file.jpg",
                           "https://pbs.twimg.com/media/%2e%2e/other.jpg",
                           "https://pbs.twimg.com.evil/media/file.jpg", "https://evil.net/media/file.jpg",
                           "http://pbs.twimg.com/media/file.jpg", url, url]}
        for invalid in (None, {}, {**post, "url": PAGE}, {**post, "handle": "other"}, {**post, "id": "456"}):
            self.assertEqual(media.mirror_media(invalid), [])
        get.assert_not_called()
        image = photo()
        get.return_value = response(image)
        self.assertEqual(media.mirror_media(post), [(url, image)])
        get.assert_called_once()
        self.assertEqual(get.call_args.args[0], url)
        self.assertFalse(get.call_args.kwargs["allow_redirects"])

    @patch("notice_media.requests.get")
    def test_mirror_rejects_mime_mismatch_small_and_over_budget_images(self, get):
        post = {"url": "https://x.com/HowlSoup/status/123", "id": "123", "handle": "howlsoup",
                "images": [f"https://pbs.twimg.com/media/test{i}.jpg" for i in range(4)]}
        image = photo()
        get.side_effect = [response(image, "image/png"), response(photo(size=(60, 60))),
                           response(image), response(photo("blue"))]
        with patch.object(media, "_MAX_TOTAL", len(image)+1):
            self.assertEqual(media.mirror_media(post), [(post["images"][2], image)])

    def test_product_coordinates_are_yx_and_padded(self):
        data = photo()
        content = media.crop_product(data, [0, 250, 250, 750])
        with Image.open(io.BytesIO(content)) as crop:
            self.assertEqual(crop.size, (220, 53))
        for invalid in (None, [0, 1000, 5], [10, 0, 1005, 999], [0, 0, 1, 2],
                        [1, 2, 3, True], [1, 2, "300", 400], [900, 900, 300, 300]):
            self.assertIsNone(media.crop_product(data, invalid))
        self.assertIsNone(media.crop_product(b"x", [0, 0, 500, 500]))
