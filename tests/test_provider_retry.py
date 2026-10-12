"""provider.chat_completion 收口的离线单测——不碰网络，用假客户端注入故障。

对应 SPEC F1（API 异常崩穿 REPL → 已修）与 §8 隔离原则（openai 异常类型
不泄漏出 provider 层，对外只有 LLMUnavailableError）。

验证三件事：
1. 瞬态断连自动重试，恢复后正常返回
2. 重试耗尽 → 翻译为 LLMUnavailableError（含尝试次数与原始异常类型）
3. 429 不重试、直接冒泡（确定性错误快速失败——AC4 计费边界实证依赖此语义）

运行：python tests/test_provider_retry.py（全部通过打印 ALL PASS）
"""
import httpx
import openai
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import provider
from provider import LLMUnavailableError, ProviderConfig, chat_completion


# 假客户端：按剧本（"fail" / "ok"）逐次响应 create 调用
class _FakeCompletions:
    def __init__(self, script):
        self.script = list(script)
        self.calls = 0

    def create(self, **kwargs):
        self.calls += 1
        self.last_kwargs = kwargs
        step = self.script.pop(0) if self.script else "ok"
        if step == "fail":
            req = httpx.Request("POST", "https://example.com/v1/chat/completions")
            # openai v2 的签名：APIConnectionError(*, message=..., request=...)
            raise openai.APIConnectionError(request=req)
        if step == "rate_limited":
            req = httpx.Request("POST", "https://example.com/v1/chat/completions")
            resp = httpx.Response(429, request=req)
            raise openai.RateLimitError("429 余额不足", response=resp, body=None)
        return "OK-RESPONSE"


class _FakeClient:
    def __init__(self, script):
        self.chat = SimpleNamespace(completions=_FakeCompletions(script))


CFG = ProviderConfig(provider="test", api_key="x", base_url="y",
                     model="fake-model", context_window=1000)


def test_retry_then_success():
    """前两次断连、第三次成功 → 重试生效，返回正常响应。"""
    client = _FakeClient(["fail", "fail", "ok"])
    saved_wait = provider.LLM_RETRY_WAIT
    provider.LLM_RETRY_WAIT = 0          # 测试不等真实退避
    try:
        result = chat_completion(client, CFG, [{"role": "user", "content": "hi"}])
    finally:
        provider.LLM_RETRY_WAIT = saved_wait
    assert result == "OK-RESPONSE"
    assert client.chat.completions.calls == 3


def test_retry_exhausted_raises_domain_error():
    """持续断连 → 抛 LLMUnavailableError（而非 openai 原生异常），含诊断信息。"""
    client = _FakeClient(["fail"] * 10)
    saved_wait = provider.LLM_RETRY_WAIT
    provider.LLM_RETRY_WAIT = 0
    try:
        try:
            chat_completion(client, CFG, [{"role": "user", "content": "hi"}])
            raise AssertionError("应当抛出 LLMUnavailableError")
        except LLMUnavailableError as e:
            assert "3 次" in str(e), f"应包含尝试次数: {e}"
            assert "APIConnectionError" in str(e), f"应包含原始异常类型: {e}"
        assert client.chat.completions.calls == provider.LLM_MAX_ATTEMPTS
    finally:
        provider.LLM_RETRY_WAIT = saved_wait


def test_rate_limit_fails_fast():
    """429 不重试、立即冒泡为 LLMUnavailableError（AC4 语义：确定性错误快速失败）。"""
    client = _FakeClient(["rate_limited"] + ["ok"] * 5)   # 若误重试，后面全是 ok
    try:
        chat_completion(client, CFG, [{"role": "user", "content": "hi"}])
        raise AssertionError("429 应当立即抛出，不重试")
    except LLMUnavailableError as e:
        assert "429" in str(e) or "RateLimitError" in str(e), f"报错应带原因: {e}"
    assert client.chat.completions.calls == 1, "429 必须首次即失败，不消耗重试"


def test_max_tokens_passthrough():
    """max_tokens 透传（v0.10 patch）：传了就出现在 create 的 kwargs 里，
    不传就不出现该键（None = 端点默认，协议字段不硬塞）。摘要器的输出
    硬上限以此为基础设施位。"""
    client = _FakeClient(["ok"])
    chat_completion(client, CFG, [{"role": "user", "content": "hi"}],
                    max_tokens=128)
    assert client.chat.completions.last_kwargs.get("max_tokens") == 128

    client = _FakeClient(["ok"])
    chat_completion(client, CFG, [{"role": "user", "content": "hi"}])
    assert "max_tokens" not in client.chat.completions.last_kwargs, \
        client.chat.completions.last_kwargs


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"  PASS  {name}")
            except AssertionError as e:
                failed += 1
                print(f"  FAIL  {name}: {e}")
    print("ALL PASS" if not failed else f"{failed} FAILED")
    sys.exit(1 if failed else 0)
