"""Add verified public posts as evidence without requiring an X API subscription."""
import re
from concurrent.futures import ThreadPoolExecutor

import events
import kr_source
import notice_media
import official_pages
import x_mirror

_LINK = re.compile(r"https://(?:www\.)?(?:twitter|x)\.com/\w{1,15}/status/[0-9]{2,20}\b", re.I)


def organizer_sources(key, pages, today):
    """Only read ID links from approved organizer pages and known edition posts."""
    ticket = kr_source.howlsoup_tickets() if key == "howlsoup" else None
    if ticket and events.iso_day(ticket["event_end_date_iso"]) < today:
        ticket = None
    links = [ticket["source_url"], *kr_source.HOWLSOUP_POSTS] if ticket else []
    for url in pages:
        if url in official_pages.SOURCES.get(key, ()):
            links.extend(link for link in _LINK.findall(official_pages.read_html(url))
                         if notice_media.is_official(key, link))
    links = list(dict.fromkeys(links))[:8]
    if not links:
        return ticket, []
    with ThreadPoolExecutor(max_workers=4) as pool:
        posts = [p for p in pool.map(x_mirror.read_post, links) if p]
    print(f"[{key}] X 원문 확인 {len(posts)}/{len(links)}건")
    return ticket, posts


def evidence(pages, ticket, posts):
    sources = dict(pages)
    for post in posts:
        sources[post["url"]] = post["published_iso"] + " " + post["text"][:1300]
    if ticket:
        sources[ticket["source_url"]] = (
            "주최 측 티켓 공지 사진에서 확인한 내용. 행사장 요약보다 우선. "
            f"하울수프 27 예매 {ticket['ticket_start_iso']} {ticket['ticket_time']}. "
            f"{ticket['details']} {ticket['booking_url']}")
    return sources


def apply_ticket(records, listed, ticket):
    if not ticket:
        return listed
    # Do not replace the next edition or override a later change from the organizer.
    if listed and (listed["event_name"] != ticket["event_name"] or
                   listed["event_date_iso"] != ticket["event_date_iso"]):
        return listed
    for row in records:
        if not isinstance(row, dict) or events.compact(str(row.get("event_name", ""))) not in (
                "하울수프27", "howlsoup27", "하울스프27"):
            continue
        source = row.get("source_url")
        if not notice_media.is_official("howlsoup", source) or not x_mirror.parse_post(source):
            continue
        # Opening reminder, actual sale and repost all refer to the original terms.
        # The sale tweet itself has a typo in the year of the closing date.
        if x_mirror.parse_post(source)[1] in {"2133887145727373319", "2133940362322559039",
                                             "2134129626272461037"}:
            continue
        if x_mirror.parse_post(source) != x_mirror.parse_post(ticket["source_url"]) and (post := x_mirror.read_post(source)):
            if post["published_iso"] > ticket["sale_notice"] and (
                    row.get("sale_notice") == post["published_iso"] or
                    row.get("schedule_notice") == post["published_iso"]):
                return None
    return ticket


def attach_verified_posts(item, posts):
    """Keep important text notices even if the search model skips them."""
    if item["_id"] != "howlsoup:27":
        return
    labels = {
        x_mirror.parse_post(url)[1]: (kind, title) for url, (kind, title) in zip(
            kr_source.HOWLSOUP_POSTS, (("general", "귀가택배 안내"), ("general", "입장 특전 공개"),
                                        ("merch", "특별 굿즈 공개")))
    }
    for p in posts:
        if p["id"] not in labels or "하울수프27" not in events.compact(p["text"]):
            continue
        kind, title = labels[p["id"]]
        notices = item.setdefault("notices", [])
        same = [n for n in notices if isinstance(n, dict) and
                x_mirror.parse_post(n.get("source_url")) == (p["handle"], p["id"])]
        if same:
            for n in same:
                n.update(kind=kind, published_iso=p["published_iso"], source_url=p["url"])
        else:
            notices.append({"kind": kind, "title": title, "published_iso": p["published_iso"],
                            "source_url": p["url"], "summary": p["text"].split("\n", 1)[-1].strip()})


def sale_post(key, item, records):
    """Require a verified author, matching edition and ticket wording before image analysis."""
    for row in records:
        if not isinstance(row, dict) or row.get("event_date_iso") != item["event_date_iso"]:
            continue
        name = row.get("event_name")
        if not isinstance(name, str) or events.identity(key, name, events.iso_day(item["event_date_iso"])) != item["_id"]:
            continue
        url = row.get("ticket_post_url") or row.get("source_url")
        address = x_mirror.parse_post(url)
        if not address:
            continue
        if key == "other":
            origin = x_mirror.parse_post(item.get("source_url"))
            if not origin or origin[0] != address[0]:
                continue
        elif not notice_media.is_official(key, url):
            continue
        post = x_mirror.read_post(url)
        if not post or not post["images"] or not post["published_iso"]:
            continue
        text = events.compact(post["text"])
        if not re.search(r"티켓|입장권|사전예매|사전등록|チケット|カタログ|入場券|ticket", text):
            continue
        if key == "other":
            if events.compact(name) not in text:
                continue
        elif key == "kemoket":
            if "新春けもケット結" not in text:
                continue
        elif key == "howlsoup":
            if not re.search(r"(?:하울수프|하울스프|howlsoup)" + item["_id"].split(":")[1] + r"(?!\d)", text):
                continue
        elif item["event_date_iso"][:4] not in text:
            continue
        return post
    return None
