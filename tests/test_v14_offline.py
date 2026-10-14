"""v0.14 离线单测——命名档案制：多 LLM 配置 + /model 运行时切换。

对应 v0.14 四件事：
- provider.init_profiles：LLM_PROFILES 解析（坏档案警告跳过 / 全坏报错 /
  LLM_DEFAULT_PROFILE 无效回退第一档并告警）；不设 = 单档案 "default"
  走既有 LLM_* 键（向后兼容是不变量）
- provider.switch_profile：(成功?, 文案) 二元组契约，未知档案列出可用
  档案；文案绝不回显 API key
- compaction.set_housekeeping：摘要器固定走启动默认档；绑定只影响
  summarize_messages 的 LLM 调用——maybe_compact 的触发口径仍按会话档
  的窗口算（口径跟着绑走会把压缩线画到别的模型窗口上）
- 接线三件：subagent.rebind（只换 client/cfg，保留 max_iter/session_id）、
  commands._run_model（无参列表 * 标当前）、main 面板第八项"模型"

测试纪律（F34 的 v0.14 版）：
- _llm_env 先 pop 全部 LLM_*/ZHIPUAI_*/ZAI_* 键（tools 导入时的
  load_dotenv 已把用户 .env 的键带进 os.environ，只覆盖自己的测试键
  会留下真实残留），再把 provider.load_dotenv 补成 no-op（init_profiles
  内部还会 load_dotenv，不补丁的话真实 .env 会在断言前重新灌进来）——
  两道防线缺一不可，测试不许依赖开发者机器 .env 的现状
- 改过 provider._PROFILES/_CURRENT、compaction._hk_*、subagent._* 的
  用例全部无条件还原；面板用例自包 _memdb（裸跑不许摸真实库）

运行：python tests/test_v14_offline.py（全部通过打印 ALL PASS）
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

import compaction
import commands
import main
import memory
import provider
import subagent

_CFG = SimpleNamespace(provider="test", model="fake",
                       context_window=1000, timeout=None)

GLM_ENV = {"LLM_GLM_API_KEY": "fake-glm-key", "LLM_GLM_MODEL": "glm-4.7",
           "LLM_GLM_BASE_URL": "https://open.bigmodel.cn/api/paas/v4"}
MINI_ENV = {"LLM_MINI_API_KEY": "fake-mini-key", "LLM_MINI_MODEL": "MiniMax-M2.7",
            "LLM_MINI_BASE_URL": "https://api.minimaxi.com/v1",
            "LLM_MINI_CONTEXT_WINDOW": "196608"}


@contextlib.contextmanager
def _llm_env(**overrides):
    """清空全部 LLM_*/ZHIPUAI_*/ZAI_* 键并注入测试键，无条件还原
    （含 load_dotenv 补丁——两道防线见模块 docstring）。"""
    prefix = ("LLM_", "ZHIPUAI_", "ZAI_")
    saved = {k: v for k, v in os.environ.items() if k.startswith(prefix)}
    saved_loader = provider.load_dotenv
    for k in saved:
        os.environ.pop(k, None)
    os.environ.update(overrides)
    provider.load_dotenv = lambda *a, **kw: None
    try:
        yield
    finally:
        provider.load_dotenv = saved_loader
        for k in [k for k in os.environ if k.startswith(prefix)]:
            if k not in saved:
                os.environ.pop(k, None)
        for k, v in saved.items():
            os.environ[k] = v


@contextlib.contextmanager
def _provider_state():
    """保存/还原 provider._PROFILES/_CURRENT——init_profiles 直调的用例
    也守同一纪律（模块状态泄漏给后续用例 = 顺序耦合，本文件首轮运行
    实证过：面板占位断言被前序用例泄漏的 _CURRENT 打红）。"""
    saved_p, saved_c = provider._PROFILES, provider._CURRENT
    try:
        yield
    finally:
        provider._PROFILES, provider._CURRENT = saved_p, saved_c


@contextlib.contextmanager
def _profiles(**overrides):
    """干净 env 上跑 init_profiles，无条件还原档案表状态。"""
    with _llm_env(**overrides), _provider_state():
        provider.init_profiles()
        yield


@contextlib.contextmanager
def _memdb():
    """AGENT_MEMORY_DB 指到临时目录（面板用例自包——裸跑不许摸真实库）。"""
    d = tempfile.mkdtemp(prefix="agentkeel_v14_db_")
    saved = os.environ.get("AGENT_MEMORY_DB")
    os.environ["AGENT_MEMORY_DB"] = str(Path(d) / "test.db")
    memory.init_db()
    try:
        yield Path(d)
    finally:
        if saved is None:
            os.environ.pop("AGENT_MEMORY_DB", None)
        else:
            os.environ["AGENT_MEMORY_DB"] = saved
        shutil.rmtree(d, ignore_errors=True)


@contextlib.contextmanager
def _unset_env(name: str):
    """临时摘掉一个环境变量（v13_3 同款：面板断言写死默认值的前提）。"""
    saved = os.environ.get(name)
    os.environ.pop(name, None)
    try:
        yield
    finally:
        if saved is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = saved


def _switches_line(out: str) -> str:
    return next(l for l in out.splitlines() if l.startswith("[switches]"))


class _Recorder:
    """chat_completion 替身：记录 (client, cfg) 调用对，返回固定摘要。"""

    def __init__(self):
        self.calls = []
        self.resp = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="摘要"))])

    def __call__(self, client, cfg, messages, **kw):
        self.calls.append((client, cfg))
        return self.resp


@contextlib.contextmanager
def _patch_summarizer():
    """把 compaction 命名空间里的 chat_completion 换成记录器（无条件还原）。"""
    rec = _Recorder()
    saved = compaction.chat_completion
    compaction.chat_completion = rec
    try:
        yield rec
    finally:
        compaction.chat_completion = saved


# ── ① 档案解析与默认档 ────────────────────────────────────────────────

def test_profile_parsing_multi_and_default():
    """多档案解析：顺序保持 LLM_PROFILES 声明序；LLM_DEFAULT_PROFILE
    生效；显式窗口进 cfg、未显式的走注册表；active() 跟随当前档。"""
    with _profiles(LLM_PROFILES="glm,mini", LLM_DEFAULT_PROFILE="mini",
                   **GLM_ENV, **MINI_ENV):
        assert provider.profile_names() == ["glm", "mini"]
        assert provider.current_profile() == "mini"
        client, cfg = provider.active()
        assert cfg.model == "MiniMax-M2.7"
        assert cfg.context_window == 196608          # 显式配置
        assert provider.profile_cfg("glm").context_window == 200_000   # 注册表
        assert provider.profile_cfg("glm").model == "glm-4.7"
        assert provider.profile_cfg("ghost") is None   # 未知名安全返回


def test_profile_broken_dropped_and_all_bad():
    """坏档案警告跳过不拦启动（I16）；全部不可用才 RuntimeError——
    比某个 key 忘配就整个起不来诚实。"""
    with _llm_env(LLM_PROFILES="glm,broken", LLM_DEFAULT_PROFILE="glm",
                  **GLM_ENV,
                  LLM_BROKEN_MODEL="x",
                  LLM_BROKEN_BASE_URL="https://x.example/v1"):
        with _provider_state():
            buf = io.StringIO()
            with redirect_stdout(buf):
                provider.init_profiles()
            assert provider.profile_names() == ["glm"]   # 块内读，读的是真实表
        out = buf.getvalue()
        assert "档案 'broken'" in out and "跳过" in out, out
    with _llm_env(LLM_PROFILES="ghost",
                  LLM_GHOST_MODEL="x",
                  LLM_GHOST_BASE_URL="https://x.example/v1"):
        try:
            with _provider_state():
                provider.init_profiles()
            raise AssertionError("全坏档案应 RuntimeError")
        except RuntimeError as e:
            assert "没有可用档案" in str(e)


def test_profile_name_validation_and_dedup():
    """档案名只许字母/数字/_/-（键名映射的前提）；重名幂等取先。"""
    with _profiles(LLM_PROFILES="glm, bad.name, glm, mini", **GLM_ENV,
                   **MINI_ENV):
        assert provider.profile_names() == ["glm", "mini"]


def test_default_profile_invalid_falls_back_with_warning():
    """LLM_DEFAULT_PROFILE 指向不存在的档案 → 告警 + 回退第一个可用档
    （静默回退会让人以为配置生效了）。"""
    with _llm_env(LLM_PROFILES="glm,mini", LLM_DEFAULT_PROFILE="ghost",
                  **GLM_ENV, **MINI_ENV):
        with _provider_state():
            buf = io.StringIO()
            with redirect_stdout(buf):
                provider.init_profiles()
            assert provider.current_profile() == "glm"   # 块内读
        assert "LLM_DEFAULT_PROFILE='ghost'" in buf.getvalue()


# ── ② 向后兼容不变量 ──────────────────────────────────────────────────

def test_backward_compat_single_default():
    """不设 LLM_PROFILES = 单档案 "default"，走既有 LLM_* 键；旧键
    ZHIPUAI_*/ZAI_BASE_URL 回退仍生效——v0.13 的 .env 一行不用改。"""
    with _profiles(LLM_API_KEY="fake", LLM_MODEL="glm-4.7",
                   LLM_BASE_URL="https://open.bigmodel.cn/api/paas/v4"):
        assert provider.profile_names() == ["default"]
        assert provider.current_profile() == "default"
        assert provider.active()[1].model == "glm-4.7"
    with _profiles(ZHIPUAI_API_KEY="fake", ZHIPUAI_MODEL="glm-4-flash",
                   ZAI_BASE_URL="https://open.bigmodel.cn/api/paas/v4"):
        assert provider.active()[1].model == "glm-4-flash"


def test_backward_compat_cloud_missing_key_raises():
    """单档案路径云端缺 key 仍 RuntimeError（v0.3 行为原样保留）。"""
    with _llm_env():
        try:
            provider.init_profiles()
            raise AssertionError("云端缺 key 应 RuntimeError")
        except RuntimeError as e:
            assert "LLM_API_KEY" in str(e)


# ── ③ 切换语义 ────────────────────────────────────────────────────────

def test_switch_semantics():
    """switch_profile：(成功?, 文案) 二元组；未知档案列出可用项；
    切换后 current_profile/active() 同步；文案绝不回显 API key。"""
    with _profiles(LLM_PROFILES="glm,mini", **GLM_ENV, **MINI_ENV):
        ok, note = provider.switch_profile("glm")
        assert ok and "已切换" in note and "glm" in note, note
        assert provider.current_profile() == "glm"
        assert provider.active()[1].model == "glm-4.7"
        assert "fake-glm-key" not in note   # key 材料绝不进文案
        ok, note = provider.switch_profile("nope")
        assert not ok and "未知档案" in note and "glm, mini" in note, note
        assert provider.current_profile() == "glm"   # 失败不改变现状


# ── ④ 家务绑定：只影响摘要调用，不污染触发口径 ─────────────────────────

def test_housekeeping_swaps_summarizer_call_only():
    """绑定后 summarize_messages 的 LLM 调用走 hk 档；未绑定时走调用方
    传入的档。绑定边界只在 summarize 内部这一个调用点。"""
    hk_client, hk_cfg = object(), SimpleNamespace(model="hk", context_window=100)
    passed_client, passed_cfg = object(), SimpleNamespace(model="pass")
    msgs = [{"role": "user", "content": "目标：验证绑定"}]
    with _patch_summarizer() as rec:
        compaction.summarize_messages(passed_client, passed_cfg, msgs)
        assert rec.calls == [(passed_client, passed_cfg)]
        compaction.set_housekeeping(hk_client, hk_cfg)
        compaction.summarize_messages(passed_client, passed_cfg, msgs)
        assert rec.calls[-1] == (hk_client, hk_cfg)
    compaction._hk_client = compaction._hk_cfg = None   # 还原（测试自带兜底）


def test_housekeeping_does_not_pollute_trigger_budget():
    """maybe_compact 的触发口径仍用会话档窗口：hk 档窗口极小、会话档
    窗口很大时，小历史不触发压缩（若口径跟着绑走，hk 的负预算会立刻
    触发压缩并调用 LLM——记录器有调用即失败）。"""
    hk_client, hk_cfg = object(), SimpleNamespace(model="hk", context_window=100)
    session_cfg = SimpleNamespace(provider="t", model="fake",
                                  context_window=100_000, timeout=None)
    msgs = [{"role": "user", "content": "短对话"}] * 3
    with _patch_summarizer() as rec:
        compaction.set_housekeeping(hk_client, hk_cfg)
        result = compaction.maybe_compact(object(), session_cfg, msgs)
        assert result is msgs, "未过阈值必须原样返回"
        assert rec.calls == [], "触发口径被 hk 污染就会调用摘要 LLM"
    compaction._hk_client = compaction._hk_cfg = None


# ── ⑤ 接线三件 ────────────────────────────────────────────────────────

def test_subagent_rebind_keeps_context():
    """rebind 只换 client/cfg；set_context 注入的 max_iter/session_id
    原样保留（delegate 落库与深度上限不因换档丢失）。"""
    saved = (subagent._client, subagent._cfg, subagent._max_iterations,
             subagent._session_id)
    try:
        c1, g1 = object(), SimpleNamespace(model="a")
        c2, g2 = object(), SimpleNamespace(model="b")
        subagent.set_context(c1, g1, max_iterations=7, session_id="sess14")
        subagent.rebind(c2, g2)
        assert (subagent._client, subagent._cfg) == (c2, g2)
        assert subagent._max_iterations == 7
        assert subagent._session_id == "sess14"
    finally:
        (subagent._client, subagent._cfg, subagent._max_iterations,
         subagent._session_id) = saved


def test_run_model_handler_contract():
    """/model 处理器：无参列表 * 标当前 + 用法行；带未知名打印错误与
    可用清单；带有效名打印切换确认（处理器不直接打印 key）。"""
    with _profiles(LLM_PROFILES="glm,mini", LLM_DEFAULT_PROFILE="mini",
                   **GLM_ENV, **MINI_ENV):
        buf = io.StringIO()
        with redirect_stdout(buf):
            commands._run_model(object(), _CFG, [], "")
        out = buf.getvalue()
        assert "[model]" in out and "* mini" in out and "  glm" in out, out
        assert "fake" not in out            # key 材料不上屏
        assert "切换：/model <名>" in out, out

        buf = io.StringIO()
        with redirect_stdout(buf):
            commands._run_model(object(), _CFG, [], "ghost")
        assert "未知档案" in buf.getvalue() and "glm, mini" in buf.getvalue()

        buf = io.StringIO()
        with redirect_stdout(buf):
            commands._run_model(object(), _CFG, [], "glm")
        out = buf.getvalue()
        assert "[model] 已切换到档案 'glm'" in out, out
        assert provider.current_profile() == "glm"


def test_model_cli_flag_and_panel_item():
    """--model 进 argparse（单发/REPL 通用）；面板第八项"模型"：
    未初始化时读占位 default + 传入 cfg 的模型名。"""
    args = main.build_parser().parse_args(["--model", "glm", "任务"])
    assert args.model == "glm"
    assert main.build_parser().parse_args([]).model is None
    with _memdb(), _unset_env("COMPACTION_THRESHOLD"):
        buf = io.StringIO()
        with redirect_stdout(buf):
            main._print_startup(_CFG, "ab12cd34", 20)
        out = buf.getvalue()
        assert "模型=default(fake)" in _switches_line(out), out
        # 已初始化的档案表：面板显示当前档案名——状态是投影不是缓存
        saved_p, saved_c = provider._PROFILES, provider._CURRENT
        try:
            provider._PROFILES = {"glm": SimpleNamespace(
                name="glm", cfg=_CFG, client=None)}
            provider._CURRENT = "glm"
            buf = io.StringIO()
            with redirect_stdout(buf):
                main._print_startup(_CFG, "ab12cd34", 20)
            assert "模型=glm(fake)" in _switches_line(buf.getvalue())
        finally:
            provider._PROFILES, provider._CURRENT = saved_p, saved_c


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items())
           if k.startswith("test_") and callable(v)]
    for fn in fns:
        try:
            fn()
        except Exception:
            print(f"  FAIL {fn.__name__}")
            raise
        print(f"  PASS {fn.__name__}")
    print(f"ALL PASS ({len(fns)} tests)")
