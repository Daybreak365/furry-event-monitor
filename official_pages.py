"""Read a small allowlist of organiser and venue pages for collection previews."""
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from functools import lru_cache
from html.parser import HTMLParser
from unicodedata import normalize

import requests


SOURCES = {
    "other": ("https://sites.google.com/view/gwangjupaws",),
    "furryjoa": ("https://www.furryjoa.com/",),
    "howlsoup": ("https://suwonmesse.com/event_document/?mod=document&uid=705",),
    "furst": ("https://furst-class.com/register/", "https://furst-class.com/2026event"),
    "furraid": ("https://www.furraid.kr/", "https://en.furraid.kr/"),
    "kemoket": ("https://skypalette.jp/kemoket/general.html",
                "https://skypalette.jp/kemoket/gaiyou.html"),
}

MAX_BYTES = 2 * 1024 * 1024  # The venue's page includes about 1.4 MB of inline styles.
MAX_CHARS = 2800


class _Text(HTMLParser):
    ignore = {"head", "script", "style", "nav", "noscript", "svg", "template", "footer"}

    def __init__(self):
        super().__init__()
        self.parts = []
        self.images = []
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.ignore:
            self.depth += 1
        if tag == "img" and not self.depth:
            attributes = dict(attrs)
            if attributes.get("src"):
                self.images.append((attributes.get("alt") or "", attributes["src"]))

    def handle_endtag(self, tag):
        if tag in self.ignore:
            self.depth = max(0, self.depth - 1)

    def handle_data(self, data):
        if not self.depth:
            self.parts.append(data)


@lru_cache(maxsize=12)
def read_html(url: str) -> str:
    """Reuse the same official document for the search and the poster within a run."""
    if not any(url in urls for urls in SOURCES.values()):
        return ""
    try:
        with requests.get(url, stream=True, timeout=(8, 10), allow_redirects=False) as resp:
            mime = resp.headers.get("Content-Type", "").split(";")[0].strip().lower()
            if resp.status_code != 200 or mime not in {"text/html", "application/xhtml+xml"}:
                return ""
            body = bytearray()
            for chunk in resp.iter_content(65536):
                body.extend(chunk)
                if len(body) > MAX_BYTES:
                    return ""
        return body.decode("utf-8-sig")
    except (requests.RequestException, ValueError):
        return ""


def page_content(url: str) -> tuple[str, list[tuple[str, str]]]:
    try:
        parser = _Text()
        parser.feed(read_html(url))
        parser.close()
        text = " ".join(" ".join(parser.parts).split())
        return (text[:MAX_CHARS] if len(text) >= 30 else ""), parser.images
    except (ValueError, AssertionError):
        # An unavailable or malformed page must not prevent the usual search.
        return "", []


def _read(url: str) -> str:
    return page_content(url)[0]


def fetch_pages(key: str) -> dict[str, str]:
    urls = SOURCES.get(key, ())
    if not urls:
        return {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        return {url: text for url, text in zip(urls, pool.map(_read, urls)) if text}


_CLOCK = r"((?:[01]\d|2[0-3]):[0-5]\d)"
_HOURS = _CLOCK + r"\s*[-~–]\s*" + _CLOCK


def _parse(key: str, text: str) -> dict | None:
    hours = price = None
    if key == "furryjoa":
        match = re.search(
            r"FURRYJOA\s+(\d{4}).{0,120}?\1년\s*(\d{1,2})월\s*(\d{1,2})일?"
            r"\s*[-~–—]\s*(\d{1,2})일\s+([가-힣A-Za-z ]{1,30}?센터)", text, re.I)
        if not match:
            return None
        year, month, first, last = map(int, match.groups()[:4])
        start, end = date(year, month, first), date(year, month, last)
        name, venue = f"퍼리조아 {year}", match[5]
    elif key == "howlsoup":
        match = re.search(r"하울수프\s*(\d+)\s+개최기간\s*:\s*([\d-]{10})\s*~\s*([\d-]{10})", text)
        hall = re.search(r"개최 장소\s*:\s*(HALL\s*\d+)", text, re.I)
        if not match or not hall:
            return None
        start, end = date.fromisoformat(match[2]), date.fromisoformat(match[3])
        name, venue = f"하울수프 {match[1]}", f"수원메쎄 {hall[1]}"
        hours = re.search(r"관람시간\s*:\s*" + _HOURS, text)
        price = re.search(r"입장료\s*:\s*사전[ㆍᆞ·]현장등록\s*:\s*([\d,]+원)", text)
    elif key == "kemoket":
        match = re.search(r"開催日\s*(\d{4})年\s*(\d{1,2})月\s*(\d{1,2})日?", text)
        if not (match and "新春けもケット結" in text and "TRC 東京流通センター" in text):
            return None
        start = end = date(*map(int, match.groups()))
        if (start.year, start.month) != (2027, 1):
            return None
        name, venue = "신춘 케모켓 결 (新春けもケット結)", "TRC 東京流通センター"
        hours = re.match(r"\s*(?:\([月火水木金土日]\))?\s*" + _HOURS, text[match.end():])
    else:
        return None

    if end < start:
        return None
    item = {"event_name": name, "event_date_iso": start.isoformat(),
            "event_end_date_iso": end.isoformat(), "venue": venue}
    if hours:
        item["event_time"] = f"{hours[1]}-{hours[2]}"
    if price:
        item["price"] = price[1]
    return item


def listed_event(key: str, pages: dict[str, str]) -> dict | None:
    """Only extract complete listings with explicit dates from a known page layout."""
    for url in SOURCES.get(key, ()):
        if url not in pages:
            continue
        text = " ".join(normalize("NFKC", pages[url]).split())
        try:
            event = _parse(key, text)
        except ValueError:  # Invalid calendar date.
            continue
        if event:
            return {**event, "source_url": url}
    return None
