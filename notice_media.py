"""Attach only raster images traced to a specific, trusted organizer page."""
import hashlib
import io
import math
import re
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlsplit

import requests
from PIL import Image, ImageOps

_SITES = {
    "howlsoup": {"howlsoup.creatorlink.net", "suwonmesse.com", "www.suwonmesse.com"},
    "furryjoa": {"www.furryjoa.com", "furryjoa.com"},
    "furraid": {"www.furraid.kr", "en.furraid.kr", "furraid.kr", "jp.furraid.kr"},
    "furst": {"www.furst-class.com", "furst-class.com", "en.furst-class.com", "jp.furst-class.com"},
    "kemoket": {"skypalette.jp", "www.skypalette.jp"},
}
_X = {"x.com", "www.x.com", "twitter.com", "www.twitter.com"}
_HANDLES = {"howlsoup": "howlsoup", "furryjoa": "furryjoa", "furraid": "furraid_kr",
            "furst": "furstclass_kr", "kemoket": "kemoket"}
_CDN = {
    "furryjoa": {"www.funzinnu.com", "funzinnu.com"},
    "howlsoup": {"d70o0vfgysr3u.cloudfront.net", "cdn.messeesang.com", "cdn.creatorlink.net",
                 "storage.creatorlink.net"},
    "furraid": {"cdn.imweb.me"},
    "furst": {"cdn.imweb.me"},
}
_FORMATS = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}
_MAX_TOTAL = 7_500_000
_RASTER = re.compile(r"\.(?:png|jpe?g|webp)$", re.I)
_UI = re.compile(r"(?:^|[./_\-])(?:fav?icon|icon|logo|rogo|avatar|menu|common|background|bg|"
                 r"button|banner|spacer|loading|sprite|placeholder|header|footer|nav|hr|back)\d*(?:$|[./_\-])", re.I)


def _url(url):
    if not isinstance(url, str) or len(url) > 2048 or re.search(r"[\s<>\\\x00-\x1f]", url):
        return None
    try:
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname or parts.netloc.lower() != parts.hostname:
            return None  # no userinfo, nonstandard ports, or ambiguous authorities
        path = unquote(parts.path)
        if "\\" in path or ".." in path.split("/") or "%" in path:
            return None
        return parts
    except ValueError:
        return None


def is_official(key: str, url: str) -> bool:
    parts = _url(url)
    if not parts or key not in _SITES:
        return False
    if parts.hostname in _X:
        return bool(re.fullmatch(r"/" + _HANDLES[key] + r"(?:/status/[0-9]+(?:/photo/[1-4])?)?/?",
                                 parts.path.lower()))
    if parts.hostname not in _SITES[key]:
        return False
    if key == "kemoket":
        return parts.path.startswith("/kemoket/")
    if parts.hostname in {"www.suwonmesse.com", "suwonmesse.com"}:
        return parts.path.rstrip("/") == "/event_document"
    return True


def _allowed_image(key, source, url):
    img = _url(url)
    if not img or _UI.search(unquote(img.path)):
        return False
    if source.hostname in _X:
        return "/status/" in source.path and img.hostname == "pbs.twimg.com" and img.path.startswith("/media/")
    if img.hostname in {"www.funzinnu.com", "funzinnu.com"}:
        return key == "furryjoa" and img.path.startswith("/cdn/furryjoaMedia/")
    if img.hostname in {"suwonmesse.com", "www.suwonmesse.com"}:
        return key == "howlsoup" and img.path.startswith("/wp-content/uploads/")
    return img.hostname in _CDN.get(key, ()) or (img.hostname not in _X and is_official(key, url))


def _read(url, types, limit, *, retry=True):
    """The caller validates both origin and path before each request. No redirects."""
    try:
        with requests.get(url, stream=True, timeout=(9, 12), allow_redirects=False) as r:
            mime = r.headers.get("Content-Type", "").split(";")[0].strip().lower()
            if r.status_code != 200 or mime not in types:
                return None
            if int(r.headers.get("Content-Length") or 0) > limit:
                return None
            buf = bytearray()
            for chunk in r.iter_content(65536):
                if len(buf) + len(chunk) > limit:
                    return None
                buf.extend(chunk)
            return mime, bytes(buf)
    except requests.Timeout:
        # One retry for attachment downloads, never for errors or redirects.
        if retry and types is _FORMATS:
            return _read(url, types, limit, retry=False)
        return None
    except (requests.RequestException, ValueError):
        return None


class _Images(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.social = []
        self.canonical = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "link" and attrs.get("rel") == "canonical":
            self.canonical = attrs.get("href")
        elif tag == "meta" and attrs.get("property") == "og:url":
            self.canonical = attrs.get("content")
        elif tag == "img":
            self.links.extend(attrs.get(k) for k in ("src", "data-src", "data-original"))
        elif tag == "a" and _RASTER.search((attrs.get("href") or "").split("?")[0]):
            self.links.append(attrs["href"])
        elif tag == "meta" and (attrs.get("property") or attrs.get("name")) in {
                "og:image", "og:image:secure_url", "twitter:image", "twitter:image:src"}:
            self.social.append(attrs.get("content"))


def discover_images(key: str, source_url: str, candidates: list, kind: str) -> list[str]:
    """Model URLs are hints, never evidence. Only keep images in the fetched source."""
    if not is_official(key, source_url):
        return []
    source = urlsplit(source_url)
    if source.hostname in _X and "/status/" not in source.path:
        return []
    if _RASTER.search(source.path) and _allowed_image(key, source, source_url):
        return [source_url]  # get_media validates its bytes
    response = _read(source_url, {"text/html", "application/xhtml+xml"}, 2_500_000)
    if not response:
        return []
    parser = _Images()
    try:
        parser.feed(response[1].decode("utf-8", "replace"))
        parser.close()
    except (ValueError, AssertionError):
        return []
    # A status ID may resolve even if the supplied X handle was wrong.
    if source.hostname in _X:
        if not is_official(key, parser.canonical):
            return []
        canonical = urlsplit(parser.canonical)
        if canonical.hostname not in _X or canonical.path.lower().rstrip("/") != source.path.lower().split("/photo/")[0].rstrip("/"):
            return []
    links = {}
    for ref in parser.social + parser.links:
        if not ref:
            continue
        try:
            url = urljoin(source_url, ref)
        except ValueError:
            continue
        if _allowed_image(key, source, url):
            links[url] = links.get(url, False) or ref in parser.social
    if not isinstance(candidates, (list, tuple)):
        candidates = []
    selected = [url for url in candidates or [] if isinstance(url, str) and url in links]
    if selected:
        return list(dict.fromkeys(selected))[:6]
    # With no exact match, use specific filenames, never site-wide social cards or banners.
    pattern = {"map": r"map|layout|配置|배치", "merch": r"goods|merch|グッズ|굿즈"}.get(kind)
    if source.hostname in _X:
        return [u for u in links if links[u]][:3]
    if not pattern:
        return []
    return [u for u in links if re.search(pattern, unquote(urlsplit(u).path).split("/")[-1], re.I)][:6]


def _decode(data, mime=None):
    try:
        with Image.open(io.BytesIO(data), formats=list(_FORMATS.values())) as im:
            if mime and im.format != _FORMATS[mime]:
                return None
            if (im.width * im.height > 24_000_000 or min(im.size) < 100
                    or max(im.size) < 200 or getattr(im, "is_animated", False)):
                return None
            im.load()
            return ImageOps.exif_transpose(im) if mime is None else True
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


def get_media(key: str, notice: dict, pages: dict) -> list[tuple[str, bytes]]:
    """Preserve the original file, bounded to three attachments and 7.5 MB in total."""
    source_url = notice.get("source_url")
    if not is_official(key, source_url):
        return []
    source = urlsplit(source_url)
    verified = pages.get(source_url) or pages.get(source_url.split("#")[0])
    if not isinstance(verified, (list, tuple)):
        return []
    links = [url for url in verified if _allowed_image(key, source, url)]
    selected = notice.get("image_urls")
    if isinstance(selected, list):
        links = [url for url in selected if url in links] or links
    return _download_images(links)


def mirror_media(post: dict | None) -> list[tuple[str, bytes]]:
    """Load only X photos from a post already verified by x_mirror.read_post."""
    if not isinstance(post, dict) or not isinstance(post.get("images"), list):
        return []
    source = _url(post.get("url"))
    if not source or source.hostname not in _X:
        return []
    match = re.fullmatch(r"/([a-zA-Z0-9_]{1,15})/status/([1-9][0-9]{1,19})", source.path)
    if not match or (match[1].lower(), match[2]) != (post.get("handle"), post.get("id")):
        return []
    links = [url for url in post["images"] if _allowed_image(None, source, url)]
    return _download_images(links)


def _download_images(links):
    """Both callers validate origins before sharing the same file and byte limits."""
    results, seen = [], set()
    remaining = _MAX_TOTAL
    for url in list(dict.fromkeys(links))[:6]:
        response = _read(url, _FORMATS, remaining)
        if not response:
            continue
        mime, data = response
        digest = hashlib.sha256(data).digest()
        if digest in seen or not _decode(data, mime):
            continue
        results.append((url, data))
        seen.add(digest)
        remaining -= len(data)
        if len(results) == 3:
            break
    return results


def crop_product(data: bytes, box) -> bytes | None:
    """Pad confirmed [ymin, xmin, ymax, xmax] thousandths in the upright source."""
    if not isinstance(box, (list, tuple)) or len(box) != 4 or not all(
            type(n) in (int, float) and 0 <= n <= 1000 for n in box):
        return None
    top, left, bottom, right = box
    if top >= bottom or left >= right:
        return None
    pic = _decode(data)
    if pic is None:
        return None
    x0, x1 = left * pic.width / 1000, right * pic.width / 1000
    y0, y1 = top * pic.height / 1000, bottom * pic.height / 1000
    w, h = x1 - x0, y1 - y0
    if min(w, h) < 40 or max(w, h) > 8 * min(w, h):
        return None
    crop = pic.crop((max(0, int(x0 - .05*w)), max(0, int(y0 - .05*h)),
                     min(pic.width, math.ceil(x1 + .05*w)), min(pic.height, math.ceil(y1 + .05*h))))
    crop.thumbnail((640, 640), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    crop.convert("RGBA").save(buf, format="PNG")
    return buf.getvalue()
