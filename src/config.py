# -*- coding: utf-8 -*-
"""全局配置：全部从 .env 或环境变量读取，代码里不出现任何密钥。"""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

# 兼容多种命名：不同教程里叫法不一样，先全部试一遍，谁有值用谁
API_KEY_ENV_NAMES = (
    "DASHSCOPE_API_KEY",   # 官方文档默认
    "DATAOPAI_API_KEY",    # 你本机用的名字
    "ALIYUN_API_KEY",
    "BAILIAN_API_KEY",
)


def _first_env(names: tuple[str, ...]) -> tuple[str, str]:
    """返回 (变量名, 值)，找不到返回 ("", "")。"""
    for name in names:
        value = (os.getenv(name) or "").strip()
        if value:
            return name, value
    return "", ""


API_KEY_SOURCE, API_KEY = _first_env(API_KEY_ENV_NAMES)

BASE_URL = os.getenv(
    "DASHSCOPE_BASE_URL",
    "https://dashscope.aliyuncs.com/compatible-mode/v1",
).strip()
MODEL = os.getenv("MODEL", "qwen-plus").strip()

DB_PATH = (ROOT / os.getenv("DB_PATH", "data/demo.db")).resolve()
TRACE_DIR = ROOT / "traces"
CHART_DIR = ROOT / "charts"


def mask(secret: str) -> str:
    """打印用：只露头尾，避免密钥进截图和日志。"""
    if not secret:
        return "(空)"
    if len(secret) <= 12:
        return secret[:3] + "***"
    return f"{secret[:6]}...{secret[-4:]}（长度 {len(secret)}）"


def looks_like_placeholder(key: str) -> bool:
    """识别「还没替换的示例值」，比如 sk-xxxxxxxx。"""
    k = (key or "").strip().lower()
    if not k:
        return False
    if k.startswith(("sk-xxx", "sk-your", "sk-你的", "sk-替换")):
        return True
    body = k[3:] if k.startswith("sk-") else k
    return bool(body) and set(body) <= {"x", "-"}


def check() -> None:
    """启动前最小自检，报错必须能直接告诉用户下一步做什么。"""
    if not API_KEY:
        raise SystemExit(
            "没有读到 API Key。当前接受的变量名：" + " / ".join(API_KEY_ENV_NAMES) + "\n\n"
            "最快解法（推荐）：在项目根目录建一个 .env 文件，写一行\n"
            "    DASHSCOPE_API_KEY=sk-你的key\n"
            "（.env 已被 .gitignore 忽略，不会被提交）\n\n"
            "具体诊断请运行：python -m src.doctor"
        )
    if looks_like_placeholder(API_KEY):
        raise SystemExit(
            f"读到的是示例占位符，不是你真正的 Key：{mask(API_KEY)}\n"
            "打开 .env，把 sk-xxxxxxxx 这一行换成百炼控制台里真实的那串（形如 sk-48 位随机字符）。"
        )
    if not DB_PATH.exists():
        raise SystemExit(f"数据库不存在：{DB_PATH}\n先运行：python data/make_demo_data.py")
