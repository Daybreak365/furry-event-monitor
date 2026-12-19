import json
import unittest
from unittest.mock import MagicMock, patch

import requests

import x_mirror


ID = "2125152441775612381"
URL = f"https://x.com/HowlSoup/status/{ID}"
PHOTO = "https://pbs.twimg.com/media/HX3be6bbcAAYUQU.jpg?name=orig"
AUTHOR = {"screen_name": "HowlSoup", "id": "1051441168335044608"}


def result(**fields):
    post = {"id": ID, "url": URL, "text": "티켓 판매 일정", "author": AUTHOR,
            "created_at": "Tue Nov 24 17:00:00 +0000 2026",
            "media": {"all": [{"type": "photo", "url": PHOTO}]}, **fields}
    return "application/json", json.dumps({"code": 200, "status": post, "author": AUTHOR}).encode()


class MirrorTest(unittest.TestCase):
    def setUp(self):
        x_mirror._fetch.cache_clear()
        self.addCleanup(x_mirror._fetch.cache_clear)

    @patch("notice_media._read")
    def test_lookup_and_cache_do_not_trust_the_submitted_handle(self, read):
        read.return_value = result()
        alias = f"https://www.twitter.com/howlsoup/status/{ID}/photo/1?s=20#photo"
        self.assertEqual(x_mirror.parse_post(alias), ("howlsoup", ID))
        self.assertIsNone(x_mirror.read_post(URL.replace("HowlSoup", "Other")))
        post = x_mirror.read_post(alias)
        self.assertEqual(post, {"url": URL.lower(), "handle": "howlsoup", "id": ID,
                                "text": "티켓 판매 일정", "images": [PHOTO], "published_iso": "2026-11-25"})
        post["images"].clear()
        self.assertEqual(x_mirror.read_post(URL)["images"], [PHOTO])
        read.assert_called_once_with(f"https://api.fxtwitter.com/2/status/{ID}", {"application/json"}, 1_000_000)

    @patch("notice_media._read")
    def test_invalid_urls_never_fetched(self, read):
        for url in (None, 1, [], "http://x.com/a/status/123", "https://x.com:443/a/status/123",
                    "https://x.com@other.invalid/a/status/123", "https://x.com/HowlSoup",
                    URL + "/photo/9", URL + "/../b", URL + "X", URL + "%2f", URL + "\n"):
            self.assertIsNone(x_mirror.read_post(url))
        read.assert_not_called()

    @patch("notice_media._read")
    def test_author_and_post_must_agree(self, read):
        for fields in ({"id": "234"}, {"url": URL + "0"}, {"url": URL.replace("HowlSoup", "Other")},
                       {"author": {"screen_name": "other"}}, {"author": {**AUTHOR, "id": "456"}},
                       {"author": {**AUTHOR, "protected": True}}, {"text": [], "media": {}}):
            x_mirror._fetch.cache_clear()
            read.return_value = result(**fields)
            self.assertIsNone(x_mirror.read_post(URL))

    @patch("notice_media._read")
    def test_only_original_photos_and_timestamp_in_korea(self, read):
        read.return_value = result(created_timestamp=1795510800, media={"all": [
            {"type": "photo", "url": PHOTO}, {"type": "photo", "url": PHOTO},
            {"type": "video", "url": PHOTO.replace("H", "V")},
            {"type": "photo", "url": PHOTO.replace("media/", "media/../")},
            {"type": "photo", "url": PHOTO.replace("twimg.com", "twimg.com.evil")},
            {"type": "photo", "url": "https://pbs.twimg.com/profile_images/logo.jpg"}]})
        post = x_mirror.read_post(URL)
        self.assertEqual(post["published_iso"], "2026-11-24")
        self.assertEqual(post["images"], [PHOTO])

    @patch("notice_media.requests.get")
    def test_graceful_network_and_response_failures(self, get):
        response = MagicMock()
        response.__enter__.return_value = response
        response.status_code = 200
        response.headers = {"Content-Type": "application/json"}
        response.iter_content.return_value = [b"invalid JSON"]
        get.side_effect = [requests.Timeout(), response]
        self.assertIsNone(x_mirror.read_post(URL))
        self.assertIsNone(x_mirror.read_post(URL + "0"))
        self.assertFalse(get.call_args.kwargs["allow_redirects"])
