# -*- coding: utf-8 -*-
"""评测脚本：Agent（多轮自修复） vs Baseline（一次直出）。

为什么要有这个文件：
「我做了个 NL2SQL」谁都会说，「我的 Agent 比直出高 X 个点，评测集和脚本都在仓库里」才有说服力。

用法：
    python eval/run_eval.py                 # 两个都跑，打印对比表
    python eval/run_eval.py --arm agent     # 只跑 agent
    python eval/run_eval.py --limit 5       # 先小规模试跑
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import agent, config, db, llm  # noqa: E402

QUESTIONS = Path(__file__).resolve().parent / "questions.jsonl"


# ------------------------------------------------------------------ 工具函数
def load_questions() -> list[dict]:
    items = []
    for line in QUESTIONS.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            items.append(json.loads(line))
    return items


def normalize(result: dict) -> list[tuple[str, ...]] | None:
    """把结果集压成可比较的形式：排序后的字符串元组列表。"""
    if not result.get("ok"):
        return None
    rows = []
    for row in result["rows"]:
        cells = []
        for v in row:
            if isinstance(v, float):
                cells.append(f"{round(v, 2):.2f}")
            else:
                cells.append(str(v))
        rows.append(tuple(cells))
    return sorted(rows)


def extract_sql(text: str) -> str:
    """从模型输出里抠出 SQL（baseline 用）。"""
    m = re.search(r"```(?:sql)?\s*(.+?)```", text, re.S | re.I)
    if m:
        return m.group(1).strip()
    m = re.search(r"(select|with)\b.+", text, re.S | re.I)
    return m.group(0).strip() if m else text.strip()


BASELINE_SYSTEM = """你是 SQL 专家。根据用户问题和数据库表结构，只输出一条 SQLite 查询语句，
不要解释，不要输出其它文字。"""


def baseline_sql(schema: str, question: str) -> str:
    prompt = f"数据库表结构：\n{schema}\n\n问题：{question}\n\n只输出一条 SQLite 查询语句。"
    return extract_sql(llm.complete_text(prompt, BASELINE_SYSTEM))


def full_schema() -> str:
    parts = []
    for table in db.list_tables(config.DB_PATH):
        info = db.describe_table(config.DB_PATH, table)
        parts.append(info["ddl"] or f"-- {table}")
    return "\n\n".join(parts)


# ------------------------------------------------------------------ 主流程
def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--arm", choices=["agent", "baseline", "both"], default="both")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--out", default="eval/results.json")
    args = parser.parse_args()

    config.check()
    items = load_questions()
    if args.limit:
        items = items[: args.limit]
    schema = full_schema()

    arms = ["agent", "baseline"] if args.arm == "both" else [args.arm]
    summary: dict[str, dict] = {}

    for arm in arms:
        hits, rounds, elapsed, tokens = 0, [], [], 0
        details = []
        print(f"\n===== 运行 {arm}（{len(items)} 题）=====")
        for q in items:
            gold = normalize(db.run_sql(config.DB_PATH, q["gold_sql"]))
            t0 = time.time()
            sql, pred = "", None
            try:
                if arm == "agent":
                    res = agent.run(q["question"])
                    sql = res.get("sql") or ""
                    pred = normalize(db.run_sql(config.DB_PATH, sql)) if sql else None
                    rounds.append(res["rounds"])
                    tokens += res["usage"]["prompt_tokens"] + res["usage"]["completion_tokens"]
                else:
                    sql = baseline_sql(schema, q["question"])
                    pred = normalize(db.run_sql(config.DB_PATH, sql))
                    rounds.append(1)
            except Exception as exc:  # noqa: BLE001
                pred = None
                print(f"  [{q['id']}] 出错：{exc}")

            dt = time.time() - t0
            elapsed.append(dt)
            ok = pred is not None and pred == gold
            hits += int(ok)
            details.append(
                {"id": q["id"], "difficulty": q["difficulty"], "question": q["question"],
                 "ok": ok, "sql": sql, "elapsed_s": round(dt, 2)}
            )
            print(f"  [{q['id']:>2}] {'[OK]' if ok else '[X]'}  {q['question']}  ({dt:.1f}s)")

        n = len(items)
        summary[arm] = {
            "n": n,
            "ex": round(hits / n * 100, 1),
            "avg_rounds": round(statistics.mean(rounds), 2) if rounds else 0,
            "p50_s": round(statistics.median(elapsed), 2) if elapsed else 0,
            "tokens": tokens,
            "details": details,
        }

    # -------------------------------------------------- 打印对比表
    print("\n" + "=" * 62)
    print(f"{'版本':<12}{'执行准确率 EX':<16}{'平均轮数':<12}{'P50 延迟':<12}")
    print("-" * 62)
    for arm in arms:
        s = summary[arm]
        print(f"{arm:<12}{str(s['ex']) + '%':<16}{s['avg_rounds']:<12}{str(s['p50_s']) + 's':<12}")
    print("=" * 62)

    if len(arms) == 2:
        delta = summary["agent"]["ex"] - summary["baseline"]["ex"]
        print(f"Agent 相比直出：{delta:+.1f} pp")

    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"明细已保存：{out}")


if __name__ == "__main__":
    main()
