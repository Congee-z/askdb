# -*- coding: utf-8 -*-
"""单次直出基线：给模型完整 DDL，只要求它输出一条 SQL。

两处共用：
1. eval 里的 baseline 对照组；
2. pipeline 的「第一跳」——直出失败才升级到 Agent。
"""
from __future__ import annotations

from . import config, db, llm, textutil

SYSTEM = (
    "你是 SQL 专家。根据用户问题和数据库表结构，只输出一条 SQLite 查询语句，"
    "不要解释，不要输出其它文字。"
)


def full_schema(db_path=None) -> str:
    """取全部建表语句。真实系统里表一多就塞不进上下文，eval 里只用于对照组。"""
    path = db_path or config.DB_PATH
    parts = []
    for table in db.list_tables(path):
        info = db.describe_table(path, table)
        parts.append(info.get("ddl") or f"-- {table}")
    return "\n\n".join(parts)


def build_prompt(schema: str, question: str) -> str:
    return (
        f"数据库表结构：\n{schema}\n\n"
        f"问题：{question}\n\n"
        "只输出一条 SQLite 查询语句。"
    )


def one_shot(question: str, schema: str | None = None, db_path=None) -> tuple[str, dict]:
    """一次调用直出 SQL，返回 (sql, usage)。"""
    schema = schema or full_schema(db_path)
    text, usage = llm.complete_text(build_prompt(schema, question), SYSTEM, return_usage=True)
    return textutil.extract_sql(text), usage
