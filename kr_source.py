"""Edition-specific official notices and posters from the pages used by the event scan."""
import re

import official_pages


# Verified organizer posts for HowlSoup 27 only. These URLs are discovery seeds.
HOWLSOUP_POSTS = (
    "https://x.com/HowlSoup/status/2128795647780483535",  # 귀가택배
    "https://x.com/HowlSoup/status/2130225876608725404",  # 입장 특전
    "https://x.com/HowlSoup/status/2133487381055472005",  # 특별 굿즈
)


def howlsoup_tickets() -> dict:
    """HowlSoup 27 only. The organizer's second and third images give prices and hours."""
    # The venue summary conflates the basic and walk-up tiers. Public entry starts
    # with early+ at 10:00. The basic price buys noon entry, not early+ admission.
    return {
        "event_name": "하울수프 27", "venue": "수원메쎄 HALL 2",
        "event_date_iso": "2027-01-16", "event_end_date_iso": "2027-01-16",
        "event_time": "10:00-17:00", "price": "20,000원",
        "source_url": "https://x.com/HowlSoup/status/2125152441775612381",
        "sale_notice": "2026-11-24", "ticket_start_iso": "2026-12-19", "ticket_time": "00:00",
        "booking_url": "https://witchform.com/payform/?uuid=HSHKGSFEEK",
        "rows": [{"label": "기본 입장", "value": "12:00 · 사전 예매"},
                 {"label": "예매 마감", "value": "1월 5일 23:00"}],
        "details": "윗치폼에서 2027년 1월 5일 23:00까지 예매합니다. "
                   "얼리+ 10:00 25,000원, 얼리 11:00 23,000원, 기본 12:00 20,000원, "
                   "현장 13:00 25,000원입니다. 퍼슈터 옵션은 입장권과 별도로 10,000원입니다.",
    }


# Keep poster matching independent from other images on the same page (e.g. site logos).
_EDITIONS = {
    "howlsoup": ("하울수프 27", "행사",
                  r"https://(?:d70o0vfgysr3u\.cloudfront\.net|suwonmesse\.com)"
                  r"/wp-content/uploads/kboard_thumbnails/[\w./-]+\.(?:jpg|jpeg|png|webp)"),
    "furryjoa": ("퍼리조아 2027", "퍼리조아 2027 포스터",
                  r"https://www\.funzinnu\.com/cdn/furryjoaMedia/ss27/[\w.-]+\.(?:jpg|jpeg|png|webp)"),
}


def _listing(key):
    if key not in _EDITIONS:
        return None, "", []
    url = official_pages.SOURCES[key][0]
    text, images = official_pages.page_content(url)
    event = official_pages.listed_event(key, {url: text})
    name, label, pattern = _EDITIONS[key]
    if not event or event["event_name"] != name:
        return None, "", []
    posters = [src for alt, src in images if alt.strip() == label and re.fullmatch(pattern, src, re.I)]
    return event, text, posters[:1]


def poster(key: str) -> tuple[str, list[str]]:
    event, _, images = _listing(key)
    return (event["source_url"] if event else ""), images


def collect(key: str) -> list[dict]:
    event, text, images = _listing(key)
    if not event:
        return []
    if key == "howlsoup":
        ticket = howlsoup_tickets()
        if event["event_date_iso"] != ticket["event_date_iso"]:
            return []
        return [dict(kind="entry", title="입장권별 가격과 입장 시간", badge="입장 안내",
                     source_url=ticket["source_url"], published_iso=ticket["sale_notice"],
                     image_urls=[], summary=ticket["details"],
                     rows=[{"label": "기본 입장", "value": "12:00 · 20,000원"},
                           {"label": "현장 구매", "value": "13:00 · 25,000원"}],
                     side=[ticket["rows"][1], {"label": "퍼슈터 옵션", "value": "+10,000원"}])]

    # The FurryJoA page doesn't state its publication date.
    notice = {"source_url": event["source_url"], "image_urls": images, "published_iso": ""}
    theme = re.search(r"2027 테마\s*:\s*([가-힣 ]{2,32})\s+제\d+회", text)
    if not theme or "테마 의상은 필수가 아니" not in text or "퍼슈트, 코스프레, 바운딩" not in text:
        return []
    name = theme[1].strip()
    return [dict(notice, kind="general", title="행사 테마와 참가 복장 안내", badge="복장 안내",
                 summary=f"2027년 테마는 ‘{name}’입니다. 테마 의상 없이도 참가할 수 있습니다.",
                 rows=[{"label": "행사 테마", "value": name},
                       {"label": "참가 예시", "value": "퍼슈트·코스프레·바운딩"}],
                 side=[{"label": "테마 의상", "value": "선택 사항"},
                       {"label": "일상복", "value": "참가 가능"}])]
