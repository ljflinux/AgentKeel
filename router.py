"""范式路由器（v0.4 新增）——入口处判断走 ReAct 还是 Plan-and-Execute。

为什么需要路由（素材库 5.5）：两范式各有代价——简单任务走 Plan 要多付一倍
LLM 调用（规划税）；多步任务走 ReAct 容易绕路。与其让用户自己选对入口，
不如单一入口 + 路由器：先判断任务形态，再派发给对应内核。

两级实现（先便宜后聪明）：
    M0 启发式：正则扫"序列连接词 / 交付物名词 / 输入长度"，零成本
    M1 LLM 判别：M0 拿不准时升级一次轻量 LLM 调用（temperature=0，严格 JSON）

兜底铁律（不变量 I6）：任何解析失败、M1 不可用、信号拿不准——一律兜底
mode="react"。理由：日常输入以短任务为主，react 的先验命中率最高；且它
判错的代价（多绕几步）远小于 plan 判错（每题都交固定规划税）。

手动挡（v0.16）：/route react|plan 跳过判别直达内核（会话级），ROUTE_MODE
环境变量设环境档。默认档 v0.17 patch 改为 react（三跑对照的决策：M1 判词
对多数简单任务是纯损耗，react 判错只多绕几步、永远是更省的先验）；auto
降为显式选择（ROUTE_MODE=auto / /route auto），M0/M1 机器保留不拆——
路由器替人判断是便利，不是垄断，也不再是默认。

reason 字段不是装饰：它随每次决策打印/持久化，是后续路由准确率评测的
标注素材（素材库 7.7 eval 的数据源）。

深层连接：Router 是 5.4 Subagent 编排的最简形——只做"派给谁"一个决策。
"""
import json
import os
import re
from dataclasses import dataclass

# ── 手动挡（v0.16）：/route 命令与 ROUTE_MODE 环境变量的生效逻辑 ──────
# 优先级：_override（/route 手动指定，会话级）> ROUTE_MODE 环境变量 >
# react（默认档，v0.17 patch 改——原 auto，三跑对照决策）。auto 现在是
# 显式选择（ROUTE_MODE=auto / /route auto），不再是默认值。None = 未
# 手动指定。与 tools._approve_override 同款传递方式（REPL 单会话进程，
# 模块级变量就是会话级状态）。
_override: str | None = None

# ROUTE_MODE 非法值的告警文案全项目只此一份（F37 同款：坏值告警回退，
# 不静默放行）；由 startup_panel 转述给用户（router 自身无 print）。
_BAD_ENV_TMPL = ("[警告] ROUTE_MODE='{raw}' 不是 auto/react/plan，"
                 "用默认档 react。")


def set_mode(mode: str | None) -> None:
    """设置手动挡（v0.16，/route 处理器调用）。

    只认 "react"/"plan"/None（None = 清挡，回落默认链 ROUTE_MODE →
    react 默认档）；"auto" 由处理器映射为 None 传入。其余值 ValueError
    ——程序化误用当场炸，不静默吞。
    """
    global _override
    if mode in ("react", "plan", None):
        _override = mode
        return
    raise ValueError(f"mode 必须是 'react'/'plan'/None，收到 {mode!r}；"
                     f"'auto' 请传 None（处理器负责映射）")


def effective_route_mode() -> tuple[str, str, str | None]:
    """生效路由模式（v0.16）：返回 (模式, 来源, 坏值警告|None)。

    模式 ∈ {"auto", "react", "plan"}；来源 ∈ {"手动", "环境", "默认"}
    （面板显示 plan(手动) / plan(环境) / react(默认) 用）。默认档 react
    （v0.17 patch，三跑对照决策）；auto 是显式选择（ROUTE_MODE=auto /
    /route auto），来源标"环境"。route() 与面板同源——面板说 plan(手动)、
    实际跑 plan 内核，漂移在这里就拦住。ROUTE_MODE 坏值告警回退默认档
    react（F37/F39 同款纪律），告警随三元组上交——本层无 print，展示归
    面板/启动。
    """
    if _override is not None:
        return _override, "手动", None
    raw = os.getenv("ROUTE_MODE")
    if raw is None:   # 未设 = 默认档；fallback 不能撞进下面的环境分支
        return "react", "默认", None
    orig = raw        # 告警展示用户输入原文，不是清洗后的值
    raw = raw.strip().lower()
    if raw in ("react", "plan"):
        return raw, "环境", None
    if raw == "auto":
        return "auto", "环境", None
    return "react", "默认", _BAD_ENV_TMPL.format(raw=orig)

# ── M0 启发式的信号词表 ────────────────────────────────────────────────
# 序列连接词：出现说明用户在描述"有先后依赖的多步骤"
_SEQUENCE_WORDS = ("先", "再", "然后", "接着", "最后", "其次", "依次", "步骤", "分步")
# 交付物名词：出现说明用户要的是"中间产物 + 最终成品"，而非一问一答
_DELIVERABLES = ("报告", "清单", "方案", "总结", "文档", "表格", "调研", "计划", "对比")
# 执行动词（v0.17 任务类型学）：命中说明任务反馈密集/路径未知——执行中
# 会出现"硬反馈改写计划"（报错、测试失败、输出不对导致下一步要变）。
# 序列词只说明"有先后"，说明不了"计划可预先冻结"：编程任务曾说三个
# 序列词被 M0 直判 plan，而反馈密集恰是 plan 的最差场景（素材库 5.5）。
# 用途：与 plan 信号冲突时否决 M0 的 plan 短路，交 M1 按类型学复判。
_REACT_VERBS = ("写", "改", "修", "调试", "排查", "重构", "实现",
                "部署", "安装", "报错", "异常")
# 输入长度阈值：超过视为"描述了一个复杂任务"的弱信号
_LONG_INPUT = 50


@dataclass
class Decision:
    """路由决策：mode 是派发目标，reason 是判断依据（进日志的评测标注）。"""
    mode: str      # "react" | "plan"
    reason: str    # 人话版的判断依据


# 三档名单（v0.19 Desktop 批抽出）：/api/turn 422 校验与 /api/state
# 的单一事实源——前端不写死路由器知识，避免漂移（spec §4 增量 #3）
ROUTE_MODES = ("auto", "react", "plan")


def route(user_input: str, client=None, cfg=None) -> Decision:
    """路由入口：默认档 react 直达（零判别开销）；显式选了 auto 才走
    M0 启发式先行、拿不准且有 client 时升级 M1 LLM 判别。

    v0.17 patch（三跑对照决策）：默认不再自动判别——M1 判词对多数简单
    任务是纯损耗，react 永远是更省的先验；要自动判别就 ROUTE_MODE=auto
    或 /route auto 显式打开。client/cfg 不传（或为 None）时只跑 M0——
    单测离线可用，不依赖真实 LLM。手动挡（v0.16）：固定模式跳过全部
    判别零开销直达——/route 的价值就在"我知道我要什么，别替我判断"。
    I6 的兜底语义只属于 auto 档：解析失败/不可用/拿不准才轮得到它。
    """
    mode, source, _warn = effective_route_mode()
    if mode != "auto":
        origin = {"手动": "手动指定（/route）", "环境": "环境指定（ROUTE_MODE）",
                  "默认": "默认档 react（v0.17 patch）"}.get(source, source)
        return Decision(mode=mode, reason=f"{origin}，跳过判别直达 {mode} 内核")
    decision = _route_heuristic(user_input)

    # M0 有明确结论（置信信号 ≥2 或明确无信号）→ 直接用，省一次 LLM 调用
    if not decision.reason.startswith("M0 拿不准"):
        return decision

    # M0 拿不准 → 升级 M1；连 client 都没有（纯离线场景）→ 兜底 react
    if client is None or cfg is None:
        return Decision(mode="react",
                        reason=f"M0 拿不准且无 LLM 可用，兜底 react。{decision.reason}")
    return _route_llm(user_input, client, cfg, m0_reason=decision.reason)


def _route_heuristic(user_input: str) -> Decision:
    """M0：规则打分。≥2 个 plan 信号且无执行动词→plan；0 信号且短输入
    →react；其余→待定（含 v0.17 的执行动词×规划信号冲突）。

    v0.17 任务类型学（素材库 5.5）：分野不是步骤多少，是反馈是否改写
    计划。执行动词命中时否决 plan 短路——降级"拿不准"交 M1 复判
    （无 client 时自然落 I6 兜底 react，代价不对称方向不变）。"""
    seq_hits = [w for w in _SEQUENCE_WORDS if w in user_input]
    deliv_hits = [w for w in _DELIVERABLES if w in user_input]
    react_hits = [w for w in _REACT_VERBS if w in user_input]
    score = len(seq_hits) + len(deliv_hits) + (1 if len(user_input) > _LONG_INPUT else 0)

    if score >= 2 and not react_hits:
        return Decision(
            mode="plan",
            reason=f"M0: 检出多步信号 seq={seq_hits} deliverable={deliv_hits} "
                   f"score={score} → plan")
    if score == 0 and len(user_input) <= _LONG_INPUT:
        return Decision(
            mode="react",
            reason=f"M0: 无序列/交付物信号且输入较短（{len(user_input)} 字）→ react")
    if score >= 2 and react_hits:
        return Decision(
            mode="react",
            reason=f"M0 拿不准: score={score} seq={seq_hits} deliv={deliv_hits} "
                   f"react_verbs={react_hits}，执行类与规划信号冲突，待 M1 复判")
    return Decision(
        mode="react",
        reason=f"M0 拿不准: score={score} seq={seq_hits} deliv={deliv_hits}，待 M1 复判")


# M1 判别提示词（v0.17 提为模块常量：可 pin 可审——提示词面审计 5.10 面 4
# 的载体）。三问判据做主干（泛化到没见过的任务），两栏典型任务类型做示例，
# 序列词陷阱明写；few-shot 只在 M0 拿不准时随这一次调用付 token（system
# 前缀固定吃缓存）。
_ROUTER_SYSTEM = (
    "你是范式路由器。判断用户输入适合哪种执行范式，先按三条判据想，再给结论：\n"
    '1. 执行中会出现"硬反馈改写计划"吗（报错/测试失败/输出不对，导致下一步要变）？→ react\n'
    "2. 子任务能预先拆成互不依赖的独立块吗（拆完各干各的，不需要彼此的中间结果）？→ plan\n"
    "3. 用户明确要成品交付物吗（报告/清单/对比表/方案）？→ 倾向 plan\n"
    "典型 react：一问一答、单点查询（0-1 次工具调用）、代码修改类（写/改/修/调试/重构"
    "——反馈密集需边做边修正）、诊断排查类（看报错/析日志——路径未知）、创作生成类。"
    "注意：含先/再/然后的代码修改类指令也是 react——序列词说明有先后，"
    "不说明计划可以预先冻结。\n"
    "典型 plan：调研汇总类（分头查再汇成报告）、批量同类改动（按清单改多处）、"
    "多阶段流水线（抓取→清洗→统计→出图）、多专家协作派工。\n"
    "拿不准一律 react——react 判错只多绕几步，plan 判错每题都交规划税。\n"
    '只输出严格 JSON：{"mode": "react或plan", "reason": "一句话判断依据"}\n'
    "示例：\n"
    '用户输入"查北京今天天气" → {"mode": "react", "reason": "单点查询，一次工具调用"}\n'
    '用户输入"修复 login.py 的空指针异常" → '
    '{"mode": "react", "reason": "代码修改类，反馈密集需边做边修正"}\n'
    '用户输入"先读 config 再改路由然后跑测试" → '
    '{"mode": "react", "reason": "代码修改类，序列词不代表计划可预先冻结"}\n'
    '用户输入"调研三款向量数据库，输出选型对比报告" → '
    '{"mode": "plan", "reason": "调研汇总类，子任务独立且要成品交付物"}'
)


def _route_llm(user_input: str, client, cfg, m0_reason: str) -> Decision:
    """M1：一次轻量 LLM 调用做判别。严格 JSON 输出，解析失败兜底 react（I6）。

    解析策略仿 planner._parse_plan 的降级风格，但更简：先按标准 JSON 解析，
    失败则正则直接抠 mode 字段，再失败兜底——三级递减，永远有返回值。
    """
    router_system = _ROUTER_SYSTEM
    # 豁免说明：这里是全项目 provider 收口之外唯一一处裸 SDK 调用——
    # 刻意的。路由判别消息短小固定、结果无重试价值（失败就该立刻兜底
    # react，而不是让用户等重试）；走 chat_completion 反而引入进度打印
    # 与重试等待。异常在下面整体兜底，不会炸主流程
    try:
        response = client.chat.completions.create(
            model=cfg.model,
            messages=[
                {"role": "system", "content": router_system},
                {"role": "user", "content": user_input},
            ],
            temperature=0,   # 判别任务要确定性，不要创造性
        )
        content = (response.choices[0].message.content or "").strip()
    except Exception as exc:   # 网络/配额等故障不能炸掉主流程 → 兜底
        return Decision(mode="react",
                        reason=f"M1 LLM 调用失败（{type(exc).__name__}），兜底 react。M0: {m0_reason}")

    # 第一级：标准 JSON 解析
    decision = _parse_mode_json(content)
    if decision is None:
        # 第二级：正则抠 mode 字段（LLM 爱在 JSON 外包话或代码围栏）
        decision = _parse_mode_regex(content)
    if decision is None:
        # 第三级：兜底 react，reason 里留下 M1 的原始输出片段供人工排查
        return Decision(mode="react",
                        reason=f"M1 输出无法解析，兜底 react。原始输出: {content[:80]!r}")
    return decision


def _parse_mode_json(content: str) -> Decision | None:
    """标准 JSON 解析；mode 值非法视同解析失败。"""
    try:
        data = json.loads(content)
        mode = data.get("mode")
        if mode in ("react", "plan"):
            return Decision(mode=mode, reason=f"M1: {data.get('reason', '')}")
    except (json.JSONDecodeError, AttributeError):
        pass
    return None


def _parse_mode_regex(content: str) -> Decision | None:
    """降级解析：正则直接抠 "mode": "..." 字段值。"""
    match = re.search(r'"mode"\s*:\s*"(react|plan)"', content)
    if match:
        return Decision(mode=match.group(1), reason=f"M1(正则降级解析): {content[:80]}")
    return None
