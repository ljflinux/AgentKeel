"""Provider 层（v0.3）：配置驱动的多厂商 LLM 接入 + 上下文窗口守卫。

v0.2 及之前的问题：
- client 创建散落在各入口（绑定智谱 zai SDK），换厂商 = 改代码
- 上下文窗口是模型属性，代码里却没有这个概念，超窗只会得到一个晦涩的 API 错误

v0.3 的方案：
- openai SDK 作为协议层：凡 OpenAI 兼容端点（智谱/DeepSeek/Moonshot/Ollama/vLLM...）
  共用同一个客户端，厂商差异全部收敛到 .env 配置
- 窗口三级解析：.env LLM_CONTEXT_WINDOW > MODEL_REGISTRY > 保守兜底 8192
- 超窗处理：先滑动窗口裁剪（保持 tool_call_id 成对），仍超则显式报错

已知平台行为（2026-10-08 实测 + 用户确认）：
- GLM Coding 端点会把非 GLM-5.3 系列的模型请求统一路由到 GLM-5.3-Flash（200K）。
  即配置的模型名只是"请求名"，实际窗口以路由结果为准——拿不准就显式配置
  LLM_CONTEXT_WINDOW。
"""
import os

from dataclasses import dataclass

from dotenv import load_dotenv
from openai import OpenAI

# 仅登记核实过官方文档的模型（docs.bigmodel.cn「模型概览」，2026-10-08 核对）。
# 未登记的模型走保守兜底值——窗口宁小勿大，或直接在 .env 显式配置 LLM_CONTEXT_WINDOW。
MODEL_REGISTRY: dict[str, int] = {
    "glm-5.3": 1_000_000,       # 1M 窗口（用户确认，2026-10-08）
    "glm-5.3-flash": 200_000,   # coding 端点的实际服务模型（非 5.3 请求均路由至此）
    "glm-5.1": 200_000,
    "glm-5": 200_000,
    "glm-5-turbo": 200_000,
    "glm-4.7": 200_000,
    "glm-4.7-flash": 200_000,
    "glm-4.7-flashx": 200_000,
    "glm-4.6": 200_000,
    "glm-4.5-air": 128_000,
    "glm-4.5-flash": 128_000,
    "glm-4-flash": 128_000,
    "glm-4-long": 1_000_000,
}
DEFAULT_CONTEXT_WINDOW = 8_192   # 未登记模型的兜底值：宁可保守
OUTPUT_RESERVE = 4_096           # 给模型回复预留的空间


class ContextWindowExceededError(RuntimeError):
    """滑动窗口裁剪后仍超出预算（通常是单条消息过大）。"""


@dataclass
class ProviderConfig:
    """一次 LLM 接入所需的全部配置。"""

    provider: str          # 逻辑名（展示用）：zhipu / deepseek / local(ollama/vllm)...
    api_key: str
    base_url: str
    model: str
    context_window: int    # 该模型的上下文窗口（token）


def _infer_provider(base_url: str) -> str:
    """从 base_url 猜逻辑名，仅供日志展示。"""
    host = base_url.split("//")[-1].split("/")[0]
    if "bigmodel" in host:
        return "zhipu"
    if "deepseek" in host:
        return "deepseek"
    if "moonshot" in host:
        return "moonshot"
    if "openai" in host:
        return "openai"
    if host.startswith(("localhost", "127.0.0.1")) or ":11434" in host:
        return "local(ollama/vllm)"
    return "openai-compatible"


def load_provider_config() -> ProviderConfig:
    """从 .env 读取 provider 配置。

    新键 LLM_* 优先；读不到时回退旧键 ZHIPUAI_*/ZAI_BASE_URL（v0.2 兼容）。
    """
    load_dotenv()

    api_key = os.getenv("LLM_API_KEY") or os.getenv("ZHIPUAI_API_KEY") or ""
    base_url = (os.getenv("LLM_BASE_URL") or os.getenv("ZAI_BASE_URL")
                or "https://open.bigmodel.cn/api/paas/v4")
    model = (os.getenv("LLM_MODEL") or os.getenv("ZHIPUAI_MODEL")
             or "glm-4-flash")

    # 窗口三级解析：显式配置 > 注册表 > 保守兜底
    window_env = os.getenv("LLM_CONTEXT_WINDOW", "").strip()
    if window_env:
        context_window = int(window_env)
    else:
        context_window = MODEL_REGISTRY.get(model.lower(), DEFAULT_CONTEXT_WINDOW)

    is_local = "localhost" in base_url or "127.0.0.1" in base_url
    if not api_key and not is_local:
        # 本地端点（Ollama/vLLM）不需要 key；云端缺 key 直接报错
        raise RuntimeError(
            "请在 .env 中设置 LLM_API_KEY（或旧键 ZHIPUAI_API_KEY），参考 .env.example"
        )

    return ProviderConfig(
        provider=_infer_provider(base_url),
        api_key=api_key or "EMPTY",   # openai SDK 要求非空；本地端点用占位符
        base_url=base_url,
        model=model,
        context_window=context_window,
    )


def create_client(cfg: ProviderConfig) -> OpenAI:
    """唯一的 SDK 触点：换厂商只动配置，不动这行代码。"""
    return OpenAI(api_key=cfg.api_key, base_url=cfg.base_url)


def estimate_tokens(text: str) -> int:
    """粗估 token 数：CJK 字符约 1 token/字，其余约 4 字符/token。

    只用于守卫（宁高勿低），不追求分词级精确。
    """
    if not text:
        return 0
    cjk = sum(1 for ch in text if ord(ch) > 0x2E7F)   # CJK 与全角区
    return cjk + (len(text) - cjk) // 4 + 1


def _get(message, key, default=None):
    """兼容 dict（tool/user 消息）与 SDK 对象（assistant 消息）。"""
    if isinstance(message, dict):
        return message.get(key, default)
    return getattr(message, key, default)


def _message_tokens(message) -> int:
    """估算单条消息的 token：正文 + tool_calls 的函数名与参数 + 固定开销。"""
    text = _get(message, "content") or ""
    for tc in (_get(message, "tool_calls") or []):
        if isinstance(tc, dict):
            fn = tc.get("function") or {}
            text += fn.get("name", "") + (fn.get("arguments") or "")
        else:
            text += tc.function.name + (tc.function.arguments or "")
    return estimate_tokens(text) + 8   # 每条消息的固定开销（role 等）


def fit_context(cfg: ProviderConfig, messages: list) -> list:
    """超窗守卫（设计笔记 5.2 的 L2 滑动窗口 + L4 显式失败）。

    1. 估算总 token，未超预算原样返回
    2. 超了 → 滑动窗口：保住 system 前缀，从最新往回保留放得下的消息；
       丢弃开头的孤儿 tool 消息（其配对的 assistant 已被裁掉），
       保证 tool_call_id 永远成对
    3. 裁完仍超（单条消息过大）→ 显式报错，给出三个关键数字
    """
    budget = cfg.context_window - min(OUTPUT_RESERVE, cfg.context_window // 4)
    total = sum(_message_tokens(m) for m in messages)
    if total <= budget:
        return messages

    # 保住 system 前缀
    head, i = [], 0
    while i < len(messages) and _get(messages[i], "role") == "system":
        head.append(messages[i])
        i += 1

    # 从最新往回保留
    kept, acc = [], sum(_message_tokens(m) for m in head)
    j = len(messages) - 1
    while j >= i:
        t = _message_tokens(messages[j])
        if acc + t > budget:
            break
        kept.append(messages[j])
        acc += t
        j -= 1
    kept.reverse()

    # 丢弃开头孤儿 tool 消息（配对的 assistant.tool_calls 已被裁掉）
    while kept and _get(kept[0], "role") == "tool":
        kept.pop(0)

    if not kept:
        raise ContextWindowExceededError(
            f"上下文超窗且无法裁剪：est={total} budget={budget} "
            f"window={cfg.context_window}（单条消息可能过大）"
        )

    # 用一条占位消息告诉模型历史被裁过（错误即反馈的友好版）
    trimmed_n = len(messages) - len(head) - len(kept)
    if trimmed_n > 0:
        kept.insert(0, {
            "role": "user",
            "content": f"[系统提示：因上下文预算限制，较早的 {trimmed_n} 条消息已被裁剪]",
        })
    return head + kept
