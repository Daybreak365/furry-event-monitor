from datetime import date, timedelta
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import announcements
import discovery
import events
import kr_source
import monitor
import official_pages
import post_sources
import x_mirror

TODAY = date(2026, 12, 19)
URL = "https://example.org/korea/first"
CON = {"event_name": "예시 컨벤션 1회", "source_url": URL, "country_code": "KR",
       "event_date_iso": "2027-03-14", "source_type": "organizer", "event_type": "convention"}


def metadata(url=URL, title="example.org"):
    return SimpleNamespace(grounding_chunks=[SimpleNamespace(web=SimpleNamespace(uri=url, title=title))])


class DiscoveryTest(unittest.TestCase):
    def test_korea_scope_source_and_first_alert_without_booking(self):
        records, leads = discovery.split([CON, {**CON, "country_code": "JP"},
            {**CON, "event_name": "퍼리조아 2027"}, {**CON, "event_name": "행사 전야제", "event_type": "party"},
            {**CON, "event_date_iso": "2026-12-18"}], [], metadata(), TODAY)
        self.assertEqual(records, [CON])
        self.assertFalse(leads)
        items, errors = events.inventory("other", records, None, TODAY)
        self.assertFalse(errors)
        snapshot, titles = events.compare(items[0], {})
        self.assertEqual(titles, ["신규 국내 행사 공개"])
        self.assertEqual(events.compare(items[0], snapshot)[1], [])
        self.assertIsNone(events.identity("kemoket", "신춘 케모켓 結", date(2027, 5, 10)))

    def test_candidate_is_followed_but_never_treated_as_confirmed(self):
        for row in [{**CON, "event_date_iso": ""}, {**CON, "source_type": "participant"},
                    {**CON, "source_url": "https://example.org/wrong"},
                    {**CON, "source_url": "https://witchform.com/payform/?uuid=FAKE"}]:
            records, leads = discovery.split([row], [], metadata(), TODAY)
            self.assertFalse(records)
            watch = discovery.refresh([], records, leads, TODAY)
            self.assertEqual(discovery.follow_up(watch, TODAY), [CON["event_name"]])
            self.assertFalse(discovery.follow_up(watch, TODAY + timedelta(days=61)))
            self.assertNotIn("source_url", watch[0])

    def test_citation_redirect_cannot_match_another_shared_site_tenant(self):
        redirect = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/1"
        self.assertFalse(discovery._matches_evidence("https://sites.google.com/view/sample",
                                                     metadata(redirect, "sites.google.com")))
        self.assertTrue(discovery._matches_evidence(URL, metadata(redirect)))
        self.assertFalse(discovery._matches_evidence("https://example.org/no", metadata()))

    @patch("x_mirror.read_post")
    def test_actor_proof_and_nonofficial_mentions(self, read):
        source = "https://x.com/fest/status/123456789"
        read.return_value = {"url": source, "text": "예시 컨벤션 1회 개최"}
        for role in ("organizer", "participant"):
            records, leads = discovery.split([{**CON, "source_type": role, "source_url": source}],
                                               [], metadata(source, "x.com"), TODAY)
            self.assertEqual(bool(records), role == "organizer")
            self.assertEqual(bool(leads), role == "participant")
        event = {**CON, "source_url": source, "_id": "other:example:2027"}
        fake = {"kind": "merch", "title": "굿즈", "source_url": "https://x.com/author/status/5678"}
        self.assertIsNone(announcements.normalize("other", event, fake, TODAY))

    def test_territory_rotation_and_distinct_candidate_filter(self):
        for i in range(4):
            now = TODAY + timedelta(days=i)
            prompt = events.prompt_for("other", now, {}, ["추적 단체"])
            self.assertIn(events.REGIONS[now.toordinal() % 4], prompt)
            self.assertIn("추적 단체", prompt)
        self.assertNotIn("추적 단체", events.prompt_for("kemoket", TODAY, {}, ["추적 단체"]))
        gps = official_pages.SOURCES["other"][0]
        confirmed, leads = discovery.split([], [CON, CON], None, TODAY, {gps:"광주 발자국단"})
        self.assertFalse(confirmed)
        self.assertEqual(len(leads), 2)


class PostSourcesTest(unittest.TestCase):
    @patch("official_pages.read_html")
    @patch("x_mirror.read_post")
    def test_organizer_links_ignore_other_accounts_and_repeats(self, read, page):
        source = "https://x.com/FurryJoa/status/12345678"
        page.return_value = source + " " + source + " https://x.com/other/status/6767"
        read.return_value = {"url": source}
        ticket, posts = post_sources.organizer_sources("furryjoa",
            {official_pages.SOURCES["furryjoa"][0]: "text"}, TODAY)
        read.assert_called_once_with(source)
        self.assertEqual(posts, [read.return_value])
        self.assertIsNone(ticket)

    @patch("x_mirror.read_post", return_value=None)
    @patch("kr_source.collect")
    def test_edition_ticket_survives_mirror_failure_and_is_sent_once(self, collect, mirror):
        ticket, posts = post_sources.organizer_sources("howlsoup", {}, TODAY)
        self.assertFalse(posts)
        collect.return_value = [{"kind":"entry", "title":"입장 안내", "source_url":ticket["source_url"],
                                 "summary": ticket["details"], "published_iso":ticket["sale_notice"]}]
        record = {**ticket, "source_url": official_pages.SOURCES["howlsoup"][0], "ticket_start_iso": ""}
        items, _ = events.inventory("howlsoup", [record], post_sources.apply_ticket([record], record, ticket), TODAY)
        event, = items
        announcements.attach("howlsoup", event, TODAY)
        self.assertEqual(event["ticket_start"], "2026-12-19 00:00")
        self.assertEqual(event["source_url"], ticket["source_url"])
        self.assertIn("현장 13:00", event["ticket_summary"])
        self.assertFalse(event["notices"])
        self.assertEqual(post_sources.organizer_sources("howlsoup", {}, date(2027, 1, 17)), (None, []))

    @patch("x_mirror.read_post")
    def test_newer_sale_announcement_overrides_saved_facts(self, read):
        ticket = kr_source.howlsoup_tickets()
        newer = {**ticket, "source_url": "https://x.com/HowlSoup/status/123456",
                 "sale_notice": "2026-12-18", "ticket_time":"19:00"}
        read.return_value = {"published_iso": newer["sale_notice"]}
        self.assertIsNone(post_sources.apply_ticket([newer], ticket, ticket))

    @patch("notice_media.mirror_media", return_value=[("image", b"photo")])
    @patch("x_mirror.read_post")
    def test_discovered_post_makes_one_merch_notice_with_original(self, read, media):
        url = kr_source.HOWLSOUP_POSTS[-1]
        handle, ident = x_mirror.parse_post(url)
        post = {"url":url, "handle":handle, "id":ident, "published_iso":"2026-12-17",
                "text":"하울수프 27 특별 굿즈 공개", "images":[]}
        read.return_value = post
        item = {"_id":"howlsoup:27", "source_url":url}
        post_sources.attach_verified_posts(item, [post, post])
        with patch("kr_source.collect", return_value=[]):
            announcements.attach("howlsoup", item, TODAY)
        note, = item["notices"]
        self.assertEqual(note["kind"], "merch")
        self.assertEqual(monitor.materials("howlsoup", {"notice":note}), media.return_value)

    @patch("x_mirror.read_post")
    def test_ticket_image_matches_edition_and_uses_explicit_sale_date(self, read):
        ticket = kr_source.howlsoup_tickets()
        row = {**ticket, "ticket_start_iso": "", "ticket_time": ""}
        items, _ = events.inventory("howlsoup", [row], None, TODAY)
        event, = items
        post = {"url":ticket["source_url"],"published_iso":"2026-11-24",
                "text":"하울수프 27 티켓 판매 일정", "images":["image"]}
        read.return_value = {**post, "text":"하울수프 26 티켓 판매 일정"}
        self.assertIsNone(post_sources.sale_post("howlsoup", event, [row]))
        read.return_value = post
        self.assertEqual(post_sources.sale_post("howlsoup", event, [row]), post)
        response = SimpleNamespace(text='{"ticket_start_iso":"2027-08-01"}')
        client = SimpleNamespace(models=SimpleNamespace(generate_content=lambda **kw: response))
        monitor.read_ticket_image(client, event, post, [("pic", b"image")])
        self.assertNotIn("ticket_start_iso", event)
        response.text = '{"ticket_start_iso":"2026-12-19", "ticket_time":"00:00"}'
        monitor.read_ticket_image(client, event, post, [("pic", b"image")])
        self.assertEqual(event["ticket_start"], "2026-12-19 00:00")
