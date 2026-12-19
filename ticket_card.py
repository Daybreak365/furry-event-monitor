"""Ticket layout for Discord. Coordinates are in a 2× grid for readable previews."""
import io
import os
import re
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

KST = timezone(timedelta(hours=9))
TYPES = {
    "merch": "굿즈 안내", "map": "부스 배치도", "entry": "입장 안내", "fursuit": "퍼슈트 안내",
    "schedule": "일정 변경", "volunteer": "봉사자 모집", "booth": "부스 안내",
    "program": "프로그램", "general": "행사 안내", "ticket": "예매 안내",
}


@lru_cache(maxsize=2)
def _font_path(bold):
    weight = "Bold" if bold else "Regular"
    paths = [
        f"/usr/share/fonts/opentype/noto/NotoSansCJK-{weight}.ttc",
        f"/usr/share/fonts/noto-cjk/NotoSansCJK-{weight}.ttc",
        f"/usr/share/fonts/truetype/noto/NotoSansKR-{weight}.ttf",
        "C:/Windows/Fonts/malgunbd.ttf" if bold else "C:/Windows/Fonts/malgun.ttf",
        "/System/Library/Fonts/AppleSDGothicNeo.ttc",
    ]
    for path in paths:
        if Path(path).is_file():
            return path
    raise RuntimeError("한글 폰트가 필요합니다. Ubuntu에서는 fonts-noto-cjk를 설치하세요.")


@lru_cache(maxsize=48)
def _font(size, bold=False):
    path = _font_path(bold)
    # Noto's second face in the CJK collection uses Korean glyph shapes.
    return ImageFont.truetype(path, size, index=1 if path.endswith(".ttc") else 0)


def _clean(value):
    return " ".join(str(value or "")[:600].split())


def _prefix(value, font, width):
    """Longest fitting prefix, including when there are no word boundaries."""
    lo, hi = 0, len(value)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if font.getlength(value[:mid]) <= width:
            lo = mid
        else:
            hi = mid - 1
    return value[:lo]


def _two_lines(text, font, width):
    first = _prefix(text, font, width)
    if (len(text) > len(first) and not text[len(first)].isspace()
            and " " in first[len(first) // 2:]):
        first = first.rsplit(" ", 1)[0]
    return first, text[len(first):].strip()


def _day(value):
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def _dates(item):
    first, last = _day(item.get("event_date_iso")), _day(item.get("event_end_date_iso"))
    if not first:
        return "개최일 미확인"

    def label(d):
        return f"{d.day}. ({'월화수목금토일'[d.weekday()]})"

    result = f"{first.year}. {first.month}. " + label(first)
    if last and last > first:
        result += "–"
        if last.year != first.year:
            result += f"{last.year}. "
        if (last.year, last.month) != (first.year, first.month):
            result += f"{last.month}. "
        result += label(last)
    return result


def dday(item):
    today = datetime.now(KST).date()
    for key, word, same_day in (("ticket_start_iso", "예매", "오늘 예매 오픈"),
                                ("event_date_iso", "개최", "오늘 개최")):
        day = _day(item.get(key))
        if day and day >= today:
            return same_day if day == today else f"{word} D-{(day - today).days}"
    end = _day(item.get("event_end_date_iso"))
    return "행사 진행 중" if end and end >= today else "새 공지"


def _facts(records):
    if not isinstance(records, list):
        return []
    return [(_clean(row.get("label")), _clean(row["value"])) for row in records
            if isinstance(row, dict) and _clean(row.get("value"))][:2]


def _photo(raw):
    if not raw:
        return None
    try:
        with Image.open(io.BytesIO(raw), formats=("JPEG", "PNG", "WEBP")) as image:
            if image.width * image.height > 12_000_000:
                return None
            # A matched product has already been cropped. Never trim its edges a second time.
            return ImageOps.contain(image.convert("RGBA"), (500, 194), Image.Resampling.LANCZOS)
    except (OSError, TypeError, ValueError, Image.DecompressionBombError):
        return None


class _Card:
    def __init__(self, light, japanese, urgent):
        if light:
            base, self.panel, self.line = "#FFFFFF", "#EDF3FA", "#CDD9E8"
            self.fg, self.sub, self.bar = "#112039", "#51647D", "#8CA1BB"
            self.accent = "#B82032" if urgent else "#994D00" if japanese else "#036998"
        else:
            base, self.panel, self.line = "#121D2F", "#19273B", "#344358"
            self.fg, self.sub, self.bar = "#F8FAFF", "#ABBCD1", "#6B8099"
            self.accent = "#FF878B" if urgent else "#FFB747" if japanese else "#58CEFF"
        self.badge = "#FF878B" if urgent else "#FFB747" if japanese else "#58CEFF"
        self.image = Image.new("RGBA", (1760, 770), base)
        self.draw = ImageDraw.Draw(self.image)
        self.draw.rectangle((1214, 0, 1760, 770), fill=self.panel)
        self.draw.rounded_rectangle((0, 0, 1759, 769), radius=48, outline=self.line, width=3)
        for y in range(38, 728, 28):
            self.draw.line((1214, y, 1214, y + 14), fill=self.bar, width=4)

    def text(self, x, y, width, value, size, color=None, *, bold=False, center=False):
        """Fit a vertically centered line before resorting to an ellipsis."""
        value = _clean(value)
        minimum = min(size, max(34, int(size * .72)))
        for pt in range(size, minimum - 1, -3):
            font = _font(pt, bold)
            if font.getlength(value) <= width:
                break
        else:
            value = _prefix(value, font, width - font.getlength("…")).rstrip() + "…"
        left, top, right, bottom = font.getbbox(value)
        if center:
            x += (width - right + left) // 2
        self.draw.text((x - left, y - (bottom + top) // 2), value, font=font, fill=color or self.fg)
        return x + right - left

    def heading(self, eyebrow, title, preview):
        d, color = self.draw, self.accent
        for x, y in ((81, 91), (92, 81), (105, 81), (116, 91)):
            d.ellipse((x - 5, y - 7, x + 5, y + 7), fill=color)
        d.polygon([(83, 107), (94, 93), (103, 93), (115, 107)], fill=color)
        for x in (91, 106):
            d.ellipse((x - 9, 100, x + 9, 115), fill=color)
        end = self.text(143, 94, 850 if preview else 990, eyebrow, 43, color, bold=True)
        if preview:
            d.rounded_rectangle((end + 30, 65, end + 175, 123), 13, outline=self.bar, width=2)
            self.text(end + 30, 94, 145, "테스트", 32, self.sub, bold=True, center=True)
        self.text(72, 210, 1070, title, 93, bold=True)

    def context(self, item, notice):
        # Calendar and venue icons are drawn explicitly to avoid emoji font dependencies.
        d, color = self.draw, self.accent
        d.rounded_rectangle((77, 312, 120, 350), radius=7, outline=color, width=4)
        d.line((78, 324, 119, 324), fill=color, width=4)
        for x in (88, 108):
            d.line((x, 306, x, 318), fill=color, width=4)
        for x, y in ((89, 333), (98, 333), (107, 333), (89, 341), (98, 341)):
            d.ellipse((x - 2, y - 2, x + 2, y + 2), fill=color)
        d.arc((80, 394, 117, 431), 150, 390, fill=color, width=4)
        d.line([(83, 421), (89, 430), (98, 440), (108, 430), (114, 421)], fill=color, width=4)
        d.ellipse((92, 405, 105, 418), outline=color, width=4)
        days = _clean(notice.get("date_text")) or _dates(item)
        # A notice can refer to e.g. a 13:00 gathering inside a 12:00–16:00 event.
        # Keep the event's opening time out of the notice-specific instructions.
        hours = "" if notice else _clean(item.get("event_time")).replace("-", "–")
        if notice and not notice.get("date_text"):
            days = "행사일   " + days
        self.text(154, 330, 989, days + ("   |   " + hours if hours else ""), 50, bold=True)
        venue = notice.get("venue") or item.get("venue")
        if not venue:
            venue = re.split(r"\s+·\s+", _clean(item.get("event_date_venue")))[-1]
        self.text(154, 417, 989, venue or "장소 미확인", 50)

    def notes(self, rows, summary):
        self.draw.line((72, 501, 1144, 501), fill=self.line, width=3)
        if rows:
            for index, (key, text) in enumerate(rows):
                y = 625 if len(rows) == 1 else 582 + 87 * index
                self.text(72, y, 262, key, 43, self.sub, bold=True)
                self.text(360, y, 784, text, 47)
        else:
            text = _clean(summary) or "자세한 내용은 공식 공지에서 확인해 주세요."
            first, tail = _two_lines(text, _font(45), 1070)
            self.text(72, 582 if tail else 625, 1070, first, 45)
            if tail:
                self.text(72, 660, 1070, tail, 45)

    def products(self, items, crops):
        visible = items[:3]
        width = (1072 - (len(visible) - 1) * 22) // len(visible)
        for i, product in enumerate(visible):
            x = 72 + i * (width + 22)
            self.draw.rounded_rectangle((x, 299, x + width, 647), radius=28, fill=self.panel)
            photo = _photo(crops[i]) if i < len(crops) else None
            if photo:
                photo.thumbnail((width - 32, 194), Image.Resampling.LANCZOS)
                self.image.alpha_composite(photo, (x + (width - photo.width) // 2, 314 + (194 - photo.height) // 2))
            else:
                self.text(x, 395, width, f"{i + 1:02}", 64, self.accent, bold=True, center=True)
            self.text(x + 12, 541, width - 24, product["name"], 42, center=True)
            self.text(x + 12, 602, width - 24, product.get("price") or "가격 미확인", 46, bold=True, center=True)
        self.text(72, 697, 1072, "전체 품목과 구매 조건은 공식 공지에서 확인", 39, self.sub)

    def stub(self, badge, side):
        self.draw.rounded_rectangle((1268, 61, 1705, 187), radius=26, fill=self.badge)
        self.text(1282, 123, 409, badge, 61, "#101B29", bold=True, center=True)
        for index, (label, value) in enumerate(side):
            y = 266 + index * 189 if len(side) > 1 else 339
            self.text(1268, y, 436, label, 42, self.sub)
            first, tail = _two_lines(_clean(value), _font(43, True), 436)
            if tail:
                self.text(1268, y + 62, 436, first, 43, bold=True)
                self.text(1268, y + 115, 436, tail, 43, bold=True)
            else:
                self.text(1268, y + 77, 436, value, 57, bold=True)
        x = 1268
        for i, w in enumerate("241312412151123124132311421225123313153211"):
            width = int(w) * 2
            self.draw.rectangle((x, 660, x + width, 710), fill=self.bar)
            x += width + 4 + 2 * (i % 3)

    def png(self):
        mask = Image.new("L", self.image.size)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, 1759, 769), radius=48, fill=255)
        for y in (0, 770):
            ImageDraw.Draw(mask).ellipse((1186, y - 28, 1242, y + 28), fill=0)
        self.image.putalpha(mask)
        output = io.BytesIO()
        self.image.save(output, "PNG")
        return output.getvalue()


def render(task, item, theme_name=None, crops=()):
    """Return one card without mutating the event or accessing the network."""
    theme = theme_name or os.getenv("CARD_THEME", "dark")
    japanese = task.get("key") == "kemoket"
    notice = item.get("notice") or {}
    kind = notice.get("kind")
    event = _clean(item.get("event_name")) or task.get("label") or "행사 안내"
    heading = "일본 동인 행사" if japanese else "국내 퍼리 행사"
    category = TYPES.get(kind, "행사 안내")
    preview = item.get("_preview") or str(item.get("_fingerprint", "")).startswith("sample_")
    card = _Card(theme.lower() == "light", japanese, notice.get("urgent") is True)
    card.heading(event if notice else heading, (notice.get("title") or category) if notice else event, preview)
    products = notice.get("products")
    if not isinstance(products, list):
        products = []
    if kind == "merch" and products and all(isinstance(p, dict) and p.get("name") for p in products[:3]):
        card.products(products, tuple(crops or ()))
    else:
        card.context(item, notice)
        card.notes(_facts((notice or item).get("rows")), notice.get("summary") or item.get("details"))

    side = _facts((notice or item).get("side"))
    badge = notice.get("badge")
    if not notice or kind == "ticket":
        badge = badge or dday(item)
        sale = item.get("ticket_start") or item.get("ticket_start_iso") or "미확인"
        if not side:
            side = [("일반 입장료", item.get("price") or "미확인"), ("예매 시작", sale)]
            if item.get("ticket_start_iso"):
                side.reverse()
    elif not side:
        side = [("공지 유형", category)] if badge and badge != category else []
        published = _day(notice.get("published_iso"))
        if published:
            side.append(("공지일", f"{published.year}. {published.month}. {published.day}."))
        if not side:
            side = [("자세한 내용", "공식 공지 참고")]
    card.stub(badge or category, side)
    return card.png()
