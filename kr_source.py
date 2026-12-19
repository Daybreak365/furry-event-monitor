"""Edition-specific official notices and posters from the pages used by the event scan."""
import re

import official_pages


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
    # Neither page states a publication date. Never convert the event date into one.
    notice = {"source_url": event["source_url"], "image_urls": images, "published_iso": ""}
    if key == "howlsoup":
        closing = re.search(r"입장 마감\s*:\s*((?:[01]\d|2[0-3]):[0-5]\d)", text)
        if not closing or not event.get("price") or not event.get("event_time"):
            return []
        price, cutoff = event["price"], closing[1]
        return [dict(notice, kind="entry", title="등록 방법과 입장 마감 안내", badge="입장 안내",
                     summary=f"사전·현장 등록은 모두 {price}이며 입장은 {cutoff}에 마감합니다.",
                     rows=[{"label": "등록 방법", "value": "사전 등록 또는 현장 등록"},
                           {"label": "관람 시간", "value": event["event_time"]}],
                     side=[{"label": "입장 마감", "value": cutoff},
                           {"label": "일반 입장료", "value": price}])]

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
