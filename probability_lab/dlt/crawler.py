"""超级大乐透开奖爬虫（数据源：中国体彩网官方接口 webapi.sporttery.cn，gameNo=85）。

* ``fetch_page``      单页抓取（随机限速 + 指数退避重试）；
* ``fetch_all``       全量抓取（首次建库 / 离线重建），按页落盘 data/raw/dlt/；
* ``fetch_updates``   增量检查（只读网络，遇到已入库期号即停）；
* ``apply_updates``   写入新期并记录 meta；
* ``update``          一步完成增量更新（进程内防重入）。
"""
from __future__ import annotations

import json
import random
import threading
import time
from pathlib import Path
from typing import Any, Iterable

import requests

from ..paths import RAW_DIR as RAW_DIR_ROOT
from . import db

API = "https://webapi.sporttery.cn/gateway/lottery/getHistoryPageListV1.qry"
GAME_NO = "85"
RAW_DIR = RAW_DIR_ROOT / "dlt"
PAGE_SIZE = 100
MIN_DELAY = 0.8
MAX_DELAY = 1.6
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.lottery.gov.cn/kj/kjlb.html?dlt",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9",
}
UPDATE_LOCK = threading.Lock()


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def make_session() -> requests.Session:
    s = requests.Session()
    s.trust_env = False
    return s


def save_raw(data: dict, page_no: int) -> Path:
    path = RAW_DIR / f"page_{page_no:03d}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    return path


def fetch_page(session: requests.Session, page_no: int, page_size: int = PAGE_SIZE, retries: int = 5) -> dict:
    params = {"gameNo": GAME_NO, "provinceId": "0", "pageSize": str(page_size), "isVerify": "1", "pageNo": str(page_no)}
    last_err = ""
    for attempt in range(1, retries + 1):
        try:
            resp = session.get(API, params=params, headers=HEADERS, timeout=25)
            resp.raise_for_status()
            data = resp.json()
            value = data.get("value")
            if isinstance(value, dict) and isinstance(value.get("list"), list):
                return data
            last_err = f"success={data.get('success')} errorCode={data.get('errorCode')} message={data.get('errorMessage')}"
        except Exception as exc:  # noqa: BLE001
            last_err = repr(exc)
        wait = min(30, 4 * attempt) + random.uniform(0.5, 1.5)
        log(f"  第 {page_no} 页请求失败（{last_err}），{wait:.1f}s 后重试 {attempt}/{retries}")
        time.sleep(wait)
    raise RuntimeError(f"第 {page_no} 页抓取失败: {last_err}")


def parse_page(data: dict) -> tuple[list[dict], list[dict]]:
    draws: list[dict] = []
    prizes: list[dict] = []
    for item in (data.get("value") or {}).get("list") or []:
        try:
            d, p = db.parse_api_draw(item)
        except Exception as exc:  # noqa: BLE001
            log(f"  跳过异常记录: {exc}")
            continue
        draws.append(d)
        prizes.extend(p)
    return draws, prizes


def fetch_all(session: requests.Session | None = None, min_delay: float = MIN_DELAY, max_delay: float = MAX_DELAY,
              max_pages: int = 80, save_raw_pages: bool = True) -> tuple[list[dict], list[dict], int]:
    """全量抓取历史开奖（按页倒序翻到空页），返回 (draws, prizes, requests)。"""
    own = session is None
    session = session or make_session()
    draws: list[dict] = []
    prizes: list[dict] = []
    requests_n = 0
    try:
        for page_no in range(1, max_pages + 1):
            data = fetch_page(session, page_no)
            requests_n += 1
            if save_raw_pages:
                save_raw(data, page_no)
            lst = (data.get("value") or {}).get("list") or []
            if not lst:
                break
            d, p = parse_page(data)
            draws.extend(d)
            prizes.extend(p)
            log(f"  第 {page_no} 页：{len(d)} 期（累计 {len(draws)}）")
            if len(lst) < PAGE_SIZE:
                break
            time.sleep(random.uniform(min_delay, max_delay))
    finally:
        if own:
            session.close()
    return draws, prizes, requests_n


def fetch_updates(existing_codes: Iterable[str], session: requests.Session | None = None, max_pages: int = 3,
                  min_delay: float = MIN_DELAY, max_delay: float = MAX_DELAY) -> dict[str, Any]:
    own = session is None
    session = session or make_session()
    existing = set(existing_codes)
    pages: list[dict[str, Any]] = []
    new_codes: list[str] = []
    requests_n = 0
    try:
        page_no = 0
        while page_no < max(1, int(max_pages)):
            page_no += 1
            data = fetch_page(session, page_no)
            requests_n += 1
            save_raw(data, page_no)
            lst = (data.get("value") or {}).get("list") or []
            if not lst:
                break
            draws, prizes = parse_page(data)
            fresh: list[dict] = []
            reached_existing = False
            for d in draws:
                if d["code"] in existing:
                    reached_existing = True
                    break
                fresh.append(d)
            if fresh:
                fresh_set = {d["code"] for d in fresh}
                pages.append({"page_no": page_no, "fresh_draws": fresh,
                              "fresh_prizes": [p for p in prizes if p["code"] in fresh_set]})
                new_codes.extend(d["code"] for d in fresh)
                existing.update(fresh_set)
            if reached_existing or not fresh or len(lst) < PAGE_SIZE:
                break
            if page_no < max_pages:
                time.sleep(random.uniform(min_delay, max_delay))
    finally:
        if own:
            session.close()
    return {
        "pages": pages,
        "new_codes": new_codes,
        "new_draws_count": len(new_codes),
        "new_prizes_count": sum(len(pg["fresh_prizes"]) for pg in pages),
        "requests": requests_n,
        "checked_at": db.now_iso(),
    }


def apply_updates(conn: Any, fetched: dict[str, Any], reason: str = "manual") -> list[str]:
    new_codes: list[str] = []
    for pg in fetched.get("pages") or []:
        if pg.get("fresh_draws"):
            db.upsert_draws(conn, pg["fresh_draws"], pg.get("fresh_prizes") or [])
            new_codes.extend(d["code"] for d in pg["fresh_draws"])
    checked_at = fetched.get("checked_at") or db.now_iso()
    if new_codes:
        db.set_meta(conn, "last_update_fetch", checked_at)
        db.set_meta(conn, "last_check_result", f"新增 {len(new_codes)} 期：{'、'.join(new_codes)}")
    else:
        db.set_meta(conn, "last_check_result", "已是最新")
    db.set_meta(conn, "last_check_at", checked_at)
    db.set_meta(conn, "last_check_reason", reason)
    return new_codes


def update(conn: Any, existing_codes: Iterable[str] | None = None, max_pages: int = 3) -> dict[str, Any]:
    if not UPDATE_LOCK.acquire(blocking=False):
        return {"skipped": True, "new_codes": [], "new_draws_count": 0, "message": "已有更新任务正在进行", "checked_at": db.now_iso()}
    try:
        if existing_codes is None:
            existing_codes = [r["code"] for r in conn.execute("SELECT code FROM draws")]
        fetched = fetch_updates(existing_codes, max_pages=max_pages)
        new_codes = apply_updates(conn, fetched)
        row = conn.execute("SELECT COUNT(*) AS n, MAX(code) AS mx FROM draws").fetchone()
        return {"skipped": False, "new_codes": new_codes, "new_draws_count": len(new_codes),
                "new_prizes_count": fetched["new_prizes_count"], "requests": fetched["requests"],
                "checked_at": fetched["checked_at"], "total_draws": row["n"], "latest_code": row["mx"]}
    finally:
        UPDATE_LOCK.release()