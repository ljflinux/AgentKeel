"""上下文压缩层（v0.8）——预算 L3：阈值触发的中段历史摘要化。

v0.3 的 fit_context（L2 滑动窗口）只会"扔"：超预算时从最旧开始裁，
被裁掉的信息永久消失。本模块补上 L3 的"压缩后回收"：估算用量超过
阈值时，把中段历史交给 LLM 压成一段摘要，以一条 user 消息替换原位
——信息还在（粗粒度），预算却腾出来了（素材库 5.2 的 L3 设计）。

一个 summarizer，三个消费点（全部收敛到本模块，摘要提示词只写一份）：
1. 运行中 compaction——react 循环每轮调用前检查（单轮工具往返撑爆
   上下文的经典场景）；main 层每轮派发前对 history 也检查一次（压缩
   结果跨轮复用，避免每轮重复摘要同一段历史）
2. --resume 长历史——上面第二个检查点的自然结果：恢复的超长历史
   变成"摘要 + 最近几条"，不再整段重放
3. 退出归档——main.archive_session 改调 summarize_messages（v0.7
   在归档里埋的"与 L3 共享技术"注释，在此兑现）

关键设计决定：
- **压缩只在内存中生效，不落库**（I14"存档 ≠ 全量回灌"的运行时版）：
  messages 表存全量 QA 骨架，compaction 是当轮的投影——下次 resume
  从头再来，宁可再花一次摘要钱，不让有损摘要污染唯一的事实源
- **切分点必须落在"非 tool 消息"上**（I15）：tool 消息与携带其
  tool_call_id 的 assistant(tool_calls) 同生共死（I1 配对），切在
  tool 消息上 = 左边留下没人应答的孤儿调用 / 右边留下没人认领的
  孤儿结果，API 直接 400
- **摘要失败降级为"不压缩"**（F19）：fit_context 的滑动窗口永远是
  兜底——压缩是优化，优化失败不能升级成故障

阈值为什么是 0.9（而非更保守的 0.7）：budget 本身已减去输出预留
（context_budget），触发点 ≈ 0.88×窗口，摘要调用自身的输入（≈触发
时用量）与输出（数百 token）都还装得下；再高，压缩调用自己先撞墙，
再低则白白多花摘要钱、过早损失细粒度历史。Claude Code 的
auto-compact 也在同一量级（~90%）。可用 COMPACTION_THRESHOLD 覆盖。

分层边界：本模块依赖 provider（唯一 LLM 触点走 chat_completion 收口），
被 react / main 导入，不依赖 tools / memory——压缩是纯运行时行为，
与工具表和持久化都不沾边。

家务绑定（v0.14）：压缩摘要固定走启动默认档（set_housekeeping 由 main
启动时绑定）——"思考档"（/model 切换）与"流水账档"分离的第一步。绑定
只影响这里的 LLM 调用：maybe_compact 的触发口径仍按会话档的窗口算
（谁在对话就按谁的预算算），口径跟着绑走会把压缩线画到别的模型窗口上。
"""
import os

from provider import (chat_completion, context_budget,
                      estimate_messages_tokens, message_field)

# 触发阈值：估算用量超过 budget 的这个比例就开始压缩（env 可覆盖，
# 非法值回退默认并警告——与 MAX_ITERATIONS 同一容错姿势）
COMPACTION_THRESHOLD = 0.9

# 压缩时保留的最近消息条数：最近的往返是任务的"工作记忆"（当前
# 问题、刚拿到的观察），必须原样保留；摘要只负责更早的"背景"
COMPACT_KEEP_TAIL = 6

# 摘要器自身输入的字符上限：三个消费点喂进来的历史长度不可控，
# 超长时保尾弃头（最新的内容最该进摘要）——摘要调用自己不能先撞窗
SUMMARIZER_SOURCE_LIMIT = 6000

# 摘要输出的硬上限（max_tokens 透传 API，v0.10 patch）：提示词里
# "200 字以内"只是软约束——推理模型（如 glm-5.3-flash）的思考 token
# 也计入 completion，实测一次退出归档 completion=3094、耗时 57s
# （2026-10-12），用户感知就是"/q 退出又慢又贵"。上限给到摘要目标
# （CJK ~200 字 ≈ 200-400 tok）的数倍是给思考过程留余量；即便截断
# 或思考吃满导致空摘要，也走既有降级路径（F19：摘要是优化不是故障）。
# 这同时守护 L3 的余量数学——模块 docstring 里"输出（数百 token）"
# 的假设从此有硬约束背书，不再指望模型自觉。
SUMMARY_MAX_TOKENS = 1500

SUMMARIZER_SYSTEM = (
    "你是对话压缩器。把给定的对话历史压缩成一段 200 字以内的摘要："
    "保留用户的目标、已做出的关键决定、涉及的环境事实"
    "（如服务器系统、路径）和未完成事项。"
    "省略对话过程与寒暄——只留对继续任务有用的信息。只输出摘要正文。"
)

# 家务绑定（v0.14）：摘要/归档专用档。None = 未绑定（单测与旧路径），
# 退回调用方传入的 client/cfg——compaction 不自己去 provider 拿默认档
# （避免 import 环 + 绑定权收在 main：唯一同时认识两者的层）
_hk_client = None
_hk_cfg = None


def set_housekeeping(client, cfg) -> None:
    """main 启动时绑定一次：压缩摘要永远走启动默认档（不跟 /model）。

    "思考档"与"流水账档"分离（v0.14）：/model 换模型不该改变压缩产物
    的长度与开销；流水账调用也不值得占用思考档的额度。"""
    global _hk_client, _hk_cfg
    _hk_client, _hk_cfg = client, cfg


def threshold() -> float:
    """解析 COMPACTION_THRESHOLD 环境变量，夹到 [0.1, 1.0]。

    每次调用现场读（不缓存）——单测改环境变量立即生效，无需重载模块。
    v0.13.3 起转正为公开函数：启动开关面板（main._print_startup）也要
    显示这个值——跨模块取值不该翻私有名（_前缀是模块内的"仅内部使用"
    契约，破例一次就会破例第二次）。
    """
    raw = os.getenv("COMPACTION_THRESHOLD", "").strip()
    if not raw:
        return COMPACTION_THRESHOLD
    try:
        v = float(raw)
    except ValueError:
        print(f"[警告] COMPACTION_THRESHOLD='{raw}' 不是数字，"
              f"用默认 {COMPACTION_THRESHOLD}。")
        return COMPACTION_THRESHOLD
    if v != v:
        # NaN 守卫：float('nan') 合法解析，且与任何数比较都是 False，
        # 会穿透下面的 min/max 夹取——阈值变 nan 后"est <= nan"恒假，
        # 每次调用都会判定超阈值（独立复审实证）
        print(f"[警告] COMPACTION_THRESHOLD='{raw}' 非法，"
              f"用默认 {COMPACTION_THRESHOLD}。")
        return COMPACTION_THRESHOLD
    return min(max(v, 0.1), 1.0)


def summarize_messages(client, cfg, messages: list) -> str:
    """把一组消息压成一段摘要文本（三个消费点共享的 LLM 摘要器）。

    输入消息是混合形状：dict（user/tool/历史重放）+ SDK 对象
    （assistant 原样回填）——统一走 provider.message_field 取字段。
    摘要失败向上抛 LLMUnavailableError，由消费点各自决定降级姿势
    （归档吞掉警告退出、compaction 回退滑动窗口）。
    """
    lines = []
    for m in messages:
        role = message_field(m, "role") or "user"
        if role == "assistant" and message_field(m, "tool_calls"):
            # 工具调用轮的 assistant 通常 content 为空——记下调了什么
            # 工具即可，参数与结果由紧随的 tool 消息行补充
            names = []
            for tc in message_field(m, "tool_calls"):
                fn = tc.get("function") if isinstance(tc, dict) else tc.function
                name = fn.get("name") if isinstance(fn, dict) else fn.name
                names.append(name or "?")
            text = f"（调用工具 {', '.join(names)}）"
        else:
            text = message_field(m, "content") or ""
        if text:
            if text.startswith("[历史摘要]"):
                # 滚动压缩场景：上一轮的摘要占位混进中段时，它不是
                # "用户发言"而是系统注入的背景——标错角色对摘要模型
                # 是实质性误导（独立复审实证）
                who = "此前摘要"
            else:
                who = {"user": "用户", "assistant": "助手",
                       "tool": "工具"}.get(role, role)
            lines.append(f"{who}: {text}")
    if not lines:
        return ""

    source = "\n".join(lines)
    if len(source) > SUMMARIZER_SOURCE_LIMIT:
        # 保尾弃头（v0.7 patch 的结论：该进摘要的目标/决定/未完成
        # 事项通常在尾部，保头会系统性裁掉最新内容）
        source = source[-SUMMARIZER_SOURCE_LIMIT:]

    # 家务绑定（v0.14）：LLM 调用走启动默认档；cfg 只在这一处换——
    # 上面的字符截断与 maybe_compact 的触发口径都属会话档，不动
    hk_client, hk_cfg = _hk_client, _hk_cfg
    response = chat_completion(
        client if hk_client is None else hk_client,
        cfg if hk_cfg is None else hk_cfg,
        messages=[
            {"role": "system", "content": SUMMARIZER_SYSTEM},
            {"role": "user", "content": source},
        ],
        temperature=0.2,
        max_tokens=SUMMARY_MAX_TOKENS,
    )
    return (response.choices[0].message.content or "").strip()


def maybe_compact(client, cfg, messages: list,
                  ratio: float | None = None,
                  keep_tail: int = COMPACT_KEEP_TAIL) -> list:
    """估算用量超阈值时压缩中段历史，否则原样返回（L3 唯一入口）。

    ratio 是触发比例（None = 现场调 threshold() 解析 env）。参数名
    不叫 threshold：v0.13.3 把阈值访问器转正为公开函数 threshold()
    后，同名参数会把函数遮蔽在函数体内（None() 直接 TypeError），
    而 ratio 在调用点的语义（占预算的比例）也更准确。

    返回**新列表**，绝不修改传入的 messages——react 的循环消息与
    main 的 history 是各自的生命周期，就地改坏引用是跨层事故。

    压缩后的形状：
        [system 前缀] + [摘要占位 user 消息] + [最近 keep_tail 条]
    tail 起点从"倒数第 keep_tail 条"往回找到第一个非 tool 消息为止
    ——被跨过的 assistant(tool_calls) 连同它的 tool 结果整体留在
    tail 里（I1 配对完整性）。摘要占位用 user 角色：摘要"说给模型
    听的背景"，连续两条 user 消息在 OpenAI 协议下合法。

    压缩后仍超预算的情况（tail 本身巨大 / 摘要偏长）不再处理——
    紧随其后的 fit_context 滑窗兜底，单条消息过大照样 fail-fast（I3）。
    跨调用的滚动压缩是预期机制：压缩过的历史继续增长再次越线时，
    中段的旧占位会与新消息一起重摘要（旧占位在摘要源里标注为
    "此前摘要"）——上下文随会话增长持续收缩，靠的就是这个滚动。
    """
    if ratio is None:
        ratio = threshold()
    est = estimate_messages_tokens(messages)
    budget = context_budget(cfg)
    if est <= budget * ratio:
        return messages

    # system 前缀（与 fit_context 的 I2 保护同一对象，永不进摘要）
    head, i = [], 0
    while i < len(messages) and message_field(messages[i], "role") == "system":
        head.append(messages[i])
        i += 1

    # tail 起点：倒数第 keep_tail 条，往回退到非 tool 切分点。
    # 退而不进（只往列表头部方向找）：切分点向前挪只会把更多完整
    # 组留在 tail，永远不会拆开任何一组
    j = max(i, len(messages) - keep_tail)
    while j > i and message_field(messages[j], "role") == "tool":
        j -= 1
    middle = messages[i:j]
    tail = messages[j:]
    if not middle or all(
            isinstance(m, dict)
            and str(m.get("content", "")).startswith("[历史摘要]")
            for m in middle):
        # 两类"压无可压"：中段为空（用量集中在 system/单条消息上），或
        # 中段只剩上一轮的摘要占位（压缩后仍超阈值的病态场景——tail
        # 巨大）。后者绝不能把摘要再摘要一遍（复合失真），交给
        # fit_context 滑窗或 fail-fast
        return messages

    print(f"  [compact] est {est}/{budget} 超阈值（{ratio:.0%}），"
          f"压缩中段 {len(middle)} 条消息…")
    try:
        summary = summarize_messages(client, cfg, middle)
    except Exception as e:
        # F19：任何摘要失败（断连/限流/超时重试耗尽）都降级为
        # "本轮不压缩"——滑窗仍是兜底，压缩失败不能变成整轮失败
        print(f"  [compact] 压缩失败（{e}），跳过本轮压缩，滑动窗口兜底。")
        return messages
    if not summary:
        # 模型返回了空摘要：拿"[历史摘要] "替换全部中段等于销毁历史，
        # 同样按失败处理
        print("  [compact] 摘要为空，跳过本轮压缩，滑动窗口兜底。")
        return messages

    compacted = head + [{
        "role": "user",
        "content": f"[历史摘要] 更早的对话已被压缩成以下摘要：\n{summary}",
    }] + tail
    after = estimate_messages_tokens(compacted)
    print(f"  [compact] 压缩完成：{len(messages)} 条 → {len(compacted)} 条，"
          f"est {est} → {after}。")
    return compacted
