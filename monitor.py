import argparse
import hashlib
import io
import json
import os
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit

import requests
from google import genai
from google.genai import types
from PIL import Image, ImageDraw, ImageFont

import events
import official_pages

STATE_FILE = Path("state.json")
KST = timezone(timedelta(hours=9))
MODEL_NAME = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
CARD_THEME = os.environ.get("CARD_THEME", "dark").strip().lower()

TASKS = [
    {
        "key": "kr_furry",
        "label": "국내 퍼리 행사",
        "accent": "#38BDF8",
        "accent_soft_dark": "#0C4A6E",
        "accent_text_dark": "#BAE6FD",
        "accent_soft_light": "#E0F2FE",
        "accent_text_light": "#0369A1",
    },
    {
        "key": "kemoket",
        "label": "케모켓 (けもケット)",
        "accent": "#F59E0B",
        "accent_soft_dark": "#78350F",
        "accent_text_dark": "#FDE68A",
        "accent_soft_light": "#FEF3C7",
        "accent_text_light": "#B45309",
    },
]

THEMES = {
    "dark": {
        "main_bg": "#0F172A",
        "stub_bg": "#162033",
        "box_bg": "#1E293B",
        "stub_box_bg": "#0F172A",
        "border": "#334155",
        "perf_line": "#475569",
        "text_primary": "#F8FAFC",
        "text_secondary": "#CBD5E1",
        "text_muted": "#94A3B8",
        "barcode": "#334155",
    },
    "light": {
        "main_bg": "#FFFFFF",
        "stub_bg": "#F8FAFC",
        "box_bg": "#F1F5F9",
        "stub_box_bg": "#FFFFFF",
        "border": "#CBD5E1",
        "perf_line": "#94A3B8",
        "text_primary": "#0F172A",
        "text_secondary": "#334155",
        "text_muted": "#64748B",
        "barcode": "#CBD5E1",
    },
}


def vertex_client() -> genai.Client:
    """Use the project's Vertex AI endpoint with Application Default Credentials."""
    project = os.getenv("GOOGLE_CLOUD_PROJECT", "").strip()
    if not project:
        raise SystemExit("GOOGLE_CLOUD_PROJECT가 없습니다. README의 Vertex AI 설정을 확인하세요.")
    return genai.Client(
        enterprise=True,  # google-genai의 Vertex AI 백엔드
        project=project,
        location=os.getenv("GOOGLE_CLOUD_LOCATION", "global"),
        http_options=types.HttpOptions(api_version="v1", timeout=90_000),
    )


def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def extract_json(raw_text: str) -> dict:
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("Vertex AI 응답이 비어 있습니다.")

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence_match:
        return json.loads(fence_match.group(1))

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return json.loads(text[start : end + 1])

    raise ValueError("Vertex AI 응답에서 JSON을 찾지 못했습니다.")


def is_valid_url(url: str) -> bool:
    return isinstance(url, str) and bool(events.clean_url(url))


def parse_iso_date(raw: str) -> date | None:
    if not raw or not isinstance(raw, str):
        return None
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", raw.strip())
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def compute_dday_badge(item: dict) -> str:
    today = datetime.now(KST).date()

    t_date = parse_iso_date(item.get("ticket_start_iso", ""))
    if t_date:
        delta = (t_date - today).days
        if delta > 0:
            return f"예매 D-{delta}"
        if delta == 0:
            return "오늘 예매 오픈"

    e_date = parse_iso_date(item.get("event_date_iso", ""))
    if e_date:
        delta = (e_date - today).days
        if delta > 0:
            return f"개최 D-{delta}"
        if delta == 0:
            return "오늘 개최"

    return "새 공지"


def load_cjk_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    candidates = (
        [
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
            "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc",
            "/usr/share/fonts/truetype/noto/NotoSansKR-Bold.ttf",
            "C:/Windows/Fonts/malgunbd.ttf",
            "/System/Library/Fonts/AppleSDGothicNeo.ttc",
        ]
        if bold
        else [
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/noto/NotoSansKR-Regular.ttf",
            "C:/Windows/Fonts/malgun.ttf",
            "/System/Library/Fonts/AppleSDGothicNeo.ttc",
        ]
    )

    linux_font_dir = Path("/usr/share/fonts")
    if linux_font_dir.exists():
        pattern = "*NotoSansCJK*Bold*.ttc" if bold else "*NotoSansCJK*Regular*.ttc"
        candidates.extend(str(p) for p in linux_font_dir.rglob(pattern))

    for path in candidates:
        if not Path(path).exists():
            continue
        if path.endswith(".ttc"):
            # Noto Sans CJK TTC: index 1은 한국어(KR) 글리프 우선, 실패 시 0 폴백
            for idx in (1, 0):
                try:
                    return ImageFont.truetype(path, size=size, index=idx)
                except OSError:
                    continue
        else:
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue

    raise RuntimeError(
        "CJK 폰트를 찾을 수 없습니다. Ubuntu에서는 'fonts-noto-cjk' 패키지를 설치해 주세요."
    )


def wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: float,
    max_lines: int | None = None,
) -> list[str]:
    clean = str(text or "").replace("\r\n", "\n").strip()
    if not clean:
        return ["미공개"]

    lines: list[str] = []
    for para in clean.split("\n"):
        para = para.strip()
        if not para:
            if lines and lines[-1] != "":
                lines.append("")
            continue

        words = para.split(" ")
        current = ""
        for word in words:
            candidate = f"{current} {word}".strip() if current else word
            if draw.textlength(candidate, font=font) <= max_width:
                current = candidate
                continue

            if current:
                lines.append(current)
                current = ""

            if draw.textlength(word, font=font) <= max_width:
                current = word
            else:
                chunk = ""
                for ch in word:
                    if draw.textlength(chunk + ch, font=font) <= max_width:
                        chunk += ch
                    else:
                        if chunk:
                            lines.append(chunk)
                        chunk = ch
                current = chunk

        if current:
            lines.append(current)

    while lines and lines[-1] == "":
        lines.pop()

    if max_lines and len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and draw.textlength(last + "…", font=font) > max_width:
            last = last[:-1]
        lines[-1] = (last + "…") if last else "…"

    return lines or ["미공개"]


def draw_lines(
    draw: ImageDraw.ImageDraw,
    lines: list[str],
    x: int,
    y: int,
    font: ImageFont.FreeTypeFont,
    fill: str,
    line_height: int,
) -> None:
    for i, line in enumerate(lines):
        if line:
            draw.text((x, y + i * line_height), line, font=font, fill=fill)


def draw_pill(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    text: str,
    font: ImageFont.FreeTypeFont,
    bg_color: str,
    fg_color: str,
    pad_x: int,
    height: int,
) -> int:
    bb = draw.textbbox((0, 0), text, font=font)
    tw = bb[2] - bb[0]
    th = bb[3] - bb[1]
    width = int(tw + pad_x * 2)
    draw.rounded_rectangle([x, y, x + width, y + height], radius=height // 2, fill=bg_color)
    draw.text(
        (x + pad_x - bb[0], y + (height - th) // 2 - bb[1]),
        text,
        font=font,
        fill=fg_color,
    )
    return width


def render_ticket_stub_card(task: dict, item: dict, theme_name: str | None = None) -> bytes:
    """안 A: 티켓 스텁형 카드 (2배 슈퍼샘플링으로 선명한 라운드·절취선 렌더링)."""
    scale = 2
    theme_key = theme_name or CARD_THEME
    t = THEMES.get(theme_key, THEMES["dark"])
    is_light = theme_key == "light"

    accent = task["accent"]
    badge_bg = task["accent_soft_light"] if is_light else task["accent_soft_dark"]
    badge_fg = task["accent_text_light"] if is_light else task["accent_text_dark"]

    # 1x 기준 치수
    W = 1040
    SPLIT_X = 684  # 좌측 메인 684px | 우측 티켓 스텁 356px
    OUTER_PAD = 12  # 투명 외곽 여백
    RADIUS = 24
    NOTCH_R = 16
    LEFT_STRIP_W = 12

    L_X = OUTER_PAD + LEFT_STRIP_W + 32
    L_W = SPLIT_X - L_X - 30
    R_X = SPLIT_X + 28
    R_W = (W - OUTER_PAD) - R_X - 28

    # 2x 스케일 폰트 로드
    f_badge = load_cjk_font(16 * scale, bold=True)
    f_meta = load_cjk_font(15 * scale, bold=False)
    f_event = load_cjk_font(20 * scale, bold=True)
    f_title = load_cjk_font(30 * scale, bold=True)
    f_label = load_cjk_font(14 * scale, bold=True)
    f_venue = load_cjk_font(19 * scale, bold=True)
    f_detail = load_cjk_font(18 * scale, bold=False)
    f_footer = load_cjk_font(14 * scale, bold=False)
    f_dday = load_cjk_font(20 * scale, bold=True)
    f_stub_val = load_cjk_font(20 * scale, bold=True)
    f_stub_price = load_cjk_font(19 * scale, bold=True)

    measure = ImageDraw.Draw(Image.new("RGBA", (1, 1)))

    event_name = str(item.get("event_name") or task["label"]).strip()
    title = str(item.get("title") or "새 공지 확인").strip()
    date_venue = str(item.get("event_date_venue") or "미공개").strip()
    ticket_start = str(item.get("ticket_start") or "미공개").strip()
    price = str(item.get("price") or "미공개").strip()
    details = str(item.get("details") or "세부 내용은 공식 출처를 확인해 주세요.").strip()
    dday_text = compute_dday_badge(item)

    # 줄바꿈 사전 계산 (2x 좌표계)
    event_lines = wrap_text(measure, event_name, f_event, L_W * scale, max_lines=2)
    title_lines = wrap_text(measure, title, f_title, L_W * scale, max_lines=3)
    venue_lines = wrap_text(measure, date_venue, f_venue, (L_W - 36) * scale, max_lines=2)
    detail_lines = wrap_text(measure, details, f_detail, (L_W - 36) * scale, max_lines=7)

    stub_inner_w = (R_W - 32) * scale
    ticket_lines = wrap_text(measure, ticket_start, f_stub_val, stub_inner_w, max_lines=4)
    price_lines = wrap_text(measure, price, f_stub_price, stub_inner_w, max_lines=4)

    # 좌측 높이 계산 (1x 기준)
    lh_event = 27
    lh_title = 40
    lh_venue = 27
    lh_detail = 27

    venue_box_h = 14 + 22 + len(venue_lines) * lh_venue + 14
    detail_box_h = 14 + 22 + len(detail_lines) * lh_detail + 14

    ly = OUTER_PAD + 28
    y_l_header = ly
    ly += 34 + 18
    y_l_event = ly
    ly += len(event_lines) * lh_event + 4
    y_l_title = ly
    ly += len(title_lines) * lh_title + 20
    y_l_venue = ly
    ly += venue_box_h + 14
    y_l_detail = ly
    ly += detail_box_h + 20
    y_l_footer = ly
    left_bottom = y_l_footer + 20 + 26

    # 우측 스텁 높이 계산 (1x 기준)
    lh_stub_val = 28
    lh_stub_price = 26
    ticket_box_h = 14 + 22 + len(ticket_lines) * lh_stub_val + 16
    price_box_h = 14 + 22 + len(price_lines) * lh_stub_price + 16

    ry = OUTER_PAD + 28
    y_r_dday = ry
    ry += 44 + 18
    y_r_ticket = ry
    ry += ticket_box_h + 14
    y_r_price = ry
    ry += price_box_h + 24
    right_bottom = ry + 48 + 24  # 하단 장식 바코드 영역

    H = max(left_bottom, right_bottom, 430) + OUTER_PAD

    # 2x 캔버스 생성
    S = scale
    img = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
    card_layer = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
    cdraw = ImageDraw.Draw(card_layer)

    card_box = [OUTER_PAD * S, OUTER_PAD * S, (W - OUTER_PAD) * S, (H - OUTER_PAD) * S]

    # 티켓 본체 배경 (좌측 메인 + 우측 스텁)
    cdraw.rectangle(card_box, fill=t["main_bg"])
    cdraw.rectangle(
        [SPLIT_X * S, OUTER_PAD * S, (W - OUTER_PAD) * S, (H - OUTER_PAD) * S],
        fill=t["stub_bg"],
    )

    # 좌측 액센트 컬러 스트라이프 + 우측 상단 얇은 액센트 바
    cdraw.rectangle(
        [OUTER_PAD * S, OUTER_PAD * S, (OUTER_PAD + LEFT_STRIP_W) * S, (H - OUTER_PAD) * S],
        fill=accent,
    )
    cdraw.rectangle(
        [SPLIT_X * S, OUTER_PAD * S, (W - OUTER_PAD) * S, (OUTER_PAD + 6) * S],
        fill=accent,
    )

    # 티켓 외곽 라운드 + 상하 반원 절취 홈(Notch) 마스크 생성
    mask = Image.new("L", (W * S, H * S), 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.rounded_rectangle(card_box, radius=RADIUS * S, fill=255)
    # 상단 절취 홈
    mdraw.ellipse(
        [
            (SPLIT_X - NOTCH_R) * S,
            (OUTER_PAD - NOTCH_R) * S,
            (SPLIT_X + NOTCH_R) * S,
            (OUTER_PAD + NOTCH_R) * S,
        ],
        fill=0,
    )
    # 하단 절취 홈
    mdraw.ellipse(
        [
            (SPLIT_X - NOTCH_R) * S,
            (H - OUTER_PAD - NOTCH_R) * S,
            (SPLIT_X + NOTCH_R) * S,
            (H - OUTER_PAD + NOTCH_R) * S,
        ],
        fill=0,
    )

    img.paste(card_layer, (0, 0), mask)
    draw = ImageDraw.Draw(img)

    # 외곽 테두리선 (반원 홈은 깔끔히 덮이도록 먼저 그린 뒤 재마스킹 없이 외곽선만 살짝 강조)
    border_layer = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
    bdraw = ImageDraw.Draw(border_layer)
    bdraw.rounded_rectangle(
        card_box,
        radius=RADIUS * S,
        outline=t["border"],
        width=2 * S,
    )
    # 반원 홈 테두리
    bdraw.ellipse(
        [
            (SPLIT_X - NOTCH_R) * S,
            (OUTER_PAD - NOTCH_R) * S,
            (SPLIT_X + NOTCH_R) * S,
            (OUTER_PAD + NOTCH_R) * S,
        ],
        outline=t["border"],
        width=2 * S,
    )
    bdraw.ellipse(
        [
            (SPLIT_X - NOTCH_R) * S,
            (H - OUTER_PAD - NOTCH_R) * S,
            (SPLIT_X + NOTCH_R) * S,
            (H - OUTER_PAD + NOTCH_R) * S,
        ],
        outline=t["border"],
        width=2 * S,
    )
    img.paste(border_layer, (0, 0), mask)
    draw = ImageDraw.Draw(img)

    # 세로 절취선 (점선)
    dash_y = (OUTER_PAD + NOTCH_R + 10) * S
    dash_end = (H - OUTER_PAD - NOTCH_R - 10) * S
    dash_len = 8 * S
    gap_len = 8 * S
    while dash_y < dash_end:
        seg_end = min(dash_y + dash_len, dash_end)
        draw.line(
            [(SPLIT_X * S, dash_y), (SPLIT_X * S, seg_end)],
            fill=t["perf_line"],
            width=2 * S,
        )
        dash_y += dash_len + gap_len

    # ==================== 좌측 메인 영역 ====================
    # 1. 카테고리 배지 + 확인 일시
    draw_pill(
        draw,
        x=L_X * S,
        y=y_l_header * S,
        text=task["label"],
        font=f_badge,
        bg_color=badge_bg,
        fg_color=badge_fg,
        pad_x=14 * S,
        height=32 * S,
    )

    now_label = datetime.now(KST).strftime("%Y.%m.%d %H:%M KST")
    nb = draw.textbbox((0, 0), now_label, font=f_meta)
    draw.text(
        (
            (L_X + L_W) * S - (nb[2] - nb[0]),
            y_l_header * S + (32 * S - (nb[3] - nb[1])) // 2 - nb[1],
        ),
        now_label,
        font=f_meta,
        fill=t["text_muted"],
    )

    # 2. 행사명 & 공지 제목
    draw_lines(draw, event_lines, L_X * S, y_l_event * S, f_event, accent, lh_event * S)
    draw_lines(draw, title_lines, L_X * S, y_l_title * S, f_title, t["text_primary"], lh_title * S)

    # 3. 개최일 / 장소 박스
    draw.rounded_rectangle(
        [L_X * S, y_l_venue * S, (L_X + L_W) * S, (y_l_venue + venue_box_h) * S],
        radius=12 * S,
        fill=t["box_bg"],
        outline=t["border"],
        width=1 * S,
    )
    draw.text(
        ((L_X + 18) * S, (y_l_venue + 12) * S),
        "개최일 · 장소",
        font=f_label,
        fill=t["text_muted"],
    )
    draw_lines(
        draw,
        venue_lines,
        (L_X + 18) * S,
        (y_l_venue + 34) * S,
        f_venue,
        t["text_primary"],
        lh_venue * S,
    )

    # 4. 주요 안내 박스
    draw.rounded_rectangle(
        [L_X * S, y_l_detail * S, (L_X + L_W) * S, (y_l_detail + detail_box_h) * S],
        radius=12 * S,
        fill=t["box_bg"],
        outline=t["border"],
        width=1 * S,
    )
    draw.text(
        ((L_X + 18) * S, (y_l_detail + 12) * S),
        "주요 안내",
        font=f_label,
        fill=t["text_muted"],
    )
    draw_lines(
        draw,
        detail_lines,
        (L_X + 18) * S,
        (y_l_detail + 34) * S,
        f_detail,
        t["text_secondary"],
        lh_detail * S,
    )

    # 5. 좌측 푸터 (하단 정렬)
    footer_y = (H - OUTER_PAD - 34) * S
    draw.text(
        (L_X * S, footer_y),
        "예매·공식 출처 링크는 메시지 상단에서 바로 열 수 있습니다.",
        font=f_footer,
        fill=t["text_muted"],
    )

    # ==================== 우측 티켓 스텁 영역 ====================
    # 1. D-Day 강조 배지 (전체 폭)
    dday_h = 44 * S
    draw.rounded_rectangle(
        [R_X * S, y_r_dday * S, (R_X + R_W) * S, y_r_dday * S + dday_h],
        radius=12 * S,
        fill=accent,
    )
    db = draw.textbbox((0, 0), dday_text, font=f_dday)
    draw.text(
        (
            R_X * S + (R_W * S - (db[2] - db[0])) // 2 - db[0],
            y_r_dday * S + (dday_h - (db[3] - db[1])) // 2 - db[1],
        ),
        dday_text,
        font=f_dday,
        fill="#0F172A",
    )

    # 2. 티켓 판매 시작 박스 (스텁 핵심 1)
    draw.rounded_rectangle(
        [R_X * S, y_r_ticket * S, (R_X + R_W) * S, (y_r_ticket + ticket_box_h) * S],
        radius=12 * S,
        fill=t["stub_box_bg"],
        outline=accent,
        width=2 * S,
    )
    draw.text(
        ((R_X + 16) * S, (y_r_ticket + 12) * S),
        "티켓 판매 시작 (KST/JST)",
        font=f_label,
        fill=accent,
    )
    draw_lines(
        draw,
        ticket_lines,
        (R_X + 16) * S,
        (y_r_ticket + 36) * S,
        f_stub_val,
        t["text_primary"],
        lh_stub_val * S,
    )

    # 3. 가격 박스 (스텁 핵심 2)
    draw.rounded_rectangle(
        [R_X * S, y_r_price * S, (R_X + R_W) * S, (y_r_price + price_box_h) * S],
        radius=12 * S,
        fill=t["stub_box_bg"],
        outline=t["border"],
        width=1 * S,
    )
    draw.text(
        ((R_X + 16) * S, (y_r_price + 12) * S),
        "티켓 가격",
        font=f_label,
        fill=t["text_muted"],
    )
    draw_lines(
        draw,
        price_lines,
        (R_X + 16) * S,
        (y_r_price + 36) * S,
        f_stub_price,
        t["text_primary"],
        lh_stub_price * S,
    )

    # 4. 우측 하단 장식 바코드 & 모델명 (티켓 느낌 완성)
    bar_bottom = (H - OUTER_PAD - 24) * S
    bar_top = bar_bottom - 26 * S
    bar_pattern = [3, 1, 2, 1, 4, 2, 1, 3, 1, 2, 1, 1, 3, 2, 1, 4, 1, 2, 3, 1, 2, 1, 3, 1]
    bx = R_X * S
    max_bx = (R_X + R_W) * S - 105 * S
    for i, w_unit in enumerate(bar_pattern * 3):
        bw = w_unit * 2 * S
        if bx + bw > max_bx:
            break
        if i % 2 == 0:
            draw.rectangle([bx, bar_top, bx + bw, bar_bottom], fill=t["barcode"])
        bx += bw + 2 * S

    tag_text = "EVENT PASS"
    tb = draw.textbbox((0, 0), tag_text, font=f_footer)
    draw.text(
        (
            (R_X + R_W) * S - (tb[2] - tb[0]),
            bar_top + ((bar_bottom - bar_top) - (tb[3] - tb[1])) // 2 - tb[1],
        ),
        tag_text,
        font=f_footer,
        fill=t["text_muted"],
    )

    # 2x -> 1x 고품질 안티앨리어싱 다운스케일
    final_img = img.resize((W, H), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    final_img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def search_json(client: genai.Client, prompt: str) -> tuple[dict, types.GroundingMetadata]:
    response = client.models.generate_content(
        model=MODEL_NAME,
        contents=prompt,
        config=types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
        ),
    )

    if not response.candidates:
        raise ValueError("Vertex AI 응답에 결과가 없습니다.")
    grounding = response.candidates[0].grounding_metadata
    if not grounding or not (grounding.web_search_queries or grounding.grounding_chunks):
        raise ValueError("Google 검색 실행을 확인할 수 없습니다.")

    data = extract_json(response.text)
    if not isinstance(data, dict):
        raise ValueError("Vertex AI 응답이 JSON 객체가 아닙니다.")
    return data, grounding


def summary_text(value: str | None) -> str:
    # Keep model output on one line and out of Markdown/Actions commands.
    text = " ".join(str(value or "").split())[:240] or "미확인"
    return re.sub(r"([\\`*_{}\[\]()<>|~!#])", r"\\\1", text)


def summary_link(label: str, url: str | None) -> str:
    try:
        if not is_valid_url(url):
            return "미확인"
        parsed = urlsplit(url)
        if not parsed.hostname or parsed.username is not None:
            return "미확인"
    except ValueError:
        return "미확인"
    return f"[{label}](<{quote(url, safe=':/?=&%#._-+~')}>)"


def scan(client: genai.Client, now: datetime):
    """Use the same evidence, filters and failure handling in every live mode."""
    for key, (label, _) in events.TARGETS.items():
        task = TASKS[1 if key == "kemoket" else 0]
        pages = official_pages.fetch_pages(key)
        listed = official_pages.listed_event(key, pages)
        metadata = None
        problems = []
        records = []
        try:
            data, metadata = search_json(client, events.prompt_for(key, now, pages))
            if not isinstance(data.get("events"), list):
                raise ValueError("행사 목록 형식 오류")
            records = data["events"]
        except Exception as exc:
            code = getattr(exc, "code", None)
            detail = {
                401: "Google Cloud 인증 확인 필요",
                403: "Vertex AI API·결제·IAM 권한 확인 필요",
                404: "프로젝트·위치·모델 확인 필요",
                429: "호출 한도·용량 확인 필요",
            }.get(code, type(exc).__name__)
            problems.append(f"조회 실패 ({code or 'Vertex AI'} · {detail})")
        items, issues = events.inventory(key, records, listed, now.date())
        problems.extend(issues)
        if key in official_pages.SOURCES and not pages:
            print(f"[{key}] 공식 페이지 직접 조회 불가 · 검색 결과만 사용")
        print(f"[{key}] {label} · 공식 페이지 {len(pages)}개 · 유효 행사 {len(items)}건")
        for problem in problems:
            print(f"[{key}] {problem}")
        yield key, task, items, metadata, pages, problems


def collect_events(client: genai.Client, preview_webhook: str = "") -> None:
    """Inventory public information independently of notification history."""
    now = datetime.now(KST)
    mode = "디스코드 테스트 전송 · 이력 변경 없음" if preview_webhook else "디스코드 전송 및 이력 변경 없음"
    lines = ["# 행사 정보 수집 테스트", "", f"{now:%Y-%m-%d %H:%M} KST · {mode}", ""]
    failed = False
    previews = []
    for key, task, items, metadata, pages, problems in scan(client, now):
        label = events.TARGETS[key][0]
        lines.extend([f"## {label}", ""])
        if problems:
            failed = True
            lines.extend([" · ".join(dict.fromkeys(problems)), ""])
        if pages:
            links = [summary_link(urlsplit(url).hostname, url) for url in pages]
            lines.extend(["직접 조회 · " + " · ".join(links), ""])
        elif key in official_pages.SOURCES:
            lines.extend(["공식 페이지 직접 조회 불가 · 검색 결과만 사용", ""])
        queries = (metadata.web_search_queries or []) if metadata else []
        if items or not problems:
            lines.extend([f"**수집 {len(items)}건** · 검색어 {len(queries)}개", ""])
        if items:
            lines.extend(["| 행사 | 개최 일시·장소 | 예매 일정·상태 | 입장료 | 출처 | 예매 |",
                          "| --- | --- | --- | --- | --- | --- |"])
            for event in items:
                cells = [summary_text(event.get(k)) for k in
                         ("event_name", "event_date_venue", "ticket_start", "price")]
                cells.append(summary_link("출처", event.get("source_url")))
                cells.append(summary_link("예매", event.get("booking_url")))
                lines.append("| " + " | ".join(cells) + " |")
            if key in ("howlsoup", "furryjoa", "kemoket"):
                previews.append((task, min(items, key=lambda e: e["event_date_iso"])))
            lines.append("")
        if queries:
            lines.extend(["검색어 · " + " / ".join(map(summary_text, queries[:10])), ""])
        references = {}
        for chunk in (metadata.grounding_chunks or []) if metadata else []:
            if chunk.web and chunk.web.uri:
                references[chunk.web.uri] = summary_text(chunk.web.title or "참고 페이지")
        if references:
            links = [summary_link(title, uri) for uri, title in list(references.items())[:10]]
            lines.extend(["Google 검색 참고 자료 · " + " · ".join(links), ""])

    if preview_webhook:
        lines.extend(["## 디스코드 테스트", ""])
        if not previews:
            lines.append("전송할 대상 행사 없음")
            failed = True
        for idx, (task, item) in enumerate(previews):
            if idx:
                time.sleep(1)
            preview = {**item, "title": "[테스트] 행사 수집 결과",
                       "details": item.get("details") or "공식 페이지에서 확인한 행사 정보입니다. 예매 일정이 확인되면 별도로 안내합니다."}
            try:
                png = render_ticket_stub_card(task, preview)
                send_discord_card(preview_webhook, task, preview, png, verify=True)
                status = "메시지 및 카드 첨부 확인"
            except Exception as exc:
                failed = True
                status = f"전송 확인 실패 ({type(exc).__name__})"
            lines.extend([f"- {summary_text(item['event_name'])} · {status}", ""])

    report = "\n".join(lines)
    print(report)
    if path := os.getenv("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as summary:
            print(report, file=summary)
    if failed:
        raise SystemExit("일부 행사 조회 또는 전송에 실패했습니다. 실행 요약을 확인하세요.")


def send_discord_card(webhook_url: str, task: dict, item: dict, png_bytes: bytes, *,
                      verify: bool = False) -> None:
    event_name = str(item.get("event_name") or task["label"]).strip()
    title = str(item.get("title") or "새 공지 확인").strip()
    booking_url = str(item.get("booking_url") or "").strip()
    source_url = str(item.get("source_url") or "").strip()

    # <>로 URL을 감싸 디스코드 기본 링크 미리보기를 끄고 카드 이미지만 깔끔하게 노출
    links = []
    if is_valid_url(booking_url):
        links.append(f"[예매 페이지 바로가기](<{booking_url}>)")
    if is_valid_url(source_url):
        links.append(f"[공식 출처 확인](<{source_url}>)")

    content_lines = [f"**[{event_name}]** {title}"]
    if links:
        content_lines.append(" | ".join(links))

    payload = {
        "username": "행사 공지 알리미",
        "content": "\n".join(content_lines),
        "allowed_mentions": {"parse": []},
    }

    filename = f"ticket_{item.get('_fingerprint', 'sample')}.png"
    try:
        resp = requests.post(
            webhook_url,
            params={"wait": "true"} if verify else None,
            data={"payload_json": json.dumps(payload, ensure_ascii=False)},
            files={"file": (filename, png_bytes, "image/png")},
            timeout=20,
        )
        resp.raise_for_status()
        if verify:
            message = resp.json()
            if not message.get("id") or not any(
                a.get("filename") == filename and a.get("size", 0) > 0
                for a in message.get("attachments", [])
            ):
                raise RuntimeError("디스코드 카드 첨부를 확인할 수 없습니다.")
    except requests.RequestException as exc:
        # HTTPError 문자열과 traceback에는 비밀 웹훅 URL이 들어갈 수 있다.
        status = exc.response.status_code if exc.response is not None else type(exc).__name__
        raise RuntimeError(f"Discord 웹훅 요청 실패 ({status})") from None


def run_test_cards(save_dir: Path | None = None) -> None:
    """API를 호출하지 않고 티켓 스텁 카드 샘플 2건을 전송하거나 로컬 저장합니다."""
    today = datetime.now(KST).date()
    sample_ticket_date = (today + timedelta(days=5)).isoformat()
    sample_event_date = (today + timedelta(days=36)).isoformat()

    samples = [
        (
            TASKS[0],
            {
                "_fingerprint": "sample_kr",
                "event_name": "하울수프 (테스트 샘플)",
                "title": "일반 참가자 사전 등록 및 티켓 1차 오픈 안내",
                "event_date_venue": "2027년 3월 14일(일) · 서울 코엑스 컨퍼런스룸",
                "event_date_iso": sample_event_date,
                "ticket_start": f"{sample_ticket_date} 20:00 KST",
                "ticket_start_iso": sample_ticket_date,
                "price": "일반 35,000원 / 스폰서 70,000원",
                "details": (
                    "실제 알림과 동일하게 행사별 개별 메시지로 전송되는 테스트 카드입니다. "
                    "본문 영역에는 구매 방식, 입장 절차, 퍼슈트 탈의실 및 교류 구역 안내가 정리됩니다."
                ),
                "booking_url": "https://example.com/booking",
                "source_url": "https://example.com/notice",
            },
        ),
        (
            TASKS[1],
            {
                "_fingerprint": "sample_jp",
                "event_name": "케모켓 けもケット (테스트 샘플)",
                "title": "일반 입장권 사전 예매 시작 및 퍼슈트 참가 안내",
                "event_date_venue": "2027년 1월 24일(일) · 일본 도쿄 TRC 제2전시장",
                "event_date_iso": "2027-01-24",
                "ticket_start": "2026년 12월 26일(토) 12:00 KST/JST",
                "ticket_start_iso": "2026-12-26",
                "price": "선행 일반 입장권 2,000엔 (별도 수수료)",
                "details": (
                    "LivePocket을 통한 전자 티켓 선착순 판매 예정입니다. "
                    "한국과 일본은 같은 시간대이며, 퍼슈트 참가자는 별도 등록 및 지정 탈의실 이용이 필요합니다."
                ),
                "booking_url": "https://skypalette.jp/kemoket/general.html",
                "source_url": "https://skypalette.jp/kemoket/general.html",
            },
        ),
    ]

    if save_dir is not None:
        save_dir.mkdir(parents=True, exist_ok=True)
        for task, item in samples:
            png_bytes = render_ticket_stub_card(task, item)
            out_path = save_dir / f"{item['_fingerprint']}.png"
            out_path.write_bytes(png_bytes)
            print(f"샘플 이미지 저장 완료: {out_path}")
        return

    webhook_url = os.environ["DISCORD_WEBHOOK_URL"]
    for idx, (task, item) in enumerate(samples):
        png_bytes = render_ticket_stub_card(task, item)
        send_discord_card(webhook_url, task, item, png_bytes)
        print(f"테스트 카드 전송 완료: {item['event_name']}")
        if idx < len(samples) - 1:
            time.sleep(1.0)


def main() -> None:
    parser = argparse.ArgumentParser(description="국내 퍼리 행사 및 케모켓 공지 모니터")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--test-card",
        action="store_true",
        help="Gemini API 호출 없이 샘플 티켓 스텁 카드 2건을 디스코드 웹훅으로 전송합니다.",
    )
    modes.add_argument(
        "--dry-run",
        action="store_true",
        help="Vertex AI로 공지만 조회합니다. 디스코드 전송과 상태 저장은 생략합니다.",
    )
    modes.add_argument(
        "--collect-only",
        action="store_true",
        help="기존 공지를 포함해 행사 정보를 수집하고 전송·저장 없이 표로 표시합니다.",
    )
    modes.add_argument(
        "--send-preview",
        action="store_true",
        help="실제 수집한 행사 카드 최대 3장을 테스트로 보내고 전송 이력은 변경하지 않습니다.",
    )
    modes.add_argument(
        "--save-sample",
        type=str,
        default=None,
        help="디스코드 전송 없이 지정한 폴더에 샘플 PNG 카드를 저장합니다.",
    )
    args = parser.parse_args()

    if args.save_sample:
        run_test_cards(save_dir=Path(args.save_sample))
        return

    if args.test_card:
        run_test_cards()
        return

    if args.collect_only:
        with vertex_client() as client:
            collect_events(client)
        return

    webhook_url = "" if args.dry_run else os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    if not args.dry_run and not webhook_url:
        raise SystemExit("DISCORD_WEBHOOK_URL 설정이 필요합니다.")
    with vertex_client() as client:
        if args.send_preview:
            collect_events(client, preview_webhook=webhook_url)
        else:
            run_monitor(client, webhook_url, dry_run=args.dry_run)


def run_monitor(client: genai.Client, webhook_url: str, *, dry_run: bool) -> None:
    state = load_state()
    changed = False
    failed = False
    print(f"Vertex AI · {MODEL_NAME} · {'조회 전용' if dry_run else '실제 알림'}")

    now = datetime.now(KST)
    for key, task, items, _, _, problems in scan(client, now):
        if problems:
            failed = True
        group = state.setdefault(task["key"], {"sent_hashes": [], "history": []})
        snapshots = group.setdefault("snapshots", {})
        count = 0
        for item in items:
            identity = item["_id"]
            previous = snapshots.get(identity, {})
            snapshot, changes = events.compare(item, previous)
            if changes:
                count += 1
                item["title"] = " · ".join(changes)
                if previous:
                    item["title"] += " 업데이트"
                print(f"[{key}] {summary_text(item['event_name'])} · {item['title']}")
                if dry_run:
                    continue
                basis = json.dumps([identity, snapshot], sort_keys=True)
                item["_fingerprint"] = hashlib.sha256(basis.encode()).hexdigest()[:16]
                try:
                    if count > 1:
                        time.sleep(1)
                    png = render_ticket_stub_card(task, item)
                    send_discord_card(webhook_url, task, item, png)
                except Exception as exc:
                    failed = True
                    print(f"[{key}] 카드 생성 또는 전송 실패 ({type(exc).__name__})")
                    continue  # Leave this edition unchanged so the next run retries it.
                print(f"[{key}] 개별 티켓 카드 전송 완료 · {summary_text(item['event_name'])}")
                group["sent_hashes"] = (group["sent_hashes"] + [item["_fingerprint"]])[-50:]
                group["history"] = (group["history"] + [{
                    "notified_at": now.date().isoformat(), "event_name": item["event_name"],
                    "title": item["title"], "ticket_start": item["ticket_start"],
                    "event_date_venue": item["event_date_venue"], "details": item.get("details", "")[:180],
                }])[-50:]
            if not dry_run and snapshot != previous:
                snapshots[identity] = snapshot
                changed = True
        if not problems:
            mode = " · 전송 및 저장 생략" if dry_run else ""
            print(f"[{key}] Google 검색 확인 · 새 공지 {count}건{mode}")

    if changed:
        save_state(state)
        print("state.json 업데이트 완료")
    if failed:
        raise SystemExit("행사 조회 또는 알림 전송 중 오류가 발생했습니다.")


if __name__ == "__main__":
    main()
