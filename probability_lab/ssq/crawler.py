"""双色球开奖爬虫服务（数据源：中国福利彩票官方网站），可被 CLI、Web 服务复用。

对外能力：
* ``fetch_page``      单页抓取（带随机限速与指数退避重试，防风控）；
* ``fetch_updates``   只联网检查是否有比库内更新的期号，返回待写入的新期数据（不碰数据库）；
* ``apply_updates``   把 ``fetch_updates`` 的结果写入数据库并记录检查日志（meta）；
* ``update``          一步完成「检查 → 写库」，供脚本 / 定时任务直接复用（带进程内防重入锁）。

设计要点：
* 官网 JSON 接口每页 100 条、按日期倒序；增量检查从最新一页往后翻，遇到已入库期号即停；
* 多次请求之间随机等待 ``min_delay ~ max_delay`` 秒，失败按 6s×次数 指数退避重试；
* 原始 JSON 按页落盘到 ``data/raw/``，可离线重建数据库；
* ``fetch_updates`` 与 ``apply_updates`` 分离，便于服务端把网络请求放在业务锁之外。
"""
from __future__ import annotations

import json
import random
import threading
import time
from pathlib import Path
from typing import Any, Iterable

import requests

from ..paths import RAW_DIR
from . import db

API = "https://www.cwl.gov.cn/cwl_admin/front/cwlkj/search/kjxx/findDrawNotice"
FIRST_ISSUE = "2013001"
PAGE_SIZE = 100
MIN_DELAY = 1.8
MAX_DELAY = 3.2

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.cwl.gov.cn/ygkj/wqkjgg/ssq/",
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "X-Requested-With": "XMLHttpRequest",
}

# 进程内防重入锁：同一时刻只允许一个更新任务（启动自检 / 定时检查 / 手动刷新共用）
UPDATE_LOCK = threading.Lock()


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def make_session() -> requests.Session:
    session = requests.Session()
    session.trust_env = False  # 直连官网，不走本机代理
    return session


def page_path(page_no: int, issue_start: str = "", issue_end: str = "") -> Path:
    tag = f"{issue_start or 'latest'}-{issue_end or 'latest'}"
    return RAW_DIR / f"page_{tag}_{page_no:03d}.json"


def save_raw(data: dict, page_no: int, issue_start: str = "", issue_end: str = "") -> Path:
    path = page_path(page_no, issue_start, issue_end)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    return path


def fetch_page(
    session: requests.Session,
    page_no: int,
    issue_start: str = "",
    issue_end: str = "",
    day_start: str = "",
    day_end: str = "",
    retries: int = 5,
) -> dict:
    """抓取一页开奖公告 JSON；失败按指数退避重试，仍失败抛 RuntimeError。"""
    params = {
        "name": "ssq",
        "issueCount": "",
        "issueStart": issue_start,
        "issueEnd": issue_end,
        "dayStart": day_start,
        "dayEnd": day_end,
        "pageNo": page_no,
        "pageSize": PAGE_SIZE,
        "week": "",
        "systemType": "PC",
    }
    last_err = ""
    for attempt in range(1, retries + 1):
        try:
            resp = session.get(API, params=params, headers=HEADERS, timeout=35)
            resp.raise_for_status()
            data = resp.json()
            if data.get("state") == 0 and isinstance(data.get("result"), list):
                return data
            last_err = f"state={data.get('state')} message={data.get('message')}"
        except Exception as exc:  # noqa: BLE001
            last_err = repr(exc)
        wait = min(60, 6 * attempt) + random.uniform(1.0, 3.0)
        log(f"  第 {page_no} 页请求失败（{last_err}），{wait:.1f}s 后重试 {attempt}/{retries}")
        time.sleep(wait)
    raise RuntimeError(f"第 {page_no} 页抓取失败: {last_err}")


def parse_page(data: dict) -> tuple[list[dict], list[dict]]:
    """把接口返回的一页解析为 (开奖记录列表, 奖级明细列表)，跳过异常记录。"""
    draws: list[dict] = []
    prizes: list[dict] = []
    for item in data.get("result") or []:
        try:
            d, p = db.parse_api_draw(item)
        except Exception as exc:  # noqa: BLE001
            log(f"  跳过异常记录: {exc}")
            continue
        draws.append(d)
        prizes.extend(p)
    return draws, prizes


def fetch_updates(
    existing_codes: Iterable[str],
    session: requests.Session | None = None,
    max_pages: int = 3,
    min_delay: float = MIN_DELAY,
    max_delay: float = MAX_DELAY,
    retries: int = 5,
    save_raw_pages: bool = True,
) -> dict[str, Any]:
    """联网检查最新开奖（只读网络，不写数据库）。

    从最新一页（pageNo=1，按日期倒序）往后翻，直到某一页全部期号都已入库、返回不足一页或达到 max_pages。
    返回：
        {"pages": [{"page_no", "fresh_draws", "fresh_prizes"}...],
         "new_codes": [...], "new_draws_count": n, "new_prizes_count": m,
         "requests": 请求次数, "checked_at": ISO 时间}
    """
    own_session = session is None
    session = session or make_session()
    existing = set(existing_codes)
    pages: list[dict[str, Any]] = []
    new_codes: list[str] = []
    requests_n = 0
    try:
        page_no = 0
        while page_no < max(1, int(max_pages)):
            page_no += 1
            data = fetch_page(session, page_no, retries=retries)
            requests_n += 1
            if save_raw_pages:
                save_raw(data, page_no)
            result = data.get("result") or []
            if not result:
                break
            draws, prizes = parse_page(data)
            # 官网按日期倒序返回：遇到第一个已入库期号即可停止（其后更旧的必然都已入库）
            fresh_draws = []
            reached_existing = False
            for d in draws:
                if d["code"] in existing:
                    reached_existing = True
                    break
                fresh_draws.append(d)
            if fresh_draws:
                fresh_set = {d["code"] for d in fresh_draws}
                fresh_prizes = [p for p in prizes if p["code"] in fresh_set]
                pages.append({"page_no": page_no, "fresh_draws": fresh_draws, "fresh_prizes": fresh_prizes})
                new_codes.extend(d["code"] for d in fresh_draws)
                existing.update(fresh_set)
            stop = reached_existing or (not fresh_draws) or len(result) < PAGE_SIZE
            if stop:
                break
            if page_no < max_pages:
                time.sleep(random.uniform(min_delay, max_delay))
    finally:
        if own_session:
            try:
                session.close()
            except Exception:  # noqa: BLE001
                pass
    return {
        "pages": pages,
        "new_codes": new_codes,
        "new_draws_count": len(new_codes),
        "new_prizes_count": sum(len(pg["fresh_prizes"]) for pg in pages),
        "requests": requests_n,
        "checked_at": db.now_iso(),
    }


def apply_updates(conn: Any, fetched: dict[str, Any], reason: str = "manual") -> list[str]:
    """把 fetch_updates 的结果写入数据库（仅写新期号），并记录 last_check_* 元信息。"""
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


def update(
    conn: Any,
    existing_codes: Iterable[str] | None = None,
    session: requests.Session | None = None,
    max_pages: int = 3,
    min_delay: float = MIN_DELAY,
    max_delay: float = MAX_DELAY,
    retries: int = 5,
) -> dict[str, Any]:
    """可复用的增量更新入口：检查官网 → 仅写入新期号 → 更新 meta。

    若已有其他更新任务正在进行（UPDATE_LOCK 被占用），返回 ``skipped=True``。
    """
    if not UPDATE_LOCK.acquire(blocking=False):
        return {"skipped": True, "new_codes": [], "new_draws_count": 0, "message": "已有更新任务正在进行", "checked_at": db.now_iso()}
    try:
        if existing_codes is None:
            existing_codes = [r["code"] for r in conn.execute("SELECT code FROM draws")]
        fetched = fetch_updates(
            existing_codes, session=session, max_pages=max_pages,
            min_delay=min_delay, max_delay=max_delay, retries=retries,
        )
        new_codes = apply_updates(conn, fetched)
        row = conn.execute("SELECT COUNT(*) AS n, MAX(code) AS mx FROM draws").fetchone()
        return {
            "skipped": False,
            "new_codes": new_codes,
            "new_draws_count": len(new_codes),
            "new_prizes_count": fetched["new_prizes_count"],
            "requests": fetched["requests"],
            "checked_at": fetched["checked_at"],
            "total_draws": row["n"],
            "latest_code": row["mx"],
        }
    finally:
        UPDATE_LOCK.release()
