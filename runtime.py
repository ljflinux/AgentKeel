"""运行时环境注入（v0.4 新增）——把"进程内已知的环境事实"在启动时写进 system prompt。

核心机制（SPEC §4-9）：工具 vs 注入的边界判据是"答案是否进程内已知且零成本"。
- 环境事实（今天几号、工作目录在哪）：进程启动时就知道，注入 system prompt，
  零工具调用成本。get_current_time 工具因此移除——用一次工具调用才能知道
  今天几号，成本差一个数量级。
- 世界事实（网页内容、天气）：进程外，只能靠工具查询。

v0.6 已落地：角色可由 souls/*.md 配置（Agent = Soul + Shared Runtime），
AGENT_BASE_PROMPT 只是"没有指定角色时的默认 Soul"。环境块新增"可用专家"
清单——Lead 选人需要的信息同样是进程内已知事实；SubAgent 不注入
（include_experts=False），它是 5.4.3 ContextProjector 的最小演示：
同一个世界，不同角色看到不同的投影。

v0.7 已落地：热记忆注入（M3）——偏好类长期记忆随启动渲染进 Lead 的
system prompt（include_memory 参数，字符预算硬限在 memory.injection_block）。
SubAgent 不注入（多角色记忆协调设计：需要时自己 recall，按需检索优于
自动灌入）。专家清单与热记忆都是"同一世界、因角色而异的投影"。

v0.10 已落地：会话级快照（cache 命中率的地基）——system prompt 是
provider 前缀缓存的最长前缀，前缀里任何一部分会话内变化都会让其后的
全部 token 缓存失效。环境块的时间戳（分钟级）与热记忆（remember 即变）
正是两大隐形杀手；两者都改为会话内只采集一次（首条请求时刻）全程复用。
环境块同时自述操作系统与 shell（模型写命令前看得到平台差异），并新增
对所有角色统一追加的公共工作纪律——Soul 的 system 会整体替换
AGENT_BASE_PROMPT，纪律放 base 里到专家就丢了，必须由 runtime 注入。

v0.13 已落地：【可用技能】段（渐进式披露第一级）——skills/ 目录的
name+description 元数据注入所有角色（Lead 与 SubAgent 统一全量，不过
滤：元数据几十字/个，注入即预算管理）。快照策略与环境/热记忆不同：
install 是显式管理动作，装完调 refresh_skills_snapshot() 重采——下一
轮立刻可见（"装进 AgentKeel 立刻能用"），代价是那一次前缀缓存重建，
这是管理动作应得的成本；时钟/remember 等无人为触发的变化仍不碰前缀
（I20 不回归）。
"""
import os
import platform
from datetime import datetime

import memory
import skills
from soul import list_souls, load_soul

# %A 在 Windows 上输出英文星期名，自己映射成中文
_WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")

# Agent 的基础角色设定（七类 system prompt 中的：①角色 ②使命 ③规则 ⑤输出约定）。
#刻意保持简短——这是"最小可用集"，5.3 M3 补记忆、7.2 补安全后再逐类扩充。
AGENT_BASE_PROMPT = """你是 AgentKeel，一个通过调用工具来完成用户任务的智能体。

工作规则：
1. 优先调用工具获取真实数据，再回答——不要凭记忆编造事实
2. 每次只做一件事：要么调用工具，要么给出最终回答（不再调工具）
3. 基于工具返回的结果回答；同一查询不要无意义地重复调用
4. 用中文回答，简洁直接

能力边界：
- 【环境信息】是你启动时就已知道的事实，直接使用，不要用工具去查
- 网页、天气等进程外的世界信息，用工具查询"""


# 公共工作纪律（v0.10）：所有角色（Lead 与全部专家）统一追加的行为约束。
# 不放进 AGENT_BASE_PROMPT 的原因：Soul 的 system 会**整体替换** base
# prompt（见 build_system_prompt），写进 base 的纪律到专家那里就丢了。
# 纪律属于"所有角色共同的身体本能"，归 runtime 注入——与环境块同一通道。
# 背景（实测 2026-10）：sre（当时角色名 devops）做 K8s 巡检建议时反复
# 尝试连接不存在的
# 集群、在 Windows 上凭 Unix 直觉写 sed 连败两轮才换 wsl——专家不缺
# 领域知识，缺的是"先确认环境再动手"的公共本能。
# v0.17 提示词面审计（素材库 5.10 面 2）：补 4-6 三条开发纪律——"本能"
# 的另一半：改前先读（写前冲突检测的因）、收尾总结改动、不确定先问。
# v0.17 patch（WorkBuddy 对照）：2 补类分——read/研究类失败换法自由
# （本纪律的出生场景：sre 连不上集群换 wsl 正确），write/execute 类
# 失败禁变招（确认门守初动不守败后变招，approve all 下放大破坏）。
# v0.17 patch（stocks 冒烟推广）：7 补 Lead 收尾纪律（子任务失败先转达
# 不默默重做）；8 补工作区卫生——stocks 实测 6 个 scratch 落仓库根顶红
# 结构测试，dev/sre/dba/network 共用同一套 bash+write 运行时是同一失败
# 面。分层：本能进纪律（通用），领域目录进 soul（stocks 的 analysis/）。
_WORK_DISCIPLINE = """工作纪律（所有角色通用）：
1. 【环境信息】描述的是本智能体自身的运行环境；任务目标（远程服务器/K8s 集群/数据库等）是否可达、是否有凭据，先用最小代价（如一次版本查询）确认再动手，不可达或无凭据时立即如实报告并停止，不要反复尝试
2. 同类操作连续失败两次：必须换方法或如实报告障碍，禁止第三次盲试；但写文件与执行命令类操作一旦失败，不得换方法重试，应立即停下如实报告失败经过并请用户确认下一步（失败后的变招可能放大破坏）
3. 写命令前先对照环境块的平台与 shell 说明；POSIX 命令不可用时用可用的等价物（如 wsl bash -c 或 PowerShell），并在回答中说明实际执行方式
4. 修改任何文件前，先用 read_file 读取目标文件的当前内容再动手，不要凭记忆或猜测改写
5. 多步骤任务收尾时，总结实际改动了什么（改了哪些文件、跑了什么命令、结果如何），不要只报告"完成了"
6. 需求不明确、信息不足或有多种合理理解时，先向用户确认再动手，不要靠猜
7. 委派的子任务回传失败或未完成声明时，先向用户如实转达子任务状态与已落盘的中间产物，再决定收窄范围重派还是亲自接手，不要无说明地默默重做全程
8. 临时脚本与中间产物（脚本、数据文件、缓存目录）放专门子目录，不落工作区根目录——正式交付物与脚手架分开放，位置遵循任务或角色的明确约定"""


# ── v0.10 会话级快照：cache 命中率的地基 ────────────────────────────────
# system prompt 是 provider 前缀缓存（prompt caching）的最长前缀：前缀里
# 任何一部分变化，其后全部 token 的缓存即失效。这里有两个隐形杀手：
# - 时间戳到分钟：每跨一分钟，下一次请求的 system prompt 就整体变 cold
# - 热记忆每次现查：会话中途 remember 一条偏好，前缀立刻变化
# 修复：两者在会话内只采集一次（首条请求时刻），之后全程复用——
# "启动时注入，会话内不刷新"从 v0.4 起就是文档承诺，直到 v0.10 才在
# 代码层面成立（此前每次 build_system_prompt 都重新采集）。
_env_snapshot: str | None = None
_memory_snapshot: str | None = None
_skills_snapshot: str | None = None   # v0.13：技能元数据段（install 后显式刷新）


def reset_prompt_cache() -> None:
    """清空会话级快照（单测隔离用：换库/换环境后强制重采；生产 REPL
    一进程一会话，不需要调用）。"""
    global _env_snapshot, _memory_snapshot, _skills_snapshot
    _env_snapshot = None
    _memory_snapshot = None
    _skills_snapshot = None


def refresh_skills_snapshot() -> None:
    """技能元数据段重采（v0.13）：/skill install 装完即调——下一轮
    build_system_prompt 就能看到新技能（"立刻能用"）。只刷新技能段：
    管理动作只换自己引入的那截前缀，环境/热记忆快照不动（I20）。"""
    global _skills_snapshot
    _skills_snapshot = None


def _collect_env() -> str:
    """采集环境事实并格式化成注入 system prompt 的文本块（会话内只调
    一次——结果被 _env_snapshot 缓存）。

    返回示例：
        【环境信息】
        - 今天是 2026-10-09 周四 17:30（启动时注入，会话内不刷新）
        - 工作目录：D:\\VibeCoding\\AgentKeel
        - 操作系统：Windows 11
        - shell：bash 工具实际经 cmd.exe 执行……

    为什么"会话内不刷新"也要写明：让模型知道这个日期的保鲜度，
    避免它把注入日期当成实时时钟（长会话中可能过时）。

    v0.10 起含操作系统与 shell 自述：模型此前对"bash 工具在 Windows 上
    到底是什么"一无所知，凭 Unix 直觉写 sed 直接失败、烧掉一整轮迭代才
    试出 wsl——平台差异属于"进程内已知且零成本"的环境事实（同 §4-9
    判据），注入优于让模型踩坑。
    """
    now = datetime.now()
    date_str = f"{now.strftime('%Y-%m-%d %H:%M')} {_WEEKDAYS[now.weekday()]}"
    workspace = os.getenv("AGENT_WORKSPACE") or os.getcwd()
    os_name, release = platform.system(), platform.release()
    lines = ["【环境信息】",
             f"- 今天是 {date_str}（启动时注入，会话内不刷新）",
             f"- 工作目录：{workspace}",
             f"- 操作系统：{os_name} {release}".rstrip()]
    if os_name == "Windows":
        # v0.17 patch（素材库 5.10.8 复跑）：旧文案只点名 sed/grep/awk，
        # head/tail 靠"等"字类推没压住——live 复跑 5 个子任务各踩一次
        # head 报错（fresh 子任务重踩，纪律 #3 同样没拦住）。名词和动词
        # 比形容词有用（5.10.7 三课），点名具体命令与具体替代
        lines.append("- shell：bash 工具实际经 cmd.exe 执行——sed/grep/awk/"
                     "head/tail 等 POSIX 命令不可直接用（head/tail 的分页"
                     "查看用 more 替代；复杂文本处理写脚本文件再执行），"
                     "需要时用 wsl bash -c \"…\" 或 PowerShell 等价命令")
    else:
        lines.append("- shell：bash 工具直接执行 POSIX shell 命令")
    return "\n".join(lines)


def _experts_block() -> str:
    """把 souls/ 目录的专家清单格式化成 Lead 的"花名册"（5.4.4 选人依据）。

    每个专家一行"名字: 简历"——Lead 靠 description 决定派谁，
    而不是靠猜。目录为空返回空串（环境块相应少一节）。
    """
    names = list_souls()
    if not names:
        return ""
    lines = ["- 可用专家（用 delegate 工具派活，soul 参数取名字）："]
    for n in names:
        lines.append(f"  * {n}: {load_soul(n).description}")
    return "\n".join(lines)


def build_system_prompt(base: str | None = None,
                        include_experts: bool = True,
                        include_memory: bool = True) -> str:
    """构建带环境注入的 system prompt。

    base 为空时用默认角色（AGENT_BASE_PROMPT，即"主 Agent"）；各阶段
    （planner/executor/synthesizer）传入自己的角色 prompt，环境块统一追加
    ——保证"任意入口的首条消息都是 system 且含当前日期"（不变量 I2/AC7）。

    include_experts（v0.6 引入，v0.9 改写条件）：专家花名册只注入
    **有 delegate 的角色**——调用方传入 can_delegate（深度公式 d < MAX，
    见 soul.max_subagent_depth）。 Lead 恒真；可继续派生的中层（如 pm）
    同样要看花名册选人；深度到顶的专家没有 delegate，看花名册纯属干扰
    （ContextProjector：同一世界，因角色而异的投影）。
    include_memory（v0.7）：SubAgent 传 False——偏好记忆是"用户的偏好"，
    SubAgent 是干专项活的，需要历史知识时自己 recall（检索制按需取），
    不自动灌入。同一环境，投影不同（ContextProjector 的最小演示）。
    """
    # v0.10 快照：环境块与热记忆都是会话内只采一次（_env_snapshot /
    # _memory_snapshot）。include_memory=False 的调用（SubAgent）不读
    # 也不写记忆快照——否则 SubAgent 先启动会把"空记忆"固化成全会话前缀，
    # Lead 后面的热记忆就永远进不了 system prompt
    global _env_snapshot, _memory_snapshot, _skills_snapshot
    if _env_snapshot is None:
        _env_snapshot = _collect_env()
    env = _env_snapshot
    if include_experts:
        experts = _experts_block()
        if experts:
            env += "\n" + experts
    if include_memory:
        if _memory_snapshot is None:
            _memory_snapshot = memory.injection_block()
        if _memory_snapshot:
            env += "\n" + _memory_snapshot
    # v0.13 技能段：所有角色统一注入（含 SubAgent——干专项活的专家最可
    # 能用到 SOP），不受 include_memory 开关管辖；快照只在 install 后
    # 经 refresh_skills_snapshot() 重采（管理动作才换前缀，I20 不回归）
    if _skills_snapshot is None:
        _skills_snapshot = skills.injection_block()
    if _skills_snapshot:
        env += "\n" + _skills_snapshot
    # 公共工作纪律对所有角色统一追加（SubAgent 的 base 被整体替换也带得上）
    return f"{base or AGENT_BASE_PROMPT}\n\n{_WORK_DISCIPLINE}\n\n{env}"
