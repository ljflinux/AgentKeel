"""v0.13.1 离线单测——观察反馈补丁包（live 冒烟失败解剖的五项修复）。

对应 v0.13.1 五项：
- 迭代预算：默认 10→20；剩 3 轮注入一次收尾提示（只注入一次、小 cap 不注入）
- read_file 默认窗口 100→400（技能说明书一屏读全，消掉拆轮）
- bash 空 stdout 的观察反馈：exit 0 且零输出时给 Windows 恢复路径提示
- 写前冲突检测：读后被外部改/删的文件拒绝盲写，逼模型重新读取
- 连续拒绝软熔断：连续 3 次被拒文案升级；任何放行执行清零计数

运行：python tests/test_v13_1_offline.py（全部通过打印 ALL PASS）
工作区与记忆库都指到临时目录，不碰仓库真身与真实 data/。
"""
import contextlib
import io
import os
import shutil
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tools
from provider import ProviderConfig
from react import run_react

CFG = ProviderConfig(provider="test", api_key="x", base_url="y",
                     model="fake", context_window=10000)


@contextlib.contextmanager
def _workspace():
    """WORKSPACE_ROOT 指到临时目录（与 test_v13 同款隔离）。"""
    d = tempfile.mkdtemp(prefix="agentkeel_v131_ws_")
    saved = tools.WORKSPACE_ROOT
    tools.WORKSPACE_ROOT = d
    try:
        yield Path(d)
    finally:
        tools.WORKSPACE_ROOT = saved
        shutil.rmtree(d, ignore_errors=True)


def _response_of(message):
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def _final(content: str):
    return _response_of(SimpleNamespace(tool_calls=None, content=content))


def _tool_call(name: str, arguments: str, call_id="call_1"):
    call = SimpleNamespace(id=call_id,
                           function=SimpleNamespace(name=name,
                                                    arguments=arguments))
    return _response_of(SimpleNamespace(tool_calls=[call], content=None))


class _RecordingClient:
    """按剧本顺序响应，记录每次请求的 kwargs（断言"模型看到了什么"）。"""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def _create(self, **kwargs):
        # 关键：react 对 messages 原地 append——必须拷贝列表本身做快照，
        # 否则每次"记录"的都是同一个不断增长的最终状态（测预算提示时
        # 第 1 次请求也会"看到"第 18 轮注入的内容）
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.script.pop(0)

    @property
    def chat(self):
        return SimpleNamespace(completions=SimpleNamespace(create=self._create))


def _message_texts(messages):
    """messages 里既有 dict（system/user/tool）也有 assistant 的
    SimpleNamespace（react 原样 append）——统一取出 (role, content)。"""
    for m in messages:
        if isinstance(m, dict):
            yield m.get("role"), str(m.get("content", ""))
        else:
            yield getattr(m, "role", None), str(getattr(m, "content", "") or "")


def _has_nudge(messages) -> bool:
    return any(content and "预算提示" in content
               for _, content in _message_texts(messages))


# ── ① read_file 默认窗口 400 ───────────────────────────────────────────

def test_read_default_400_one_call_for_skill_doc():
    """默认窗口 400：150 行的技能说明书一轮读全，不再出现"还有 N 行未读取"
    （live 冒烟：shelf.md 150 行被 100 行上限拆成两轮，纯浪费）。"""
    with _workspace() as ws:
        doc = ws / "shelf.md"
        doc.write_text("".join(f"第{i}行\n" for i in range(1, 151)),
                       encoding="utf-8")
        r = tools.execute_tool("read_file", {"path": "shelf.md"})
        assert "第 1-150 行 / 共 150 行" in r, r[:120]
        assert "未读取" not in r


def test_read_default_400_caps_at_500_and_splits():
    """默认 400 不推翻上限语义：超 400 行仍提示续读；显式 max_lines 仍以
    500 封顶（防误读大文件的原始设计不变）。"""
    with _workspace() as ws:
        big = ws / "big.txt"
        big.write_text("".join(f"L{i}\n" for i in range(1, 601)),
                       encoding="utf-8")
        r = tools.execute_tool("read_file", {"path": "big.txt"})
        assert "第 1-400 行 / 共 600 行" in r
        assert "还有 200 行未读取" in r
        r2 = tools.execute_tool("read_file",
                                {"path": "big.txt", "max_lines": 5000})
        assert "第 1-500 行 / 共 600 行" in r2


# ── ② bash 空 stdout 的观察反馈 ─────────────────────────────────────────

def test_bash_silent_success_gets_windows_hint():
    """exit 0 且零输出：追加 Windows 恢复路径提示（live 冒烟 iter9 的
    静默失败——模型只看到 exit 0 + 空，无从判断多行 python -c 被 cmd
    吞了）。有输出/非零退出的原路径文案不变。"""
    r = tools.execute_tool("bash", {"command": 'python -c ""'},
                           confirm=lambda d, name, args: True)
    assert "exit_code=0" in r
    assert "命令成功但没有任何输出" in r, r
    assert "write_file 写脚本文件" in r

    r2 = tools.execute_tool("bash", {"command": "echo hi"},
                            confirm=lambda d, name, args: True)
    assert "提示：命令成功但没有任何输出" not in r2
    assert "hi" in r2

    r3 = tools.execute_tool("bash", {"command": "exit 3"},
                            confirm=lambda d, name, args: True)
    assert "命令非零退出" in r3
    assert "提示：命令成功但没有任何输出" not in r3


# ── ③ 写前冲突检测 ─────────────────────────────────────────────────────

def test_staleness_refuse_then_reread_ok():
    """读后被外部修改 → 拒绝盲写并给恢复路径；重新读取 → 放行；写入成功
    后快照刷新，紧接着的二连写不误报（对照 Claude Code 源码同款机制）。"""
    with _workspace() as ws:
        f = ws / "note.txt"
        f.write_text("A" * 10, encoding="utf-8")
        r0 = tools.execute_tool("read_file", {"path": "note.txt"})
        assert "第 1-" in r0, "前置：先通过工具读取建立快照"
        # 外部修改（长度不同，保证 mtime 即使撞上粒度 size 也必不同）
        f.write_text("B" * 20, encoding="utf-8")
        r = tools.execute_tool("write_file",
                               {"path": "note.txt", "content": "C"},
                               confirm=lambda d, name, args: True)
        assert "已被外部修改或删除" in r, r
        assert "重新 read_file" in r, "拒绝文案必须给恢复路径"
        assert f.read_text(encoding="utf-8") == "B" * 20, "盲写必须被挡住"
        # 模型按提示重新读取 → 快照刷新 → 写入放行
        tools.execute_tool("read_file", {"path": "note.txt"})
        r2 = tools.execute_tool("write_file",
                                {"path": "note.txt", "content": "D"},
                                confirm=lambda d, name, args: True)
        assert "已写入" in r2, r2
        assert f.read_text(encoding="utf-8") == "D"
        # 写后快照已刷新：紧接着再写同一文件不该误报
        r3 = tools.execute_tool("write_file",
                                {"path": "note.txt", "content": "E"},
                                confirm=lambda d, name, args: True)
        assert "已写入" in r3, r3


def test_staleness_new_file_and_deleted_file():
    """没读过的全新文件直接写（不设门槛）；读过但被外部删除的文件同样
    拒绝盲写（安全侧失配）。"""
    with _workspace() as ws:
        r = tools.execute_tool("write_file",
                               {"path": "new.txt", "content": "x"},
                               confirm=lambda d, name, args: True)
        assert "已写入" in r, "从没读过的文件不得拦"
        f = ws / "gone.txt"
        f.write_text("data", encoding="utf-8")
        tools.execute_tool("read_file", {"path": "gone.txt"})
        f.unlink()
        r2 = tools.execute_tool("write_file",
                                {"path": "gone.txt", "content": "y"},
                                confirm=lambda d, name, args: True)
        assert "已被外部修改或删除" in r2, r2


# ── ④ 连续拒绝软熔断 ───────────────────────────────────────────────────

def test_denial_breaker_escalates_at_three():
    """连续 3 次被拒：前两次原文案，第 3 次起带熔断提示（停止重试、向
    用户求助）。"""
    deny = lambda d, name="", arguments=None: False   # noqa: E731
    with _workspace() as ws:
        args = {"path": "a.txt", "content": "x"}
        r1 = tools.execute_tool("write_file", args, confirm=deny)
        r2 = tools.execute_tool("write_file", args, confirm=deny)
        assert "用户拒绝了本次 write_file 操作" in r1
        assert "熔断提示" not in r1 and "熔断提示" not in r2
        r3 = tools.execute_tool("write_file", args, confirm=deny)
        assert "熔断提示" in r3 and "已连续 3 次" in r3, r3
        r4 = tools.execute_tool("write_file", args, confirm=deny)
        assert "已连续 4 次" in r4


def test_denial_breaker_resets_on_success():
    """任何一次放行的执行清零计数——中间穿插的正常操作说明模型已换方案。"""
    with _workspace() as ws:
        deny = lambda d, name="", arguments=None: False   # noqa: E731
        args = {"path": "a.txt", "content": "x"}
        for _ in range(3):
            tools.execute_tool("write_file", args, confirm=deny)
        tools.execute_tool("write_file", {"path": "b.txt", "content": "y"},
                           confirm=lambda d, name, args: True)   # 放行一次
        assert tools._CONSECUTIVE_DENIALS == 0
        r = tools.execute_tool("write_file", args, confirm=deny)
        assert "熔断提示" not in r, "清零后单次拒绝不该带熔断提示"


def test_dangerous_kernel_block_counts_toward_breaker():
    """危险命令内核拦截也计入熔断（它连确认门都不走——死循环里模型
    反复撞内核层同样该被提醒）。"""
    with _workspace() as ws:
        asked = []
        bad = {"command": "rm -rf /"}
        for _ in range(2):
            r = tools.execute_tool("bash", bad, confirm=lambda d, name, args: asked.append(d) or False)
            assert "[安全拦截]" in r and "熔断提示" not in r
        r3 = tools.execute_tool("bash", bad, confirm=lambda d, name, args: asked.append(d) or False)
        assert "熔断提示" in r3 and "已连续 3 次" in r3, r3
        assert asked == [], "内核拦截不得触达确认门"


# ── ⑤ 迭代预算：cap 20 + 剩 3 轮收尾提示 ────────────────────────────────

def test_budget_nudge_injected_once_at_remaining_three():
    """cap=20：第 18 轮（剩 3 轮）注入一次收尾提示——第 18 次请求开始
    看得到，之前的请求看不到；stdout 只打一行 [budget]。"""
    with _workspace() as ws:
        script = [_tool_call("list_dir", '{"path": "."}', f"c{i}")
                  for i in range(17)] + [_final("最终回答")]
        client = _RecordingClient(script)
        buf = io.StringIO()
        with redirect_stdout(buf):
            answer = run_react("慢慢调研", client, CFG, max_iterations=20)
        assert answer == "最终回答"
        assert len(client.calls) == 18
        for i, call in enumerate(client.calls):
            if i < 17:
                assert not _has_nudge(call["messages"]), \
                    f"第 {i+1} 次请求不该看到预算提示"
            else:
                assert _has_nudge(call["messages"]), \
                    "第 18 次请求（剩 3 轮）必须看到预算提示"
        assert buf.getvalue().count("[budget]") == 1, "只注入一次、只打一行"
        # v0.17 patch（stocks 冒烟实测）：抽象的"不要开启大动作"压不住
        # 12k-token 的脚本写作——收尾提示必须点名具体禁止动词
        nudge = next(c for _, c in _message_texts(client.calls[-1]["messages"])
                     if c and "预算提示" in c)
        assert "写文件" in nudge and "脚本" in nudge, nudge
        assert "文字" in nudge, nudge


def test_budget_nudge_skipped_for_small_caps():
    """小 cap（单测惯用的 3/5 轮）不注入——既有用例的 messages 形状
    不被改写（守卫条件 max_iterations > 5）。"""
    with _workspace() as ws:
        script = ([_tool_call("list_dir", '{"path": "."}', f"c{i}")
                   for i in range(2)] + [_final("done")])
        client = _RecordingClient(script)
        buf = io.StringIO()
        with redirect_stdout(buf):
            run_react("hi", client, CFG, max_iterations=3)
        for call in client.calls:
            assert not _has_nudge(call["messages"])
        assert "[budget]" not in buf.getvalue()


# ── 入口默认值对齐 ─────────────────────────────────────────────────────

def test_default_cap_alignment():
    """入口与 SubAgent 的默认上限与 react 的提示阈值同源对齐（防再改
    一处漏一处）。查源码静态默认值而非活对象——subagent._max_iterations
    是运行时状态，先跑的用例会改写它。"""
    import re as _re

    import commands as _commands
    import react as _react
    import subagent
    # v0.15.1：解析收拢到 commands.effective_max_iterations，pin 跟着事实搬家
    csrc = Path(_commands.__file__).read_text(encoding="utf-8")
    assert 'MAX_ITERATIONS", "20"' in csrc
    ssrc = Path(subagent.__file__).read_text(encoding="utf-8")
    assert "_max_iterations = 20" in ssrc
    # react 收尾提示阈值 3 与注入守卫 >5 存在（防手滑删掉守卫）
    rtxt = Path(_react.__file__).read_text(encoding="utf-8")
    assert "max_iterations > 5" in rtxt
    assert _re.search(r"max_iterations - iteration \+ 1 <= 3", rtxt)


if __name__ == "__main__":
    def _reset_session_state():
        """独立跑与 pytest 的 conftest 同款隔离：每条用例前后清零
        （字母序里内核拦截用例先跑，计数残留会让熔断用例首断言翻车）。"""
        tools._CONSECUTIVE_DENIALS = 0
        tools._READ_SNAPSHOT.clear()

    fns = [v for k, v in sorted(globals().items())
           if k.startswith("test_") and callable(v)]
    for fn in fns:
        _reset_session_state()
        try:
            fn()
        finally:
            _reset_session_state()
        print(f"  PASS {fn.__name__}")
    print(f"ALL PASS ({len(fns)} tests)")
