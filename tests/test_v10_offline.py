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

import commands as commands_mod

import extensions
import memory
import runtime
import subagent
import tools
from provider import ProviderConfig, chat_completion
from react import fmt_elapsed, run_react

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


def _tool_call_msg(name: str, arguments: str):
    call = SimpleNamespace(id="call_1",
                           function=SimpleNamespace(name=name,
                                                    arguments=arguments))
    return _response_of(SimpleNamespace(tool_calls=[call], content=None))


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


def test_env_windows_cmd_pitfalls_named():
    """v0.17 patch（素材库 5.10.8 复跑）：Windows 环境块必须点名 head/tail
    并给出替代（more / 写脚本文件）——旧文案只点 sed/grep/awk、head 靠
    "等"字类推，实测复跑 5 个子任务各踩一次 head 报错（每个 fresh 子任务
    重踩，纪律 #3 同样没拦住）。红态：对旧文案证 FAIL。"""
    _fresh_db()
    runtime.reset_prompt_cache()
    p = runtime.build_system_prompt()
    if platform.system() == "Windows":
        assert "head" in p, "环境块未点名 head 坑"
        assert "more" in p, "未给出 head 的替代命令"
        assert "脚本文件" in p, "未给出复杂文本处理的替代路径"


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
    saved = (list(tools.TOOL_SCHEMA), dict(tools.TOOL_FUNCTIONS),
             dict(tools.TOOL_PERMISSION), dict(tools._TOOL_ORIGIN))
    try:
        subagent.register()   # 幂等：确保 delegate 已在注册表里
        schema = next(t for t in tools.TOOL_SCHEMA
                      if t["function"]["name"] == "delegate")
        desc = schema["function"]["parameters"]["properties"]["task"]["description"]
        assert "环境" in desc, desc
    finally:
        tools.TOOL_SCHEMA[:] = saved[0]
        tools.TOOL_FUNCTIONS.clear()
        tools.TOOL_FUNCTIONS.update(saved[1])
        tools.TOOL_PERMISSION.clear()
        tools.TOOL_PERMISSION.update(saved[2])
        tools._TOOL_ORIGIN.clear()
        tools._TOOL_ORIGIN.update(saved[3])


# ══ ② /status 投影与来源登记 ═════════════════════════════════════════════

def test_tool_origin_registered():
    """_TOOL_ORIGIN 来源登记：内置=core，delegate=builtin，扩展工具=
    扩展名；幂等重注册不覆盖已有来源（/status 不说谎的前提）。"""
    saved = (list(tools.TOOL_SCHEMA), dict(tools.TOOL_FUNCTIONS),
             dict(tools.TOOL_PERMISSION), dict(tools._TOOL_ORIGIN))
    try:
        subagent.register()
        assert tools._TOOL_ORIGIN["delegate"] == "builtin"
        assert tools._TOOL_ORIGIN["bash"] == "core"
        extensions.ExtensionAPI("myext").register_tool(
            {"type": "function",
             "function": {"name": "my_tool", "description": "x",
                          "parameters": {"type": "object", "properties": {}}}},
            lambda: "ok")
        assert tools._TOOL_ORIGIN["my_tool"] == "myext"
        subagent.register()   # 幂等：重注册不得把来源改写
        assert tools._TOOL_ORIGIN["delegate"] == "builtin"
    finally:
        tools.TOOL_SCHEMA[:] = saved[0]
        tools.TOOL_FUNCTIONS.clear()
        tools.TOOL_FUNCTIONS.update(saved[1])
        tools.TOOL_PERMISSION.clear()
        tools.TOOL_PERMISSION.update(saved[2])
        tools._TOOL_ORIGIN.clear()
        tools._TOOL_ORIGIN.update(saved[3])


def test_status_projection():
    """/status 是投影：已加载扩展、钩子归属、工具来源、角色与派生深度
    全部从事实源现算——经注册表调用（与 REPL 同一路径）。"""
    import main as entry

    saved_tables = (list(tools.TOOL_SCHEMA), dict(tools.TOOL_FUNCTIONS),
                    dict(tools.TOOL_PERMISSION), dict(tools._TOOL_ORIGIN))
    extensions._reset()
    subagent.register()
    try:
        extensions.load_all({})   # 真实 guard → 扩展与钩子视图有内容
        buf = io.StringIO()
        with redirect_stdout(buf):
            commands_mod.COMMANDS["/status"][1](None, CFG, [], "")
        out = buf.getvalue()
        assert "guard" in out, out                    # 已加载扩展
        assert "tool_call" in out, out                # 钩子归属分组
        assert "builtin" in out and "core" in out     # 工具来源两类都在
        assert "delegate" in out and "bash" in out
        assert "analyst" in out                       # souls 花名册
        assert "MAX_SUBAGENT_DEPTH" in out
    finally:
        extensions._reset()
        tools.TOOL_SCHEMA[:] = saved_tables[0]
        tools.TOOL_FUNCTIONS.clear()
        tools.TOOL_FUNCTIONS.update(saved_tables[1])
        tools.TOOL_PERMISSION.clear()
        tools.TOOL_PERMISSION.update(saved_tables[2])
        tools._TOOL_ORIGIN.clear()
        tools._TOOL_ORIGIN.update(saved_tables[3])


def test_parse_slash_with_args():
    """带参命令解析（v0.10）：首词小写化为键、剩余为参数、别名归一。"""
    import main as entry

    assert commands_mod.parse_slash("/approve all") == ("/approve", "all")
    assert commands_mod.parse_slash("/approve") == ("/approve", "")
    assert commands_mod.parse_slash("/QUIT") == ("/q", "")
    assert commands_mod.parse_slash("/context  ") == ("/context", "")


# ══ ③ 耗时与进度显示 ═════════════════════════════════════════════════════

def test_fmt_elapsed_boundaries():
    """耗时格式化的三个刻度：秒 / 分 / 时（人眼友好，毫秒无信息量）。"""
    assert fmt_elapsed(0) == "0s"
    assert fmt_elapsed(45.9) == "45s"
    assert fmt_elapsed(192.4) == "3m12s"
    assert fmt_elapsed(3725) == "1h02m"


def test_react_prints_progress_and_elapsed():
    """③ 观测行：单轮即答出 [done]（轮数 · 耗时）且无 iter 行；带工具
    轮时 iter 行带 n/max 进度分母、进度条与 ⏱ 前缀。工具选 read 级的
    list_dir——确认门不掺和（档位无关，测试不碰 stdin）。"""
    # 单轮：直接给最终回答
    buf = io.StringIO()
    with redirect_stdout(buf):
        answer = run_react("hi", _RecordingClient([_final("最终回答")]),
                           CFG, max_iterations=3)
    out = buf.getvalue()
    assert answer == "最终回答"
    assert "[done]" in out and "耗时" in out, out
    assert "[iter" not in out, "没有工具轮就不该有进度行"

    # 工具轮：list_dir（read 级，免确认）→ 最终回答
    script = [_tool_call_msg("list_dir", '{"path": "."}'), _final("看完了")]
    buf = io.StringIO()
    with redirect_stdout(buf):
        answer = run_react("列目录", _RecordingClient(script), CFG,
                           max_iterations=3)
    out = buf.getvalue()
    assert answer == "看完了"
    assert "[iter 1/3" in out, out                  # n/max 进度分母
    assert "█" in out and "·" in out, out           # 进度条
    assert "⏱" in out, out                          # 工具行耗时前缀
    assert "[done]" in out, out


# ══ ⑤ /approve 档位与内核危险命令层 ══════════════════════════════════════

def test_approve_level_matrix():
    """四态判定矩阵：override ∈ {off, write, all, None} × 工具级别
    {read, write, execute}。用记录型 confirm 回调断言"门开没开"——
    .env 白名单清空，单变量控制。"""
    saved_override = tools._approve_override
    saved_env = os.environ.get("AGENT_AUTO_APPROVE")
    saved_whitelist = set(tools.AUTO_APPROVE)
    try:
        os.environ["AGENT_AUTO_APPROVE"] = ""
        tools.AUTO_APPROVE.clear()

        def gate(name, args, override):
            tools._approve_override = override
            asked = []
            tools.execute_tool(name, args,
                               confirm=lambda d, name, args: asked.append(d) or True)
            return asked

        # execute 级（bash，命令无害——只看确认门；all 档真执行 echo，无害）
        assert len(gate("bash", {"command": "echo ok"}, "off")) == 1
        assert len(gate("bash", {"command": "echo ok"}, "write")) == 1, \
            "write 档不豁免 execute"
        assert gate("bash", {"command": "echo ok"}, "all") == [], \
            "all 档免确认（I9 的显式豁免路）"
        assert len(gate("bash", {"command": "echo ok"}, None)) == 1
        # write 级：off/默认要确认，write/all 免确认
        tmp = os.path.join(tempfile.mkdtemp(prefix="ak_v10_ap_"), "x.txt")
        assert len(gate("write_file", {"path": tmp, "content": "x"}, "off")) == 1
        assert gate("write_file", {"path": tmp, "content": "x"}, "write") == []
        # read 级在任何档位都不问（含比默认更严的 off）
        for override in ("off", "write", "all", None):
            assert gate("list_dir", {"path": "."}, override) == []
    finally:
        tools._approve_override = saved_override
        if saved_env is None:
            os.environ.pop("AGENT_AUTO_APPROVE", None)
        else:
            os.environ["AGENT_AUTO_APPROVE"] = saved_env
        tools.AUTO_APPROVE.clear()
        tools.AUTO_APPROVE.update(saved_whitelist)


def test_set_auto_approve_validates():
    """set_auto_approve 的输入校验：未知档位 ValueError；None = 清除覆盖。"""
    saved = tools._approve_override
    try:
        tools.set_auto_approve("write")
        assert tools._approve_override == "write"
        tools.set_auto_approve(None)
        assert tools._approve_override is None
        try:
            tools.set_auto_approve("everything")
            raise AssertionError("未知档位应被拒绝")
        except ValueError:
            pass
    finally:
        tools._approve_override = saved


def test_get_auto_approve_reflects_state():
    """展示口径：会话覆盖时显示档位名；未覆盖时显示 .env 白名单现状。"""
    saved = tools._approve_override
    saved_whitelist = set(tools.AUTO_APPROVE)
    try:
        tools.AUTO_APPROVE.clear()
        tools._approve_override = None
        assert "未设置" in tools.get_auto_approve()
        tools.AUTO_APPROVE.add("write")
        assert "write" in tools.get_auto_approve()
        tools._approve_override = "all"
        assert tools.get_auto_approve() == "all"
    finally:
        tools._approve_override = saved
        tools.AUTO_APPROVE.clear()
        tools.AUTO_APPROVE.update(saved_whitelist)


def test_dangerous_command_kernel_layer():
    """内核级危险命令层：确认门之前、任何档位都拦——危险命令不该走到
    确认门（confirm 回调被触达即失败）。正/反例都钉：rm -rf / 必拦，
    rm -rf /tmp/build 这类合法清理不误伤（新精确口径的存在意义）。"""
    dangerous = [
        "rm -rf /", "rm -fr ~", "rm -rf /*", "rm -r -f /",
        "mkfs.ext4 /dev/sda1", "dd if=/dev/zero of=/dev/sda",
        "> /dev/sda", "format c:", "rd /s /q c:\\", "diskpart",
    ]
    for cmd in dangerous:
        def _must_not_ask(description, name="", arguments=None, _cmd=cmd):
            raise AssertionError(f"危险命令不该走到确认门: {_cmd}")
        out = tools.execute_tool("bash", {"command": cmd},
                                 confirm=_must_not_ask)
        assert "拦截" in out, (cmd, out)
        assert cmd in out, "拦截文案应带命令原文，方便对账"

    legal = ["rm -rf /tmp/build", "rm -rf ./dist", "rm file.txt",
             "ls /", "dir c:\\", "rm -rf build"]
    for cmd in legal:
        asked = []
        out = tools.execute_tool("bash", {"command": cmd},
                                 confirm=lambda d, name, args: asked.append(d) or True)
        assert "拦截" not in out, (cmd, out)
        assert len(asked) == 1, f"合法命令应走正常确认门: {cmd}"


def test_dangerous_block_survives_approve_all():
    """/approve all 不能关闭危险命令层——这正是 B 案的硬约束：
    免确认豁免的是'每次按 y'，不是'全部安全网'。"""
    saved = tools._approve_override
    try:
        tools.set_auto_approve("all")
        out = tools.execute_tool("bash", {"command": "rm -rf /"},
                                 confirm=lambda d, name, args: True)
        assert "拦截" in out, out
    finally:
        tools._approve_override = saved


def test_guard_extension_uses_shared_list():
    """guard 扩展收编后：block 语义保留，与内核同一份清单（扩展组合
    内核能力是合法形态）；精确口径在扩展层同样成立——/tmp 子路径放行。"""
    extensions._reset()
    try:
        loaded = extensions.load_all({})
        assert "guard" in loaded, loaded
        try:
            extensions.transform("tool_call", {"command": "rm -rf /"}, "bash")
            raise AssertionError("危险命令应被 guard 拦截")
        except extensions.ExtensionBlock as e:
            assert "rm -rf /" in e.reason, e.reason
        out = extensions.transform("tool_call",
                                   {"command": "rm -rf /tmp/build"}, "bash")
        assert out == {"command": "rm -rf /tmp/build"}, "合法清理不该被误伤"
    finally:
        extensions._reset()


def test_approve_command_show_and_warning():
    """/approve 命令：无参显示当前档位；all 档带醒目警告与'仅本会话'
    限定（I9 显式豁免的警示要件）；未知档位不改变状态。"""
    import main as entry

    saved = tools._approve_override
    try:
        tools._approve_override = None
        buf = io.StringIO()
        with redirect_stdout(buf):
            commands_mod.COMMANDS["/approve"][1](None, CFG, [], "")
        assert "当前档位" in buf.getvalue()

        buf = io.StringIO()
        with redirect_stdout(buf):
            commands_mod.COMMANDS["/approve"][1](None, CFG, [], "all")
        printed = buf.getvalue()
        assert tools._approve_override == "all"
        assert "仅本会话" in printed, printed
        assert "拦截" in printed, "all 档警告必须说明危险清单仍在"

        tools._approve_override = None
        buf = io.StringIO()
        with redirect_stdout(buf):
            commands_mod.COMMANDS["/approve"][1](None, CFG, [], "everything")
        assert tools._approve_override is None, "未知档位不得改变状态"
        assert "未知档位" in buf.getvalue()
    finally:
        tools._approve_override = saved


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
