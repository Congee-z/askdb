# -*- coding: utf-8 -*-
"""工具层：给模型用的「手」。

每个工具两件事：一张 JSON Schema（告诉模型怎么调）+ 一个实现（真正干活）。
dispatch 永远返回可 JSON 序列化的 dict，永远不抛异常。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from . import config, db

# ---------------------------------------------------------------- 工具声明
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "list_tables",
            "description": "列出数据库里所有的表名。不确定有哪些数据时先调用它。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "describe_table",
            "description": "查看某张表的建表语句、字段类型和前 3 行样例数据。写 SQL 前必须先看表结构。",
            "parameters": {
                "type": "object",
                "properties": {
                    "table": {"type": "string", "description": "表名，必须是 list_tables 返回的名字之一"}
                },
                "required": ["table"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_sql",
            "description": (
                "执行一条只读 SQL（SELECT / WITH），返回列名与前 200 行。"
                "如果报错，error 字段会告诉你怎么错的，请据此修正后重试。"
                "如果返回 0 行，先怀疑自己的过滤条件写错，再怀疑真的没数据。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "sql": {"type": "string", "description": "单条 SELECT 语句，不要带分号"}
                },
                "required": ["sql"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "make_chart",
            "description": "把上一条 run_sql 的结果画成图表保存为 PNG。只有用户明确要看图时才调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["bar", "line", "pie"], "description": "图类型"},
                    "title": {"type": "string", "description": "图表标题"},
                    "x_column": {"type": "string", "description": "作为横轴的列名"},
                    "y_column": {"type": "string", "description": "作为纵轴的列名"},
                },
                "required": ["kind", "x_column", "y_column"],
            },
        },
    },
]


# ---------------------------------------------------------------- 上下文
class ToolContext:
    """在一次问答里共享状态：记住最近一次查询结果，供画图工具使用。"""

    def __init__(self) -> None:
        self.last_result: dict | None = None

    def __repr__(self) -> str:  # pragma: no cover
        return f"<ToolContext last={'yes' if self.last_result else 'no'}>"


# ---------------------------------------------------------------- 实现
def _make_chart(ctx: ToolContext, kind: str, title: str, x_column: str, y_column: str) -> dict:
    last = ctx.last_result
    if not last or not last.get("ok"):
        return {"ok": False, "error": "还没有可用的查询结果，请先成功执行一次 run_sql"}

    columns = last["columns"]
    if x_column not in columns or y_column not in columns:
        return {"ok": False, "error": f"列名不对。可选列：{columns}"}

    xi, yi = columns.index(x_column), columns.index(y_column)
    labels = [str(r[xi]) for r in last["rows"]]
    values = [r[yi] for r in last["rows"]]

    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib import font_manager

        # 尽量让中文标题不乱码
        for name in ("Microsoft YaHei", "SimHei", "DejaVu Sans"):
            if any(f.name == name for f in font_manager.fontManager.ttflist):
                plt.rcParams["font.sans-serif"] = [name]
                break
        plt.rcParams["axes.unicode_minus"] = False

        fig, ax = plt.subplots(figsize=(8, 4.5), dpi=120)
        if kind == "pie":
            ax.pie(values, labels=labels, autopct="%1.1f%%")
        elif kind == "line":
            ax.plot(labels, values, marker="o")
        else:
            ax.bar(labels, values)
        ax.set_title(title or f"{y_column} by {x_column}")
        ax.set_xlabel(x_column)
        ax.set_ylabel(y_column)
        plt.setp(ax.get_xticklabels(), rotation=30, ha="right")
        fig.tight_layout()

        config.CHART_DIR.mkdir(parents=True, exist_ok=True)
        out = config.CHART_DIR / f"chart_{datetime.now():%Y%m%d_%H%M%S}.png"
        fig.savefig(out)
        plt.close(fig)
        return {"ok": True, "path": str(out)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"画图失败：{type(exc).__name__}: {exc}"}


def dispatch(name: str, args: dict, ctx: ToolContext) -> dict:
    """按名字调用工具。任何异常都转成 {"ok": False, "error": ...} 交给模型处理。"""
    try:
        if name == "list_tables":
            tables = db.list_tables(config.DB_PATH)
            return {"ok": True, "tables": tables, "count": len(tables)}

        if name == "describe_table":
            return db.describe_table(config.DB_PATH, str(args.get("table", "")))

        if name == "run_sql":
            result = db.run_sql(config.DB_PATH, str(args.get("sql", "")))
            if result.get("ok"):
                ctx.last_result = result
            return result

        if name == "make_chart":
            return _make_chart(
                ctx,
                str(args.get("kind", "bar")),
                str(args.get("title", "")),
                str(args.get("x_column", "")),
                str(args.get("y_column", "")),
            )

        return {"ok": False, "error": f"未知工具：{name}"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"工具执行异常：{type(exc).__name__}: {exc}"}


def to_json(obj: dict, limit: int = 4000) -> str:
    """喂回给模型的字符串：限制长度，避免一次查询撑爆上下文。"""
    text = json.dumps(obj, ensure_ascii=False, default=str)
    if len(text) > limit:
        text = text[:limit] + f"...(已截断，原始长度 {len(text)})"
    return text
