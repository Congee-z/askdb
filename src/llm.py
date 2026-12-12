# -*- coding: utf-8 -*-
"""模型层：阿里云百炼（OpenAI 兼容接口）的薄封装。

只做三件事：统一消息格式、重试、统计 token。换模型只要改 .env。
"""
from __future__ import annotations

import time

from openai import OpenAI

from . import config

_client: OpenAI | None = None


def client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI(api_key=config.API_KEY, base_url=config.BASE_URL)
    return _client


def _normalize(message) -> dict:
    """把 SDK 返回的 message 对象压成纯 dict，方便存 trace 和回填。"""
    out: dict = {"role": "assistant", "content": message.content or ""}
    tool_calls = getattr(message, "tool_calls", None)
    if tool_calls:
        out["tool_calls"] = [
            {
                "id": tc.id,
                "type": "function",
                "function": {"name": tc.function.name, "arguments": tc.function.arguments},
            }
            for tc in tool_calls
        ]
        if not out["content"]:
            out["content"] = None
    return out


def chat(messages: list[dict], tools: list[dict] | None = None,
         temperature: float = 0.0, max_retries: int = 3) -> dict:
    """一次对话请求，返回 {"message": dict, "usage": dict}。"""
    last_err: Exception | None = None
    for attempt in range(max_retries):
        try:
            resp = client().chat.completions.create(
                model=config.MODEL,
                messages=messages,
                tools=tools or None,
                temperature=temperature,
            )
            usage = getattr(resp, "usage", None)
            return {
                "message": _normalize(resp.choices[0].message),
                "usage": {
                    "prompt_tokens": getattr(usage, "prompt_tokens", 0) or 0,
                    "completion_tokens": getattr(usage, "completion_tokens", 0) or 0,
                },
            }
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            if attempt < max_retries - 1:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"调用模型失败（已重试 {max_retries} 次）：{last_err}")


def complete_text(prompt: str, system: str = "", temperature: float = 0.0,
                  return_usage: bool = False):
    """不挂工具的纯文本补全 —— 评测里的 baseline 用它。

    return_usage=True 时返回 (文本, usage)，方便对比 token 成本。
    """
    messages: list[dict] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    reply = chat(messages, tools=None, temperature=temperature)
    text = reply["message"]["content"] or ""
    if return_usage:
        return text, reply["usage"]
    return text
