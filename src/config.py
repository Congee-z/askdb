# -*- coding: utf-8 -*-
"""全局配置：全部从 .env 读取，代码里不出现任何密钥。"""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

API_KEY = os.getenv("DASHSCOPE_API_KEY", "").strip()
BASE_URL = os.getenv(
    "DASHSCOPE_BASE_URL",
    "https://dashscope.aliyuncs.com/compatible-mode/v1",
).strip()
MODEL = os.getenv("MODEL", "qwen-plus").strip()

DB_PATH = (ROOT / os.getenv("DB_PATH", "data/demo.db")).resolve()
TRACE_DIR = ROOT / "traces"
CHART_DIR = ROOT / "charts"


def check() -> None:
    """启动前做一次最小自检，报错信息要能直接指导用户。"""
    if not API_KEY or API_KEY.startswith("sk-xxx"):
        raise SystemExit(
            "没有读到 DASHSCOPE_API_KEY。\n"
            "1) 把 .env.example 复制成 .env\n"
            "2) 打开 https://bailian.console.aliyun.com/ 右上角创建 API-KEY\n"
            "3) 把 sk- 开头的字符串填进 .env 的 DASHSCOPE_API_KEY"
        )
    if not DB_PATH.exists():
        raise SystemExit(
            f"数据库不存在：{DB_PATH}\n先运行：python data/make_demo_data.py"
        )
