"""Normalize organizer announcements independently from general admission changes."""
from hashlib import sha256
from urllib.parse import urlsplit

import events
import kemoket_source
import kr_source
import notice_media
import x_mirror

KINDS = {
    "merch": "공식 굿즈", "map": "부스 배치도·목록", "entry": "입장 안내",
    "fursuit": "퍼슈트", "schedule": "일정 변경", "booth": "부스 모집",
    "volunteer": "자원봉사", "program": "프로그램", "general": "기타 안내",
}
SOURCE_KEYS = {"howlsoup:27", "furryjoa:2027", "kemoket:2027-spring"}


def plain(value, limit=120):
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())[:limit]


def facts(value):
    if not isinstance(value, list):
        return []
    return [{"label": plain(row.get("label"), 12), "value": plain(row["value"], 72)}
            for row in value if isinstance(row, dict) and plain(row.get("value"))][:2]


def normalize(key, event, raw, today, *, direct=False):
    if not isinstance(raw, dict):
        return None
    source = events.clean_url(plain(raw.get("source_url"), 900))
    title = plain(raw.get("title"), 90)
    kind = plain(raw.get("kind"))
    if not source or not title or "officialgoods.html" in source.lower():
        return None
    if not notice_media.is_official(key, source):
        # Discovery can still link to another organizer. Never fetch arbitrary domains.
        if key != "other" or urlsplit(event["source_url"]).hostname != urlsplit(source).hostname:
            return None
        if x_mirror.parse_post(source):
            organizer = x_mirror.parse_post(event["source_url"])
            if not organizer or x_mirror.parse_post(source)[0] != organizer[0]:
                return None
    if kind not in KINDS:
        kind = "general"
    published = plain(raw.get("published_iso"))
    day = events.iso_day(published)
    if day and day > today:
        return None
    notice = {
        "kind": kind, "title": title, "source_url": source,
        "published_iso": published if day else "", "summary": plain(raw.get("summary"), 480),
        "badge": plain(raw.get("badge"), 16) or KINDS[kind],
        "rows": facts(raw.get("rows")), "side": facts(raw.get("side")),
        "urgent": raw.get("urgent") is True and kind == "schedule",
        "products": [], "image_urls": [], "_direct": direct,
    }
    if direct:
        for field in ("date_text", "venue"):
            notice[field] = plain(raw.get(field))
    if isinstance(raw.get("image_urls"), list):
        for value in raw["image_urls"][:10]:
            if url := events.clean_url(plain(value, 1400)):
                notice["image_urls"].append(url)
    if kind == "merch" and isinstance(raw.get("products"), list):
        for product in raw["products"]:
            if isinstance(product, dict) and (name := plain(product.get("name"), 50)):
                notice["products"].append({"name": name, "price": plain(product.get("price"), 32)})
    # A translated title, a tracking tag or a changed description isn't a new publication.
    page = urlsplit(source)
    canonical = events.comparable("booking_url", source)
    if page.hostname in ("x.com", "twitter.com", "www.x.com", "www.twitter.com"):
        address = x_mirror.parse_post(source)
        if not address:
            return None
        if not direct:
            post = x_mirror.read_post(source)
            if not post:
                return None
            notice.update(source_url=post["url"], image_urls=post["images"],
                          published_iso=post["published_iso"])
        canonical = "x/" + address[1]
    identity = [event["_id"], kind, canonical]
    # A news index can host multiple announcements without individual permalinks.
    # For the fixed, edition-specific pages use the same key even when a search
    # omits a date or a direct fetch temporarily fails.
    if (not direct and not page.query and not page.fragment and
            page.path.rstrip("/") in {"", "/kemoket", "/news", "/notice"} and
            not (event["_id"] == "furryjoa:2027" and kind == "general")):
        identity.extend([notice["published_iso"], events.compact(plain(raw.get("original_title"), 150))])
    notice["_uid"] = sha256("\n".join(identity).encode()).hexdigest()[:24]
    return notice


def attach(key, event, today):
    """The source-specific listing wins over a paraphrase of the same posting."""
    event["rows"] = facts(event.get("rows"))
    direct = []
    if event["_id"] in SOURCE_KEYS:
        try:
            direct = kemoket_source.collect() if key == "kemoket" else kr_source.collect(key)
        except (ValueError, OSError, AssertionError) as exc:
            print(f"[{key}] 공지 직접 조회 실패 ({type(exc).__name__}) · 검색 결과 사용")
    by_id = {}
    sale = x_mirror.parse_post(event.get("source_url")) if event.get("ticket_start_iso") else None
    for trusted, records in ((True, direct), (False, event.get("notices", []))):
        for raw in records:
            note = normalize(key, event, raw, today, direct=trusted)
            if not note:
                continue
            if not trusted and key == "kemoket" and kemoket_source.same_list(note, direct):
                continue
            # The ticket and the admission table can be one and the same X post.
            if sale and sale == x_mirror.parse_post(note["source_url"]) and note["kind"] in ("entry", "general"):
                if trusted:
                    event["ticket_summary"] = note["summary"]
                continue
            if trusted and key == "howlsoup" and event.get("sale_notice", "") > note["published_iso"]:
                continue
            by_id.setdefault(note["_uid"], note)
    event["notices"] = list(by_id.values())
    # Do not also send the legacy date-only card for a full, separately tracked post.
    for n in event["notices"]:
        field = n["kind"] + "_notice"
        if field in events.NOTICE_LABELS and (not n["published_iso"] or event.get(field, "") <= n["published_iso"]):
            event.pop(field, None)


def notice_item(event, note):
    return {**event, "notice": note, "title": note["title"], "booking_url": "",
            "source_url": note["source_url"], "details": note["summary"]}


def previews(entries):
    """At most one piece of merchandise, a floor plan, a general guide and a ticket."""
    cards = []
    for kinds in (("merch",), ("map",), ("fursuit", "entry", "general", "program", "booth",
                                        "volunteer", "schedule")):
        options = [(key, task, notice_item(event, n)) for key, task, event in entries
                   for n in event["notices"] if n["kind"] in kinds]
        if options:
            cards.append(max(options, key=lambda o: (o[2]["notice"]["_direct"],
                             -kinds.index(o[2]["notice"]["kind"]), o[2]["notice"]["published_iso"])))
    if entries:
        cards.append(min(entries, key=lambda o: (o[0] not in ("howlsoup", "furryjoa"),
                                                  o[2]["event_date_iso"])))
    return cards
