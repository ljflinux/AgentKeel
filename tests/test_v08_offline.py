"""v0.8 离线单测——不依赖真实 LLM，验证预算 L3 运行中上下文压缩。

对应素材库 5.2 的 L3（阈值触发中段摘要化）与 SPEC v0.8 机制：
- 共享摘要器：提示词/输入上限/混合消息形状（dict + SDK 对象）
- maybe_compact：触发与不触发两路、tail 切分点永不拆散 tool 配对（I15）、
  失败与空摘要降级（F19）、无可压缩中段时原样返回
- 阈值：env 覆盖、非法值回退、夹取 [0.1, 1.0]
- 压缩只在内存生效：DB 存档不被污染（I14 运行时版）
- run_react 集成：单轮循环内压缩真的发生且模型看到 [历史摘要]

运行：python tests/test_v08_offline.py（全部通过打印 ALL PASS）
记忆库走 AGENT_MEMORY_DB 指到的临时目录，不碰真实 data/。
"""
import os
import sys
import tempfile
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import commands as commands_mod
import compaction
import memory
import react as react_mod
from provider import (LLMUnavailableError, ProviderConfig, chat_completion,
                      fit_context)

# 小窗口配置：budget = 200 - min(4096, 200//4) = 150，
# 阈值 0.9 → est 超过 135 就触发（用中文长文本精确卡这个界）
CFG_SMALL = ProviderConfig(provider="test", api_key="x", base_url="y",
                           model="fake", context_window=200)
CFG_BIG = ProviderConfig(provider="test", api_key="x", base_url="y",
                         model="fake", context_window=10000)


def _fresh_db():
    d = tempfile.mkdtemp(prefix="agentkeel_v08_")
    os.environ["AGENT_MEMORY_DB"] = os.path.join(d, "mem.db")
    memory.init_db()


def _response_of(message):
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def _final(content: str):
    return _response_of(SimpleNamespace(tool_calls=None, content=content))


class _RecordingClient:
    """按剧本顺序响应，并记录每次调用的 kwargs——
    断言"模型实际看到了什么"必须用它，而不是只看返回值。
    messages 记录调用时刻的快照（浅拷贝列表）：react 循环事后还会往
    同一个列表 append assistant 响应对象，记引用会看到"发出后"的状态。"""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def _create(self, **kwargs):
        kwargs["messages"] = list(kwargs.get("messages") or [])
        self.calls.append(kwargs)
        return self.script.pop(0)

    @property
    def chat(self):
        return SimpleNamespace(completions=SimpleNamespace(create=self._create))


def _assistant_with_tools(call_id, name):
    """模拟 SDK 形状的 assistant 工具调用消息（react 回填的是对象不是 dict）。"""
    tc = SimpleNamespace(id=call_id, function=SimpleNamespace(
        name=name, arguments="{}"))
    return SimpleNamespace(role="assistant", content=None, tool_calls=[tc])


def _pairing_ok(messages) -> bool:
    """I1 配对完整性检查：tool 结果必须能在前方 assistant.tool_calls
    里找到凭证；assistant 的调用必须被应答。切断任意一对即 False。
    兼容 dict 与对象两种形状。"""
    answered, pending = set(), set()
    for m in messages:
        role = m.get("role") if isinstance(m, dict) else m.role
        if role == "assistant":
            tcs = (m.get("tool_calls") if isinstance(m, dict) else m.tool_calls) or []
            for tc in tcs:
                tid = tc.get("id") if isinstance(tc, dict) else tc.id
                if tid not in answered:
                    pending.add(tid)
        elif role == "tool":
            tid = m.get("tool_call_id")
            if tid not in pending:
                return False   # 孤儿结果：配对的调用已被裁掉
            pending.discard(tid)
    return not pending   # 存在没人应答的调用同样不合格


# ── 共享摘要器 summarize_messages ─────────────────────────────────────────

def test_summarize_basic_prompt_and_source():
    """摘要调用形状：system 用共享压缩提示词；source 带角色标注；
    temperature 0.2（归档与压缩同参数——一份实现两处受益）；
    max_tokens 硬上限（v0.10 patch：推理模型的思考 token 计入
    completion，"200 字以内"的软约束压不住，输出必须封顶）。"""
    client = _RecordingClient([_final("这是摘要")])
    msgs = [{"role": "user", "content": "帮我查服务器"},
            {"role": "assistant", "content": "是 Ubuntu 24.04"}]
    out = compaction.summarize_messages(client, CFG_BIG, msgs)
    assert out == "这是摘要", out
    assert len(client.calls) == 1
    sent = client.calls[0]["messages"]
    assert "压缩" in sent[0]["content"], sent[0]
    assert "用户: 帮我查服务器" in sent[1]["content"], sent[1]
    assert "助手: 是 Ubuntu 24.04" in sent[1]["content"], sent[1]
    assert client.calls[0]["temperature"] == 0.2
    assert client.calls[0]["max_tokens"] == compaction.SUMMARY_MAX_TOKENS


def test_summarize_mixed_message_shapes():
    """混合形状：SDK 对象的 assistant(tool_calls) 记成"调用工具 X"，
    dict 的 tool 结果记成"工具: ..."——中段历史正是这种混合体。"""
    client = _RecordingClient([_final("摘要")])
    msgs = [{"role": "user", "content": "看下配置"},
            _assistant_with_tools("c1", "read_file"),
            {"role": "tool", "tool_call_id": "c1", "content": "文件内容"},
            {"role": "assistant", "content": "配置是 A"}]
    compaction.summarize_messages(client, CFG_BIG, msgs)
    source = client.calls[0]["messages"][1]["content"]
    assert "（调用工具 read_file）" in source, source
    assert "工具: 文件内容" in source, source
    assert "配置是 A" in source, source


def test_summarize_empty_input_no_llm():
    """空输入直接返回空串，不浪费一次 LLM 调用。"""
    client = _RecordingClient([])
    assert compaction.summarize_messages(client, CFG_BIG, []) == ""
    assert client.calls == []


def test_summarize_source_limit_tail_keep():
    """摘要器自保护：超长输入截到 SUMMARIZER_SOURCE_LIMIT 且保尾弃头
    ——最新的内容最该进摘要，保头会系统性裁掉它。"""
    client = _RecordingClient([_final("摘要")])
    msgs = [{"role": "user", "content": "开头的话" + "旧" * 4000}]
    msgs += [{"role": "user", "content": "中间填充" + "中" * 4000}
             for _ in range(2)]
    msgs.append({"role": "user", "content": "这是最新消息"})
    compaction.summarize_messages(client, CFG_BIG, msgs)
    source = client.calls[0]["messages"][1]["content"]
    assert len(source) <= compaction.SUMMARIZER_SOURCE_LIMIT, len(source)
    assert source.endswith("这是最新消息"), source[-50:]
    assert "开头的话" not in source, "最旧内容应被裁掉"


# ── maybe_compact：触发、切分、降级 ───────────────────────────────────────

def _long_history(n_pairs=3, chars=50):
    """构造能撑过小窗口阈值的历史：每条 50 个中文字 ≈ 59 token。"""
    msgs = []
    for i in range(n_pairs):
        msgs.append({"role": "user", "content": f"问题{i}：" + "问" * chars})
        msgs.append({"role": "assistant", "content": f"回答{i}：" + "答" * chars})
    return msgs


def test_maybe_compact_not_triggered_no_llm():
    """未超阈值：原样返回（同一对象）、一次 LLM 都不调——压缩是
    条件行为，不是每轮税。"""
    msgs = [{"role": "system", "content": "sys"},
            {"role": "user", "content": "你好"},
            {"role": "assistant", "content": "你好！"}]
    client = _RecordingClient([])
    out = compaction.maybe_compact(client, CFG_SMALL, msgs)
    assert out is msgs, "未触发必须原样返回同一对象"
    assert client.calls == []


def test_maybe_compact_triggered_shape():
    """触发：system 保留 + 中段换成摘要占位 + tail 原样（对象身份不破坏）。"""
    msgs = [{"role": "system", "content": "sys"}] + _long_history() + [
        {"role": "user", "content": "新问题" + "新" * 40}]
    # 8 条消息：0 sys, 1-6 历史, 7 新问题；keep_tail=2 → 切分点 j=6（a3，
    # 非 tool 合法）→ middle=[1:6], tail=[6,7]
    client = _RecordingClient([_final("压缩后的摘要")])
    out = compaction.maybe_compact(client, CFG_SMALL, msgs, keep_tail=2)
    assert len(client.calls) == 1, "应恰好调用一次摘要 LLM"
    assert len(out) == 4, out
    assert out[0] is msgs[0], "system 必须原样保留（I2）"
    assert out[1]["role"] == "user"
    assert out[1]["content"].startswith("[历史摘要]"), out[1]
    assert "压缩后的摘要" in out[1]["content"]
    assert out[2] is msgs[6] and out[3] is msgs[7], "tail 必须原样保留"


def test_maybe_compact_cut_never_orphans_tools():
    """I15：切分点落在 tool 消息上时自动回退到它的 assistant——
    无论 keep_tail 怎么取，结果序列的 tool 配对永远完整。"""
    base = [{"role": "system", "content": "sys"},
            {"role": "user", "content": "问" * 50},
            _assistant_with_tools("c1", "bash"),
            {"role": "tool", "tool_call_id": "c1", "content": "结果" * 25},
            {"role": "user", "content": "继" * 50}]
    for keep_tail in (1, 2, 3, 4):
        client = _RecordingClient([_final("摘要")])
        out = compaction.maybe_compact(client, CFG_SMALL, base,
                                       keep_tail=keep_tail)
        # 唯一的不变量是配对完整：整个工具往返落进中段被压缩掉是
        # 合法结果（与其 assistant 同生共死），"结果里必须有 tool 消息"
        # 反而是错误断言
        assert _pairing_ok(out), f"keep_tail={keep_tail} 出现孤儿 tool 消息"


def test_maybe_compact_failure_and_empty_summary_degrade():
    """F19：摘要 LLM 断连 / 返回空摘要——都降级为原样返回，
    绝不让压缩失败升级成整轮失败（滑窗永远是兜底）。"""
    msgs = [{"role": "system", "content": "sys"}] + _long_history()
    orig_len = len(msgs)

    class _Boom:
        chat = SimpleNamespace(completions=SimpleNamespace(
            create=lambda **k: (_ for _ in ()).throw(
                LLMUnavailableError("网络断了"))))

    out = compaction.maybe_compact(_Boom(), CFG_SMALL, msgs, keep_tail=2)
    assert out is msgs and len(out) == orig_len

    client = _RecordingClient([_final("   ")])   # 空白摘要 = 没有摘要
    out = compaction.maybe_compact(client, CFG_SMALL, msgs, keep_tail=2)
    assert out is msgs, "空摘要必须按失败处理，不能拿占位符替换全部历史"


def test_maybe_compact_no_middle_returns_unchanged():
    """用量集中在单条巨型消息上（无中段可压）：原样返回、不调 LLM
    ——该场景归 fit_context 管（滑窗或 fail-fast I3），压缩不越权。"""
    msgs = [{"role": "system", "content": "sys"},
            {"role": "user", "content": "巨" * 400}]
    client = _RecordingClient([])
    out = compaction.maybe_compact(client, CFG_SMALL, msgs, keep_tail=2)
    assert out is msgs
    assert client.calls == []


def test_maybe_compact_never_resummarize_summary():
    """压缩后仍超阈值的病态场景（tail 巨大）：下一轮中段只剩摘要占位
    本身时不得再摘要一遍——"摘要的摘要"是复合失真，交给滑窗。
    （占位与正常消息混合时允许滚动增量摘要，见 summarize 的此前摘要
    角色标注。）"""
    msgs = [{"role": "system", "content": "sys"},
            {"role": "user",
             "content": "[历史摘要] 更早的对话已被压缩成以下摘要：\n旧摘要"},
            {"role": "user", "content": "巨" * 400},
            {"role": "assistant", "content": "答" * 400}]
    client = _RecordingClient([])
    out = compaction.maybe_compact(client, CFG_SMALL, msgs, keep_tail=2)
    assert out is msgs
    assert client.calls == []


# ── 阈值配置 ──────────────────────────────────────────────────────────────

def test_threshold_env_parse_and_clamp():
    """env 覆盖与容错：非法值回退默认并警告；越界值夹进 [0.1, 1.0]；
    NaN 不得穿透夹取（与任何数比较都是 False，会让每次调用都触发）。"""
    cases = [(None, compaction.COMPACTION_THRESHOLD),
             ("0.5", 0.5), ("5", 1.0), ("0.01", 0.1), ("abc", 0.9),
             ("nan", 0.9)]
    for raw, expected in cases:
        if raw is None:
            os.environ.pop("COMPACTION_THRESHOLD", None)
        else:
            os.environ["COMPACTION_THRESHOLD"] = raw
        try:
            assert compaction.threshold() == expected, (raw, expected)
        finally:
            os.environ.pop("COMPACTION_THRESHOLD", None)


def test_threshold_env_drives_trigger():
    """阈值真的参与触发判断：est 介于 0.5 与 0.9 预算之间的历史，
    默认不压缩、env 调低后压缩——不是摆设参数。"""
    msgs = [{"role": "user", "content": "问" * 30},     # 39 token/条
            {"role": "assistant", "content": "答" * 30},
            {"role": "user", "content": "续" * 30}]     # 合计 117
    # budget=150：0.9×150=135 ≥ 117 不触发
    os.environ.pop("COMPACTION_THRESHOLD", None)
    client = _RecordingClient([])
    assert compaction.maybe_compact(client, CFG_SMALL, msgs,
                                    keep_tail=1) is msgs
    assert client.calls == []
    # 0.5×150=75 < 117 触发
    os.environ["COMPACTION_THRESHOLD"] = "0.5"
    try:
        client = _RecordingClient([_final("摘要")])
        out = compaction.maybe_compact(client, CFG_SMALL, msgs, keep_tail=1)
        assert len(client.calls) == 1
        assert out[0]["content"].startswith("[历史摘要]")
    finally:
        os.environ.pop("COMPACTION_THRESHOLD", None)


def test_summarize_labels_previous_summary():
    """滚动压缩：上一轮的 [历史摘要] 占位混进中段时，在摘要源里必须
    标为"此前摘要"而不是"用户"——系统注入的背景不是用户发言。"""
    client = _RecordingClient([_final("新摘要")])
    msgs = [{"role": "user",
             "content": "[历史摘要] 更早的对话已被压缩成以下摘要：\n旧摘要"},
            {"role": "user", "content": "新问题"}]
    compaction.summarize_messages(client, CFG_BIG, msgs)
    source = client.calls[0]["messages"][1]["content"]
    assert "此前摘要: [历史摘要]" in source, source
    assert "用户: [历史摘要]" not in source, source
    assert "用户: 新问题" in source, source


# ── 压缩不落库（I14 运行时版）与 react 集成 ──────────────────────────────

def test_history_compaction_not_persisted():
    """I14：压缩只改内存投影——DB 里的 QA 骨架一条不少，
    下次 resume 从全量重新开始（宁可再花摘要钱，不污染事实源）。"""
    _fresh_db()
    sid = "sessC"
    for i in range(10):
        memory.log_message(sid, "lead", "user", f"问题{i}：" + "问" * 100)
        memory.log_message(sid, "lead", "assistant", f"回答{i}：" + "答" * 100)
    history = memory.load_messages(sid)
    client = _RecordingClient([_final("历史摘要内容")])
    out = compaction.maybe_compact(client, CFG_SMALL, history, keep_tail=2)
    assert out[0]["content"].startswith("[历史摘要]"), out[0]
    assert len(out) < len(history)
    # 存档纹丝不动
    assert memory.session_message_count(sid) == 20
    assert len(memory.load_messages(sid)) == 20


def test_run_react_compacts_mid_turn():
    """集成：真实 system prompt（环境块/花名册 ~千级 token）加长历史
    撑过阈值，run_react 真的触发压缩——第一次 LLM 调用是摘要器，
    第二次模型看到 [历史摘要] 占位并给出最终回答。窗口取 4000：装得
    下 system prompt（否则 fit_context 按 I3 fail-fast，那是另一条
    已测路径），又小到让 16 条长历史稳定越线。SubAgent 与 Lead 共用
    run_react，此路径两者同享。"""
    _fresh_db()
    cfg = ProviderConfig(provider="test", api_key="x", base_url="y",
                         model="fake", context_window=4000)
    history = _long_history(n_pairs=8, chars=200)   # 16 条长消息
    client = _RecordingClient([_final("压缩好的摘要"), _final("最终回答")])
    answer = react_mod.run_react("新问题" + "新" * 40, client, cfg,
                                 max_iterations=3, history=history)
    assert answer == "最终回答", answer
    assert len(client.calls) == 2, "第一次摘要 + 第二次正式调用"
    live = client.calls[1]["messages"]
    assert any(isinstance(m, dict) and str(m.get("content", "")).startswith(
        "[历史摘要]") for m in live), "正式调用必须带上压缩占位"
    assert _pairing_ok(live)


def test_compact_history_parity_no_resummarize():
    """main 侧检查点（compact_history）与 react 内核的触发口径必须一致
    ——独立复审 Important-1 的回归钉。历史落在旧口径差区间（est(history)
    不超阈值、est(system+history) 超阈值）时：main 必须压掉（旧实现只看
    est(history)，第一条断言即失败）；压完之后 react 视角不再触发第二次
    摘要（旧缺陷=同一段历史每轮重新摘要一遍）。"""
    import main as entry
    import runtime
    from provider import context_budget, estimate_messages_tokens

    _fresh_db()
    # 本测试依赖 system prompt 的实际形状（est_sys 边界），必须重采快照
    # ——_fresh_db 只换库不重置 runtime 会话级缓存，全套运行时会拿到
    # 前序测试缓存的旧快照（顺序依赖潜伏缺陷，v0.17 patch 环境块加行顶出）
    runtime.reset_prompt_cache()
    cfg = ProviderConfig(provider="test", api_key="x", base_url="y",
                         model="fake", context_window=3000)
    t_budget = context_budget(cfg) * 0.9     # 2025

    sys_prompt = runtime.build_system_prompt()
    est_sys = estimate_messages_tokens(
        [{"role": "system", "content": sys_prompt}])
    assert est_sys < t_budget - 500, "前提：system prompt 不足以独自撑爆预算"

    # 落在口径差区间的历史：est(hist) ≈ t_budget − est_sys + 100
    #（按实测 est_sys 动态构造——硬编码填充字数会随 system prompt 实际
    # 尺寸漂到区间外）。目标性质：est(hist) ≤ t_budget（旧 main 不触发），
    # est(sys)+est(hist) > t_budget（react 每轮都会触发）
    pad = (int(t_budget) - est_sys + 100) // 10 - 14   # 每条 ≈ pad+14 token
    assert pad >= 10, pad
    history = []
    for i in range(5):
        history.append({"role": "user",
                        "content": f"问题{i}：" + "问" * pad})
        history.append({"role": "assistant",
                        "content": f"回答{i}：" + "答" * pad})
    est_hist = estimate_messages_tokens(history)
    assert est_hist <= t_budget, (est_hist, t_budget)   # 旧口径不触发
    assert est_sys + est_hist > t_budget                # 新口径触发

    client = _RecordingClient([_final("探针摘要")])
    out = entry.compact_history(client, cfg, history)
    assert len(client.calls) == 1, "探针口径下 main 必须压掉口径差区间"
    assert out[0]["content"].startswith("[历史摘要]"), out[0]
    assert len(out) < len(history)

    # react 视角（system + 压缩后 history + 本轮输入）：不得二次摘要
    live = ([{"role": "system", "content": sys_prompt}] + out
            + [{"role": "user", "content": "新问题"}])
    client2 = _RecordingClient([])
    again = compaction.maybe_compact(client2, cfg, live)
    assert client2.calls == [], "main 压过之后 react 不得再摘要一遍"
    assert again is live


# ── 观测性补丁：L2 滑窗不再静默 + 真实 usage 对账 ────────────────────────

def test_fit_context_slide_prints_and_silent_when_not_triggered():
    """L2 滑窗触发必须留痕（[slide] 行带裁剪条数与前后 est）——此前
    裁剪完全静默，历史被扔用户毫无感知；未触发时保持安静（条件行为，
    不是每轮税）。"""
    import io
    from contextlib import redirect_stdout

    msgs = [{"role": "user", "content": f"问{i}：" + "问" * 30}
            for i in range(5)]                       # 5×41=205 > budget 150
    buf = io.StringIO()
    with redirect_stdout(buf):
        out = fit_context(CFG_SMALL, msgs)
    printed = buf.getvalue()
    assert "[slide]" in printed, printed
    assert "2 条" in printed, printed                # 裁掉最早的 2 条
    assert len(out) == 4, out                        # 裁剪占位 + 保留 3 条
    assert out[0]["content"].startswith("[系统提示"), out[0]

    small = msgs[:3]                                 # 123 ≤ 150，不触发
    buf = io.StringIO()
    with redirect_stdout(buf):
        assert fit_context(CFG_SMALL, small) is small
    assert buf.getvalue() == "", "未触发不得打印"


def test_chat_completion_prints_real_usage_and_tolerates_absence():
    """usage 是 API 事后返回的真实 token 数——打印出来与本地估算对账；
    端点不返回 usage 字段时不得崩，只报耗时（部分流式/本地部署没有）。"""
    import io
    from contextlib import redirect_stdout

    rich = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(
            tool_calls=None, content="好"))],
        usage=SimpleNamespace(prompt_tokens=1234, completion_tokens=56))
    buf = io.StringIO()
    with redirect_stdout(buf):
        chat_completion(_RecordingClient([rich]), CFG_BIG,
                        [{"role": "user", "content": "hi"}])
    assert "prompt=1234" in buf.getvalue(), buf.getvalue()
    assert "completion=56" in buf.getvalue(), buf.getvalue()

    buf = io.StringIO()
    with redirect_stdout(buf):
        chat_completion(_RecordingClient([_final("好")]), CFG_BIG,
                        [{"role": "user", "content": "hi"}])
    assert "prompt=" not in buf.getvalue(), buf.getvalue()
    assert "完成" in buf.getvalue(), buf.getvalue()


# ── /context 报表：纯投影的分类归并 ──────────────────────────────────────

def test_context_report_categorization():
    """六类目按 role+内容前缀推导、各就各位；空类目隐藏；报表头部的
    est 必须等于逐条估算之和（报表是投影，不是第二套口径）。"""
    from provider import context_report, estimate_messages_tokens

    msgs = [
        {"role": "system", "content": "系统提示词"},
        {"role": "user",
         "content": "[历史摘要] 更早的对话已被压缩成以下摘要：\n旧摘要内容"},
        {"role": "user", "content": "早前的问题"},
        {"role": "assistant", "content": "早前的回答"},
        _assistant_with_tools("c1", "bash"),
        {"role": "tool", "tool_call_id": "c1", "content": "工具输出内容"},
        {"role": "user", "content": "本轮的新问题"},
    ]
    report = context_report(msgs, CFG_BIG)
    for expected in ("system prompt", "压缩占位", "历史问答",
                     "工具往返", "本轮输入"):
        assert expected in report, (expected, report)
    assert "滑窗占位" not in report, "没出现的类目不占行"
    assert f"est {estimate_messages_tokens(msgs)} tok" in report, report
    assert "窗口 10000" in report, report


def test_context_report_budget_is_the_denominator():
    """百分比与进度条以 budget 为分母——与压缩/滑窗的触发判断同一把
    尺子，报表里的 100% 就是触发线；滑窗占位同样被识别归类。"""
    from provider import context_budget, context_report

    msgs = [
        {"role": "system", "content": "系统"},
        {"role": "user",
         "content": "[系统提示：因上下文预算限制，较早的 5 条消息已被裁剪]"},
        {"role": "user", "content": "hi"},
    ]
    report = context_report(msgs, CFG_SMALL)
    assert "滑窗占位" in report, report
    assert f"budget {context_budget(CFG_SMALL)} tok" in report, report


def test_context_probe_matches_trigger_view():
    """/context 的探针必须带 system——与 compact_history 触发口径同
    视角。不带 system 的报表数字会比触发线低一个 system 宽度（千级
    token），报表看着宽裕、下一轮却触发压缩（Important-1 口径差的
    报表版）。"""
    import main as entry

    probe = commands_mod.context_probe([{"role": "user", "content": "hi"}])
    assert probe[0]["role"] == "system", probe[0]
    assert len(probe) == 2, probe
    # 空历史时探针也不是空的：system prompt 本身就是用量的大头
    assert len(commands_mod.context_probe([])) == 1


def test_slash_command_registry_and_help():
    """命令注册表制：/help 的列表就是注册表（加命令自动进列表，不需
    要记得改第二处）；/q 处理器返回 quit 信号（/quit /exit 别名的
    归一化在 parse_slash，不属注册表）；/context 经注册表调用同样出
    报表——处理器签名统一 (client, cfg, history, arg="")。"""
    import io
    from contextlib import redirect_stdout
    import main as entry

    # v0.16 加 /route（此前 v0.15.1 加 /banner、v0.15 加 /mcp、v0.13.2 加 /sessions /rename）——注册表契约变更是显式
    # 事件，这里必须随版本改（本测试的存在意义就是逼你看见这次变更）
    assert set(commands_mod.COMMANDS) == {"/help", "/archive", "/context", "/status",
                                   "/banner", "/approve", "/quiet", "/model",
                                   "/skill", "/skills", "/sessions", "/rename",
                                   "/mcp", "/route", "/q"}, commands_mod.COMMANDS
    assert commands_mod.COMMANDS["/q"][1](None, CFG_BIG, []) == "quit"

    buf = io.StringIO()
    with redirect_stdout(buf):
        commands_mod.COMMANDS["/help"][1](None, CFG_BIG, [])
    printed = buf.getvalue()
    for name in commands_mod.COMMANDS:
        assert name in printed, (name, printed)
    assert "上下文" in printed, printed          # 说明列不是空的

    buf = io.StringIO()
    with redirect_stdout(buf):
        commands_mod.COMMANDS["/context"][1](None, CFG_BIG,
                                      [{"role": "user", "content": "hi"}])
    assert "[context]" in buf.getvalue(), buf.getvalue()


# ── 输入侧 pre-flight：注定超窗的大粘贴提前拒绝 ─────────────────────────

def test_input_overflow_boundary_reject_and_pass():
    """pre-flight 的"注定失败"条件 = est(system)+est(input) > budget：
    恰好贴线放行（None）、再多一个字即拒（文案带 est/budget 数字）。
    测试用大窗口卡精确边界——小窗口下真实 system prompt 本身就超预算，
    任何输入都会被拒（那是窗口配置错误，不是 pre-flight 的靶子）。"""
    import main as entry
    import runtime
    from provider import context_budget, estimate_messages_tokens

    est_sys = estimate_messages_tokens(
        [{"role": "system", "content": runtime.build_system_prompt()}])
    budget = context_budget(CFG_BIG)                     # 7500

    # "巨"*n 的消息 est = n+9（n 个 CJK +1 兜底 +8 固定开销）；
    # 恰好贴线：est(sys)+est(input) == budget → 放行
    pad = budget - est_sys - 9
    assert entry.input_overflow("巨" * pad, CFG_BIG) is None
    # 再多一个字：压缩救不了本轮输入（最新一条），注定 fail-fast → 拒
    msg = entry.input_overflow("巨" * (pad + 1), CFG_BIG)
    assert msg is not None
    assert str(budget) in msg and "不派发" in msg, msg


def test_archive_cancels_gracefully_on_ctrl_c():
    """归档期取消（F20，v0.12 搬家）：归档从"退出自动"改为 /archive
    显式命令后，KeyboardInterrupt 的收口点从 exit_archive 挪到
    /archive 处理器——KeyboardInterrupt 属 BaseException，
    archive_session 的 except Exception 接不住，必须由处理器层收掉：
    打印取消提示、不裸 traceback、回提示符。骨架纹丝不动。"""
    import io
    from contextlib import redirect_stdout
    import main as entry

    class _CtrlCOnCall:
        chat = SimpleNamespace(completions=SimpleNamespace(
            create=lambda **k: (_ for _ in ()).throw(KeyboardInterrupt())))

    _fresh_db()
    memory.log_message("sessCtrlC", "lead", "user", "在吗")
    memory.log_message("sessCtrlC", "lead", "assistant", "在")
    saved = commands_mod._current_session
    commands_mod._current_session = "sessCtrlC"
    buf = io.StringIO()
    try:
        with redirect_stdout(buf):
            # 不得抛——Ctrl+C 取消归档动作，REPL 继续活着
            commands_mod.COMMANDS["/archive"][1](_CtrlCOnCall(), CFG_BIG, [], "")
    finally:
        commands_mod._current_session = saved
    assert "归档已取消" in buf.getvalue(), buf.getvalue()
    # 骨架纹丝不动：取消归档 ≠ 丢数据
    assert memory.session_message_count("sessCtrlC") == 2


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
