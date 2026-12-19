"""Read public post IDs only. This step never needs Discord or Google credentials."""
import json
import os
import re
import time
from pathlib import Path

import requests

HANDLES = {"howlsoup": "howlsoup", "furryjoa": "furryjoa", "furraid": "furraid_kr",
           "furst": "furstclass_kr", "kemoket": "kemoket"}
SEARCHES = {
    "kr": ('(하울수프 OR 퍼리조아 OR "퍼:레이드" OR "FURST CLASS") '
           '(티켓 OR 예매 OR 굿즈 OR 부스 OR 공지)'),
    "new": ('("퍼리 컨벤션" OR "퍼리 행사" OR "퍼리 온리전" OR "퍼슈트 행사" OR "수인 온리전" '
            'OR "퍼슈트 축제") (개최 OR 참가 OR 부스 OR 모집 OR 예매 OR 일정) lang:ko'),
    "jp": ('(新春けもケット OR 新春けもケ OR けもケット結) '
           '(カタログ OR 配置図 OR お品書き OR 入場 OR グッズ OR 着ぐるみ)'),
}
# A shorter alternative for intermittent server errors. Keep one search per minute.
SIMPLE_SEARCHES = {
    "kr": "하울수프",
    "new": "퍼리 행사",
    "jp": "新春けもケット",
}
# Cron is UTC. The daily Vertex job runs on the last of these slots at 08:10 KST.
SLOTS = {"10 5 * * *": "new", "10 11 * * *": "kr", "10 17 * * *": "jp", "10 23 * * *": "kr"}
BASE = "https://www.xfluxapi.com/api/v1"
CACHE = Path(".xflux-ids.json")
ID = re.compile(r"[1-9][0-9]{15,19}")
MAX_AGE = 36 * 3600


def _ids(rows, limit):
    if not isinstance(rows, list):
        raise ValueError("invalid list")
    ids = {}
    valid = False
    for row in rows[:limit]:
        if not isinstance(row, dict):
            continue
        post_id = str(row.get("id") or row.get("tweet_id"))
        if ID.fullmatch(post_id):
            valid = True
            if not str(row.get("text", "")).lstrip().startswith("RT @"):
                ids[post_id] = None
    if rows and not valid:
        raise ValueError("no valid IDs")
    return list(ids)


def request(key, source, *, fallback=""):
    if source in SEARCHES:
        route = "/search"
        params = {"q": fallback or SEARCHES[source], "limit": 10 if fallback else 20}
    else:
        route = f"/users/{HANDLES[source]}/tweets"
        params = {"limit": 10}
    # Never log response bodies, exception text, requests, handles from search or the key.
    try:
        with requests.get(BASE + route, params=params, headers={"Authorization": "Bearer " + key},
                          timeout=(6, 20), allow_redirects=False) as response:
            status = response.status_code
            if status != 200:
                code = ""
                if status in (429, 500, 502, 503, 504):
                    try:
                        body = response.json()
                        code = body.get("code")
                        if not code and status == 500:
                            # Report only fixed categories, never the provider's raw message.
                            message = str(body.get("error", "")).lower()
                            for term in ("quota", "rate limit", "budget", "upstream", "timeout",
                                         "unavailable", "database", "internal server error"):
                                if term in message:
                                    return None, "HTTP 500 " + term
                    except (AttributeError, ValueError):
                        pass
                if code not in ("QUOTA_EXCEEDED", "SEARCH_TWEET_BUDGET_EXCEEDED",
                                "SEARCH_DAILY_SPEND_CAP", "SEARCH_RATE_LIMITED",
                                "SEARCH_EMPTY_COOLDOWN", "RATE_LIMIT_EXCEEDED", "UPSTREAM_ERROR"):
                    code = ""
                return None, f"HTTP {status} {code}".strip()
            data = response.json()
            rows = data.get("data") if isinstance(data, dict) else data
            return _ids(rows, params["limit"]), "OK"
    except (ValueError, RecursionError, UnicodeError):
        return None, "응답 형식 오류"
    except requests.RequestException:
        return None, "연결 실패"


def cached(path, now):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    if not isinstance(data, dict):
        return {}
    result = {}
    for slot in SLOTS:
        batch = data.get(slot)
        if not isinstance(batch, dict) or not isinstance(batch.get("ids"), dict):
            continue
        stamp = batch.get("at")
        if type(stamp) is not int or not 0 <= now - stamp <= MAX_AGE:
            continue
        clean = {}
        for source in (*HANDLES, SLOTS[slot]):
            ids = batch["ids"].get(source)
            if isinstance(ids, list):
                clean[source] = [v for v in ids[:20] if isinstance(v, str) and ID.fullmatch(v)]
        result[slot] = {"at": stamp, "ids": clean}
    return result


def combined(batches):
    sources = {}
    for batch in batches.values():
        for source, ids in batch["ids"].items():
            sources.setdefault(source, set()).update(ids)
    return {k: sorted(values, key=int, reverse=True) for k, values in sources.items()}


def poll(key, schedule, *, probe=False, path=CACHE):
    now = int(time.time())
    # A manual test never reads or replaces the scheduled feed.
    batches = cached(path, now) if schedule in SLOTS else {}
    query = SLOTS.get(schedule, "kr")
    sources = ["howlsoup", query] if probe else [*HANDLES, query]
    batch = {}
    health = []
    for index, source in enumerate(sources):
        if index == 3:
            # Free: 3 calls per 60 seconds, including at most one search.
            time.sleep(61)
        ids, status = request(key, source)
        if (source in SEARCHES and status.startswith(("HTTP 500", "HTTP 502", "HTTP 504"))
                and not any(tag in status.lower() for tag in ("quota", "rate", "budget", "cap"))):
            # A failed search still counts against the per-minute cap. Never retry
            # an exhausted budget, authentication failure, or daily service cap.
            print(f"[XFlux] {source} · {status} · 61초 후 짧은 검색식으로 한 번만 재시도", flush=True)
            time.sleep(61)
            fallback = "퍼리조아" if schedule == "10 11 * * *" else SIMPLE_SEARCHES[source]
            ids, status = request(key, source, fallback=fallback)
        size = f" · 원문 ID {len(ids)}건" if ids is not None else ""
        print(f"[XFlux] {source} · {status}{size}", flush=True)
        health.append(ids is not None)
        if ids is not None:
            batch[source] = ids
        if status.startswith(("HTTP 401", "HTTP 403")) or "QUOTA_EXCEEDED" in status:
            break
    if batch:
        batches[schedule] = {"at": now, "ids": batch}
    if schedule in SLOTS and not probe:
        path.write_text(json.dumps(batches), encoding="utf-8")
    return combined(batches), all(health)


def main(check=None):
    key = os.environ.get("XFLUX_API_KEY", "").strip()
    probe = os.environ.get("XFLUX_PROBE") == "true"
    schedule = os.environ.get("XFLUX_SCHEDULE", "")
    if not key:
        print("[XFlux] XFLUX_API_KEY 미등록 · 기존 수집 경로 유지")
        if probe:
            raise SystemExit(1)
        return None
    ids, ok = poll(key, schedule, probe=probe)
    if probe:
        if check and ids:
            check(ids)
        if not ok:
            raise SystemExit("XFlux 연결 테스트 실패 · 위의 상태를 확인하세요.")
        print("[XFlux] 계정 조회 및 키워드 검색 연결 성공 · 디스코드 전송 없음")
        return
    if not ok:
        print("::warning::XFlux 일부 조회 실패 · 기존 수집 경로와 최근 결과를 사용합니다.")
    if output := os.environ.get("GITHUB_OUTPUT"):
        with open(output, "a", encoding="utf-8") as fh:
            print("ids=" + json.dumps(ids, separators=(",", ":")), file=fh)
