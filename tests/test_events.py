from datetime import date
import unittest

import events


TODAY = date(2026, 12, 19)
JOA = {
    "event_name": "퍼리조아 2027", "event_date_iso": "2027-02-27",
    "event_end_date_iso": "2027-02-28", "venue": "고양 국제청소년문화센터",
    "source_url": "https://www.furryjoa.com/",
}


class InventoryTest(unittest.TestCase):
    def test_uses_end_date_including_last_day_and_rejects_bad_dates(self):
        self.assertTrue(events.normalize("furryjoa", JOA, date(2027, 2, 28)))
        self.assertIsNone(events.normalize("furryjoa", JOA, date(2027, 3, 1)))
        for end in ("2027-02-26", "2027-02-29", "올해"):
            with self.assertRaises(ValueError):
                events.normalize("furryjoa", {**JOA, "event_end_date_iso": end}, TODAY)

    def test_partial_search_never_hides_valid_results(self):
        rows, issues = events.inventory("furryjoa", [{}, JOA, {"event_name": "Unknown"}], None, TODAY)
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(issues), 2)

    def test_named_events_and_package_excluded_from_other(self):
        self.assertIsNone(events.normalize("other", JOA, TODAY))
        for scope in ("howlsoup", "furst", "other"):
            self.assertIsNone(events.identity(scope, "FURST CLASS_Trip X Howl Soup27", TODAY))
        self.assertIsNone(events.identity("furst", "FURST CLASS_Trip", TODAY))
        self.assertIsNone(events.identity("kemoket", "けもケット", date(2027, 4, 18)))

    def test_merge_ticket_details_with_official_dates_exactly_once(self):
        official = {**JOA, "event_name": "하울수프 27", "event_date_iso": "2027-01-16",
                    "event_end_date_iso": "2027-01-16", "venue": "수원메쎄 HALL 2",
                    "source_url": "https://suwonmesse.com/event_document/?mod=document&uid=705"}
        for alias in ("하울수프 27 (2027)", "Howl Soup 27", "하울수프 2027"):
            record = {**official, "event_name": alias, "ticket_start_iso": "2026-12-25",
                      "venue": "수원", "booking_url": "https://example.org/buy"}
            rows, issues = events.inventory("howlsoup", [record], official, TODAY)
            self.assertFalse(issues)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["venue"], "수원메쎄 HALL 2")
            self.assertEqual(rows[0]["ticket_start"], "2026-12-25")
            self.assertEqual(rows[0]["_id"], "howlsoup:27")

    def test_missing_ticket_info_is_not_an_announcement(self):
        item = events.normalize("furryjoa", {**JOA, "ticket_start_iso": "2027-03-01",
                               "ticket_time": "19:00", "booking_url": "https://www.furryjoa.com/",
                               "entry_notice": "2027-01-01"}, TODAY)
        snapshot, changes = events.compare(item, {})
        self.assertNotIn("ticket_time", snapshot)
        self.assertFalse(changes)
        self.assertEqual(snapshot["venue"], JOA["venue"])

    def test_ignores_wording_tracking_and_missing_or_older_notices(self):
        data = {**JOA, "price": "20,000원", "booking_url": "https://example.org/buy?a=1",
                "ticket_start_iso": "2026-12-20", "ticket_time": "20:00", "sale_notice": "2026-12-13"}
        first, changes = events.compare(data, {})
        self.assertTrue(changes)
        changed = {**data, "price": "20000 KRW", "details": "새로운 설명", "sale_notice": "2026-12-10",
                   "booking_url": "https://example.org/buy/?utm_campaign=big&a=1", "venue": "고양 국제 청소년 문화센터"}
        self.assertEqual(events.compare(changed, first), (first, []))
        self.assertEqual(events.compare(JOA, first), (first, []))
        for field, new in (("ticket_time", "21:00"), ("price", "25,000원"),
                           ("booking_url", "https://example.org/buy?a=2"),
                           ("entry_notice", "2026-12-17"), ("sale_notice", "2026-12-18"),
                           ("event_date_iso", "2027-02-26"), ("fursuit_notice", "2026-12-18")):
            updated, changes = events.compare({**data, field: new}, first)
            self.assertEqual(changes, [events.LABELS[field]])
            self.assertEqual(updated[field], new)
            self.assertEqual(events.compare({**data, field: new}, updated), (updated, []))
