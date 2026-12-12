# -*- coding: utf-8 -*-
"""生成演示数据库（6 个班 / 40 名学生 / 240 条成绩）。

为什么要脚本而不是直接给 .db：
1. 仓库里不放二进制数据，clone 下来一条命令就能重建；
2. 随机种子固定，任何人跑出来的数据完全一样，评测结果可复现。

v2 变更：scores 增加 exam_type（期中/期末）。
原来只有日期，"期末考试"这种问法模型无从判断哪个日期是期末——
这不是模型的问题，是数据模型缺字段。
"""
from __future__ import annotations

import random
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "demo.db"

SUBJECTS = ["语文", "数学", "英语"]
EXAMS = [("2026-06-15", "期中"), ("2026-11-20", "期末")]


def main() -> None:
    random.seed(42)  # 固定种子：保证可复现
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE classes (
            id    INTEGER PRIMARY KEY,
            name  TEXT NOT NULL,
            grade TEXT NOT NULL
        );
        CREATE TABLE students (
            id          INTEGER PRIMARY KEY,
            name        TEXT NOT NULL,
            class_id    INTEGER NOT NULL REFERENCES classes(id),
            gender      TEXT NOT NULL,
            enroll_year INTEGER NOT NULL
        );
        CREATE TABLE scores (
            id         INTEGER PRIMARY KEY,
            student_id INTEGER NOT NULL REFERENCES students(id),
            subject    TEXT NOT NULL,
            score      REAL NOT NULL,
            exam_date  TEXT NOT NULL,
            exam_type  TEXT NOT NULL
        );
        """
    )

    classes = [(i, f"高一（{i}）班", "高一") for i in range(1, 7)]
    cur.executemany("INSERT INTO classes VALUES (?,?,?)", classes)

    students = []
    for sid in range(1, 41):
        students.append(
            (
                sid,
                f"学生{sid:02d}",
                (sid - 1) % 6 + 1,
                "男" if sid % 2 == 1 else "女",
                2025 if sid <= 26 else 2024,
            )
        )
    cur.executemany("INSERT INTO students VALUES (?,?,?,?,?)", students)

    scores = []
    idx = 1
    for student_id in range(1, 41):
        for subject in SUBJECTS:
            for exam_date, exam_type in EXAMS:
                base = {"语文": 80, "数学": 74, "英语": 78}[subject]
                value = max(35, min(100, int(round(random.gauss(base, 9)))))
                scores.append((idx, student_id, subject, float(value), exam_date, exam_type))
                idx += 1
    cur.executemany("INSERT INTO scores VALUES (?,?,?,?,?,?)", scores)

    conn.commit()

    print(f"已生成 {DB_PATH}")
    for table in ("classes", "students", "scores"):
        n = cur.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"  {table:<9} {n} 行")
    print("\n表结构提示：scores 含 exam_type 列（期中/期末），可直接按考试类型过滤。")
    conn.close()


if __name__ == "__main__":
    main()
