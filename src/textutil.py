# -*- coding: utf-8 -*-
"""标准化模型输出，让 Agent 的结论和表格不出结构性毛病。"""
from __future__ import annotations

import re
import unicodedata

# 模型爱写的加粗标记，在终端和 GitHub 里都会显示成字面量
_NOISE = re.compile(r"\*\*(.+?)\*\*")

# 模型被要求在结尾写一行 "SQL: ..."，这是「它认为的答案」的权威来源
_DECLARED = re.compile(r"^\s*SQL\s*[:：]\s*(.+?)\s*$", re.M | re.I)


def clean(text: str) -> str:
    """去掉 markdown 加粗星号（终端不渲染，显示成 **结论** 很难看）。"""
    if not text:
        return ""
    return _NOISE.sub(r"\1", text)


def extract_declared_sql(text: str) -> str:
    """取模型在结尾声明的答案 SQL。

    为什么需要它：Agent 常常先跑一条查询、再跑一条「核对」查询，
    如果按「最后执行的 SQL」判定答案，就会把核对语句当成答案——这是评测里
    一个非常隐蔽的错判来源。
    """
    if not text:
        return ""
    found = _DECLARED.findall(text)
    if found:
        sql = found[-1].strip().strip("`").strip()
        return sql.rstrip("。.;；").strip()
    return ""


def extract_sql(text: str) -> str:
    """从自然语言里抠出第一条 SQL（兜底用）。"""
    if not text:
        return ""
    m = re.search(r"```(?:sql)?\s*(.+?)```", text, re.S | re.I)
    if m:
        return m.group(1).strip()
    m = re.search(r"(?:SELECT|WITH)\b.+", text, re.S | re.I)
    return m.group(0).strip() if m else ""


def looks_complex(sql: str) -> bool:
    """判断是不是「值得多花一轮去复核」的查询。

    口径要克制：只有子查询 / HAVING / UNION / EXISTS 这类"过滤条件藏在中间"的写法
    才容易翻车；普通 JOIN + GROUP BY 很稳，复核纯属浪费一次调用。
    """
    if not sql:
        return False
    s = sql.upper()
    if any(h in s for h in ("HAVING", " UNION ", " EXISTS", " IN (SELECT")):
        return True
    return s.count("SELECT") > 1  # 子查询

def _dwidth(text: str) -> int:
    """终端显示宽度：中文/全角算 2 列。"""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)


def render_markdown_tables(text: str) -> str:
    """把 markdown 表格渲染成对齐的纯文本表格。

    模型经常输出 | a | b | 这种表格，终端不渲染 markdown，直接打在屏幕上是一堆竖线。
    这里把它排成列，顺便去掉 --- 分隔行，让 CLI 输出干净一些。
    """
    if not text or "|" not in text:
        return text

    lines = text.splitlines()
    out: list[str] = []
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        if stripped.startswith("|") and stripped.endswith("|"):
            block = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                block.append(lines[i].strip())
                i += 1
            rows = []
            for line in block:
                cells = [c.strip() for c in line.strip("|").split("|")]
                if cells and all(set(c) <= set("-: ") and c for c in cells):
                    continue  # 跳过 |---|---| 分隔行
                rows.append(cells)
            if rows:
                ncol = max(len(r) for r in rows)
                rows = [r + [""] * (ncol - len(r)) for r in rows]
                widths = [max(_dwidth(r[c]) for r in rows) for c in range(ncol)]
                for ri, row in enumerate(rows):
                    cells = [cell + " " * (widths[c] - _dwidth(cell))
                             for c, cell in enumerate(row)]
                    out.append("  " + "  ".join(cells).rstrip())
                    if ri == 0:
                        out.append("  " + "  ".join("─" * widths[c] for c in range(ncol)))
            continue
        out.append(lines[i])
        i += 1
    return "\n".join(out)
