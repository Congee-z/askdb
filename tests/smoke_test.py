# -*- coding: utf-8 -*-
"""离线自检：不花钱、不联网，验证「安全校验」和「工具循环」是通的。

用法：python tests/smoke_test.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import agent, config, db, llm  # noqa: E402

passed, failed = 0, 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global passed, failed
    if cond:
        passed += 1
        print(f"  [OK] {name}")
    else:
        failed += 1
        print(f"  [X] {name}  {detail}")


def main() -> None:
    print("1) 数据库安全校验")
    for bad in (
        "DROP TABLE students",
        "DELETE FROM scores",
        "SELECT 1; SELECT 2",
        "PRAGMA table_info(students)",
        "UPDATE students SET name='x'",
    ):
        r = db.run_sql(config.DB_PATH, bad)
        check(f"拒绝 {bad[:32]!r}", r["ok"] is False, str(r))

    print("\n2) 正常查询")
    r = db.run_sql(config.DB_PATH, "SELECT COUNT(*) FROM students")
    check("COUNT 可执行", r["ok"] and r["rows"][0][0] == 40, str(r))
    r = db.run_sql(config.DB_PATH, "SELECT * FROM scores")
    check("行数上限生效", r["ok"] and r["row_count"] == db.MAX_ROWS, str(r.get("row_count")))

    print("\n3) 工具循环（用假模型替换真模型）")

    scripted = [
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "c1", "type": "function",
             "function": {"name": "list_tables", "arguments": "{}"}}]},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "c2", "type": "function",
             "function": {"name": "run_sql",
                          "arguments": '{"sql": "SELECT COUNT(*) FROM students"}'}}]},
        {"role": "assistant", "content": "一共有 40 名学生。", "tool_calls": None},
    ]

    def fake_chat(messages, tools=None, temperature=0.0, max_retries=3):
        # 每收到一次请求就吐出剧本里的下一条
        return {"message": scripted.pop(0), "usage": {"prompt_tokens": 1, "completion_tokens": 1}}

    original = llm.chat
    llm.chat = fake_chat  # type: ignore[assignment]
    try:
        res = agent.run("一共有多少名学生？")
    finally:
        llm.chat = original  # type: ignore[assignment]

    check("得到最终回答", "40" in res["answer"], res["answer"])
    check("轮数为 3", res["rounds"] == 3, str(res["rounds"]))
    check("工具轨迹记录了 2 次调用", len(res["trace"]) == 2, str(len(res["trace"])))
    check("最终 SQL 被捕获", res["sql"] == "SELECT COUNT(*) FROM students", str(res["sql"]))

    print(f"\n通过 {passed} 项，失败 {failed} 项")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
