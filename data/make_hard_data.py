# -*- coding: utf-8 -*-
"""生成「难库」：字段名不直观 + 值域有坑，用来验证 Agent 的探查能力是否值得。

和 demo.db（教学用，字段名一眼就懂）不同，这个库模仿真实的企业表：
  1. 表名/字段名是缩写的：t_usr、o_id、st、pay_dt
  2. 日期是 '2026/3/7' —— 月份不补零，'2026-03%' 这种写法一定查不到
  3. 金额单位是「分」，题问「元」时必须 /100
  4. 未支付订单的 pay_dt 是空字符串 ''，不是 NULL

这三条只有「看过样例数据」才知道——这正好是 Agent 的 describe_table 能看、
而「拿到 DDL 一次性直出」看不出来的东西。
"""
from __future__ import annotations

import random
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "hard.db"

STATUS = [("10", "待付款"), ("20", "已付款"), ("30", "已完成"), ("40", "已取消")]
CATS = [("C1", "数码"), ("C2", "家居"), ("C3", "服饰"), ("C4", "食品")]
SKUS = [
    ("S01", "蓝牙耳机", "C1", 19900),
    ("S02", "机械键盘", "C1", 34900),
    ("S03", "显示器", "C1", 109900),
    ("S04", "台灯", "C2", 9900),
    ("S05", "收纳箱", "C2", 5900),
    ("S06", "床品四件套", "C2", 39900),
    ("S07", "卫衣", "C3", 15900),
    ("S08", "运动鞋", "C3", 45900),
    ("S09", "保温杯", "C4", 8900),
    ("S10", "坚果礼盒", "C4", 12900),
]


def d(m: int, day: int) -> str:
    """故意不补零：3 月 7 日 → '2026/3/7'"""
    return f"2026/{m}/{day}"


def main() -> None:
    random.seed(7)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE t_dict (
            dtype TEXT NOT NULL,
            code  TEXT NOT NULL,
            name  TEXT NOT NULL,
            PRIMARY KEY (dtype, code)
        );
        CREATE TABLE t_cat (
            cat_cd TEXT PRIMARY KEY,
            cat_nm TEXT NOT NULL
        );
        CREATE TABLE t_sku (
            sku     TEXT PRIMARY KEY,
            sku_nm  TEXT NOT NULL,
            cat_cd  TEXT NOT NULL REFERENCES t_cat(cat_cd),
            price   INTEGER NOT NULL          -- 单位：分
        );
        CREATE TABLE t_usr (
            u_id    INTEGER PRIMARY KEY,
            u_nm    TEXT NOT NULL,
            g_cd    TEXT NOT NULL,            -- M / F
            reg_dt  TEXT NOT NULL             -- 形如 2026/3/7
        );
        CREATE TABLE t_ord (
            o_id    INTEGER PRIMARY KEY,
            u_id    INTEGER NOT NULL REFERENCES t_usr(u_id),
            st      TEXT NOT NULL,            -- 见 t_dict: order_status
            amt     INTEGER NOT NULL,         -- 单位：分
            pay_dt  TEXT NOT NULL DEFAULT ''  -- 未支付为 ''，不是 NULL
        );
        CREATE TABLE t_ord_it (
            oi_id INTEGER PRIMARY KEY,
            o_id  INTEGER NOT NULL REFERENCES t_ord(o_id),
            sku   TEXT NOT NULL REFERENCES t_sku(sku),
            qty   INTEGER NOT NULL
        );
        """
    )

    cur.executemany("INSERT INTO t_dict VALUES (?,?,?)",
                    [("order_status", c, n) for c, n in STATUS]
                    + [("gender", "M", "男"), ("gender", "F", "女")])
    cur.executemany("INSERT INTO t_cat VALUES (?,?)", CATS)
    cur.executemany("INSERT INTO t_sku VALUES (?,?,?,?)", SKUS)

    # 60 个用户，注册日期分布在 1~6 月
    users = []
    for uid in range(1, 61):
        users.append((uid, f"用户{uid:03d}",
                      "M" if uid % 3 else "F",
                      d(random.randint(1, 6), random.randint(1, 28))))
    cur.executemany("INSERT INTO t_usr VALUES (?,?,?,?)", users)

    # 120 个订单
    orders, items = [], []
    oi_id = 1
    for oid in range(1, 121):
        uid = random.randint(1, 60)
        st = random.choices([s[0] for s in STATUS], weights=[1, 2, 5, 2])[0]
        # 每单 1~3 个商品行
        chosen = random.sample(SKUS, random.randint(1, 3))
        total = 0
        for sku, _, _, price in chosen:
            qty = random.randint(1, 3)
            items.append((oi_id, oid, sku, qty))
            oi_id += 1
            total += price * qty
        # 已付款/已完成才有支付时间，其余为空串
        pay = d(random.randint(1, 6), random.randint(1, 28)) if st in ("20", "30") else ""
        orders.append((oid, uid, st, total, pay))

    cur.executemany("INSERT INTO t_ord VALUES (?,?,?,?,?)", orders)
    cur.executemany("INSERT INTO t_ord_it VALUES (?,?,?,?)", items)

    conn.commit()
    for t in ("t_dict", "t_cat", "t_sku", "t_usr", "t_ord", "t_ord_it"):
        n = cur.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        print(f"  {t:<9} {n} 行")
    print(f"\n已生成 {DB_PATH}")
    print("值域提示（题面不会告诉你，只有看样例才知道）：")
    print("  reg_dt/pay_dt 形如 '2026/3/7'（不补零）")
    print("  amt/price 单位是「分」")
    print("  未支付订单 pay_dt = ''（空串，不是 NULL）")
    conn.close()


if __name__ == "__main__":
    main()
