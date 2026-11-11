"""v0.4 离线单测——不依赖真实 LLM，验证 Router 判定、环境注入、工具表契约。

对应 SPEC：AC1(部分)/AC7、不变量 I2/I5/I6。
运行：python tests/test_v04_offline.py（全部通过打印 ALL PASS，任一失败抛 AssertionError）
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from planner import _parse_plan
from router import route
from runtime import build_system_prompt
from tools import TOOL_SCHEMA


def test_tool_schema_contract():
    """AC7 后半 + §7 契约：不再有 get_current_time；工具集与 SPEC §7 同步
    （v0.4 时 4 个，v0.5 起 6 个——断言只锁"契约不被静默破坏"，不锁数量）。"""
    names = [t["function"]["name"] for t in TOOL_SCHEMA]
    assert "get_current_time" not in names, f"时间工具应已移除，实际: {names}"
    assert len(names) == 9, f"应为 9 个工具（v0.13 起含 load_skill），实际: {names}"


def test_env_injection():
    """AC7 前半：system prompt 含注入的日期与工作目录（环境块）。"""
    prompt = build_system_prompt()
    assert "今天是" in prompt, "环境注入缺少日期"
    assert "工作目录" in prompt, "环境注入缺少工作目录"
    # 角色定制版本也要带环境块（planner 等阶段共用机制）
    assert "【环境信息】" in build_system_prompt("你是规划器")


def test_router_m0_confident_plan():
    """AC6 路径一：多步信号 + 交付物名词 → M0 直接判 plan（无需 LLM）。
    （v0.17 patch：默认档改 react，M0 机器只在显式 auto 档上电。）"""
    saved = os.environ.pop("ROUTE_MODE", None)
    os.environ["ROUTE_MODE"] = "auto"
    try:
        d = route("先搜索A项目的资料，再搜索B项目的资料，最后整理成对比清单")
        assert d.mode == "plan", f"应判 plan，实际: {d}"
    finally:
        if saved is None:
            os.environ.pop("ROUTE_MODE", None)
        else:
            os.environ["ROUTE_MODE"] = saved


def test_router_m0_confident_react():
    """AC6 路径二：短输入无信号 → M0 直接判 react。
    （v0.17 patch：显式 auto 档验证，理由同上。）"""
    saved = os.environ.pop("ROUTE_MODE", None)
    os.environ["ROUTE_MODE"] = "auto"
    try:
        d = route("列出当前目录的文件")
        assert d.mode == "react", f"应判 react，实际: {d}"
        assert d.reason.startswith("M0:"), f"应标明 M0 判定，实际: {d.reason}"
    finally:
        if saved is None:
            os.environ.pop("ROUTE_MODE", None)
        else:
            os.environ["ROUTE_MODE"] = saved


def test_router_offline_fallback():
    """不变量 I6 离线面：M0 拿不准且无 LLM → 兜底 react 且 reason 说明。
    （v0.17 patch：I6 兜底语义本就只属于 auto 档，显式 auto 进档验证。）"""
    saved = os.environ.pop("ROUTE_MODE", None)
    os.environ["ROUTE_MODE"] = "auto"
    try:
        long_ambiguous = "帮我看看这个事情应该怎么处理比较好一些，麻烦了" * 3  # >50 字无强信号
        d = route(long_ambiguous)
        assert d.mode == "react", f"兜底必须是 react，实际: {d}"
        assert "拿不准" in d.reason and "兜底" in d.reason, f"reason 应说明兜底链路: {d.reason}"
    finally:
        if saved is None:
            os.environ.pop("ROUTE_MODE", None)
        else:
            os.environ["ROUTE_MODE"] = saved


def test_planner_parse_still_bulletproof():
    """不变量 I5：三级降级解析在工具清单变更后依旧全能兜底。"""
    assert len(_parse_plan("完全不是 JSON 的输出", "兜底目标")) == 1
    assert _parse_plan('```json\n[{"id": 1, "task": "t"}]\n```', "x")[0]["task"] == "t"


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"  PASS  {name}")
    print("ALL PASS")
