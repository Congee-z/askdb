# AskDB — 用中文问你的表格数据

> 一个**会自己改错**的 NL2SQL Agent：把 Excel/CSV 丢给它，用中文提问，它自己查表结构、写 SQL、跑、报错就重写、结果为空就自查，最后给出结论和图表。

不是「一次调用就出结果」的套壳应用——它是一个带工具调用、执行反馈和自我修复的循环。

```
用户提问
   ↓
[选表] list_tables → [看结构] describe_table → [写 SQL] → [执行] run_sql
                                                        ├─ 报错 ──→ 读 error message，重写 SQL（最多 3 轮）
                                                        ├─ 0 行 ──→ 自查过滤条件，重试一次
                                                        └─ 成功 ──→ 结果健全性检查 → 出图 → 自然语言结论
```

## 它解决了什么

| 传统写法 | 本项目 |
|---|---|
| 一次 prompt 直接吐 SQL | 多轮工具调用，先看 schema 再写 |
| 报错就当失败 | 把 SQLite 的错误信息当成信号，自动改写 |
| 查出 0 行就说「没数据」 | 先怀疑条件写错，自查一轮再下结论 |
| 不知道效果好不好 | 自带 60 条评测集，Agent vs 直出对比 |

## 评测结果

在 60 条中文问题上，对比「多轮 Agent」与「一次性直出」：

| 版本 | 执行准确率 (EX) | 平均工具轮数 | P50 延迟 | Token 消耗 |
|---|---|---|---|---|
| baseline（一次直出） | _待填_ | 1 | _待填_ | _待填_ |
| **Agent（自修复）** | **_待填_** | _待填_ | _待填_ | _待填_ |

> 评测集、标准 SQL 和评测脚本都在 `eval/` 下，可一键复现：`python eval/run_eval.py`

## 快速开始

```bash
# 1) 装依赖（建议 Python 3.10+）
pip install -r requirements.txt

# 2) 配置密钥：把 .env.example 复制成 .env，填入阿里云百炼 API-KEY
#    获取地址 https://bailian.console.aliyun.com/  →  右上角 API-KEY

# 3) 生成演示数据（6 个班 / 40 名学生 / 240 条成绩）
python data/make_demo_data.py

# 4) 问一句
python -m src.cli "每个班各有多少名学生" -v
```

`-v` 会打印每一轮的工具调用，能直观看到它「先查表、再写 SQL」的过程。

## 目录结构

```
askdb/
├── src/
│   ├── config.py     # 全部配置从 .env 读，代码里没有任何密钥
│   ├── db.py         # 只读连接 + SQL 静态校验 + 超时保护
│   ├── tools.py      # 4 个工具的 Schema 与实现
│   ├── llm.py        # 百炼（OpenAI 兼容）薄封装：重试 / token 统计
│   ├── agent.py      # 主循环：决策 → 调工具 → 反馈 → 再决策
│   └── cli.py        # 命令行入口
├── data/
│   └── make_demo_data.py   # 固定随机种子，数据可复现
├── eval/
│   ├── questions.jsonl     # 评测集：问题 + 标准 SQL + 难度
│   └── run_eval.py         # EX 计算，Agent vs baseline
└── tests/
    └── smoke_test.py       # 离线自检：不联网、不花钱
```

## 三个设计要点

**1. 安全不靠 prompt，靠代码**
模型只能调 `run_sql`，而这一层做了三重拦截：只读连接（`mode=ro`）、只允许 `SELECT/WITH`、黑名单挡住写操作；再加 10 秒执行超时和 200 行返回上限。**提示词可以被绕过，代码不会。**

**2. 错误信息是资产，不是异常**
`run_sql` 永远不抛异常，失败时返回 `{"ok": false, "error": "no such column: xxx"}`。模型拿到的不是崩溃，而是「哪里错了」，这才有得改。

**3. 0 行时先怀疑自己**
查出空结果时，Agent 会被要求先检查日期格式、字符串空格、JOIN 是否漏行，再下「没有数据」的结论。这一条能挡掉相当一部分假阴性。

## Roadmap

- [x] 工具层 + Agent 循环 + 命令行
- [x] 只读安全校验、超时、行数上限
- [x] 演示数据生成器、离线自检
- [ ] 评测集扩充到 60 条，产出 Agent vs baseline 对比表
- [ ] 支持上传自己的 Excel/CSV，自动建表
- [ ] Streamlit 网页界面 + 查询历史
- [ ] SQL 结果缓存，减少重复查询的 token 消耗

## 技术栈

Python 3.10+ · SQLite · 阿里云百炼（qwen-plus，OpenAI 兼容接口）· matplotlib

## License

MIT
