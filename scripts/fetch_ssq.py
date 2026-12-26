#!/usr/bin/env python3
"""双色球历史开奖抓取脚本（数据源：中国福利彩票官方网站）。

用法：
    python3 scripts/fetch_ssq.py                 # 全量抓取 2013001 至今（带本地缓存，限速）
    python3 scripts/fetch_ssq.py --min-delay 2.5 --max-delay 4
    python3 scripts/fetch_ssq.py --update        # 增量：只抓最新若干页，遇到已入库期号即停
    python3 scripts/fetch_ssq.py --rebuild-db    # 用本地 data/raw 缓存重建数据库（不联网）

说明：
  * 抓取 / 解析 / 限速 / 增量逻辑都收敛在 ``ssq/crawler.py``，本脚本只是命令行外壳；
    Web 服务启动自检与定时刷新也复用同一个 crawler；
  * 数据源接口：https://www.cwl.gov.cn/cwl_admin/front/cwlkj/search/kjxx/findDrawNotice
  * 每页 100 条，逐页顺序请求，每次请求之间随机等待 --min-delay ~ --max-delay 秒；
  * 失败自动退避重试，避免触发官网风控；原始 JSON 落盘 data/raw/，数据库按 config/db.json 配置（sqlite / mysql）。
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from probability_lab.ssq import crawler, db  # noqa: E402

RAW_DIR = crawler.RAW_DIR
FIRST_ISSUE = crawler.FIRST_ISSUE
PAGE_SIZE = crawler.PAGE_SIZE


def ingest_page(conn, data: dict) -> tuple[int, list[str]]:
    draws, prizes = crawler.parse_page(data)
    if draws:
        db.upsert_draws(conn, draws, prizes)
    return len(draws), [d["code"] for d in draws]


def run_full(args: argparse.Namespace) -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    conn = db.connect()
    db.init_db(conn)
    session = crawler.make_session()

    page_no = 0
    total_ingested = 0
    all_codes: set[str] = set()
    total_reported: int | None = None
    max_pages = args.pages or None

    crawler.log(f"开始抓取双色球 {args.start} 至今的数据（每页 {PAGE_SIZE} 条，间隔 {args.min_delay}~{args.max_delay}s）")
    while True:
        page_no += 1
        if max_pages and page_no > max_pages:
            break
        path = crawler.page_path(page_no, args.start, args.end)

        if path.exists() and not args.refresh:
            data = json.loads(path.read_text(encoding="utf-8"))
            crawler.log(f"第 {page_no:02d} 页：使用本地缓存 {path.name}")
        else:
            data = crawler.fetch_page(session, page_no, args.start, args.end, args.day_start, args.day_end)
            crawler.save_raw(data, page_no, args.start, args.end)
            crawler.log(
                f"第 {page_no:02d} 页：网络抓取成功，返回 {len(data.get('result', []))} 条"
                f"（接口 total={data.get('total')}）"
            )
            time.sleep(random.uniform(args.min_delay, args.max_delay))

        total_reported = data.get("total", total_reported)
        n, codes = ingest_page(conn, data)
        new_codes = [c for c in codes if c not in all_codes]
        all_codes.update(codes)
        total_ingested += len(new_codes)
        crawler.log(f"  入库 {len(new_codes)} 条，本页期号 {codes[0] if codes else '-'} ~ {codes[-1] if codes else '-'}")

        result = data.get("result", [])
        if not result or len(result) < PAGE_SIZE:
            break
        if total_reported is not None and page_no * PAGE_SIZE >= int(total_reported):
            break

    db.set_meta(conn, "last_full_fetch", db.now_iso())
    row = conn.execute("SELECT COUNT(*) AS n, MIN(code) AS mn, MAX(code) AS mx FROM draws").fetchone()
    crawler.log(
        f"全量抓取完成：本次新增/更新 {total_ingested} 条；库内共 {row['n']} 期"
        f"（{row['mn']} ~ {row['mx']}）"
    )


def run_update(args: argparse.Namespace) -> None:
    conn = db.connect()
    db.init_db(conn)
    row0 = conn.execute("SELECT COUNT(*) AS n, MAX(code) AS mx FROM draws").fetchone()
    crawler.log(f"增量更新：库内已有 {row0['n']} 期（最新 {row0['mx']}），从官网最新一页开始检查")
    res = crawler.update(conn, max_pages=10, min_delay=args.min_delay, max_delay=args.max_delay)
    if res.get("skipped"):
        crawler.log(f"增量更新跳过：{res.get('message')}")
        return
    if res["new_codes"]:
        crawler.log(f"新增期号：{'、'.join(res['new_codes'])}（共 {res['new_draws_count']} 期）")
    else:
        crawler.log("官网没有比库内更新的开奖")
    crawler.log(f"增量更新完成：库内共 {res['total_draws']} 期，最新 {res['latest_code']}（请求 {res['requests']} 次）")


def run_rebuild(args: argparse.Namespace) -> None:
    """仅使用 data/raw 下的缓存重建数据库。"""
    conn = db.connect()
    db.init_db(conn)
    files = sorted(RAW_DIR.glob(f"page_{args.start}-{args.end or 'latest'}_*.json"))
    if not files:
        files = sorted(RAW_DIR.glob("page_*.json"))
    seen: set[str] = set()
    count = 0
    for f in files:
        data = json.loads(f.read_text(encoding="utf-8"))
        draws, prizes = crawler.parse_page(data)
        fresh_draws = []
        fresh_codes: set[str] = set()
        for d in draws:
            if d["code"] in seen or d["code"] in fresh_codes:
                continue
            fresh_codes.add(d["code"])
            fresh_draws.append(d)
        fresh_prizes = [p for p in prizes if p["code"] in fresh_codes]
        if fresh_draws:
            db.upsert_draws(conn, fresh_draws, fresh_prizes)
            count += len(fresh_draws)
            seen.update(fresh_codes)
    row = conn.execute("SELECT COUNT(*) AS n, MIN(code) AS mn, MAX(code) AS mx FROM draws").fetchone()
    crawler.log(f"缓存重建完成：读取 {len(files)} 个文件，共 {row['n']} 期（{row['mn']} ~ {row['mx']}）")


def main() -> None:
    parser = argparse.ArgumentParser(description="抓取双色球历史开奖数据")
    parser.add_argument("--start", default=FIRST_ISSUE, help="起始期号，默认 2013001")
    parser.add_argument("--end", default="", help="结束期号，默认至今")
    parser.add_argument("--day-start", default="", help="起始日期 YYYY-MM-DD（可选）")
    parser.add_argument("--day-end", default="", help="结束日期 YYYY-MM-DD（可选）")
    parser.add_argument("--min-delay", type=float, default=1.8, help="请求间最小等待秒数")
    parser.add_argument("--max-delay", type=float, default=3.2, help="请求间最大等待秒数")
    parser.add_argument("--pages", type=int, default=0, help="最多抓取页数（调试用）")
    parser.add_argument("--refresh", action="store_true", help="忽略本地缓存重新抓取")
    parser.add_argument("--update", action="store_true", help="增量更新最新开奖")
    parser.add_argument("--rebuild-db", action="store_true", help="用本地缓存重建数据库")
    args = parser.parse_args()

    if args.update:
        run_update(args)
    elif args.rebuild_db:
        run_rebuild(args)
    else:
        run_full(args)


if __name__ == "__main__":
    main()
