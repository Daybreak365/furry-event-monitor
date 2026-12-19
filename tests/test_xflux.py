"""XFlux free-plan polling tests. No live key, web requests or real sleeps."""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

import xflux


KEY = "xflux_test_key"
POST = "2133940362322559039"
OTHER = "2133887145727373319"


def response(payload, status=200):
    reply = MagicMock(status_code=status)
    reply.__enter__.return_value = reply
    reply.json.return_value = payload
    return reply


class XFluxTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cache = root / "ids.json"
        self.output = root / "output"
        self.enterContext(patch.dict(os.environ, {"GITHUB_OUTPUT": str(self.output)}, clear=True))
        self.log = self.enterContext(redirect_stdout(io.StringIO()))
        self.get = self.enterContext(patch("xflux.requests.get"))
        self.get.return_value = response({"data": [{"id": POST, "text": "private test phrase"}]})
        self.sleep = self.enterContext(patch("xflux.time.sleep"))

    def test_no_key_skips_collection_and_fails_explicit_probe(self):
        xflux.main()
        os.environ["XFLUX_PROBE"] = "true"
        with self.assertRaises(SystemExit):
            xflux.main()
        self.get.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_probe_uses_bearer_without_cache_or_output(self):
        os.environ.update(XFLUX_API_KEY=KEY, XFLUX_PROBE="true")
        with patch("xflux.cached") as read, patch.object(Path, "write_text") as write:
            xflux.main()
        read.assert_not_called()
        write.assert_not_called()
        self.assertFalse(self.output.exists())
        self.sleep.assert_not_called()
        first, second = self.get.call_args_list
        self.assertEqual(first.args[0], "https://www.xfluxapi.com/api/v1/users/howlsoup/tweets")
        self.assertEqual(second.args[0], "https://www.xfluxapi.com/api/v1/search")
        for call in (first, second):
            self.assertEqual(call.kwargs["headers"]["Authorization"], "Bearer " + KEY)
            self.assertFalse(call.kwargs["allow_redirects"])
            self.assertNotIn(KEY, call.args[0])
        for value in (POST, KEY, "private test phrase"):
            self.assertNotIn(value, self.log.getvalue())

    def test_return_only_deduplicated_numeric_original_post_ids(self):
        rows = [{"id": int(POST), "text": "private test phrase"}, {"tweet_id": POST},
                {"id": OTHER, "text": "RT @example: repost"}, {"id": "123\n::error::"},
                {"id": "https://example.org"}, None]
        for body in (rows, {"data": rows}):
            self.get.return_value = response(body)
            self.assertEqual(xflux.request(KEY, "kr"), ([POST], "OK"))
        self.get.return_value = response({"data": []})
        self.assertEqual(xflux.request(KEY, "new"), ([], "OK"))
        self.get.return_value = response({"data": [{"unknown": POST}]})
        self.assertIsNone(xflux.request(KEY, "new")[0])

    def test_four_runs_stay_within_quota_and_merge_earlier_searches(self):
        pauses = []
        self.sleep.side_effect = lambda seconds: pauses.append((self.get.call_count, seconds))
        for hour, query in [(5, "new"), (11, "kr"), (17, "jp"), (23, "kr")]:
            self.get.return_value = response({"data": [{"id": OTHER if hour == 11 else POST,
                                                        "text": "private test phrase"}]})
            ids, ok = xflux.poll(KEY, f"10 {hour} * * *", path=self.cache)
            self.assertTrue(ok)
            self.assertEqual(self.get.call_count, 6)
            self.assertEqual(pauses.pop(), (3, 61))
            calls = self.get.call_args_list
            searches = [c for c in calls if c.args[0].endswith("/search")]
            self.assertEqual(len(searches), 1)
            self.assertEqual(searches[0].kwargs["params"], {"q": xflux.SEARCHES[query], "limit": 20})
            self.get.reset_mock()
        self.assertEqual(ids["kr"], [POST, OTHER])
        self.assertEqual(ids["jp"], [POST])
        self.assertEqual(ids["new"], [POST])
        self.assertEqual(ids["howlsoup"], [POST, OTHER])
        self.assertNotIn("private test phrase", self.cache.read_text())
        self.assertNotIn(KEY, self.cache.read_text())

    def test_cache_expiry_and_untrusted_data(self):
        now = 200000
        self.cache.write_text("truncated")
        self.assertEqual(xflux.cached(self.cache, now), {})
        self.cache.write_text(json.dumps({
            "10 5 * * *": {"at": now - 36 * 3600 - 1, "ids": {"new": [POST]}},
            "10 11 * * *": {"at": now + 1, "ids": {"kr": [POST]}},
            "10 17 * * *": {"at": now, "ids": {"jp": [OTHER, {}, "bad"], "kr": [POST]}},
            "arbitrary": {"at": now, "ids": {"jp": [POST]}},
        }))
        self.assertEqual(xflux.combined(xflux.cached(self.cache, now)), {"jp": [OTHER]})

    def test_failed_auth_or_exhausted_quota_stops_polling(self):
        for status in (401, 403, 429):
            self.get.return_value = response({"error": KEY, "code": "QUOTA_EXCEEDED"}, status)
            ids, ok = xflux.poll(KEY, "", path=self.cache)
            self.assertFalse(ok)
            self.assertEqual(ids, {})
            self.get.assert_called_once()
            self.get.reset_mock()
        self.assertNotIn(KEY, self.log.getvalue())

    def test_partial_failure_exports_only_good_ids_and_hides_errors(self):
        os.environ["XFLUX_API_KEY"] = KEY
        good = self.get.return_value
        self.get.side_effect = [good, requests.Timeout(KEY), good, good, good,
                                response({"code": KEY, "error": KEY}, 503)]
        xflux.main()
        report = self.output.read_text()
        ids = json.loads(report.removeprefix("ids="))
        self.assertEqual(ids["howlsoup"], [POST])
        self.assertNotIn("kr", ids)
        self.assertIn("::warning::", self.log.getvalue())
        for value in (KEY, "private test phrase"):
            self.assertNotIn(value, self.log.getvalue() + report)

    def test_transient_search_error_waits_one_window_and_retries_only_search(self):
        os.environ.update(XFLUX_API_KEY=KEY, XFLUX_PROBE="true")
        good = self.get.return_value
        self.get.side_effect = [good, response({"error": KEY}, 500), good]
        check = MagicMock()
        xflux.main(check)
        check.assert_called_once_with({"howlsoup": [POST], "kr": [POST]})
        self.sleep.assert_called_once_with(61)
        self.assertEqual(self.get.call_count, 3)
        self.assertEqual(self.get.call_args_list[1].args, self.get.call_args_list[2].args)
        self.assertEqual(self.get.call_args.kwargs["params"]["q"], xflux.SIMPLE_SEARCHES["kr"])
        self.assertEqual(self.get.call_args.kwargs["params"]["limit"], 10)
        self.assertNotIn(KEY, self.log.getvalue())

    def test_no_retry_when_500_describes_quota(self):
        self.get.side_effect = [self.get.return_value, response({"error": "quota " + KEY}, 500)]
        _, ok = xflux.poll(KEY, "", probe=True)
        self.assertFalse(ok)
        self.sleep.assert_not_called()
        self.assertNotIn(KEY, self.log.getvalue())

    def test_failed_search_still_checks_available_timeline_and_reports_failure(self):
        os.environ.update(XFLUX_API_KEY=KEY, XFLUX_PROBE="true")
        self.get.side_effect = [self.get.return_value, response({}, 500), response({}, 502)]
        check = MagicMock()
        with self.assertRaises(SystemExit):
            xflux.main(check)
        self.sleep.assert_called_once_with(61)
        check.assert_called_once_with({"howlsoup": [POST]})
