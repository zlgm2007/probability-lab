#!/usr/bin/env python3
"""把 ssq/schema.py 的 COMMENT_MAP（表/字段中文说明）同步到 MySQL 的 COMMENT 元数据。

在 MySQL 里执行 `SHOW FULL COLUMNS FROM draws` 或 `SHOW TABLE STATUS` 时即可看到中文说明；
可重复执行（幂等），只改注释，不改数据类型/数据/索引。

用法：
    python3 scripts/apply_db_comments.py            # 应用到 config/db.json 指向的 MySQL 库
    python3 scripts/apply_db_comments.py --dry-run  # 只打印将执行的 ALTER 语句
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from probability_lab.ssq import db  # noqa: E402
from probability_lab.ssq.schema import COMMENT_MAP  # noqa: E402


def quote(text: str) -> str:
    return "'" + str(text).replace("\\", "\\\\").replace("'", "''") + "'"


def column_def(col: dict) -> str:
    """按 information_schema 还原列定义（类型/可空/默认值/自增），保证 MODIFY 不改变原语义。"""
    parts = [f"`{col['COLUMN_NAME']}`", col["COLUMN_TYPE"]]
    parts.append("NULL" if col["IS_NULLABLE"] == "YES" else "NOT NULL")
    default = col["COLUMN_DEFAULT"]
    extra = (col["EXTRA"] or "").lower()
    if default is not None:
        if "default_generated" in extra or str(default).upper() in ("CURRENT_TIMESTAMP",):
            parts.append(f"DEFAULT {default}")
        else:
            parts.append(f"DEFAULT {quote(default)}")
    if "auto_increment" in extra:
        parts.append("AUTO_INCREMENT")
    return " ".join(parts)


def main() -> None:
    ap = argparse.ArgumentParser(description="同步表/字段中文注释到 MySQL")
    ap.add_argument("--dry-run", action="store_true", help="只打印 SQL，不执行")
    args = ap.parse_args()

    conn = db.connect()
    if db.dialect_of(conn) != "mysql":
        raise SystemExit("当前配置的存储后端不是 MySQL，请先确认 config/db.json 的 backend=mysql")
    print(f"已连接：{db.describe(conn)['dsn']}", flush=True)

    stmts: list[str] = []
    for table, comments in COMMENT_MAP.items():
        table_comment = comments.get("__table__", "")
        stmts.append(f"ALTER TABLE `{table}` COMMENT = {quote(table_comment)}")
        rows = conn.execute(
            "SELECT COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE, COLUMN_DEFAULT, EXTRA, COLUMN_COMMENT "
            "FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s "
            "ORDER BY ORDINAL_POSITION",
            (table,),
        ).fetchall()
        if not rows:
            print(f"⚠ 表不存在，跳过：{table}")
            continue
        for col in rows:
            name = col["COLUMN_NAME"]
            if name not in comments:
                print(f"⚠ {table}.{name} 未在 COMMENT_MAP 中定义，跳过")
                continue
            stmt_col = column_def(col)
            stmts.append(f"ALTER TABLE `{table}` MODIFY COLUMN {stmt_col} COMMENT {quote(comments[name])}")

    if args.dry_run:
        for s in stmts:
            print(s + ";")
        print(f"\n共 {len(stmts)} 条（dry-run，未执行）")
        conn.close()
        return

    for s in stmts:
        conn.execute(s)
    conn.commit()

    # 复核：统计已带注释的列数与表注释
    total = conn.execute(
        "SELECT COUNT(*) AS c FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = DATABASE() AND COLUMN_COMMENT <> ''"
    ).fetchone()["c"]
    print(f"✓ 已应用 {len(stmts)} 条 ALTER；当前库内带注释字段数：{total}")
    for table in COMMENT_MAP:
        row = conn.execute(
            "SELECT TABLE_COMMENT FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s",
            (table,),
        ).fetchone()
        print(f"  {table:<15} {row['TABLE_COMMENT'] if row else '?'}")
    conn.close()


if __name__ == "__main__":
    main()
