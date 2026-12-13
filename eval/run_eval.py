# -*- coding: utf-8 -*-
"""评测脚本：Agent（多轮自修复） vs Baseline（一次直出）。

两个关键设计：
1) 同时给出「严格 EX」和「列对齐 EX」。
   - 严格 EX：结果集形状与取值完全一致，最保守；
   - 列对齐 EX：允许多返回列、允许列顺序不同（按列名对齐后比较），
     避免把「答对了但多带了一列」误判成错。
2) 记录 Agent 声明的 SQL 与实际最后执行的 SQL，便于定位错判。

用法：
    python eval/run_eval.py                 # 两个都跑
    python eval/run_eval.py --arm agent     # 只跑 agent
    python eval/run_eval.py --limit 3       # 小规模试跑（前 3 题都是简单题）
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

from src import agent, config, db, llm, pipeline  # noqa: E402

QUESTIONS = Path(__file__).resolve().parent / "questions.jsonl"
BENCH = {
    "easy": (ROOT / "data" / "demo.db", Path(__file__).resolve().parent / "questions.jsonl"),
    "hard": (ROOT / "data" / "hard.db", Path(__file__).resolve().parent / "questions_hard.jsonl"),
}
DIFF_NAME = {1: "简单", 2: "中等", 3: "困难"}


# ------------------------------------------------------------------ 结果归一化
def load_questions(path: Path = QUESTIONS) -> list[dict]:
    items = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            items.append(json.loads(line))
    return items


def _cell(v) -> str:
    if isinstance(v, float):
        if v == int(v):          # 12345.0 与 12345 视为同一结果
            return str(int(v))
        return f"{round(v, 2):.2f}"
    return str(v)


def normalize(result: dict, gold_cols: list[str] | None = None,
              lenient: bool = False) -> list[tuple[str, ...]] | None:
    """把结果集压成可比较的形式（行排序后比较，不依赖行顺序）。"""
    if not result.get("ok"):
        return None
    cols = [str(c) for c in (result.get("columns") or [])]
    rows = result["rows"]

    if lenient and gold_cols:
        if all(c in cols for c in gold_cols):
            idx = [cols.index(c) for c in gold_cols]        # 按列名对齐
        elif len(cols) > len(gold_cols):
            idx = list(range(len(gold_cols)))               # 多返回列 → 取前 k 列
        else:
            idx = list(range(len(cols)))
        rows = [[r[i] for i in idx] for r in rows]

    return sorted(tuple(_cell(v) for v in row) for row in rows)


def extract_sql(text: str) -> str:
    m = re.search(r"```(?:sql)?\s*(.+?)```", text, re.S | re.I)
    if m:
        return m.group(1).strip()
    m = re.search(r"(select|with)\b.+", text, re.S | re.I)
    return m.group(0).strip() if m else text.strip()


BASELINE_SYSTEM = """你是 SQL 专家。根据用户问题和数据库表结构，只输出一条 SQLite 查询语句，
不要解释，不要输出其它文字。"""


def baseline_sql(schema: str, question: str) -> tuple[str, dict]:
    prompt = f"数据库表结构：\n{schema}\n\n问题：{question}\n\n只输出一条 SQLite 查询语句。"
    text, usage = llm.complete_text(prompt, BASELINE_SYSTEM, return_usage=True)
    return extract_sql(text), usage


def full_schema() -> str:
    parts = []
    for table in db.list_tables(config.DB_PATH):
        info = db.describe_table(config.DB_PATH, table)
        parts.append(info["ddl"] or f"-- {table}")
    return "\n\n".join(parts)


def bar(value: float, width: int = 16) -> str:
    filled = int(round(value / 100 * width))
    return "█" * filled + "·" * (width - filled)


# ------------------------------------------------------------------ 主流程
def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--arm", choices=["baseline", "agent", "escalate", "both"],
                        default="both",
                        help="escalate=先直出，报错或 0 行才升级到 Agent")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--bench", choices=list(BENCH), default="easy",
                        help="easy=教学库(3表)  hard=业务库(6表,值域有坑)")
    parser.add_argument("--only", default="", help="只跑指定题号，逗号分隔，如 11,12")
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    db_path, qpath = BENCH[args.bench]
    config.DB_PATH = db_path          # tools/agent 运行时读 config.DB_PATH
    config.check()
    items = load_questions(qpath)
    if args.only:
        wanted = {int(x) for x in args.only.split(",") if x.strip()}
        items = [q for q in items if q["id"] in wanted]
    if args.limit:
        items = items[: args.limit]
    schema = full_schema()

    arms = ["agent", "baseline"] if args.arm == "both" else [args.arm]
    summary: dict[str, dict] = {}

    for arm in arms:
        hits_strict, hits_lenient, rounds, elapsed, tokens = 0, 0, [], [], 0
        strategies: list[str] = []
        details = []
        print(f"\n===== 运行 {arm}（{len(items)} 题）=====")
        for q in items:
            gold_res = db.run_sql(config.DB_PATH, q["gold_sql"])
            gold = normalize(gold_res)
            gold_cols = [str(c) for c in (gold_res.get("columns") or [])]

            t0 = time.time()
            sql, pred_res, used = "", None, "direct"
            try:
                res = pipeline.run_question(q["question"], arm)
                sql = res.get("sql") or ""
                used = res.get("strategy", arm)
                pred_res = db.run_sql(config.DB_PATH, sql) if sql else None
                rounds.append(res.get("rounds", 1))
                u = res.get("usage") or {}
                tokens += u.get("prompt_tokens", 0) + u.get("completion_tokens", 0)
                strategies.append(used)
            except Exception as exc:  # noqa: BLE001
                pred_res = None
                strategies.append("error")
                print(f"  [{q['id']}] 出错：{exc}")

            dt = time.time() - t0
            elapsed.append(dt)
            strict = pred_res is not None and normalize(pred_res) == gold
            lenient = pred_res is not None and normalize(pred_res, gold_cols, lenient=True) == gold
            hits_strict += int(strict)
            hits_lenient += int(lenient)

            flag = "OK  " if strict else ("OK* " if lenient else "FAIL")
            mark = f"  [{used}]" if arm == "escalate" else ""
            print(f"  [{q['id']:>2}] {flag}  {q['question']}  ({dt:.1f}s){mark}")

            details.append({
                "id": q["id"], "difficulty": q["difficulty"], "question": q["question"],
                "strict": strict, "lenient": lenient, "sql": sql, "strategy": used,
                "columns": (pred_res or {}).get("columns"),
                "rows_preview": (pred_res or {}).get("rows", [])[:3],
                "gold_columns": gold_cols,
                "gold_rows": gold_res.get("rows", [])[:3],
                "elapsed_s": round(dt, 2),
            })

        n = len(items)
        by_diff = {}
        for d in (1, 2, 3):
            subset = [x for x in details if x["difficulty"] == d]
            if not subset:
                continue
            by_diff[DIFF_NAME[d]] = {
                "n": len(subset),
                "strict": round(sum(x["strict"] for x in subset) / len(subset) * 100, 1),
                "lenient": round(sum(x["lenient"] for x in subset) / len(subset) * 100, 1),
            }

        summary[arm] = {
            "n": n,
            "ex": round(hits_strict / n * 100, 1),
            "ex_lenient": round(hits_lenient / n * 100, 1),
            "avg_rounds": round(statistics.mean(rounds), 2) if rounds else 0,
            "p50_s": round(statistics.median(elapsed), 2) if elapsed else 0,
            "tokens": tokens,
            "escalated": sum(1 for x in strategies if x == "escalated"),
            "by_difficulty": by_diff,
            "details": details,
        }

    # -------------------------------------------------- 总表
    print("\n" + "=" * 78)
    print(f"基准：{args.bench}   题目数：{len(items)}")
    print(f"{'版本':<12}{'严格EX':<10}{'列对齐EX':<11}{'平均轮数':<11}{'P50':<9}{'Token':<10}")
    print("-" * 78)
    for arm in arms:
        s = summary[arm]
        print(f"{arm:<12}{str(s['ex']) + '%':<10}{str(s['ex_lenient']) + '%':<11}"
              f"{str(s['avg_rounds']):<11}{str(s['p50_s']) + 's':<9}{s['tokens']:<10}")

    # -------------------------------------------------- 按难度
    print("\n" + "=" * 78)
    print("按难度拆解（严格EX / 列对齐EX）")
    print("-" * 78)
    print(f"{'难度':<8}{'题数':<8}" + "".join(f"{a:<32}" for a in arms))
    for lv in ("简单", "中等", "困难"):
        counts = [summary[a]["by_difficulty"].get(lv, {}).get("n", 0) for a in arms]
        if not any(counts):
            continue
        cells = []
        for a in arms:
            d = summary[a]["by_difficulty"].get(lv, {})
            cells.append(f"{d.get('strict', 0):>5.1f}% / {d.get('lenient', 0):>5.1f}% {bar(d.get('lenient', 0), 10)}")
        print(f"{lv:<8}{max(counts):<8}" + "".join(f"{c:<32}" for c in cells))
    print("=" * 78)

    if "escalate" in summary:
        e = summary["escalate"]
        rate = e["escalated"] / e["n"] * 100 if e["n"] else 0
        print(f"升级路由：{e['escalated']}/{e['n']} 题升级到 Agent（{rate:.0f}%），"
              f"其余 {e['n'] - e['escalated']} 题走直出")

    if len(arms) == 2:
        delta = summary["agent"]["ex_lenient"] - summary["baseline"]["ex_lenient"]
        cost = (summary["agent"]["tokens"] / summary["baseline"]["tokens"]) if summary["baseline"]["tokens"] else 0
        print(f"Agent 相比直出（列对齐）：{delta:+.1f} pp      成本倍数：{cost:.1f}x")

    out = ROOT / (args.out or f"eval/results_{args.bench}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"明细已保存：{out}")


if __name__ == "__main__":
    main()
