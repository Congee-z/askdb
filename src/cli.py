# -*- coding: utf-8 -*-
"""命令行入口。

用法：
    python -m src.cli "每个班有多少学生"
    python -m src.cli "数学平均分最低的是哪个班" -v
"""
from __future__ import annotations

import argparse
import re

from . import agent, config


def main() -> None:
    parser = argparse.ArgumentParser(description="AskDB —— 用中文问你的表格数据")
    parser.add_argument("question", help="你的问题，例如：每个班有多少学生")
    parser.add_argument("-v", "--verbose", action="store_true", help="打印每一步工具调用")
    parser.add_argument("--max-rounds", type=int, default=agent.MAX_ROUNDS)
    args = parser.parse_args()

    config.check()

    print(f"\n模型：{config.MODEL}   数据库：{config.DB_PATH.name}\n问题：{args.question}\n" + "-" * 60)

    result = agent.run(args.question, max_rounds=args.max_rounds, verbose=args.verbose)

    answer = result["answer"]
    # 模型在结尾会写一行 "SQL: ..."，把它摘出来单独展示，正文里不再重复
    found = re.findall(r"^\s*SQL\s*[:：]\s*(.+)$", answer, re.M | re.I)
    if found:
        answer = re.sub(r"^\s*SQL\s*[:：].*$", "", answer, flags=re.M | re.I).strip()

    print("-" * 60)
    print(answer)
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
