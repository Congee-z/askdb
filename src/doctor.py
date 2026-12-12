# -*- coding: utf-8 -*-
"""环境自检：把「Key 读不到」这件事一次查清。

用法：python -m src.doctor
"""
from __future__ import annotations

import os
import platform
import sys
from pathlib import Path

from . import config

OK = "[OK]"
NO = "[X]"
WARN = "[!] "


def _registry_env(name: str) -> str:
    """Windows：读注册表里的用户级/系统级环境变量。

    用途：区分「压根没设」和「设了但当前进程没继承」——
    后者是最常见的坑：设完变量没重启 PyCharm。
    """
    if os.name != "nt":
        return ""
    try:
        import winreg
    except ImportError:
        return ""

    locations = (
        (winreg.HKEY_CURRENT_USER, "Environment"),
        (winreg.HKEY_LOCAL_MACHINE,
         r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
    )
    for root, path in locations:
        try:
            with winreg.OpenKey(root, path) as key:
                value, _ = winreg.QueryValueEx(key, name)
                if value:
                    return str(value)
        except OSError:
            continue
    return ""


def section(title: str) -> None:
    print(f"\n{title}")
    print("-" * 58)


def main() -> int:
    print("=" * 58)
    print("AskDB 环境自检")
    print("=" * 58)
    print(f"Python      : {sys.version.split()[0]}  ({platform.system()})")
    print(f"工作目录    : {Path.cwd()}")
    print(f"项目根目录  : {config.ROOT}")

    problems: list[str] = []

    # ---------------------------------------------------------- 1. Key
    section("1) API Key")
    for name in config.API_KEY_ENV_NAMES:
        in_process = (os.getenv(name) or "").strip()
        in_registry = _registry_env(name)
        if in_process:
            print(f"  {OK} {name:<20} 进程内已读到：{config.mask(in_process)}")
        elif in_registry:
            print(f"  {WARN}{name:<20} 系统里有（{config.mask(in_registry)}），但当前进程没读到")
            problems.append(
                f"{name} 设置后当前 Python 进程没有继承 → 重启 PyCharm（完全退出再打开），"
                "或者直接用 .env 文件"
            )
        else:
            print(f"  ·  {name:<20} 未设置")

    env_file = config.ROOT / ".env"
    if env_file.exists():
        raw = env_file.read_text(encoding="utf-8", errors="ignore")
        found = [line.split("=", 1)[0].strip() for line in raw.splitlines()
                 if "=" in line and not line.strip().startswith("#")]
        print(f"  {OK} .env 存在，包含字段：{', '.join(found) or '(空)'}")
        if "DASHSCOPE_API_KEY" in found:
            for line in raw.splitlines():
                if line.strip().startswith("DASHSCOPE_API_KEY"):
                    value = line.split("=", 1)[1].strip().strip('"').strip("'")
                    print(f"     其中 DASHSCOPE_API_KEY = {config.mask(value)}")
                    break
    else:
        print(f"  {NO} 项目根目录没有 .env 文件")
        problems.append("建一个 .env（复制 .env.example），写 DASHSCOPE_API_KEY=sk-...")

    if config.API_KEY:
        print(f"\n  {OK} 实际生效：{config.API_KEY_SOURCE} = {config.mask(config.API_KEY)}")
        if config.looks_like_placeholder(config.API_KEY):
            print(f"  {NO} 但这是示例占位符，不是真 Key")
            problems.append("打开 .env，把 sk-xxxxxxxx 换成百炼控制台里真实的 Key")
    else:
        print(f"\n  {NO} 没有拿到任何可用的 Key，后面的模型调用会失败")

    # ---------------------------------------------------------- 2. 数据库
    section("2) 数据库")
    if config.DB_PATH.exists():
        try:
            from . import db
            tables = db.list_tables(config.DB_PATH)
            print(f"  {OK} {config.DB_PATH.name} 存在，表：{', '.join(tables) or '(空)'}")
        except Exception as exc:  # noqa: BLE001
            print(f"  {NO} 打开失败：{exc}")
            problems.append("数据库文件损坏，重新运行 python data/make_demo_data.py")
    else:
        print(f"  {NO} 不存在：{config.DB_PATH}")
        problems.append("运行 python data/make_demo_data.py 生成演示数据")

    # ---------------------------------------------------------- 3. 模型连通性
    section("3) 模型连通性")
    print(f"  base_url : {config.BASE_URL}")
    print(f"  model    : {config.MODEL}")
    if config.API_KEY:
        try:
            from . import llm
            reply = llm.chat(
                [{"role": "user", "content": "只回复两个字：收到"}],
                tools=None,
                max_retries=1,
            )
            text = (reply["message"]["content"] or "").strip()
            print(f"  {OK} 调用成功，模型回复：{text[:30]!r}")
        except Exception as exc:  # noqa: BLE001
            msg = str(exc)
            print(f"  {NO} 调用失败：{msg[:300]}")
            low = msg.lower()
            if "401" in msg or "invalidapikey" in low or "invalid_api_key" in low:
                problems.append("Key 无效：去百炼控制台重新创建 API-KEY，注意别复制到空格")
            elif "403" in msg:
                problems.append("Key 没权限：确认百炼服务已开通、账号已实名认证")
            elif "model" in low and ("not found" in low or "not exist" in low):
                problems.append(f"模型名 {config.MODEL!r} 不对：去百炼「模型广场」抄准确名字")
            elif "429" in msg or "rate" in low:
                problems.append("触发限流：等一分钟再试，或检查免费额度是否用完")
            elif "timeout" in low or "connection" in low:
                problems.append("网络不通：检查代理/VPN，必要时设置 HTTPS_PROXY")
            else:
                problems.append("把上面这段报错原文发我")
    else:
        print("  ·  跳过（没有 Key）")

    # ---------------------------------------------------------- 结论
    print("\n" + "=" * 58)
    if problems:
        print("需要处理：")
        for i, p in enumerate(problems, 1):
            print(f"  {i}. {p}")
        return 1
    print("全部通过，可以运行：python -m src.cli \"每个班各有多少名学生\" -v")
    return 0


if __name__ == "__main__":
    sys.exit(main())
