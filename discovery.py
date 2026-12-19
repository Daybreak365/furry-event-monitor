"""Nationwide discovery and follow-up. Only confirmed events reach Discord."""
from datetime import timedelta
from urllib.parse import urlsplit

import announcements
import events
import x_mirror


def _host(url):
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


def _matches_evidence(url, metadata):
    """Check the search result's domain, including when Vertex wraps the link."""
    host = _host(url)
    if host in {"namu.wiki", "en.wikifur.com", "recal.kr", "furryindex.com", "furpic.net"}:
        return False
    shared = host in {"x.com", "twitter.com", "sites.google.com", "witchform.com", "forms.gle", "docs.google.com",
                      "blog.naver.com", "cafe.naver.com", "instagram.com", "threads.net", "linktr.ee"}
    for chunk in getattr(metadata, "grounding_chunks", None) or []:
        page = getattr(chunk, "web", None)
        if not page:
            continue
        target = events.clean_url(page.uri or "")
        if target and _host(target) == host:
            if events.comparable("booking_url", url) == events.comparable("booking_url", target):
                return True
            continue
        # Google Search returns a redirect URL with the original domain as title.
        if (not shared and _host(target) == "vertexaisearch.cloud.google.com" and
                (page.title or "").lower().strip().removeprefix("www.") == host):
            return True
    return False


def split(records, leads, metadata, today, pages=None):
    """Keep mentions, incomplete announcements and unverifiable links separate."""
    confirmed, candidates = [], {}
    gps = "https://sites.google.com/view/gwangjupaws"
    if "광주 발자국단" in (pages or {}).get(gps, ""):
        candidates["광주발자국단"] = {"event_name": "광주 발자국단", "source_url": gps,
                                "reason": "지역 주최 단체 · 차기 행사 확인 대상"}
    if not isinstance(leads, list):
        leads = []
    for is_event, group in ((True, records), (False, leads)):
        for row in group:
            if not isinstance(row, dict) or row.get("country_code") != "KR":
                continue
            name = announcements.plain(row.get("event_name"), 80)
            url = events.clean_url(announcements.plain(row.get("source_url"), 700))
            if not name or not url.startswith("https://") or not events.identity("other", name, today):
                continue
            kind = row.get("event_type")
            if kind and kind not in ("convention", "market", "festival"):
                continue
            start = events.iso_day(announcements.plain(row.get("event_date_iso")))
            end = events.iso_day(announcements.plain(row.get("event_end_date_iso"))) or start
            if end and end < today:
                continue
            role = row.get("source_type")
            reason = announcements.plain(row.get("reason"), 80) or "주최 측 확인 대기"
            source_ok = False
            if _host(url) in ("x.com", "twitter.com"):
                post = x_mirror.read_post(url)
                if post:
                    url = post["url"]
                    source_ok = (role == "organizer" and
                                 events.compact(name) in events.compact(post["text"]) and
                                 _matches_evidence(url, metadata))
                else:
                    reason = "X 원문 확인 대기"
            elif is_event:
                source_ok = url in (pages or {}) or _matches_evidence(url, metadata)
                if not source_ok:
                    reason = "주최 측 출처 재확인 필요"
            if (is_event and start and kind and source_ok and
                    role in ("organizer", "venue", "seller")):
                item = {**row, "event_name": name, "source_url": url}
                booking = events.clean_url(announcements.plain(row.get("booking_url"), 850))
                if not booking.startswith("https://") or (
                        _host(booking) != _host(url) and not _matches_evidence(booking, metadata)):
                    item.pop("booking_url", None)
                confirmed.append(item)
            else:
                if is_event and not start:
                    reason = "개최일 확인 대기"
                candidates.setdefault(events.compact(name), {
                    "event_name": name, "source_url": url, "reason": reason})
    for event in confirmed:
        candidates.pop(events.compact(event["event_name"]), None)
    return confirmed, list(candidates.values())[:30]


def refresh(previous, items, candidates, today):
    """Revisit new organizers without persisting personal posts or historic event text."""
    current = {events.compact(r["event_name"]): r for r in previous
               if r["until"] >= today.isoformat()}
    for item in candidates + items:
        name = item["event_name"]
        key = events.compact(name)
        if key in current and "_id" not in item:
            continue
        current[key] = {"event_name": name,
                        "until": item.get("event_end_date_iso") or (today + timedelta(days=60)).isoformat()}
    return list(current.values())[-60:]


def follow_up(previous, today):
    active = [item["event_name"] for item in previous if item["until"] >= today.isoformat()]
    # Rotate larger lists to leave room for previously unknown events.
    offset = today.toordinal() * 10 % max(1, len(active))
    return (active[offset:] + active[:offset])[:15]
