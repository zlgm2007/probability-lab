#!/usr/bin/env python3
"""抓取超级大乐透全量历史开奖并写入独立数据库 dlt（与双色球 ssq 库隔离）。

用法：
    python scripts/fetch_dlt.py            # 全量抓取（约 30 页，慢速限速约 40s）
    python scripts/fetch_dlt.py --check    # 仅增量检查最新一期
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from probability_lab.dlt import crawler, db  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="仅增量检查最新开奖")
    args = ap.parse_args()

    conn = db.connect()
    db.init_db(conn)
    print("目标库:", db.describe(conn))
    t0 = time.time()
    if args.check:
        res = crawler.update(conn)
        print("增量检查:", res)
        return 0

    draws, prizes, requests_n = crawler.fetch_all()
    print(f"抓取完成：{len(draws)} 期 / {len(prizes)} 条奖级明细 / {requests_n} 次请求 / {time.time() - t0:.1f}s")
    if not draws:
        print("未抓到任何数据，终止写入")
        return 1
    draws.sort(key=lambda d: d["code"])
    n = db.upsert_draws(conn, draws, prizes)
    db.set_meta(conn, "last_full_fetch_at", db.now_iso())
    db.set_meta(conn, "last_update_fetch", db.now_iso())
    db.set_meta(conn, "last_check_result", f"全量入库 {n} 期")
    row = conn.execute(
        "SELECT COUNT(*) AS n, MIN(code) AS mn, MAX(code) AS mx, MIN(draw_date) AS d0, MAX(draw_date) AS d1 FROM draws"
    ).fetchone()
    era_rows = conn.execute("SELECT rules_era, COUNT(*) AS n FROM draws GROUP BY rules_era ORDER BY rules_era").fetchall()
    print("入库完成:", dict(row), "规则时代分布:", [(r["rules_era"], r["n"]) for r in era_rows])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())