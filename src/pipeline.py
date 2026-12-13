# -*- coding: utf-8 -*-
"""三种策略的统一入口：direct / agent / escalate。

为什么要 escalate（升级路由）：
  - 单次直出便宜（一次调用、几百 token），但在「值域有坑」的库上会写出
    「语法正确、结果为空」的 SQL——它自己并不知道错了；
  - Agent 能修，但贵 10 倍以上。
  - 折中：先直出，只有「执行报错」或「返回 0 行」时才升级到 Agent。

关键在于 0 行是一个**廉价而明确**的失败信号，不需要额外训练一个分类器。

已知局限（写进 README，不藏）：
  如果正确答案本来就是空集（例如「有几个学生不及格」真的一个都没有），
  会误触发一次不必要的升级。实测基准里没有这种题，但真实场景会碰到。
"""
from __future__ import annotations

from . import agent, baseline, config, db

STRATEGIES = ("baseline", "agent", "escalate")


def looks_suspicious(result: dict) -> tuple[bool, str]:
    """判断第一跳的结果是否「可疑到值得再花一次钱」。

    注意：不能只看「0 行」。聚合查询（COUNT/SUM）永远返回一行，
    过滤条件写错时它返回的是「一行 0」，而不是 0 行——
    而这恰恰是最常见的失败形态（日期格式写错 → COUNT 得 0）。
    """
    if not result.get("ok"):
        return True, result.get("error") or "SQL 执行报错"
    rows = result.get("rows") or []
    if not rows:
        return True, "返回 0 行"
    if len(rows) == 1 and len(rows[0]) == 1:
        value = rows[0][0]
        if value in (0, 0.0, "", None):
            return True, "聚合结果为 0 或空"
    return False, ""


def _usage(prompt: int = 0, completion: int = 0) -> dict:
    return {"prompt_tokens": prompt, "completion_tokens": completion}


def _add(a: dict, b: dict) -> dict:
    return _usage(a.get("prompt_tokens", 0) + b.get("prompt_tokens", 0),
                  a.get("completion_tokens", 0) + b.get("completion_tokens", 0))


def run_question(question: str, strategy: str = "agent", verbose: bool = False) -> dict:
    """跑一题，返回统一结构：sql / rounds / usage / strategy / trace。"""
    if strategy == "agent":
        res = agent.run(question, verbose=verbose)
        res.setdefault("strategy", "agent")
        return res

    if strategy == "baseline":
        sql, usage = baseline.one_shot(question)
        return {
            "ok": True, "answer": "", "sql": sql, "strategy": "direct",
            "rounds": 1, "elapsed_s": 0.0, "usage": usage, "trace": [],
        }

    if strategy != "escalate":
        raise ValueError(f"未知策略：{strategy}")

    # ---------- 第一跳：直出 ----------
    schema = baseline.full_schema()
    first_sql, first_usage = baseline.one_shot(question, schema=schema)
    first = db.run_sql(config.DB_PATH, first_sql) if first_sql else {"ok": False, "error": "空 SQL"}

    suspicious, reason = looks_suspicious(first)
    if not suspicious:
        # 结果正常 → 直接交卷，不升级
        return {
            "ok": True, "answer": "", "sql": first_sql, "strategy": "direct",
            "rounds": 1, "elapsed_s": 0.0, "usage": first_usage,
            "first_sql": first_sql, "trace": [],
        }

    # ---------- 第二跳：升级 ----------
    res = agent.run(question, verbose=verbose)
    res["strategy"] = "escalated"
    res["first_sql"] = first_sql
    res["first_reason"] = reason
    res["usage"] = _add(first_usage, res.get("usage") or _usage())
    return res
