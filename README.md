<div align="center">

# AskDB

**用中文问你的表格数据 —— 一个会先看数据、再写 SQL 的 Agent**

[![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)](#快速开始)
[![License](https://img.shields.io/badge/license-MIT-2ea44f)](LICENSE)
[![LLM](https://img.shields.io/badge/LLM-Qwen%20%C2%B7%20%E7%99%BE%E7%82%BC-6A5ACD)](#技术栈)
[![Eval](https://img.shields.io/badge/benchmark-2%20sets%20%2F%2022%20questions-orange)](eval/)

不是「一次调用就出结果」的套壳应用。它会先查有哪些表、看样例数据、再写 SQL；
写错就读报错改，查出 0 行先怀疑自己的过滤条件，最后给出结论和图表。

</div>

![demo](docs/demo.gif)

---

## 一分钟看懂

同一个模型、同一批问题，只差「能不能自己去看数据」：

| 基准 | 单次直出 | 多轮 Agent | 成本倍数 |
|---|---|---|---|
| **教学库**（3 张表，字段名直白） | 91.7% | 91.7% | 23x |
| **业务库**（6 张表，日期/金额/空值有坑） | 80.0% | **100.0%** | 12x |

> **结论：表结构简单时不要用 Agent——直出够用且便宜 20 倍。**
> 只有当「不先看几行数据就写不对」时，多轮探查才划算。

这个结论是跑出来的，不是想出来的。评测集、标准 SQL、对比脚本全在 [`eval/`](eval/) 下，可一键复现。

## 它解决什么问题

把 DDL 喂给模型、让它一次写对 SQL，在真实业务库里经常失败——不是因为 SQL 语法难，而是因为**有些信息 DDL 里没有**：

| 看起来 | 实际存的 | 猜错的后果 |
|---|---|---|
| `reg_dt TEXT` | `2026/3/7`（月份不补零） | 写成 `LIKE '2026-03%'` → 查出 0 行，还以为真没数据 |
| `amt INTEGER` | 单位是**分**（`19900`） | 直接当元求和 → 大 100 倍 |
| `pay_dt TEXT` | 未支付是空串 `''`，不是 `NULL` | 写成 `IS NULL` → 0 行 |

这三类坑就是「业务库」基准的考点。Agent 的 `describe_table` 能在写 SQL 前看到样例数据，
而「拿 DDL 一次性直出」看不到——这正是它值得多花几轮 token 的地方。

## 工作流程

```
用户提问
   ↓
[选表] list_tables → [看结构/样例] describe_table → [写 SQL] → [执行] run_sql
                                                        ├─ 报错 ──→ 读 error，重写 SQL
                                                        ├─ 0 行 ──→ 自查过滤条件后重试
                                                        └─ 成功 ──→ 出图 → 自然语言结论
```

一次问答最多 6 轮，全程 trace 落盘（`traces/`），可回放每一步的输入输出。

## 快速开始

```bash
# 1) 安装依赖
pip install -r requirements.txt

# 2) 配置密钥：复制 .env.example 为 .env，填入阿里云百炼 API-KEY
#    获取地址 https://bailian.console.aliyun.com/  →  右上角 API-KEY

# 3) 生成演示数据（固定随机种子，结果可复现）
python data/make_demo_data.py
python data/make_hard_data.py

# 4) 问一句
python -m src.cli "每个班各有多少名学生" -v

# 5) 再换业务库问一句（字段名不直观，日期是 2026/3/7 这种格式）
python -m src.cli "2026 年 3 月注册的用户有多少人" -v --db data/hard.db
```

`-v` 会打印每一轮的工具调用，能直观看到它「先查表、再写 SQL」的过程。

出问题先跑自检：

```bash
python -m src.doctor
```

它会检查 Key、`.env`、数据库、模型连通性，并区分「变量没设」和「设了但 IDE 没继承」。

## 评测怎么做

两份基准、两种口径、一组消融——这部分才是这个项目的主体。

**两种口径**，因为「答对了但多返回一列」不该被判错：

| 口径 | 规则 | 用途 |
|---|---|---|
| 严格 EX | 行列完全一致 | 对外宣称的数字 |
| 列对齐 EX | 允许多列 / 列顺序不同，按列名对齐 | 反映语义是否正确 |

**一组消融**：第一版 Agent 在复杂查询收尾前会追加一轮自检（「你的过滤条件有没有可能写错？」）。
听上去合理，实测是**负收益**——同一道题：

| 配置 | 结果 | 轮数 | 耗时 | Token |
|---|---|---|---|---|
| 开启复核 | ❌ 错 | 6 | 15.6s | 12,413 |
| 关闭复核 | ✅ 对 | 4 | 6.7s | 6,549 |

模型本来写对了，被这句「再检查一下」问得开始怀疑自己，把「数班级个数」改成了「列出各班平均分」，
连 `> 80` 的条件都丢了。于是默认关闭（复现时设 `ENABLE_REVIEW=1`）。

**关于噪声**：同一份数据、同一份代码，baseline 三次跑出 `100% / 91.7% / 91.7%`，且错的题每次不同。
单次评测有 ±8pp 波动，**小于这个幅度的差异不当结论**。业务库上的 +20pp 才是站得住的。

```bash
python eval/run_eval.py                  # 基准 A：教学库
python eval/run_eval.py --bench hard     # 基准 B：业务库
python eval/run_eval.py --only 11        # 只复测某题
```

### 复现上面的数字

```bash
python data/make_demo_data.py && python data/make_hard_data.py
python eval/run_eval.py                 # 基准 A
python eval/run_eval.py --bench hard    # 基准 B
```

结果分别写入 `eval/results_easy.json` 与 `eval/results_hard.json`——每题的标准 SQL、实际执行的 SQL、
返回的列与行都在里面，可以直接对着看是哪一步错的。

## 已知局限

这份 README 不藏短：

- **只在 SQLite 上验证**，没测过 MySQL / PostgreSQL 的方言差异（分页、日期函数、标识符引号）。
- **评测集规模小**（22 题），单题权重 4~9 个百分点，一题的随机波动就能改变结论方向。
- **三表以上 JOIN 没有专项评测**，目前的难点集中在值域陷阱与子查询，不是连接逻辑。
- **成本仍然高**：业务库上是直出的 12 倍 token。要落地得按题目难度路由，这也是 Roadmap 的最后一项。
- **单次评测有 ±8pp 噪声**，仓库里只保留了最后一次的结果文件，结论来自多次重复运行。

## 目录结构

```
askdb/
├── src/
│   ├── config.py     # 配置全部来自 .env，代码里没有密钥
│   ├── db.py         # 只读连接 + SQL 静态校验 + 超时 + 行数上限
│   ├── tools.py      # 4 个工具的 Schema 与实现
│   ├── llm.py        # 百炼（OpenAI 兼容）封装：重试 / token 统计
│   ├── agent.py      # 主循环：决策 → 调工具 → 反馈 → 再决策
│   ├── textutil.py   # 输出清洗、答案 SQL 提取
│   ├── doctor.py     # 环境自检
│   └── cli.py        # 命令行入口
├── data/             # 两套数据库的生成脚本（固定种子）
├── eval/             # 22 道题 + 标准 SQL + 对比脚本
└── tests/smoke_test.py  # 离线自检：不联网、不花钱
```

## 三个设计要点

**1. 安全不靠 prompt，靠代码**
模型只能调 `run_sql`，这一层做了三重拦截：只读连接（`mode=ro`）、只允许 `SELECT/WITH`、
黑名单挡住写操作；再加 10 秒执行超时和 200 行返回上限。**提示词可以被绕过，代码不会。**

**2. 错误信息是资产，不是异常**
`run_sql` 永远不抛异常，失败时返回 `{"ok": false, "error": "no such column: xxx"}`。
模型拿到的不是崩溃，而是「哪里错了」，这才有得改。

**3. 答案以模型「声明」的 SQL 为准**
Agent 常常先查答案、再跑一条核对。若按「最后执行的 SQL」记录，会把核对语句当成答案——
这是评测里最隐蔽的错判来源，`trace` 里会留 `__sql_check__` 标记。

## 技术栈

Python 3.10+ · SQLite · 阿里云百炼（qwen 系列，OpenAI 兼容接口）· matplotlib

## Roadmap

- [x] 工具层 + Agent 循环 + 命令行
- [x] 只读安全校验、超时、行数上限
- [x] 双基准评测 + 严格/列对齐两种口径
- [x] 消融实验：复核轮为负收益，已默认关闭
- [ ] 网页界面（Streamlit）+ 查询历史
- [ ] 支持上传自己的 Excel/CSV，自动建表
- [ ] 按题目难度路由：简单题直出、复杂题走 Agent（预计省 60% 成本）

## License

[MIT](LICENSE)
