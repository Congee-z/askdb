# -*- coding: utf-8 -*-
"""命令行入口。

用法：
    python -m src.cli "每个班有多少学生"
    python -m src.cli "2026 年 3 月注册的用户有多少人" -v --db data/hard.db
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

from . import agent, config, textutil


def main() -> None:
    parser = argparse.ArgumentParser(description="AskDB —— 用中文问你的表格数据")
    parser.add_argument("question", help="你的问题，例如：每个班有多少学生")
    parser.add_argument("-v", "--verbose", action="store_true", help="打印每一步工具调用")
    parser.add_argument("--max-rounds", type=int, default=agent.MAX_ROUNDS)
    parser.add_argument("--db", default="",
                        help="数据库路径，默认用 .env 里的 DB_PATH；如 data/hard.db")
    args = parser.parse_args()

    # 允许临时指定库，方便对比两套基准 / 演示不同数据
    if args.db:
        candidate = Path(args.db)
        config.DB_PATH = (candidate if candidate.is_absolute()
                          else (config.ROOT / candidate)).resolve()

    config.check()

    print(f"\n模型：{config.MODEL}   数据库：{config.DB_PATH.name}\n问题：{args.question}\n" + "-" * 60)

    result = agent.run(args.question, max_rounds=args.max_rounds, verbose=args.verbose)

    answer = result["answer"]
    # 模型在结尾会写一行 "SQL: ..."，把它摘出来单独展示，正文里不再重复
    found = re.findall(r"^\s*SQL\s*[:：]\s*(.+)$", answer, re.M | re.I)
    if found:
        answer = re.sub(r"^\s*SQL\s*[:：].*$", "", answer, flags=re.M | re.I).strip()

    print("-" * 60)
    print(textutil.render_markdown_tables(answer))
    print("-" * 60)

    sql = found[-1].strip() if found else (result.get("sql") or "")
    if sql:
        print(f"最终 SQL：{sql}")
    print(
        f"轮数 {result['rounds']} | 耗时 {result['elapsed_s']}s | "
        f"tokens {result['usage']['prompt_tokens']}+{result['usage']['completion_tokens']}"
    )


if __name__ == "__main__":
    main()
