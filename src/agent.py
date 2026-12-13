# -*- coding: utf-8 -*-
"""Agent 主循环。

一次问答 = 模型决策 → 调工具 → 把结果喂回去 → 再决策，直到它给出最终回答。
这个「循环」就是它和普通聊天机器人的唯一区别。
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime

from . import config, llm, textutil, tools

MAX_ROUNDS = 6          # 最多几轮「决策 + 调工具」
# 消融开关：DISABLE_REVIEW=1 可关闭「复杂查询收尾自检」，用于对比实验
# 消融实验结论：同一道题开启复核后由「对」变「错」，且 token 翻倍，故默认关闭。
# 需要复现该实验时设置 ENABLE_REVIEW=1。
REVIEW_ENABLED = os.getenv("ENABLE_REVIEW", "").strip().lower() in ("1", "true", "yes")
ZERO_ROW_NUDGE_ONCE = 1  # 结果为空时最多纠正几次

SYSTEM_PROMPT = """你是一个严谨的数据分析助手，用中文回答，通过工具访问 SQLite 数据库。

## 工作流程（必须遵守）
1. 不确定表结构时先 list_tables，再 describe_table 看字段和样例数据。
2. 写 SQL 之前确认字段名、类型，以及是否需要 JOIN。
3. 用 run_sql 执行，一次只执行一条只读 SQL。
4. run_sql 返回 error 时，读懂错误信息再改，不要重复同样的错误。
5. 返回 0 行时，先检查过滤条件（日期格式、字符串空格、JOIN 是否漏行），必要时修正后重试。
6. 拿到结果后再组织回答。

## 答案纪律
- 每个数字都必须来自 run_sql 的返回结果，绝对不要估算或编造。
- 结果为空就如实说没有，不要用「可能」「大概」填补。
- 回答最后附一张 Markdown 表格展示数据（列数 ≤ 5 时）。
- 结尾用一行写清楚你实际执行的 SQL，格式固定为：
  SQL: 你的最后一条查询语句
- 不要使用 **加粗** 等 Markdown 强调符号，纯文本叙述即可。

## 问法与 SQL 的对应关系（踩过坑，务必遵守）
- 问「几个 / 多少个 / 数量 / 多少名」→ 必须用 COUNT 或 COUNT(DISTINCT)，
  只返回**单个数字**；不要返回明细列表，也不要 GROUP BY 展开成多行。
  例：「语文平均分高于 80 分的班级有几个」应是
  SELECT COUNT(*) FROM (SELECT c.id ... GROUP BY c.id HAVING AVG(score) > 80)，而不是列出每个班的平均分。
- 问「哪些 / 列出 / 分别是什么」→ 返回明细行，可以附加统计列，但主体是枚举。
- 问「每个 … 各 …」→ 用 GROUP BY，一行一个分组。
- 限定条件（高于/低于/等于某值）必须写进 SQL 的 WHERE 或 HAVING，不能在文字里口头补充。
- 遇到日期、金额、状态码这类字段，写 SQL 前先 describe_table 看样例数据，确认：
  · 日期的真实格式（是否补零、用 / 还是 -）
  · 金额的单位（元还是分）
  · 空值是 NULL 还是空字符串
  这些信息猜错，SQL 语法正确但结果一定是错的。
"""

# 复杂查询在收尾前，额外加一轮自检（简单查询跳过，省一次调用）
REVIEW_PROMPT = (
    "收尾前做最后一次自检：你即将给出的 SQL 是否可能因为过滤条件写错而漏掉数据？"
    "如果结果看起来可疑（比如数量是 0、或者明显偏少），请再执行一次核对查询；"
    "如果确认没问题，直接输出最终回答。不要重复已经执行过的查询。"
)


def run(question: str, max_rounds: int = MAX_ROUNDS, verbose: bool = False) -> dict:
    """跑一次问答，返回回答、轮数、调用轨迹和 token 用量。"""
    started = time.time()
    ctx = tools.ToolContext()
    messages: list[dict] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": question},
    ]

    trace: list[dict] = []
    usage = {"prompt_tokens": 0, "completion_tokens": 0}
    last_sql: str | None = None
    nudges = 0
    reviewed = False

    for rnd in range(1, max_rounds + 1):
        reply = llm.chat(messages, tools=tools.TOOLS)
        msg = reply["message"]
        usage["prompt_tokens"] += reply["usage"]["prompt_tokens"]
        usage["completion_tokens"] += reply["usage"]["completion_tokens"]
        messages.append(msg)

        calls = msg.get("tool_calls") or []
        if not calls:
            # —— 复杂查询：收尾前再压一轮自检，避免「看起来对」就交卷 ——
            if REVIEW_ENABLED and last_sql and not reviewed and textutil.looks_complex(last_sql):
                reviewed = True
                messages.append({"role": "user", "content": REVIEW_PROMPT})
                if verbose:
                    print("  [复核] 复杂查询，追加一轮自检")
                continue

            answer = textutil.clean(msg.get("content") or "")
            # 以模型「声明」的 SQL 为准，而不是「最后执行」的那条：
            # Agent 常先跑答案查询、再跑一条核对查询，按最后执行取会把核对语句当成答案。
            declared = textutil.extract_declared_sql(answer)
            final_sql = declared or last_sql
            if declared and last_sql and declared != last_sql:
                trace.append(
                    {
                        "round": rnd,
                        "tool": "__sql_check__",
                        "args": {"declared": declared, "last_executed": last_sql},
                        "ok": True,
                        "result_preview": "模型声明的 SQL 与最后执行的 SQL 不一致（以声明为准）",
                        "elapsed_ms": 0,
                    }
                )
            result = {
                "ok": True,
                "answer": answer,
                "sql": final_sql,
                "sql_declared": declared,
                "sql_last_executed": last_sql,
                "rounds": rnd,
                "elapsed_s": round(time.time() - started, 2),
                "usage": usage,
                "trace": trace,
            }
            _save_trace(question, result)
            return result

        for call in calls:
            name = call["function"]["name"]
            raw_args = call["function"].get("arguments") or "{}"
            try:
                args = json.loads(raw_args)
            except json.JSONDecodeError:
                args = {}

            if verbose:
                print(f"  [轮 {rnd}] {name}({json.dumps(args, ensure_ascii=False)[:160]})")

            out = tools.dispatch(name, args, ctx)
            if name == "run_sql":
                last_sql = args.get("sql")

            trace.append(
                {
                    "round": rnd,
                    "tool": name,
                    "args": args,
                    "ok": out.get("ok", False),
                    "result_preview": tools.to_json(out, 600),
                    "elapsed_ms": out.get("elapsed_ms"),
                }
            )
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": tools.to_json(out),
                }
            )

            # —— 关键分支：查出 0 行时，逼模型怀疑自己的条件写错了 ——
            if name == "run_sql" and out.get("ok") and out.get("row_count") == 0 and nudges < ZERO_ROW_NUDGE_ONCE:
                nudges += 1
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "注意：上一条 SQL 返回 0 行。在给出「没有数据」这个结论之前，"
                            "请先检查是否过滤条件写错（日期格式、字符串前后空格、"
                            "大小写、JOIN 是否把行过滤掉），必要时修正 SQL 重试一次。"
                        ),
                    }
                )

    # 轮数用完还没收敛
    result = {
        "ok": False,
        "answer": f"超过最大轮数 {max_rounds} 仍未得出结果，请把问题拆小一些再试。",
        "sql": last_sql,
        "rounds": max_rounds,
        "elapsed_s": round(time.time() - started, 2),
        "usage": usage,
        "trace": trace,
    }
    _save_trace(question, result)
    return result


def _save_trace(question: str, result: dict) -> None:
    """把每次问答的完整轨迹落盘，方便复现和排查——面试时这是加分项。"""
    try:
        config.TRACE_DIR.mkdir(parents=True, exist_ok=True)
        path = config.TRACE_DIR / f"{datetime.now():%Y%m%d_%H%M%S_%f}.json"
        payload = {"question": question, **result}
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    except Exception:  # noqa: BLE001  落盘失败不影响主流程
        pass
