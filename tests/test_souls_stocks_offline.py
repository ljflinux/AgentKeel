"""stocks soul 离线单测——股票分析员角色契约。

对应 souls/stocks.md（数据驱动型分析员，对照研究 3 之后第一个新角色）：
- 自动入花名册（零代码，纯 markdown 资产，v0.17 三件套同款机制）
- 白名单语义：数据驱动 = bash/write_file 拉数据写报告 + tavily_search
  查资讯；无 delegate（I12）、带 load_skill（v13 契约）
- 两条 soul 级红线在正文：严禁交易操作 / 禁止凭记忆报行情数字
  （数据纪律是这个角色区别于其他角色的命根子——模型记忆里的行情
  必然过时，凭记忆报价就是编造）

运行：python tests/test_souls_stocks_offline.py（全部通过打印 ALL PASS）
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import soul
from soul import load_soul, tools_for_soul


def test_stocks_in_roster_and_parses():
    """花名册自动发现 + 解析健康（description/system 非空——soul 解析
    fail-fast，frontmatter 写错会炸启动，测试要挡在启动前）。"""
    assert "stocks" in set(soul.list_souls())
    s = load_soul("stocks")
    assert s.description and s.system


def test_stocks_whitelist_semantics():
    """数据驱动型白名单：bash/write_file/tavily_search 在场；
    无 delegate（I12）、带 load_skill（v13 契约）——v17 三件套同款。"""
    schema, _functions = tools_for_soul(load_soul("stocks"), depth=1)
    allowed = {t["function"]["name"] for t in schema}
    for must in ("bash", "write_file", "read_file", "list_dir",
                 "tavily_search", "recall", "load_skill"):
        assert must in allowed, f"缺 {must}：{sorted(allowed)}"
    assert "delegate" not in allowed, "stocks 拿到 delegate（违反 I12）"


def test_stocks_body_redlines():
    """两条 soul 级红线写进正文：交易禁令 + 数据诚实。"""
    s = load_soul("stocks")
    assert "严禁" in s.system and "交易" in s.system, "缺交易禁区"
    assert "记忆" in s.system and ("过时" in s.system or "编造" in s.system), \
        "缺数据纪律（禁凭记忆报行情数字）"


def test_stocks_workspace_hygiene():
    """v0.17 patch（stocks 冒烟实测）：scratch 脚本与中间产物落
    analysis/ 子目录——首次 live 冒烟把 6 个脚本甩在仓库根，把结构测试
    顶红。纪律写进 soul 正文（模型每次都看得到的地方）。"""
    s = load_soul("stocks")
    assert "analysis/" in s.system, "缺工作区卫生约定（scratch 放 analysis/）"


def test_stocks_report_location_and_staged_delivery():
    """v0.17 patch（冒烟复跑实测）：① 报告落 reports/ 目录——两代产物
    位置要对齐（Lead 找子任务交付物靠约定：复跑时 SubAgent 数据放
    analysis/ 而 Lead 只查了 reports/，重复取数仍发生）；② 分阶段交付
    策略——先落骨架再充实，被迭代上限杀死也留半成品。"""
    s = load_soul("stocks")
    assert "reports/" in s.system, "缺报告落盘目录约定（reports/）"
    assert "骨架" in s.system, "缺分阶段交付策略（先落骨架再充实）"


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items())
           if k.startswith("test_") and callable(v)]
    for fn in fns:
        try:
            fn()
            print(f"  PASS {fn.__name__}")
        except Exception as e:
            print(f"  FAIL {fn.__name__}")
            raise
    print(f"ALL PASS ({len(fns)} tests)")
