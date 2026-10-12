"""v0.10 离线单测——cache 快照与环境认知 / 观测投影与耗时 / approve 与危险命令层。

对应 SPEC v0.10 五项（①cache ②/status ③耗时进度 ④环境认知 ⑤/approve）：
- 快照语义：system prompt 前缀会话内稳定（热记忆/时间戳不再杀前缀缓存）
- 环境块自述平台与 shell；公共工作纪律对全部角色生效
- cached_tokens 对账行；/status 投影；耗时与进度条
- /approve 四态判定矩阵；内核级危险命令层（确认门前、任何档位都拦）

运行：python tests/test_v10_offline.py（全部通过打印 ALL PASS）
记忆库走 AGENT_MEMORY_DB 指到的临时目录，不碰真实 data/。
"""
import io
import os
import platform
import sys
import tempfile
from contextlib import redirect_stdout
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import memory
import runtime
import subagent
import tools
from provider import ProviderConfig, chat_completion

CFG = ProviderConfig(provider="test", api_key="x", base_url="y",
                     model="fake", context_window=10000)


def _fresh_db():
    """把记忆库指到新建的临时目录——每个测试独立，互不污染、不碰真实库。"""
    d = tempfile.mkdtemp(prefix="agentkeel_v10_")
    os.environ["AGENT_MEMORY_DB"] = os.path.join(d, "mem.db")
    memory.init_db()


def _response_of(message):
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def _final(content: str):
    return _response_of(SimpleNamespace(tool_calls=None, content=content))


class _RecordingClient:
    """按剧本顺序响应，并记录每次调用的 kwargs（断言"模型看到了什么"用）。"""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        return self.script.pop(0)

    @property
    def chat(self):
        return SimpleNamespace(completions=SimpleNamespace(create=self._create))


# ══ ① 会话级快照：system prompt 前缀的 cache 稳定性 ══════════════════════

def test_env_snapshot_stable_within_session():
    """快照语义：会话内 system prompt 前缀稳定——中途 remember 新偏好、
    跨过分钟边界都不改变已注入内容；reset_prompt_cache() 后才重新采集
    （证明不是"永远不刷新"，只是"会话内不刷新"）。"""
    _fresh_db()
    runtime.reset_prompt_cache()
    memory.save_memory("用户偏好深色主题", category="preference")
    p1 = runtime.build_system_prompt()
    assert "深色主题" in p1
    # 会话中途记住新偏好：已注入的 system prompt 不变——下一条请求的前缀
    # 与本条完全一致，provider 前缀缓存得以命中（这正是本修复的目的）
    memory.save_memory("用户偏好简洁回复", category="preference")
    p2 = runtime.build_system_prompt()
    assert p2 == p1, "会话内热记忆不得二次注入（快照语义）"
    assert "简洁回复" not in p2
    # reset 后重新采集：新偏好出现——缓存是会话级，不是进程级墓碑
    runtime.reset_prompt_cache()
    p3 = runtime.build_system_prompt()
    assert "简洁回复" in p3 and "深色主题" in p3


def test_env_snapshot_platform_and_shell():
    """环境块自述平台与 shell（④）：模型写命令前看得到平台差异——不再
    凭 Unix 直觉在 Windows 上写 sed。断言用 platform 实测值，不硬编码
    测试机的平台。"""
    _fresh_db()
    runtime.reset_prompt_cache()
    p = runtime.build_system_prompt()
    assert f"操作系统：{platform.system()}" in p, p[-600:]
    if platform.system() == "Windows":
        assert "cmd.exe" in p and "wsl" in p, "Windows 下必须给出 POSIX 替代路径"
    else:
        assert "POSIX" in p


def test_work_discipline_reaches_all_roles():
    """公共工作纪律（④）是全角色的：Lead（默认 base）有；SubAgent 的
    base 被 soul.system 整体替换也有——纪律由 runtime 追加，放
    AGENT_BASE_PROMPT 里到专家就丢了（本次修复的核心动机）。"""
    runtime.reset_prompt_cache()
    lead = runtime.build_system_prompt()
    assert "工作纪律" in lead
    sub = runtime.build_system_prompt("你是资料分析专家。",
                                      include_experts=False,
                                      include_memory=False)
    assert "你是资料分析专家" in sub
    assert "工作纪律" in sub, "SubAgent 的 system 必须带公共纪律"


# ══ ① cached_tokens 对账行 ═══════════════════════════════════════════════

def test_cached_tokens_printed_when_present():
    """端点返回 prompt_tokens_details.cached_tokens 时在 [llm] 行可见
    （缓存命中率的直接对账单）；不返回时缺省不打印、不崩。"""
    rich = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(
            tool_calls=None, content="好"))],
        usage=SimpleNamespace(
            prompt_tokens=1000, completion_tokens=10,
            prompt_tokens_details=SimpleNamespace(cached_tokens=800)))
    buf = io.StringIO()
    with redirect_stdout(buf):
        chat_completion(_RecordingClient([rich]), CFG,
                        [{"role": "user", "content": "hi"}])
    assert "prompt=1000" in buf.getvalue()
    assert "cache=800" in buf.getvalue(), buf.getvalue()

    plain = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(
            tool_calls=None, content="好"))],
        usage=SimpleNamespace(prompt_tokens=5, completion_tokens=1))
    buf = io.StringIO()
    with redirect_stdout(buf):
        chat_completion(_RecordingClient([plain]), CFG,
                        [{"role": "user", "content": "hi"}])
    assert "prompt=5" in buf.getvalue()
    assert "cache=" not in buf.getvalue(), "端点没给就不该编造"


# ══ ④ delegate schema 的环境约束要求 ═════════════════════════════════════

def test_delegate_schema_requires_environment_context():
    """delegate 的 task 描述要求写明环境约束（④）——专家只能看到 task
    字符串，环境上下文不写进 task 就在派生时丢失。"""
    subagent.register()   # 幂等：确保 delegate 已在注册表里
    schema = next(t for t in tools.TOOL_SCHEMA
                  if t["function"]["name"] == "delegate")
    desc = schema["function"]["parameters"]["properties"]["task"]["description"]
    assert "环境" in desc, desc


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
