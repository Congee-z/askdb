# -*- coding: utf-8 -*-
"""数据层：只读连接 + SQL 安全校验 + 超时保护。

这一层的设计目标只有一个：**模型写出来的 SQL 不能把数据库搞坏，也不能把服务拖死。**
"""
from __future__ import annotations

import re
import sqlite3
import time
from pathlib import Path

MAX_ROWS = 200          # 单次查询最多返回行数
TIMEOUT_SECONDS = 10    # 单条查询最长执行时间

# 写操作 / 危险操作黑名单（宁可误杀，不可放过）
_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|replace|attach|detach|"
    r"pragma|vacuum|reindex|truncate)\b",
    re.IGNORECASE,
)
_ALLOWED_HEAD = re.compile(r"^\s*(select|with)\b", re.IGNORECASE)


class QueryError(Exception):
    """SQL 被安全策略拒绝，或执行失败。"""


def connect(db_path: str | Path) -> sqlite3.Connection:
    """只读模式打开，即使模型绕过校验也写不进去。"""
    conn = sqlite3.connect(f"file:{Path(db_path).as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def validate(sql: str) -> str:
    """静态校验：只允许单条 SELECT / WITH。"""
    s = (sql or "").strip()
    if not s:
        raise QueryError("SQL 为空")
    s = s.rstrip(";").strip()
    if ";" in s:
        raise QueryError("只允许执行单条语句（检测到分号），请把多条 SQL 合并或只保留一条")
    if not _ALLOWED_HEAD.match(s):
        raise QueryError("只允许 SELECT 或 WITH 开头的只读查询")
    if _FORBIDDEN.search(s):
        raise QueryError("检测到写操作或危险关键字，只允许只读查询")
    return s


def run_sql(db_path: str | Path, sql: str) -> dict:
    """执行查询，永不抛异常——错误会作为结果返回给模型，让它自己改。"""
    started = time.time()
    try:
        safe_sql = validate(sql)
    except QueryError as exc:
        return {"ok": False, "error": str(exc), "elapsed_ms": 0}

    conn = None
    try:
        conn = connect(db_path)
        deadline = started + TIMEOUT_SECONDS
        ticks = [0]

        def _progress() -> int:
            ticks[0] += 1
            return 1 if time.time() > deadline else 0

        conn.set_progress_handler(_progress, 1000)
        cur = conn.execute(safe_sql)
        columns = [d[0] for d in (cur.description or [])]
        rows = cur.fetchmany(MAX_ROWS)
        return {
            "ok": True,
            "columns": columns,
            "rows": [list(r) for r in rows],
            "row_count": len(rows),
            "truncated": len(rows) >= MAX_ROWS,
            "elapsed_ms": int((time.time() - started) * 1000),
            "sql": safe_sql,
        }
    except sqlite3.OperationalError as exc:
        msg = str(exc)
        if "interrupted" in msg.lower():
            msg = f"查询超过 {TIMEOUT_SECONDS} 秒被中止，请缩小范围或加过滤条件"
        return {"ok": False, "error": msg, "elapsed_ms": int((time.time() - started) * 1000)}
    except Exception as exc:  # noqa: BLE001 最后兜底，保证 agent 循环不中断
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "elapsed_ms": 0}
    finally:
        if conn is not None:
            conn.close()


def list_tables(db_path: str | Path) -> list[str]:
    conn = connect(db_path)
    try:
        cur = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
        return [r[0] for r in cur.fetchall()]
    finally:
        conn.close()


def describe_table(db_path: str | Path, table: str) -> dict:
    """返回建表语句、字段列表、前 3 行样例。"""
    names = list_tables(db_path)
    if table not in names:
        return {"ok": False, "error": f"表 {table!r} 不存在，可用表：{names}"}

    conn = connect(db_path)
    try:
        ddl_row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
        cols = [
            {"name": r["name"], "type": r["type"], "pk": bool(r["pk"])}
            for r in conn.execute(f'PRAGMA table_info("{table}")').fetchall()
        ]
        sample = conn.execute(f'SELECT * FROM "{table}" LIMIT 3').fetchall()
        return {
            "ok": True,
            "table": table,
            "ddl": ddl_row["sql"] if ddl_row else "",
            "columns": cols,
            "sample_rows": [dict(r) for r in sample],
            "row_total": conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0],
        }
    finally:
        conn.close()
