"""分层结构断言——结构审计轮的自动闸门（v0.13.4）。

复杂度增长的教训（F24 潜伏 5 个版本 / v0.13 审计轮 5 个注册表泄漏 /
v0.13.2 测试写脏真实库）：真 bug 全在组合路径，而组合路径的厚度取决于
依赖方向——低层一旦回头 import 高层，任何单文件内都读不出问题。

本测试只做一件事：**用 ast 钉住当前的依赖图**，让"基础层调用编排层 /
入口层"从此写进去就红。分层语义（dst_level ≤ src_level 合法，低层不
认识高层）：

  L0 纯基础设施   console / lineedit / memory / skills / router / events
                  ——零本地依赖：终端、存储、技能目录、脚手架、事件总线
  L1 基础能力层   provider / compaction / tools / soul
                  ——LLM 触点、预算口径、工具双注册表、角色
  L2 组装与编排   runtime / extensions / commands / react / mcp / agent /
                  planner / executor / subagent
                  ——环境注入、扩展机制、REPL 命令、两范式循环、MCP 客户端
  L3 入口         main（CLI）+ webserver（--web，v0.18）——组装与启动，
                  依赖所有人；webserver 自身 import main 是 L3 层内合法边，
                  反向禁向（内核层 import web 层）由
                  test_kernel_never_imports_web_layer 单独钉住

另有两条注册表纪律：
- 每个非历史标本的 .py 必须登记层级——新文件忘登记当场红，逼着
  显式选层（不登记 = 不许进项目）
- L3 入口白名单钉死在 test_top_level_entries_pinned：main + webserver
  双入口（v0.18 结构事件——docstring 旧话"第二个入口出现就是结构
  事件"在此兑现）

历史标本（agent-v0.1 / agent-v0.2 / demo）不参与分层——它们是教学
对照物，冻结在各自的版本语境里，不跟现役代码一起演进。

运行：python tests/test_structure_offline.py（全部通过打印 ALL PASS）
"""
import ast
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = Path(__file__).resolve().parent.parent

# 历史标本：教学对照物，冻结不演进，不参与分层断言
_EXHIBITS = {"agent-v0.1", "agent-v0.2", "demo"}

# 不参与分层的根目录脚本，两类：
# · 一次性 scratch（weread 冒烟的解析工具，从未入版本库）：清理后从名单
#   移除——这部分只减不增
# · 常驻测试靶子（demo_bug：故意埋 bug 的修复实测素材，untracked 不入库，
#   留盘供反复重埋复测）：非生产模块不占 LAYERS，但长期在盘
_SCRATCH = {"parse_agent_shelf", "wr_parse", "demo_bug"}

# 层级登记表：模块名 → 层级（0 最底层）。新文件必须在此显式选层。
LAYERS = {
    # L0 纯基础设施：零本地依赖
    "console": 0, "lineedit": 0, "memory": 0, "skills": 0, "router": 0,
    "events": 0,                  # Task 1 已登记；保留此行使整块照抄 = 正确终态
    "session_store": 0,           # M2 Task 2：零本地依赖纯基础设施（仅标准库）
    # L1 基础能力层：只许依赖更低层
    "provider": 1, "compaction": 1, "tools": 1, "soul": 1,
    # L2 组装与编排：可依赖 L0/L1，层内互依合法，禁 import 入口层
    "runtime": 2, "extensions": 2, "commands": 2, "react": 2, "mcp": 2,
    "agent": 2, "planner": 2, "executor": 2, "subagent": 2,
    # L3 入口
    "main": 3, "webserver": 3,
}


def _imports_of(path: Path) -> set[str]:
    """ast 提取一个文件的本地 import 集合（import a / from a import b
    两种形态；相对导入本项目不存在，遇到按无处理）。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    deps = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            deps |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            deps.add(node.module.split(".")[0])
    return deps & set(LAYERS)


def test_all_files_layered():
    """注册表覆盖：每个现役 .py 必须在 LAYERS 里显式选层。"""
    actual = {p.stem for p in ROOT.glob("*.py")} - _EXHIBITS - _SCRATCH
    missing = actual - set(LAYERS)
    assert not missing, f"新文件未登记层级：{sorted(missing)}（请显式选层）"
    stale = set(LAYERS) - actual
    assert not stale, f"登记表指向不存在的模块：{sorted(stale)}（请清理）"


def test_top_level_entries_pinned():
    """L3 入口白名单：main（CLI）+ webserver（--web，v0.18 结构事件）。
    docstring 原话"第二个入口出现就是结构事件"——这就是那个事件。"""
    tops = [name for name, lv in LAYERS.items() if lv == 3]
    assert tops == ["main", "webserver"], tops


def test_kernel_never_imports_web_layer():
    """L0-L2 禁 import webserver/fastapi/uvicorn（spec §3.1）：事件只上行，
    内核不感知订阅者。webserver 自身 import main 是 L3 层内合法边。
    动态 import（importlib / __import__ 字符串式）不在本闸门边界内。"""
    banned = {"webserver", "fastapi", "uvicorn"}
    bad = []
    for name, lv in LAYERS.items():
        if lv >= 3:
            continue
        src = ROOT / f"{name}.py"
        if not src.exists():
            continue
        for node in ast.walk(ast.parse(src.read_text(encoding="utf-8"))):
            mods = []
            if isinstance(node, ast.Import):
                mods = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                mods = [node.module.split(".")[0]]
            hit = banned & set(mods)
            if hit:
                bad.append(f"{name} -> {sorted(hit)}")
    assert not bad, f"内核层 import web 层：{bad}"


def test_dependency_direction():
    """核心禁向规则：level(dst) ≤ level(src)——低层不认识高层。
    断言失败信息里给出具体边，照着改依赖或（确属分层错误时）改登记表。"""
    bad = []
    for src_name, src_lv in LAYERS.items():
        src = ROOT / f"{src_name}.py"
        if not src.exists():
            continue
        for dst in sorted(_imports_of(src)):
            dst_lv = LAYERS[dst]
            if dst_lv > src_lv:
                bad.append(f"{src_name}(L{src_lv}) -> {dst}(L{dst_lv})")
    assert not bad, "依赖方向违规（低层 import 高层）：\n  " + "\n  ".join(bad)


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
