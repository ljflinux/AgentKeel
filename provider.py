"""Provider 层（v0.3）：配置驱动的多厂商 LLM 接入 + 上下文窗口守卫。

v0.2 及之前的问题：
- client 创建散落在各入口（绑定智谱 zai SDK），换厂商 = 改代码
- 上下文窗口是模型属性，代码里却没有这个概念，超窗只会得到一个晦涩的 API 错误

v0.3 的方案：
- openai SDK 作为协议层：凡 OpenAI 兼容端点（智谱/DeepSeek/Moonshot/Ollama/vLLM...）
  共用同一个客户端，厂商差异全部收敛到 .env 配置
- 窗口三级解析：.env LLM_CONTEXT_WINDOW > MODEL_REGISTRY > 保守兜底 8192
- 超窗处理：先滑动窗口裁剪（保持 tool_call_id 成对），仍超则显式报错

已知平台行为（2026-10-08 实测 + 用户确认）：
- GLM Coding 端点会把非 GLM-5.3 系列的模型请求统一路由到 GLM-5.3-Flash（200K）。
  即配置的模型名只是"请求名"，实际窗口以路由结果为准——拿不准就显式配置
  LLM_CONTEXT_WINDOW。
"""
import os
import time

from dataclasses import dataclass

from dotenv import load_dotenv
import openai
from openai import OpenAI

from console import Spinner, is_verbose   # v0.11：等待动画与安静模式开关

# 仅登记核实过官方文档的模型（docs.bigmodel.cn「模型概览」，2026-10-08 核对）。
# 未登记的模型走保守兜底值——窗口宁小勿大，或直接在 .env 显式配置 LLM_CONTEXT_WINDOW。
MODEL_REGISTRY: dict[str, int] = {
    "glm-5.3": 1_000_000,       # 1M 窗口（用户确认，2026-10-08）
    "glm-5.3-flash": 200_000,   # coding 端点的实际服务模型（非 5.3 请求均路由至此）
    "glm-5.1": 200_000,
    "glm-5": 200_000,
    "glm-5-turbo": 200_000,
    "glm-4.7": 200_000,
    "glm-4.7-flash": 200_000,
    "glm-4.7-flashx": 200_000,
    "glm-4.6": 200_000,
    "glm-4.5-air": 128_000,
    "glm-4.5-flash": 128_000,
    "glm-4-flash": 128_000,
    "glm-4-long": 1_000_000,
}
DEFAULT_CONTEXT_WINDOW = 8_192   # 未登记模型的兜底值：宁可保守
OUTPUT_RESERVE = 4_096           # 给模型回复预留的空间


class ContextWindowExceededError(RuntimeError):
    """滑动窗口裁剪后仍超出预算（通常是单条消息过大）。"""


@dataclass
class ProviderConfig:
    """一次 LLM 接入所需的全部配置。"""

    provider: str          # 逻辑名（展示用）：zhipu / deepseek / local(ollama/vllm)...
    api_key: str
    base_url: str
    model: str
    context_window: int    # 该模型的上下文窗口（token）
    timeout: float | None = None   # 【v0.9】单次调用超时秒数；None = SDK 默认 600s


def _infer_provider(base_url: str) -> str:
    """从 base_url 猜逻辑名，仅供日志展示。"""
    host = base_url.split("//")[-1].split("/")[0]
    if "bigmodel" in host:
        return "zhipu"
    if "deepseek" in host:
        return "deepseek"
    if "moonshot" in host:
        return "moonshot"
    if "openai" in host:
        return "openai"
    if host.startswith(("localhost", "127.0.0.1")) or ":11434" in host:
        return "local(ollama/vllm)"
    return "openai-compatible"


def load_provider_config() -> ProviderConfig:
    """从 .env 读取 provider 配置。

    新键 LLM_* 优先；读不到时回退旧键 ZHIPUAI_*/ZAI_BASE_URL（v0.2 兼容）。
    """
    load_dotenv()

    api_key = os.getenv("LLM_API_KEY") or os.getenv("ZHIPUAI_API_KEY") or ""
    base_url = (os.getenv("LLM_BASE_URL") or os.getenv("ZAI_BASE_URL")
                or "https://open.bigmodel.cn/api/paas/v4")
    model = (os.getenv("LLM_MODEL") or os.getenv("ZHIPUAI_MODEL")
             or "glm-4-flash")

    # 窗口三级解析：显式配置 > 注册表 > 保守兜底
    window_env = os.getenv("LLM_CONTEXT_WINDOW", "").strip()
    if window_env:
        context_window = int(window_env)
    else:
        context_window = MODEL_REGISTRY.get(model.lower(), DEFAULT_CONTEXT_WINDOW)

    is_local = "localhost" in base_url or "127.0.0.1" in base_url
    if not api_key and not is_local:
        # 本地端点（Ollama/vLLM）不需要 key；云端缺 key 直接报错
        raise RuntimeError(
            "请在 .env 中设置 LLM_API_KEY（或旧键 ZHIPUAI_API_KEY），参考 .env.example"
        )

    # LLM_TIMEOUT（v0.9 捎带）：软断网下的挂死出口。SDK 默认读超时 600s，
    # 配合 chat_completion 的 3 次重试 = 30 分钟才报错——长任务生成慢是真
    # 需要 600s，但网络已死时等满三次纯属浪费。APITimeoutError 已在重试
    # 清单里，调小总时长即可，零新增故障路径。非法值显式告警后回退
    # SDK 默认——静默回退会让人以为配置生效了
    timeout = None
    raw_timeout = os.getenv("LLM_TIMEOUT", "").strip()
    if raw_timeout:
        try:
            timeout = float(raw_timeout)
            if timeout <= 0:
                raise ValueError
        except ValueError:
            print(f"[警告] LLM_TIMEOUT='{raw_timeout}' 不是正数，"
                  f"用 SDK 默认 600s。")
            timeout = None

    return ProviderConfig(
        provider=_infer_provider(base_url),
        api_key=api_key or "EMPTY",   # openai SDK 要求非空；本地端点用占位符
        base_url=base_url,
        model=model,
        context_window=context_window,
        timeout=timeout,
    )


def create_client(cfg: ProviderConfig) -> OpenAI:
    """唯一的 SDK 触点：换厂商只动配置，不动这行代码。

    cfg.timeout 有值时传给 SDK（openai 的 client.timeout 即单请求总超时）；
    超时抛 APITimeoutError，走 chat_completion 的瞬态重试清单。
    """
    kwargs = {"api_key": cfg.api_key, "base_url": cfg.base_url}
    if cfg.timeout:
        kwargs["timeout"] = cfg.timeout
    return OpenAI(**kwargs)


# ────────────────────────────────────────────────────────────────────────
# LLM 调用收口（v0.5 patch：修 SPEC F1「API 异常崩穿 REPL」）
#
# 背景实测（2026-10-09）：生成长脚本时连接等待响应头被中间网络设备掐断
# （SSL read 挂掉），openai SDK 包装为 APIConnectionError——此前四处调用点
# 均无处理，异常直接崩穿 REPL；且长生成期间（可达 1-2 分钟）零输出，
# 用户以为程序死了。本函数一并解决：进度可见 → 瞬态错误重试 → 最终失败
# 翻译成领域异常冒泡，由入口层兜底。
# ────────────────────────────────────────────────────────────────────────
LLM_MAX_ATTEMPTS = 3   # 总尝试次数（首次 + 2 次重试）
LLM_RETRY_WAIT = 2     # 秒；第 n 次重试前等待 LLM_RETRY_WAIT * n（线性退避）


class LLMUnavailableError(RuntimeError):
    """LLM 调用最终无法完成时的领域异常（重试耗尽，或确定性错误立即失败）。

    openai 的异常类型属于 SDK 细节，按 SPEC §8 隔离原则锁死在本层——
    内核（react/planner/executor）和入口只认识这一个领域异常，任何
    SDK 层故障最终都以它冒泡（入口据此兜底，REPL 不崩）。
    """


def chat_completion(client, cfg, messages, tools=None, temperature=None,
                    max_tokens=None):
    """统一的 LLM 调用入口：打印进度 → 瞬态错误重试 → 失败翻译为领域异常。

    为什么收口在 provider 层（而不在各调用点 try/except）：
    - react/planner/executor 共 4 处调用，各写一遍异常处理必然漂移
      （prompt 漂移的教训同理：同一件事只写一份）
    - openai 异常类型不得泄漏到业务层（SPEC §8：SDK 细节锁死 provider.py）
    - 每次调用打印一行进度与耗时——长生成期间用户看得见"程序活着"

    max_tokens（v0.10 patch）：输出 token 硬上限的协议标准字段，需要
    "输出必须有限"的调用点透传（如共享摘要器——推理模型的思考 token
    计入 completion，"200 字以内"的软约束实测压不住，见 compaction 模块）。
    None = 不传该字段，端点用默认值。

    只重试瞬态错误（断连/超时/5xx）。**不重试 429**：限流/余额不足是
    确定性错误（本项目还靠它实证端点计费边界，见 SPEC AC4），快速失败
    比干等三次更有信息量。

    v0.11 输出工程：等待期间由 Spinner 行内动画指示（替代此前的静态
    "调用中…"行——静态行打完终端照样几分钟没动静）。安静模式（/quiet）
    下动画文本更短、完成行折叠为一行紧凑对账；详细模式保留完整对账行。
    失败/重试行两种模式都打——错误即反馈，不随安静模式折叠。
    """
    last_error = None
    for attempt in range(1, LLM_MAX_ATTEMPTS + 1):
        started = time.time()
        try:
            kwargs = {"model": cfg.model, "messages": messages}
            if tools:
                kwargs["tools"] = tools
            if temperature is not None:
                kwargs["temperature"] = temperature
            if max_tokens is not None:
                kwargs["max_tokens"] = max_tokens
            # Spinner 文本本身承载"在干嘛"（模型名/第几次尝试）——TTY 下
            # 是动画行，非 TTY 下 Spinner 自动退化为静态一行（日志保留
            # "调用发生在何时"的记录），详细度只影响文本长短
            label = (f"[llm] {cfg.model} 思考中（第 {attempt}/{LLM_MAX_ATTEMPTS} 次）"
                     if is_verbose() else "思考中")
            with Spinner(label):
                response = client.chat.completions.create(**kwargs)
            # usage 是 API 事后返回的真实 token 数——本地估算的天然对账单
            #（估算宁高勿低，偏差多少每轮可见）。部分端点/流式场景不返回
            # usage，缺了就只报耗时
            usage = getattr(response, "usage", None)
            prompt_toks = getattr(usage, "prompt_tokens", None) if usage else None
            if prompt_toks is not None:
                # cache 命中数（v0.10）：支持前缀缓存的端点在
                # prompt_tokens_details.cached_tokens 里返回命中量——命中
                # 部分按缓存价计费（通常为全价的零头），这一行就是"缓存
                # 有没有生效"的直接对账单（v0.10 快照修复的效果可见化）。
                # 端点不返回时缺省不打印——与 usage 缺失同一纪律：容忍
                # 而非假设，不编造数字
                details = getattr(usage, "prompt_tokens_details", None)
                cached = getattr(details, "cached_tokens", None) if details else None
                cache_part = f" cache={cached}" if cached is not None else ""
                if is_verbose():
                    print(f"  [llm] 完成，耗时 {time.time() - started:.1f}s，"
                          f"prompt={prompt_toks}{cache_part}"
                          f" completion={getattr(usage, 'completion_tokens', '?')} tok")
                else:
                    # 安静模式：一行紧凑对账（token 数与缓存命中仍在——
                    # v0.10 的对账纪律不随安静模式消失，只折叠）
                    print(f"  [llm] {time.time() - started:.1f}s · "
                          f"prompt={prompt_toks}{cache_part} "
                          f"completion={getattr(usage, 'completion_tokens', '?')}")
            else:
                if is_verbose():
                    print(f"  [llm] 完成，耗时 {time.time() - started:.1f}s")
                else:
                    print(f"  [llm] {time.time() - started:.1f}s")
            return response
        except (openai.APIConnectionError,        # 断连/SSL 被掐/DNS 失败
                openai.APITimeoutError,            # SDK 读超时（默认 600s）
                openai.InternalServerError) as e:  # 5xx 服务端故障
            last_error = e
            if attempt < LLM_MAX_ATTEMPTS:
                wait = LLM_RETRY_WAIT * attempt
                print(f"  [llm] 调用失败（{type(e).__name__}），{wait}s 后重试…")
                time.sleep(wait)
        except openai.OpenAIError as e:
            # 确定性错误（429 限流/余额不足、401 认证失败、参数错误）：
            # 重试无意义——立即翻译冒泡，快速失败比干等三次更有信息量
            #（本项目还靠 429 实证端点计费边界，见 SPEC AC4）
            raise LLMUnavailableError(
                f"LLM 调用被拒绝，未重试（{type(e).__name__}: {e}）") from e

    raise LLMUnavailableError(
        f"LLM 连续 {LLM_MAX_ATTEMPTS} 次调用失败"
        f"（{type(last_error).__name__}: {last_error}）。请检查网络后重试。")


def estimate_tokens(text: str) -> int:
    """粗估 token 数：CJK 字符约 1 token/字，其余约 4 字符/token。

    只用于守卫（宁高勿低），不追求分词级精确。
    """
    if not text:
        return 0
    cjk = sum(1 for ch in text if ord(ch) > 0x2E7F)   # CJK 与全角区
    return cjk + (len(text) - cjk) // 4 + 1


def message_field(message, key, default=None):
    """兼容 dict（tool/user 消息）与 SDK 对象（assistant 消息）取字段。

    公开给 compaction 层（v0.8）：压缩器要遍历中段历史提取文本，
    面对的是同一种混合形状——"消息长什么样"的知识属于本层，
    不该在别处再抄一份。
    """
    if isinstance(message, dict):
        return message.get(key, default)
    return getattr(message, key, default)


def _message_tokens(message) -> int:
    """估算单条消息的 token：正文 + tool_calls 的函数名与参数 + 固定开销。"""
    text = message_field(message, "content") or ""
    for tc in (message_field(message, "tool_calls") or []):
        if isinstance(tc, dict):
            fn = tc.get("function") or {}
            text += fn.get("name", "") + (fn.get("arguments") or "")
        else:
            text += tc.function.name + (tc.function.arguments or "")
    return estimate_tokens(text) + 8   # 每条消息的固定开销（role 等）


def context_budget(cfg: ProviderConfig) -> int:
    """输入侧 token 预算：窗口减去给模型回复预留的空间。

    fit_context（L2 滑窗）与 compaction（v0.8 L3 压缩）共用这一个口径
    ——触发压缩的阈值和滑窗裁剪必须量同一把尺子，两处各算一套必然漂移
    （prompt 漂移的教训同理：同一件事只写一份）。
    """
    return cfg.context_window - min(OUTPUT_RESERVE, cfg.context_window // 4)


def estimate_messages_tokens(messages: list) -> int:
    """估算一组消息的总 token（守卫口径，宁高勿低）。"""
    return sum(_message_tokens(m) for m in messages)


def context_report(messages: list, cfg: ProviderConfig) -> str:
    """分门别类的上下文用量报表（v0.8 观测性——main 的 /context 命令）。

    纯投影函数：不维护任何额外状态，分类依据全部可从消息自身推导
    （role + 内容前缀）——"压缩是投影不是状态"（I14）的观测版，报表
    随时可从事实源重算，永不失真。类目百分比与进度条以 budget（输入
    侧口径）为分母——与压缩/滑窗的触发判断同一把尺子，报表里的 100%
    就是触发线。

    类目判据（顺序即优先级：占位消息也是 user 角色，必须先于
    "本轮输入"判定）：
      system prompt   role == system
      压缩占位        [历史摘要] 前缀（v0.8 L3 的替换物）
      滑窗占位        [系统提示 前缀（fit_context 的裁剪告知）
      工具往返        role == tool，或 assistant 携带 tool_calls
      本轮输入        列表最后一条 user
      历史问答        其余 user / assistant
    """
    # 最后一条 user 的下标——它是"本轮输入"，与其余问答分开看
    last_user = max((i for i, m in enumerate(messages)
                     if message_field(m, "role") == "user"), default=-1)

    names = ["system prompt", "压缩占位", "滑窗占位",
             "工具往返", "本轮输入", "历史问答"]
    toks = [0] * len(names)
    for i, m in enumerate(messages):
        role = message_field(m, "role")
        text = message_field(m, "content") or ""
        if role == "system":
            k = 0
        elif isinstance(text, str) and text.startswith("[历史摘要]"):
            k = 1
        elif isinstance(text, str) and text.startswith("[系统提示"):
            k = 2
        elif role == "tool" or (role == "assistant"
                                and message_field(m, "tool_calls")):
            k = 3
        elif i == last_user:
            k = 4
        else:
            k = 5
        toks[k] += _message_tokens(m)

    total = estimate_messages_tokens(messages)
    budget = context_budget(cfg)
    bar_w = 24
    lines = [f"[context] est {total} tok / budget {budget} tok"
             f"（窗口 {cfg.context_window}）—— {total / budget:.0%}"]
    for name, tok in zip(names, toks):
        if not tok:
            continue   # 没出现的类目不占行（Claude Code /context 同款）
        pct = tok / budget
        filled = min(bar_w, round(pct * bar_w))
        bar = "█" * filled + "·" * (bar_w - filled)
        lines.append(f"  {name:<14}{tok:>7} tok {pct:6.1%}  {bar}")
    return "\n".join(lines)


def fit_context(cfg: ProviderConfig, messages: list) -> list:
    """超窗守卫（设计笔记 5.2 的 L2 滑动窗口 + L4 显式失败）。

    1. 估算总 token，未超预算原样返回
    2. 超了 → 滑动窗口：保住 system 前缀，从最新往回保留放得下的消息；
       丢弃开头的孤儿 tool 消息（其配对的 assistant 已被裁掉），
       保证 tool_call_id 永远成对
    3. 裁完仍超（单条消息过大）→ 显式报错，给出三个关键数字
    """
    budget = context_budget(cfg)
    total = estimate_messages_tokens(messages)
    if total <= budget:
        return messages

    # 保住 system 前缀
    head, i = [], 0
    while i < len(messages) and message_field(messages[i], "role") == "system":
        head.append(messages[i])
        i += 1

    # 从最新往回保留
    kept, acc = [], sum(_message_tokens(m) for m in head)
    j = len(messages) - 1
    while j >= i:
        t = _message_tokens(messages[j])
        if acc + t > budget:
            break
        kept.append(messages[j])
        acc += t
        j -= 1
    kept.reverse()

    # 丢弃开头孤儿 tool 消息（配对的 assistant.tool_calls 已被裁掉）
    while kept and message_field(kept[0], "role") == "tool":
        kept.pop(0)

    if not kept:
        raise ContextWindowExceededError(
            f"上下文超窗且无法裁剪：est={total} budget={budget} "
            f"window={cfg.context_window}（单条消息可能过大）"
        )

    trimmed_n = len(messages) - len(head) - len(kept)
    if trimmed_n > 0:
        # 占位消息告诉模型历史被裁过（错误即反馈的友好版）；随后这行
        # 打印是屏幕侧的同一原则——此前 L2 触发完全静默，历史被扔了
        # 用户毫无感知。L3 压缩有 [compact] 行，L2 滑窗同样不能哑
        kept.insert(0, {
            "role": "user",
            "content": f"[系统提示：因上下文预算限制，较早的 {trimmed_n} 条消息已被裁剪]",
        })
        result = head + kept
        print(f"  [slide] 超预算（est {total} > budget {budget}），"
              f"滑动窗口裁掉最早 {trimmed_n} 条消息，"
              f"est {total} → {estimate_messages_tokens(result)}。")
        return result
    return head + kept
