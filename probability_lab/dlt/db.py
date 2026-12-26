"""超级大乐透存储层（独立数据库 dlt，与双色球 ssq 库物理隔离）。

配置优先级：环境变量 DLT_* > config/db.json 的 "dlt" 段 > 继承 db.json 的 mysql/sqlite 连接信息（库名强制为 dlt）。
    DLT_DB_BACKEND=sqlite|mysql
    DLT_SQLITE_PATH=data/dlt.db
    DLT_MYSQL_HOST / DLT_MYSQL_PORT / DLT_MYSQL_USER / DLT_MYSQL_PASSWORD / DLT_MYSQL_DATABASE
安全约束：MySQL 库名不允许为 ssq，防止与双色球数据混淆。
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from ..paths import CONFIG_PATH, DLT_DB_PATH, resolve_path
from ..ssq.db import (  # 复用底层 SQLite/MySQL 适配器（与双色球同款，仅连接配置独立）
    _connect_mysql,
    _connect_sqlite,
    dialect_of,
    now_iso,
    parse_int,
    parse_money,
    table_columns,
)

from .schema import MYSQL_DDL, SCHEMA

DB_PATH = DLT_DB_PATH
TZ = timezone(timedelta(hours=8))
SOURCE = "sporttery.cn"

DEFAULT_CONFIG: dict[str, Any] = {
    "backend": "sqlite",
    "sqlite": {"path": str(DB_PATH)},
    "mysql": {"host": "127.0.0.1", "port": 3306, "user": "root", "password": "", "database": "dlt"},
}

CHINESE_TIER = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def load_config() -> dict[str, Any]:
    cfg: dict[str, Any] = json.loads(json.dumps(DEFAULT_CONFIG))
    if CONFIG_PATH.exists():
        user = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        # 继承双色球的连接方式，但库名/文件永远独立
        if isinstance(user.get("mysql"), dict):
            cfg["mysql"].update({k: v for k, v in user["mysql"].items() if k != "database"})
            cfg["sqlite"]["path"] = str(DB_PATH)
        if "backend" in user:
            cfg["backend"] = user["backend"]
        sec = user.get("dlt") if isinstance(user.get("dlt"), dict) else {}
        if sec.get("backend"):
            cfg["backend"] = sec["backend"]
        if isinstance(sec.get("mysql"), dict):
            cfg["mysql"].update(sec["mysql"])
        if isinstance(sec.get("sqlite"), dict):
            cfg["sqlite"].update(sec["sqlite"])
    env = os.environ
    if env.get("DLT_DB_BACKEND"):
        cfg["backend"] = env["DLT_DB_BACKEND"].strip().lower()
    if env.get("DLT_SQLITE_PATH"):
        cfg["sqlite"]["path"] = env["DLT_SQLITE_PATH"]
    for key in ("host", "user", "password", "database"):
        val = env.get(f"DLT_MYSQL_{key.upper()}")
        if val is not None:
            cfg["mysql"][key] = val
    if env.get("DLT_MYSQL_PORT"):
        cfg["mysql"]["port"] = int(env["DLT_MYSQL_PORT"])
    # sqlite 路径允许写相对路径（按项目根目录解析）
    cfg["sqlite"]["path"] = str(resolve_path(cfg["sqlite"]["path"]))
    if cfg["backend"] not in ("sqlite", "mysql"):
        raise RuntimeError(f"不支持的数据库后端: {cfg['backend']}（可选 sqlite / mysql）")
    if cfg["backend"] == "mysql":
        database = str(cfg["mysql"].get("database") or "dlt")
        if not re.fullmatch(r"[A-Za-z0-9_]+", database):
            raise RuntimeError(f"数据库名不合法: {database!r}")
        if database == "ssq":
            raise RuntimeError("大乐透数据库名不得为 ssq（与双色球隔离）")
    return cfg


def connect(db_path: Path | str | None = None, backend: str | None = None) -> Any:
    """建立大乐透数据库连接。显式传 db_path 时固定走 SQLite（测试/离线工具）。"""
    if db_path is not None:
        return _connect_sqlite(db_path)
    cfg = load_config()
    chosen = (backend or cfg["backend"]).strip().lower()
    if chosen == "mysql":
        return _connect_mysql(cfg["mysql"])
    return _connect_sqlite(cfg["sqlite"]["path"])


def describe(conn: Any) -> dict[str, str]:
    if dialect_of(conn) == "mysql":
        return {"backend": "mysql", "dsn": conn.info}
    try:
        row = conn.execute("PRAGMA database_list").fetchone()
        path = row["file"] if row and row["file"] else str(DB_PATH)
    except Exception:  # noqa: BLE001
        path = str(DB_PATH)
    return {"backend": "sqlite", "dsn": f"sqlite://{path}"}


def init_db(conn: Any) -> None:
    if dialect_of(conn) == "mysql":
        for stmt in MYSQL_DDL:
            conn.execute(stmt)
        conn.commit()
        return
    conn.executescript(SCHEMA)
    conn.commit()


# --------------------------------------------------------------------------- 解析
_TIER_RE = re.compile(r"^(一|二|三|四|五|六|七|八|九)等奖$")
_CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def detect_era(labels: Iterable[str]) -> str:
    """按官方奖级标签判断规则时代：含九等奖=B(9级)，含七等奖=C(7级)，否则 A(6级)。"""
    s = set(labels)
    if "九等奖" in s:
        return "B"
    if "七等奖" in s:
        return "C"
    return "A"


def parse_api_draw(item: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """解析体彩官网 getHistoryPageListV1 单条开奖记录。"""
    code = str(item["lotteryDrawNum"]).strip()
    if not re.fullmatch(r"\d{5}", code):
        raise ValueError(f"期号格式异常: {code!r}")
    draw_date = str(item["lotteryDrawTime"]).strip()[:10]
    d = datetime.strptime(draw_date, "%Y-%m-%d")
    nums = [int(x) for x in str(item["lotteryDrawResult"]).split()]
    if len(nums) != 7:
        raise ValueError(f"期号 {code} 开奖号码数量异常: {item.get('lotteryDrawResult')!r}")
    fronts = sorted(nums[:5])
    backs = sorted(nums[5:])
    if len(set(fronts)) != 5 or min(fronts) < 1 or max(fronts) > 35:
        raise ValueError(f"期号 {code} 前区号码异常: {fronts}")
    if len(set(backs)) != 2 or min(backs) < 1 or max(backs) > 12:
        raise ValueError(f"期号 {code} 后区号码异常: {backs}")

    base_prizes: list[tuple[int, str, Any]] = []
    labels: list[str] = []
    for p in item.get("prizeLevelList") or []:
        label = str(p.get("prizeLevel") or "").strip()
        labels.append(label)
        m = _TIER_RE.match(label)
        if not m:
            continue  # 跳过 "一等奖(追加)" / "三等奖派奖" 等
        base_prizes.append((_CN_NUM[m.group(1)], label, p))
    if not base_prizes:
        # 极少数早期记录若无标准标签，按奖级数量兜底
        raise ValueError(f"期号 {code} 无基本奖级明细")
    era = detect_era(labels)

    draw = {
        "code": code,
        "issue_year": 2000 + int(code[:2]),
        "seq": int(code[2:]),
        "draw_date": draw_date,
        "week": "一二三四五六日"[d.weekday()],
        "fronts": ",".join(f"{n:02d}" for n in fronts),
        "backs": ",".join(f"{n:02d}" for n in backs),
        "sales": parse_int(item.get("totalSaleAmount")),
        "poolmoney": parse_money(item.get("poolBalanceAfterdraw")),
        "rules_era": era,
        "source": SOURCE,
        "raw_json": json.dumps(item, ensure_ascii=False),
        "fetched_at": now_iso(),
    }
    prizes: list[dict[str, Any]] = []
    for tier, label, p in base_prizes:
        amount = p.get("stakeAmount")
        prizes.append({
            "code": code,
            "tier": tier,
            "tier_label": label,
            "num": parse_int(p.get("stakeCount")),
            "money": parse_money(amount),
            "money_raw": None if amount is None else str(amount),
        })
    return draw, prizes


# --------------------------------------------------------------------------- 读写
def upsert_draws(conn: Any, draws: Iterable[dict], prizes: Iterable[dict]) -> int:
    draws = list(draws)
    prizes = list(prizes)
    with conn:
        if draws:
            conn.executemany(
                """
                INSERT INTO draws(code, issue_year, seq, draw_date, week, fronts, backs, sales,
                                  poolmoney, rules_era, source, raw_json, fetched_at)
                VALUES(:code, :issue_year, :seq, :draw_date, :week, :fronts, :backs, :sales,
                       :poolmoney, :rules_era, :source, :raw_json, :fetched_at)
                ON CONFLICT(code) DO UPDATE SET
                    issue_year=excluded.issue_year, seq=excluded.seq, draw_date=excluded.draw_date,
                    week=excluded.week, fronts=excluded.fronts, backs=excluded.backs, sales=excluded.sales,
                    poolmoney=excluded.poolmoney, rules_era=excluded.rules_era,
                    raw_json=excluded.raw_json, fetched_at=excluded.fetched_at
                """,
                draws,
            )
            conn.executemany("DELETE FROM prizes WHERE code = ?", [(d["code"],) for d in draws])
        if prizes:
            conn.executemany(
                """
                INSERT INTO prizes(code, tier, tier_label, num, money, money_raw)
                VALUES(:code, :tier, :tier_label, :num, :money, :money_raw)
                """,
                prizes,
            )
    return len(draws)


def row_to_draw(row: Any) -> dict[str, Any]:
    return {
        "code": row["code"],
        "issue_year": row["issue_year"],
        "seq": row["seq"],
        "date": row["draw_date"],
        "week": row["week"],
        "fronts": [int(x) for x in row["fronts"].split(",")],
        "backs": [int(x) for x in row["backs"].split(",")],
        "sales": row["sales"],
        "poolmoney": row["poolmoney"],
        "rules_era": row["rules_era"],
    }


def get_draws(conn: Any, ascending: bool = True) -> list[dict[str, Any]]:
    order = "ASC" if ascending else "DESC"
    rows = conn.execute(f"SELECT * FROM draws ORDER BY code {order}").fetchall()
    return [row_to_draw(r) for r in rows]


def get_prizes_map(conn: Any) -> dict[str, dict[int, dict[str, Any]]]:
    out: dict[str, dict[int, dict[str, Any]]] = {}
    for r in conn.execute("SELECT * FROM prizes ORDER BY code, tier"):
        out.setdefault(r["code"], {})[r["tier"]] = {
            "tier": r["tier"],
            "label": r["tier_label"],
            "num": r["num"],
            "money": r["money"],
            "money_raw": r["money_raw"],
        }
    return out


def set_cache(conn: Any, key: str, payload: Any) -> None:
    with conn:
        conn.execute(
            """
            INSERT INTO backtest_cache(cache_key, payload, updated_at) VALUES(?,?,?)
            ON CONFLICT(cache_key) DO UPDATE SET payload=excluded.payload, updated_at=excluded.updated_at
            """,
            (key, json.dumps(payload, ensure_ascii=False), now_iso()),
        )


def get_cache(conn: Any, key: str) -> Any | None:
    row = conn.execute("SELECT payload FROM backtest_cache WHERE cache_key=?", (key,)).fetchone()
    return json.loads(row["payload"]) if row else None


def set_meta(conn: Any, name: str, value: str) -> None:
    with conn:
        conn.execute(
            "INSERT INTO meta(name, value) VALUES(?, ?) "
            "ON CONFLICT(name) DO UPDATE SET value=excluded.value",
            (name, str(value)),
        )


def get_meta(conn: Any, name: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE name=?", (name,)).fetchone()
    return row["value"] if row else None


def get_all_meta(conn: Any) -> dict[str, str]:
    return {r["name"]: r["value"] for r in conn.execute("SELECT name, value FROM meta")}