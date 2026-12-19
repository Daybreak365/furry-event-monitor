"""Read the Jan 2027 organizer's own links and announcements before search fallback."""
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from unicodedata import normalize
from urllib.parse import urljoin, urlsplit

import notice_media
from official_pages import _Text

BASE = "https://skypalette.jp/kemoket/"
LIST = BASE + "list.html"
SUITS = BASE + "kgrm.html"
EDITION = "新春けもケット結"


def check_admission(event, pages):
    """A placeholder for general attendees is not proof that admission is on sale."""
    info = pages.get(BASE + "general.html", "")
    if "調整中です" not in info or re.search(r"チケット|カタログ|販売開始|購入はこちら", info):
        return
    landing = {BASE, BASE + "general.html", BASE + "gaiyou.html", BASE + "index.html"}

    def is_landing(field):
        addr = urlsplit(event.get(field, ""))
        return addr._replace(fragment="", query="").geturl() in landing

    if is_landing("booking_url"):
        event.pop("booking_url")
    if not event.get("booking_url") and is_landing("source_url"):
        for field in ("price", "ticket_start_iso", "ticket_time", "sale_notice"):
            event.pop(field, None)
        event["ticket_start"] = "일정 미확인"


def same_list(note, direct):
    """Different labels or a guessed URL can refer to the same single character list."""
    if not any(n.get("source_url") == BASE + "kgrm2.html" for n in direct):
        return False
    url = urlsplit(note["source_url"])
    if url.hostname not in ("skypalette.jp", "www.skypalette.jp"):
        return False
    title = note["title"].replace(" ", "")
    return (url.path == "/kemoket/kgrm2.html" or
            (url.path == "/kemoket/kigurumi.html" and "목록" in title))


def _page(url):
    # Only the three constants above are fetched. Ignore links from stalls and ads.
    if url not in (LIST, SUITS, BASE):
        return ""
    response = notice_media._read(url, {"text/html", "application/xhtml+xml"}, 1024 * 1024)
    if not response:
        return ""
    try:
        # The site declares Shift-JIS in some headers but serves UTF-8.
        html = response[1].decode("utf-8-sig")
    except UnicodeError:
        return ""
    html = re.sub(r"<!--.*?-->|<script\b[^>]*>.*?</script>", "", html, flags=re.S | re.I)
    # The current edition on list.html is only present in the sharing metadata.
    if not re.search(r'data-text=["\'][^"\']*2027年1月\d+日[^"\']*新春けもケット\s*結', html):
        return ""
    return html


def _visible(html):
    parser = _Text()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, AssertionError):
        return ""
    return re.sub(r"\s", "", normalize("NFKC", "".join(parser.parts)))


def _published(home, label):
    # Generic page refreshes and application deadlines are not publication dates.
    match = re.search(r"(\d{4}/\d\d/\d\d):■" + EDITION + label + "を?公開", home)
    if match:
        try:
            return date.fromisoformat(match[1].replace("/", "-")).isoformat()
        except ValueError:
            pass
    return ""


def _fact(label, value):
    return {"label": label, "value": value}


def _layout(html, home):
    links = re.findall(r'<a\s+[^>]*?href=["\']([^"\']+)["\'][^>]*>\s*配置全体図\s*</a>', html, re.I)
    images = [urljoin(LIST, href) for href in links if re.fullmatch(
        r"(?:\./)?img/map_[a-zA-Z0-9_-]+\.(?:jpe?g|png|webp)(?:\?[\w=&-]+)?", href)]
    if not images:
        return None
    text = _visible(html[:20000])
    count = re.search(r"参加サークル:(\d+)サークル", text)
    side = [_fact("배치도", "전체 도면")]
    blocks = re.findall(r'href="#([a-z])"', html.split("配置全体図")[0])
    if len(blocks) > 1 and "".join(blocks) == "abcdefghijklmnopqrstuvwxyz"[:len(blocks)]:
        side = [_fact("배치 구역", f"{blocks[0].upper()}~{blocks[-1].upper()} 블록")]
    if count:
        side.insert(0, _fact("참가 서클", f"{count[1]}팀"))
    return {
        "kind": "map", "title": "서클 목록과 부스 배치도 공개", "badge": "배치도",
        "summary": "공식 서클 목록에서 부스 번호를 찾고 전체 배치도에서 위치를 확인하세요.",
        "source_url": LIST, "image_urls": images[:1], "side": side,
        "published_iso": _published(home, "参加サークルリスト"),
        "rows": [_fact("부스 번호", "공식 서클 목록에서 확인"),
                 _fact("구역별 확대", "공식 페이지에서 확인")] if "分断させた会場図" in text else [],
    }


def _fursuit(html, home):
    text = _visible(html)
    if EDITION not in text or "着ぐるみ交流エリア参加案内" not in text:
        return None
    hours = re.search(r"着ぐるみ参加可能時間(\d\d?:\d\d)[~〜-](\d\d?:\d\d)", text)
    cost = re.search(r"着ぐるみ参加費\(更衣室利用料込み\):([\d,]+)円", text)
    rows, side = [], []
    if "入場料、撮影登録は特にありません" in text:
        rows.append(_fact("관람·촬영", "행사 입장 후 추가 요금 없음"))
    if cost:
        rows.append(_fact("퍼슈트 착용", f"{cost[1]}엔 별도 · 탈의실 포함"))
    if hours:
        side.append(_fact("착용 참가 예정", f"{hours[1]}–{hours[2]}"))
    if "交流エリアは第二展示室2階(F室)にて展開予定" in text:
        side.append(_fact("예정 장소", "제2전시실 2층 F실"))
    facts = [f"{f['label']} {f['value']}" for f in rows + side]
    return {
        "kind": "fursuit", "title": "퍼슈트 교류 구역 안내", "badge": "참가 안내",
        "summary": " · ".join(facts) or "일반 관람과 퍼슈트 착용 참가 조건은 공식 안내를 확인하세요.",
        "published_iso": _published(home, "着ぐるみエリア参加案内"),
        "source_url": SUITS, "image_urls": [], "rows": rows, "side": side,
    }


def collect() -> list[dict]:
    with ThreadPoolExecutor(max_workers=2) as pool:
        layout, guide, index = pool.map(_page, (LIST, SUITS, BASE))
    home = _visible(index)
    notices = [_layout(layout, home), _fursuit(guide, home)]
    published = _published(home, "着ぐるみ参加キャラクターリスト")
    if published and re.search(r'href=["\'](?:\./)?kgrm2\.html["\']', index):
        notices.append({
            "kind": "general", "title": "퍼슈트 참가 캐릭터 목록 공개", "badge": "목록 공개",
            "summary": "교류 구역에 참가하는 캐릭터 목록을 공식 페이지에서 확인하세요.",
            "published_iso": published, "source_url": BASE + "kgrm2.html", "image_urls": [],
        })
    return [notice for notice in notices if notice]
