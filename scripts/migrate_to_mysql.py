#!/usr/bin/env python3
"""把 SQLite（data/ssq.db）中的全部业务数据迁移到本地 MySQL，并可选写入 config/db.json 切换后端。

用法：
    python3 scripts/migrate_to_mysql.py                 # 迁移到 127.0.0.1:3306/ssq 并切换配置
    python3 scripts/migrate_to_mysql.py --no-write-config
    python3 scripts/migrate_to_mysql.py --database ssq_dev --user root --password ''

迁移内容：draws / prizes / prediction_log / meta / backtest_cache（可重复执行，幂等）。
迁移完成后自动校验两边行数与关键字段摘要是否一致。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from probability_lab.paths import CONFIG_PATH, SSQ_DB_PATH  # noqa: E402
from probability_lab.ssq import db  # noqa: E402

SRC_DEFAULT = SSQ_DB_PATH


def src_counts(src: sqlite3.Connection) -> dict[str, int]:
    return {t: src.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("draws", "prizes", "prediction_log", "meta", "backtest_cache")}


def dst_counts(dst) -> dict[str, int]:
    return {t: dst.execute(f"SELECT COUNT(*) AS c FROM {t}").fetchone()["c"]
            for t in ("draws", "prizes", "prediction_log", "meta", "backtest_cache")}


def draws_digest(rows) -> str:
    h = hashlib.md5()
    for code, reds, blue in rows:
        h.update(f"{code}|{reds}|{blue}\n".encode())
    return h.hexdigest()


def migrate(src: sqlite3.Connection, dst) -> dict[str, int]:
    # 1) draws + prizes：复用业务层 upsert（自动适配 MySQL 语法），分批提交
    rows = src.execute("SELECT * FROM draws ORDER BY code").fetchall()
    draws = []
    for r in rows:
        d = dict(r)
        draws.append({
            "code": d["code"], "issue_year": d["issue_year"], "seq": d["seq"],
            "draw_date": d["draw_date"], "week": d["week"], "reds": d["reds"],
            "blue": d["blue"], "sales": d["sales"], "poolmoney": d["poolmoney"],
            "content": d["content"], "raw_json": d["raw_json"], "fetched_at": d["fetched_at"],
        })
    prizes = [dict(r) for r in src.execute("SELECT code, type, num, money, money_raw FROM prizes").fetchall()]
    by_code: dict[str, list[dict]] = {}
    for p in prizes:
        by_code.setdefault(p["code"], []).append(p)
    batch = 100
    for i in range(0, len(draws), batch):
        chunk = draws[i:i + batch]
        chunk_prizes: list[dict] = []
        for d in chunk:
            chunk_prizes.extend(by_code.get(d["code"], []))
        db.upsert_draws(dst, chunk, chunk_prizes)

    # 2) prediction_log：按业务唯一键 (target_issue, model, budget) 幂等写入
    preds = [dict(r) for r in src.execute("SELECT * FROM prediction_log ORDER BY id").fetchall()]
    if preds:
        cols = ("target_issue", "model", "reds", "blues", "budget", "special",
                "tickets_json", "created_at", "evaluated", "result_json")
        sql = (
            f"INSERT INTO prediction_log({', '.join(cols)}) VALUES({', '.join('?' for _ in cols)}) "
            "ON DUPLICATE KEY UPDATE reds=VALUES(reds), blues=VALUES(blues), special=VALUES(special), "
            "tickets_json=VALUES(tickets_json), created_at=VALUES(created_at), "
            "evaluated=VALUES(evaluated), result_json=VALUES(result_json)"
        )
        dst.executemany(sql, [tuple(p[c] for c in cols) for p in preds])
        dst.commit()

    # 3) meta
    for name, value in src.execute("SELECT name, value FROM meta").fetchall():
        db.set_meta(dst, name, value)

    # 4) backtest_cache（payload 是 JSON 文本，用 set_cache 重新序列化保证一致）
    for key, payload in src.execute("SELECT cache_key, payload FROM backtest_cache").fetchall():
        db.set_cache(dst, key, json.loads(payload))

    return {"draws": len(draws), "prizes": len(prizes), "prediction_log": len(preds)}


def verify(src: sqlite3.Connection, dst) -> tuple[bool, list[str]]:
    lines: list[str] = []
    ok = True
    sc, dc = src_counts(src), dst_counts(dst)
    lines.append(f"{'表':<16}{'SQLite':>8}{'MySQL':>8}  结果")
    for t in sc:
        same = sc[t] == dc[t]
        ok = ok and same
        lines.append(f"{t:<16}{sc[t]:>8}{dc[t]:>8}  {'✓ 一致' if same else '✗ 不一致'}")
    s_digest = draws_digest(src.execute("SELECT code, reds, blue FROM draws ORDER BY code"))
    d_digest = draws_digest((r["code"], r["reds"], r["blue"]) for r in dst.execute("SELECT code, reds, blue FROM draws ORDER BY code"))
    same_d = s_digest == d_digest
    ok = ok and same_d
    lines.append(f"draws 内容摘要  SQLite={s_digest[:12]}  MySQL={d_digest[:12]}  {'✓ 一致' if same_d else '✗ 不一致'}")
    latest = dst.execute("SELECT code, draw_date, reds, blue FROM draws ORDER BY code DESC LIMIT 1").fetchone()
    lines.append(f"MySQL 最新一期：{latest['code']} {latest['draw_date']} 红 {latest['reds']} 蓝 {latest['blue']}")
    s_keys = {r[0] for r in src.execute("SELECT cache_key FROM backtest_cache")}
    d_keys = {r["cache_key"] for r in dst.execute("SELECT cache_key FROM backtest_cache")}
    same_k = s_keys == d_keys
    ok = ok and same_k
    lines.append(f"回测缓存键：{sorted(d_keys)}  {'✓ 一致' if same_k else '✗ 不一致'}")
    return ok, lines


def main() -> None:
    ap = argparse.ArgumentParser(description="SQLite → MySQL 数据迁移")
    ap.add_argument("--sqlite", default=str(SRC_DEFAULT))
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=3306)
    ap.add_argument("--user", default="root")
    ap.add_argument("--password", default="")
    ap.add_argument("--database", default="ssq")
    ap.add_argument("--write-config", dest="write_config", action="store_true", default=True)
    ap.add_argument("--no-write-config", dest="write_config", action="store_false")
    args = ap.parse_args()

    src_path = Path(args.sqlite)
    if not src_path.exists():
        raise SystemExit(f"SQLite 源库不存在：{src_path}")
    src = sqlite3.connect(str(src_path))
    src.row_factory = sqlite3.Row

    mcfg = {"host": args.host, "port": args.port, "user": args.user,
            "password": args.password, "database": args.database}
    t0 = time.time()
    dst = db.connect_mysql(mcfg)
    print(f"已连接 MySQL：{dst.info}", flush=True)
    db.init_db(dst)

    stats = migrate(src, dst)
    print(f"迁移完成（{time.time() - t0:.2f}s）：{stats}", flush=True)

    ok, lines = verify(src, dst)
    print("\n".join(lines), flush=True)

    if args.write_config:
        cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8")) if CONFIG_PATH.exists() else {}
        cfg["backend"] = "mysql"
        cfg["mysql"] = mcfg
        cfg.setdefault("sqlite", {"path": str(src_path)})
        CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"\n已写入配置 {CONFIG_PATH}：backend=mysql", flush=True)
    dst.close()
    src.close()
    if not ok:
        raise SystemExit("校验未通过，请检查上方不一致项")


if __name__ == "__main__":
    main()
