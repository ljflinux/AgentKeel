"""v0.17 离线单测——提示词面审计 + 路由任务类型学 + Soul 三件套。

对应 v0.17 五件事（素材库 5.10 七个提示词面的兑现）：
- 面 1 工具描述即教程：bash 描述前移 v0.13.1 的环境坑教训（多行
  python -c 被吞 → 先 write_file 脚本再执行）；read_file 描述教
  "编辑前先读"（write_file 写前冲突检测的因）
- 面 2 工作纪律：_WORK_DISCIPLINE 三条环境纪律扩成六条——补开发纪律
  （改前先读 / 收尾总结改动 / 不确定先问）
- 面 4 路由任务类型学：M0 加 react 侧执行动词表否决 plan 短路（序列词
  只说明"有先后"，说明不了"计划可冻结"——编程任务曾被三个序列词直判
  plan，而反馈密集恰是 plan 的最差场景）；M1 提示词提为模块常量
  _ROUTER_SYSTEM 并按三问判据重写 + 四条 few-shot（含序列词陷阱样本）
- 面 7 摘要提示：SUMMARIZER_SYSTEM 补排除项——省略对话过程，只留对
  继续任务有用的信息（决定与环境事实原本已在，红态钉的是"不是过程"）
- 面 3 Soul 三件套：architect（只读架构）/ dev（全动作开发）/ reviewer
  （只读评审）——花名册自动发现零代码，纯 markdown 资产；三个 soul
  均带 load_skill（v13 工具契约：元数据可见的工具必须可装载）

测试纪律（v16 同款）：动的模块状态 = router._override + ROUTE_MODE
环境变量，各自保存并无条件还原；本文件不摸面板/记忆库，裸跑安全。

运行：python tests/test_v17_offline.py（全部通过打印 ALL PASS）
"""
import contextlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import commands
import compaction
import mcp
import router
import runtime
import soul
import tools
from types import SimpleNamespace

_CFG = SimpleNamespace(provider="test", model="fake",
                       context_window=1000, timeout=None)


class _NoLLM:
    """哨兵 client：允许 M1 升级的用例若摸到它即 fail（v16 同款）。"""
    def __getattribute__(self, name):
        raise AssertionError(f"不应触碰 client（摸到了 {name}）")


@contextlib.contextmanager
def _override(mode: str | None):
    """临时设 router._override 并无条件还原（None = 清挡回落默认链
    ROUTE_MODE → react 默认档，v0.17 patch 起默认不再是 auto）。"""
    saved = router._override
    router._override = mode
    try:
        yield
    finally:
        router._override = saved


@contextlib.contextmanager
def _env(name: str, value: str | None):
    """临时设/摘一个环境变量（value None = 摘掉；无条件还原）。"""
    saved = os.environ.get(name)
    if value is None:
        os.environ.pop(name, None)
    else:
        os.environ[name] = value
    try:
        yield
    finally:
        if saved is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = saved


def _schema_desc(name: str) -> str:
    """按名字取工具描述（面 1 的断言入口）。"""
    for t in tools.TOOL_SCHEMA:
        if t["function"]["name"] == name:
            return t["function"]["description"]
    raise AssertionError(f"TOOL_SCHEMA 缺工具 {name}")


# ── 面 1：工具描述即教程（教训从失败后的恢复提示前移到调用前）─────────

def test_bash_description_carries_script_lesson():
    """bash 描述带多行脚本教训：v0.13.1 在空输出反馈里教的（事后），
    现在前移到描述里（事前）——多行脚本先 write_file 再执行。"""
    desc = _schema_desc("bash")
    assert "write_file" in desc and "吞" in desc, desc


def test_read_file_description_teaches_read_before_edit():
    """read_file 描述教"编辑前先读"：write_file 的写前冲突检测是这个
    纪律的因——不读就写会被拒，与其被拒再学，不如读描述时就懂。
    （自指 read_file 冗余，描述里的教学点 = 编辑前读 + 点名 write_file
    的冲突检测后果。）"""
    desc = _schema_desc("read_file")
    assert "编辑" in desc and "write_file" in desc and "冲突" in desc, desc


# ── 面 2：工作纪律从环境扩到开发 ─────────────────────────────────────

def test_work_discipline_rules():
    """_WORK_DISCIPLINE 八条：三条环境纪律 + 三条开发纪律 + v0.17 patch
    Lead 收尾纪律 + 工作区卫生——每行一个策略，不是形容词。"""
    s = runtime._WORK_DISCIPLINE
    numbered = [ln for ln in s.splitlines() if ln[:2] in ("1.", "2.", "3.",
                                                          "4.", "5.", "6.",
                                                          "7.", "8.")]
    assert len(numbered) == 8, s
    assert "read_file" in s, "缺改前先读"
    assert "总结" in s, "缺收尾总结改动"
    assert "确认" in s, "缺不确定先问"
    # v0.17 patch：失败纪律类分——write/execute 失败禁变招，read 类换法自由
    assert "写文件与执行命令" in s, "缺失败纪律类分"
    # v0.17 patch（stocks 冒烟实测）：子任务触顶回传失败状态时，Lead 不得
    # 无说明地默默重做全程（时长/成本翻倍，还撞同一堵墙）
    assert "子任务" in s and "默默重做" in s, "缺 Lead 收尾纪律（不默默重做）"
    # v0.17 patch（stocks 冒烟推广）：scratch 不落仓库根——dev/sre/dba/
    # network 共用同一套 bash+write 运行时，同一失败面
    assert "子目录" in s and "根目录" in s, "缺工作区卫生纪律"


# ── 面 4a：M0 执行动词否决 plan 短路（任务类型学的启发式半边）─────────

def test_m0_react_verb_vetoes_plan_shortcut():
    """序列词 + 执行动词冲突：'先读 config 再改路由然后跑测试' 三个
    序列词曾被 M0 直判 plan；执行动词（改）命中说明反馈密集路径未知，
    应否决 plan 短路交 M1 复判——本用例无 client，落兜底 react。
    （v0.17 patch：默认档改 react，M0/M1 机器只在显式 auto 档上电，
    本组测试统一 _env ROUTE_MODE=auto 进 auto 档。）"""
    with _override(None), _env("ROUTE_MODE", "auto"):
        d = router.route("先读 config 再改路由然后跑测试")
        assert d.mode == "react", d
        assert "拿不准" in d.reason, d.reason


def test_m0_plan_untouched_without_react_verbs():
    """无执行动词的规划任务零漂移：调研/对比/报告三个交付物信号仍
    直判 plan——对冲只发生在冲突时，plan 甜区不多付一次 M1。"""
    with _override(None), _env("ROUTE_MODE", "auto"):
        d = router.route("调研向量数据库，对比三款存储引擎，输出选型报告")
        assert d.mode == "plan", d
        assert d.reason.startswith("M0"), d.reason


def test_m0_short_input_untouched():
    """零信号短输入零漂移：直判 react 不升级 M1（哨兵 client 证明）。"""
    with _override(None), _env("ROUTE_MODE", "auto"):
        d = router.route("查北京天气", _NoLLM(), _CFG)
        assert d.mode == "react", d
        assert d.reason.startswith("M0"), d.reason


# ── 面 4b：M1 提示词 = 三问判据 + 类型学 + few-shot ──────────────────

def test_router_system_typology_and_fewshots():
    """_ROUTER_SYSTEM 模块常量：三问判据（硬反馈改写计划 / 子任务独立 /
    成品交付）、序列词陷阱明写、四条 few-shot（react ≥3 含代码修改样本、
    plan ≥1 含调研样本）、严格 JSON 输出契约不丢。"""
    s = router._ROUTER_SYSTEM
    assert "硬反馈" in s, "缺判据一：反馈是否改写计划"
    assert "独立" in s, "缺判据二：子任务可独立"
    assert "交付" in s or "成品" in s, "缺判据三：成品交付物"
    assert "序列词" in s, "缺序列词陷阱说明"
    assert "代码修改" in s, "react 类型学缺代码修改类"
    assert s.count('"mode": "react"') >= 3, "few-shot react 样本不足"
    assert s.count('"mode": "plan"') >= 1, "few-shot 缺 plan 样本"
    assert "JSON" in s, "输出契约丢失"


# ── 面 7：摘要提示补排除项 ───────────────────────────────────────────

def test_summarizer_prompt_excludes_chatter():
    """SUMMARIZER_SYSTEM：决定与环境事实原本已在（v0.8 起），本版钉的是
    排除项——省略对话过程与寒暄，只留对继续任务有用的信息。"""
    s = compaction.SUMMARIZER_SYSTEM
    assert "决定" in s and "事实" in s, "存量契约（决定/事实）不得回退"
    assert "省略" in s and "过程" in s, "缺排除项：不是对话过程"


# ── 面 3：Soul 三件套 ────────────────────────────────────────────────

def test_souls_trio_roster_and_whitelists():
    """architect/dev/reviewer 自动入花名册；白名单符合角色语义：
    architect/reviewer 只读（无 bash/write_file），dev 全动作；
    三者都带 load_skill（v13 工具契约）、都无 delegate（I12）。"""
    names = set(soul.list_souls())
    assert {"architect", "dev", "reviewer"} <= names, names
    for n in ("architect", "dev", "reviewer"):
        s = soul.load_soul(n)
        assert s.description and s.system, n
        allowed = set(tools_for_soul_safe(n))
        assert "delegate" not in allowed, f"{n} 拿到 delegate（违反 I12）"
        assert "load_skill" in allowed, f"{n} 白名单缺 load_skill（v13 契约）"
    arch = set(tools_for_soul_safe("architect"))
    rev = set(tools_for_soul_safe("reviewer"))
    dev = set(tools_for_soul_safe("dev"))
    for read_only in (arch, rev):
        assert "bash" not in read_only and "write_file" not in read_only
        assert "read_file" in read_only and "list_dir" in read_only
    assert "bash" in dev and "write_file" in dev, "dev 应有全动作工具"


def tools_for_soul_safe(name: str) -> list[str]:
    """tools_for_soul 的便捷包装：返回投影后的工具名列表（depth=1 =
    Lead 直派的常规 SubAgent，与 v06 套件的白名单检查同款口径）。"""
    from soul import load_soul, tools_for_soul
    schema, _functions = tools_for_soul(load_soul(name), depth=1)
    return [t["function"]["name"] for t in schema]


# ── 版本双源 ─────────────────────────────────────────────────────────

def test_version_dual_source_v020():
    """版本双源钉值（v15_2 一致性测试管相等，本用例管值）：commands 与
    mcp.CLIENT_INFO 同步升 0.20——静态 pin 变更 = 显式契约事件。"""
    assert commands.VERSION == "v0.20", commands.VERSION
    assert mcp.CLIENT_INFO["version"] == "0.20", mcp.CLIENT_INFO
    assert mcp.CLIENT_INFO["name"] == "agentkeel"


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
