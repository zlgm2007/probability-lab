"""存储层：开奖数据、奖级明细、预测与回测结果。

支持两种后端（同一套 SQL 接口，业务代码无需感知）：
- sqlite（默认）：data/ssq.db，零配置，单文件；
- mysql：本机/远端 MySQL（需 pymysql），连接参数来自 config/db.json 或环境变量。

配置优先级：环境变量 > config/db.json > 默认值（sqlite）。
    SSQ_DB_BACKEND=sqlite|mysql
    SSQ_SQLITE_PATH=data/ssq.db
    SSQ_MYSQL_HOST / SSQ_MYSQL_PORT / SSQ_MYSQL_USER / SSQ_MYSQL_PASSWORD / SSQ_MYSQL_DATABASE
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from ..paths import CONFIG_PATH, SSQ_DB_PATH, resolve_path
from .schema import MYSQL_DDL, SCHEMA

DB_PATH = SSQ_DB_PATH
TZ = timezone(timedelta(hours=8))

DEFAULT_CONFIG: dict[str, Any] = {
    "backend": "sqlite",
    "sqlite": {"path": str(DB_PATH)},
    "mysql": {"host": "127.0.0.1", "port": 3306, "user": "root", "password": "", "database": "ssq"},
}

def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


# --------------------------------------------------------------------------- 配置
def load_config() -> dict[str, Any]:
    cfg: dict[str, Any] = json.loads(json.dumps(DEFAULT_CONFIG))
    if CONFIG_PATH.exists():
        try:
            user = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            for key, val in user.items():
                if isinstance(val, dict) and isinstance(cfg.get(key), dict):
                    cfg[key].update(val)
                else:
                    cfg[key] = val
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"无法解析数据库配置 {CONFIG_PATH}: {exc}") from exc
    env = os.environ
    if env.get("SSQ_DB_BACKEND"):
        cfg["backend"] = env["SSQ_DB_BACKEND"].strip().lower()
    if env.get("SSQ_SQLITE_PATH"):
        cfg["sqlite"]["path"] = env["SSQ_SQLITE_PATH"]
    for key in ("host", "user", "password", "database"):
        val = env.get(f"SSQ_MYSQL_{key.upper()}")
        if val is not None:
            cfg["mysql"][key] = val
    if env.get("SSQ_MYSQL_PORT"):
        cfg["mysql"]["port"] = int(env["SSQ_MYSQL_PORT"])
    # sqlite 路径允许写相对路径（按项目根目录解析）
    cfg["sqlite"]["path"] = str(resolve_path(cfg["sqlite"]["path"]))
    if cfg["backend"] not in ("sqlite", "mysql"):
        raise RuntimeError(f"不支持的数据库后端: {cfg['backend']}（可选 sqlite / mysql）")
    return cfg


# --------------------------------------------------------------------------- MySQL 适配器
def _translate_sql(sql: str) -> str:
    """把 SQLite 风格 SQL 改写为 MySQL 可用形式（占位符与 upsert 语法）。"""
    s = sql
    m = re.search(r"ON\s+CONFLICT\s*\([^)]*\)\s+DO\s+UPDATE\s+SET\s+(.*)$", s, flags=re.I | re.S)
    if m:
        assigns = re.sub(
            r"(\w+)\s*=\s*excluded\.(\w+)",
            lambda mm: f"{mm.group(1)}=VALUES({mm.group(2)})",
            m.group(1),
        )
        s = s[: m.start()] + "ON DUPLICATE KEY UPDATE " + assigns
    s = re.sub(r"(?<![:%\w]):([A-Za-z_]\w*)", r"%(\1)s", s)
    s = s.replace("?", "%s")
    return s


class MySQLCursor:
    """pymysql 游标的薄包装：保证底层游标在用完后关闭（连接带缓冲游标）。"""

    def __init__(self, cur, conn):
        self._cur = cur
        self._conn = conn

    def fetchone(self):
        row = self._cur.fetchone()
        return row

    def fetchall(self):
        return self._cur.fetchall()

    def __iter__(self):
        return iter(self._cur.fetchall())

    def close(self):
        try:
            self._cur.close()
        except Exception:  # noqa: BLE001
            pass


class MySQLConnection:
    """用与 sqlite3.Connection 相同的调用方式操作 MySQL。"""

    dialect = "mysql"

    def __init__(self, conn, info: str, mcfg: dict[str, Any] | None = None):
        self._conn = conn
        self.info = info
        self._mcfg = mcfg

    @staticmethod
    def _lost(exc: Exception) -> bool:
        """连接被服务端断开（wait_timeout / 网络抖动）时可重连重试一次。"""
        code = exc.args[0] if getattr(exc, "args", None) else None
        return code in (2006, 2013, 0) or "gone away" in str(exc) or "Lost connection" in str(exc)

    def _reconnect(self) -> None:
        if not self._mcfg:
            raise RuntimeError("缺少连接参数，无法重连 MySQL")
        try:
            self._conn.close()
        except Exception:  # noqa: BLE001
            pass
        self._conn = _open_mysql_raw(self._mcfg)

    def execute(self, sql: str, params: Any = None) -> MySQLCursor:
        for attempt in (1, 2):
            cur = self._conn.cursor()
            try:
                cur.execute(_translate_sql(sql), params)
                return MySQLCursor(cur, self)
            except Exception as exc:
                try:
                    cur.close()
                except Exception:  # noqa: BLE001
                    pass
                if attempt == 1 and self._lost(exc):
                    self._reconnect()
                    continue
                raise
        raise RuntimeError("unreachable")

    def executemany(self, sql: str, seq: Iterable[Any]) -> None:
        rows = list(seq)
        for attempt in (1, 2):
            cur = self._conn.cursor()
            try:
                cur.executemany(_translate_sql(sql), rows)
                return
            except Exception as exc:
                if attempt == 1 and self._lost(exc):
                    self._reconnect()
                    continue
                raise
            finally:
                try:
                    cur.close()
                except Exception:  # noqa: BLE001
                    pass

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "MySQLConnection":
        # 连接默认 autocommit=True（读操作各自独立事务，总能读到最新已提交数据）；
        # 进入 with 块时显式开启事务，保证多语句写入的原子性（与 sqlite3 的 with conn 语义一致）。
        try:
            self._conn.begin()
        except Exception:  # noqa: BLE001
            pass
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        if exc_type is None:
            self._conn.commit()
        else:
            self._conn.rollback()
        return False


def _connect_sqlite(path: Path | str) -> sqlite3.Connection:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _open_mysql_raw(mcfg: dict[str, Any]):
    """打开一条 pymysql 连接（自动建库并切库）；由 MySQLConnection 管理生命周期。"""
    try:
        import pymysql
        from pymysql.cursors import DictCursor
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("使用 MySQL 后端需要先安装驱动：pip install pymysql") from exc
    database = str(mcfg.get("database") or "ssq")
    if not re.fullmatch(r"[A-Za-z0-9_]+", database):
        raise RuntimeError(f"数据库名不合法: {database!r}")
    raw = pymysql.connect(
        host=str(mcfg.get("host") or "127.0.0.1"), port=int(mcfg.get("port") or 3306),
        user=str(mcfg.get("user") or "root"), password=str(mcfg.get("password") or ""),
        charset="utf8mb4", autocommit=True, connect_timeout=6, cursorclass=DictCursor,
    )
    try:
        with raw.cursor() as cur:
            cur.execute(
                f"CREATE DATABASE IF NOT EXISTS `{database}` "
                "DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
            cur.execute(f"USE `{database}`")
        raw.commit()
    except Exception:
        raw.close()
        raise
    return raw


def _connect_mysql(mcfg: dict[str, Any]) -> MySQLConnection:
    raw = _open_mysql_raw(mcfg)
    dsn = f"mysql://{mcfg.get('user') or 'root'}@{mcfg.get('host') or '127.0.0.1'}:{int(mcfg.get('port') or 3306)}/{mcfg.get('database') or 'ssq'}"
    return MySQLConnection(raw, dsn, mcfg)


def connect(db_path: Path | str | None = None, backend: str | None = None) -> Any:
    """建立数据库连接。显式传 db_path 时固定走 SQLite（便于测试/离线工具）。"""
    if db_path is not None:
        return _connect_sqlite(db_path)
    cfg = load_config()
    chosen = (backend or cfg["backend"]).strip().lower()
    if chosen == "mysql":
        return _connect_mysql(cfg["mysql"])
    return _connect_sqlite(cfg["sqlite"]["path"])


def connect_mysql(mcfg: dict[str, Any]) -> MySQLConnection:
    """按给定参数连接 MySQL（供迁移脚本等显式指定目标库使用）。"""
    return _connect_mysql(mcfg)


def dialect_of(conn: Any) -> str:
    return getattr(conn, "dialect", "sqlite")


def describe(conn: Any) -> dict[str, str]:
    """返回当前连接对应的存储后端描述，用于展示与排查。"""
    if dialect_of(conn) == "mysql":
        return {"backend": "mysql", "dsn": conn.info}
    try:
        row = conn.execute("PRAGMA database_list").fetchone()
        path = row["file"] if row and row["file"] else str(DB_PATH)
    except Exception:  # noqa: BLE001
        path = str(DB_PATH)
    return {"backend": "sqlite", "dsn": f"sqlite://{path}"}


def table_columns(conn: Any, table: str) -> set[str]:
    if dialect_of(conn) == "mysql":
        rows = conn.execute(
            "SELECT COLUMN_NAME AS c FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = ?",
            (table,),
        ).fetchall()
        return {r["c"] for r in rows}
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return {r["name"] for r in rows}


def _pred_index_names(conn: Any) -> set[str]:
    rows = conn.execute(
        "SELECT DISTINCT INDEX_NAME AS n FROM information_schema.STATISTICS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'prediction_log'"
    ).fetchall()
    return {r["n"] for r in rows}


def init_db(conn: Any) -> None:
    if dialect_of(conn) == "mysql":
        for stmt in MYSQL_DDL:
            conn.execute(stmt)
        conn.commit()
        cols = table_columns(conn, "prediction_log")
        if "special" not in cols:
            conn.execute("ALTER TABLE prediction_log ADD COLUMN special TINYINT DEFAULT 0")
        if "source" not in cols:
            conn.execute("ALTER TABLE prediction_log ADD COLUMN source VARCHAR(16) DEFAULT 'manual'")
        idx = _pred_index_names(conn)
        if "idx_pred_issue_model_budget" in idx:
            conn.execute("ALTER TABLE prediction_log DROP INDEX idx_pred_issue_model_budget")
        if "idx_pred_issue_model_budget_special" not in idx:
            conn.execute(
                "ALTER TABLE prediction_log ADD UNIQUE KEY "
                "idx_pred_issue_model_budget_special (target_issue, model, budget, special)"
            )
        conn.commit()
        return
    conn.executescript(SCHEMA)
    cols = table_columns(conn, "prediction_log")
    if "special" not in cols:
        conn.execute("ALTER TABLE prediction_log ADD COLUMN special INTEGER DEFAULT 0")
    if "source" not in cols:
        conn.execute("ALTER TABLE prediction_log ADD COLUMN source TEXT DEFAULT 'manual'")
    conn.execute("DROP INDEX IF EXISTS idx_pred_issue_model_budget")
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_pred_issue_model_budget_special "
        "ON prediction_log(target_issue, model, budget, special)"
    )
    # 旧版 SQLite 库列名迁移：meta.key -> meta.name，backtest_cache.key -> backtest_cache.cache_key
    meta_cols = table_columns(conn, "meta")
    if "key" in meta_cols and "name" not in meta_cols:
        conn.execute("ALTER TABLE meta RENAME COLUMN key TO name")
    cache_cols = table_columns(conn, "backtest_cache")
    if "key" in cache_cols and "cache_key" not in cache_cols:
        conn.execute("ALTER TABLE backtest_cache RENAME COLUMN key TO cache_key")
    conn.commit()


# --------------------------------------------------------------------------- 解析
def parse_money(raw: Any) -> int | None:
    """奖金字段可能带括号说明，取开头数字部分。"""
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    m = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)", s.replace(",", ""))
    if not m:
        return None
    return int(float(m.group(1)))


def parse_int(raw: Any) -> int | None:
    if raw is None:
        return None
    s = str(raw).strip().replace(",", "")
    if not s:
        return None
    try:
        return int(float(s))
    except ValueError:
        return None


def parse_api_draw(item: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    code = str(item["code"]).strip()
    date_raw = str(item.get("date", "")).strip()
    m = re.match(r"(\d{4}-\d{2}-\d{2})", date_raw)
    draw_date = m.group(1) if m else date_raw
    week_m = re.search(r"\(([^)]+)\)", date_raw)
    week = week_m.group(1) if week_m else item.get("week", "")
    reds = sorted(int(x) for x in str(item["red"]).split(",") if str(x).strip())
    if len(reds) != 6:
        raise ValueError(f"期号 {code} 红球数量异常: {item.get('red')}")
    blue = int(item["blue"])
    draw = {
        "code": code,
        "issue_year": int(code[:4]),
        "seq": int(code[4:]),
        "draw_date": draw_date,
        "week": week,
        "reds": ",".join(f"{n:02d}" for n in reds),
        "blue": blue,
        "sales": parse_int(item.get("sales")),
        "poolmoney": parse_int(item.get("poolmoney")),
        "content": item.get("content", ""),
        "raw_json": json.dumps(item, ensure_ascii=False),
        "fetched_at": now_iso(),
    }
    prizes: list[dict[str, Any]] = []
    for g in item.get("prizegrades") or []:
        try:
            gtype = int(g.get("type"))
        except (TypeError, ValueError):
            continue
        if gtype < 1 or gtype > 7:
            continue
        money_raw = g.get("typemoney")
        prizes.append(
            {
                "code": code,
                "type": gtype,
                "num": parse_int(g.get("typenum")),
                "money": parse_money(money_raw),
                "money_raw": None if money_raw is None else str(money_raw),
            }
        )
    return draw, prizes


# --------------------------------------------------------------------------- 读写
def upsert_draws(conn: Any, draws: Iterable[dict], prizes: Iterable[dict]) -> int:
    draws = list(draws)
    prizes = list(prizes)
    with conn:
        if draws:
            conn.executemany(
                """
                INSERT INTO draws(code, issue_year, seq, draw_date, week, reds, blue, sales,
                                  poolmoney, content, raw_json, fetched_at)
                VALUES(:code, :issue_year, :seq, :draw_date, :week, :reds, :blue, :sales,
                       :poolmoney, :content, :raw_json, :fetched_at)
                ON CONFLICT(code) DO UPDATE SET
                    issue_year=excluded.issue_year, seq=excluded.seq, draw_date=excluded.draw_date,
                    week=excluded.week, reds=excluded.reds, blue=excluded.blue, sales=excluded.sales,
                    poolmoney=excluded.poolmoney, content=excluded.content,
                    raw_json=excluded.raw_json, fetched_at=excluded.fetched_at
                """,
                draws,
            )
            conn.executemany("DELETE FROM prizes WHERE code = ?", [(d["code"],) for d in draws])
        if prizes:
            conn.executemany(
                """
                INSERT INTO prizes(code, type, num, money, money_raw)
                VALUES(:code, :type, :num, :money, :money_raw)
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
        "reds": [int(x) for x in row["reds"].split(",")],
        "blue": int(row["blue"]),
        "sales": row["sales"],
        "poolmoney": row["poolmoney"],
        "content": row["content"],
    }


def get_draws(conn: Any, ascending: bool = True) -> list[dict[str, Any]]:
    order = "ASC" if ascending else "DESC"
    rows = conn.execute(f"SELECT * FROM draws ORDER BY code {order}").fetchall()
    return [row_to_draw(r) for r in rows]


def get_prizes_map(conn: Any) -> dict[str, dict[int, dict[str, Any]]]:
    out: dict[str, dict[int, dict[str, Any]]] = {}
    for r in conn.execute("SELECT * FROM prizes"):
        out.setdefault(r["code"], {})[r["type"]] = {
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
