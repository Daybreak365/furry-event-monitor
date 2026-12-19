"""Recover individual public X posts by ID through FxTwitter's read-only API."""
import json
import re
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from functools import lru_cache

import notice_media

_KST = timezone(timedelta(hours=9))
_POST = re.compile(
    r"https://(?:www\.)?(?:x|twitter)\.com/([a-z0-9_]{1,15})/status/([1-9][0-9]{1,19})"
    r"(?:/photo/[1-4])?/?(?:[?#][^\s<>\\\x00-\x1f]*)?", re.ASCII | re.I)
_PHOTO = re.compile(
    r"https://pbs\.twimg\.com/media/[a-zA-Z0-9_-]+\.(?:jpe?g|png|webp)"
    r"(?:\?name=(?:orig|large|medium|small))?")


def parse_post(url):
    """Return a handle and decimal ID. Discard search tags and photo selectors."""
    if isinstance(url, str) and len(url) <= 2048 and (match := _POST.fullmatch(url)):
        return match[1].lower(), match[2]
    return None


def _published(post):
    stamp = post.get("created_timestamp")
    if type(stamp) is int:
        return datetime.fromtimestamp(stamp, _KST).date().isoformat()
    raw = post.get("created_at")
    if isinstance(raw, str) and raw:
        when = parsedate_to_datetime(raw)
        if when.tzinfo:
            return when.astimezone(_KST).date().isoformat()
    return ""


def _photos(post):
    media = post.get("media")
    items = media.get("all") if isinstance(media, dict) else None
    if not isinstance(items, list):
        return []
    photos = []
    for item in items:
        if isinstance(item, dict) and item.get("type") == "photo":
            url = item.get("url")
            if isinstance(url, str) and _PHOTO.fullmatch(url) and url not in photos:
                photos.append(url)
    return photos[:4]


@lru_cache(maxsize=256)
def _fetch(post_id):
    # Only a validated numeric ID is interpolated. No redirects or caller-supplied hosts.
    response = notice_media._read(f"https://api.fxtwitter.com/2/status/{post_id}",
                                  {"application/json"}, 1_000_000)
    if not response:
        return None
    try:
        data = json.loads(response[1])
        if not isinstance(data, dict) or data.get("code") != 200:
            return None
        post = data.get("status")
        if not isinstance(post, dict) or str(post.get("id")) != post_id:
            return None
        source = parse_post(post.get("url"))
        if not source or source[1] != post_id:
            return None
        handle = source[0]
        authors = [p["author"] for p in (post, data) if p.get("author") is not None]
        if not authors or any(not isinstance(a, dict) or a.get("protected") or
                              not isinstance(a.get("screen_name"), str) or
                              a["screen_name"].lower() != handle for a in authors):
            return None
        if len({str(a["id"]) for a in authors if a.get("id") is not None}) > 1:
            return None
        text = post.get("text")
        photos = _photos(post)
        if not isinstance(text, str) or not (text.strip() or photos):
            return None
        return {"url": f"https://x.com/{handle}/status/{post_id}", "id": post_id, "handle": handle,
                "text": text.strip()[:25000], "images": photos, "published_iso": _published(post)}
    except (ValueError, OverflowError, OSError, RecursionError):
        return None


def read_id(post_id):
    """Resolve a search hit using the canonical URL and author returned by the mirror."""
    if isinstance(post_id, str) and re.fullmatch(r"[1-9][0-9]{15,19}", post_id):
        post = _fetch(post_id)
        if post:
            return {**post, "images": post["images"].copy()}


def read_post(url):
    """Match the source handle even on a cache hit. A post's ID alone is insufficient."""
    parsed = parse_post(url)
    if parsed:
        post = _fetch(parsed[1])
        if post and post["handle"] == parsed[0]:
            return {**post, "images": post["images"].copy()}
    return None
