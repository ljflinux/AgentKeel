"""Extensions 机制（v0.9）——"加工具 / 改行为"从改源码降为装扩展。

素材库 7.6 的正式落地（对照研究 1/2 的直接输入）。设计走**进程内**路线
（Pi 式）：扩展就是被 import 进来的 Python 模块，拿到的是活对象回调——
全信任、高表达力。对照 Claude Code 的进程外 shell 钩子（最小接口、
声明式配置），取舍记录见素材库 7.6 对照研究 1。

两种扩展形态（Pi 的原始洞察，本项目各自的内置先例）：

1. **形态 A 能力注册**——向内核"添加"东西：
   - register_tool(schema, func, permission)：原子注册三张表（I17），
     双注册表 + 权限表一次写齐，消灭"加工具要改三处"的手动同步契约。
     subagent.register() 已重构为本函数的调用者——内置功能降格为
     "第一个扩展"，与第三方扩展走完全相同的通道
   - register_command(name, desc, handler)：REPL 斜杠命令注册表
     （main.COMMANDS）是合法落点，加命令 = 一次注册

2. **形态 B 事件钩子**——在内核的固定点"介入"流程。v0.9 最小集 5 个，
   每个都有内置先例对应（素材库 7.6 对照研究 1 的映射表）：

   | 事件                  | 触发点                        | 回调签名              | 支持语义          |
   |-----------------------|-------------------------------|-----------------------|-------------------|
   | session_start         | 启动注入完成后、REPL 开始前    | cb()                  | notify            |
   | before_llm_request    | react 每次调 LLM 前           | cb(messages)          | transform / block |
   | tool_call             | execute_tool 确认门之前       | cb(arguments, name)   | transform / block |
   | after_tool_result     | L1 截断之后、回填模型之前     | cb(result, name)      | transform         |
   | session_end           | 退出归档之后                  | cb()                  | notify            |

语义三级（返回值约定）：
- **notify**——返回 None，仅观察，流程原样继续
- **transform**——返回新值替换输入；多扩展按注册顺序（= 文件名排序）
  链式改写，前一个的输出是后一个的输入
- **block**——抛 ExtensionBlock(reason) 短路整个链。reason 必须送达
  该看见的一方（不变量 I18）：tool_call 拦截 → reason 作为工具结果回
  模型；before_llm_request 拦截 → reason 作为本轮回答。这是本项目
  F8"拦截必须给模型可消化的反馈"原则的制度化，与 Claude Code hooks
  的 exit-2-stderr 机制殊途同归

异常隔离（不变量 I16，内核存活）：扩展代码不可信——setup() 抛异常只
跳过该扩展；回调抛异常降级为 notify 并告警一行，原流程绝不中断。
ExtensionBlock 是唯一允许穿透的异常（它是语义，不是故障）。

诚实边界：钩子只埋 react 内核——plan 内核与 compaction 摘要器不埋
（基础设施不是推理）；SubAgent 共享同一循环，钩子对它们同样生效
（Shared Runtime：策略对全部角色一致）。

发现机制：extensions/ 目录按文件名排序 importlib 加载，每个模块暴露
setup(api)；目录不存在 = 零扩展零开销（AC16）。扩展自己的 import 在
exec 时解析，此时本模块已加载完毕，`from extensions import ...` 无环。
"""
import importlib.util
from pathlib import Path

import tools

EXTENSIONS_DIR = Path(__file__).parent / "extensions"

# 合法事件集：on() 注册时校验，拼错事件名在 setup 阶段就炸（fail-fast），
# 而不是装上线后每次事件都静默不触发
EVENTS = {
    "session_start",
    "before_llm_request",
    "tool_call",
    "after_tool_result",
    "session_end",
}


class ExtensionBlock(Exception):
    """block 语义的载体。reason 是给"该看见的一方"的反馈文案（I18），
    不是给开发者的错误信息——所以要写成模型/用户能读懂的话。"""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class ExtensionAPI:
    """交给每个扩展的 API 句柄。扩展只看得到这一层接口——内核的
    三张表、钩子注册表都不直接暴露（能力边界收在 API 形状里）。"""

    def __init__(self, name: str, commands: dict | None = None):
        self.name = name
        self._commands = commands   # REPL 命令注册表（main 传入），None = 未挂载

    # ── 形态 A：能力注册 ────────────────────────────────────────────
    def register_tool(self, schema: dict, func, permission: str = "execute") -> None:
        """把一个工具原子注册进全局三张表（不变量 I17）。

        schema["function"]["name"] 是唯一键，重名注册幂等跳过（重入保护
        ——原 subagent.register() 的防重入语义收编于此）。permission 缺省
        "execute"：扩展工具默认最严——v0.5"未登记按最严对待"的老原则
        前移到注册时刻；execute 级恒需人工确认（I9），AUTO_APPROVE 对它
        无效，所以装一个来路不明的扩展也不会静默获得免确认的危险工具。
        """
        name = schema["function"]["name"]
        if any(t["function"]["name"] == name for t in tools.TOOL_SCHEMA):
            return
        tools.TOOL_SCHEMA.append(schema)
        tools.TOOL_FUNCTIONS[name] = func
        tools.TOOL_PERMISSION[name] = permission
        tools._TOOL_ORIGIN[name] = self.name   # v0.10：来源登记（/status 投影）

    def register_command(self, name: str, description: str, handler) -> None:
        """注册 REPL 斜杠命令（handler 签名 (client, cfg, history)，
        返回 "quit" 退出——与内置 COMMANDS 约定一致）。/help 的列表即
        注册表，扩展注册的命令自动出现在帮助里。"""
        if self._commands is None:
            print(f"[ext:{self.name}] 警告：REPL 命令表未挂载，"
                  f"register_command({name!r}) 被忽略")
            return
        self._commands[name] = (description, handler)

    # ── 形态 B：事件钩子 ────────────────────────────────────────────
    def on(self, event: str, callback) -> None:
        """订阅生命周期事件。注册顺序 = 触发顺序（发现机制按文件名
        排序 import，因此同目录下扩展的先后是确定性的）。"""
        if event not in EVENTS:
            raise ValueError(f"未知事件 {event!r}（可用：{sorted(EVENTS)}）")
        _hooks.setdefault(event, []).append((self.name, callback))


# 钩子注册表：事件名 → [(扩展名, callback), ...]。模块级而非 API 实例级——
# 内核（react/main）按事件名分发，不该关心是哪个扩展订的
_hooks: dict[str, list] = {}

# 内置功能的注册通道：subagent.register() 经它注册 delegate——
# "内置降格为第一个扩展"，走与第三方扩展完全相同的路径
builtin = ExtensionAPI("builtin")

# 本次进程成功加载的扩展名（v0.10 /status 的投影源——load_all 的留痕）。
# 是"加载成功的记录"不是"目录内容的快照"：加载失败的扩展不在此列
_loaded: list[str] = []


def loaded_names() -> list[str]:
    """本次进程成功加载的扩展名（/status 投影源）。"""
    return list(_loaded)


def hook_owners() -> dict[str, list[str]]:
    """事件 → 订阅扩展名列表（按注册顺序）——/status 的钩子投影源。
    只报"谁订了什么"，回调本体不外泄：内核之外的代码没有调用回调的
    合法场景（分发语义归 emit/transform）。"""
    return {ev: [name for name, _ in cbs] for ev, cbs in _hooks.items()}


def emit(event: str, *args) -> None:
    """notify 语义分发：顺序调用全部回调，返回值一律丢弃。"""
    for ext_name, cb in _hooks.get(event, []):
        try:
            cb(*args)
        except Exception as e:
            # I16：回调故障降级为告警，不中断内核（KeyboardInterrupt 是
            # BaseException 不在此列——Ctrl+C 语义是取消，不是故障）
            print(f"  [ext:{ext_name}] {event} 回调异常"
                  f"（{type(e).__name__}: {e}），已忽略")


def transform(event: str, value, *args):
    """transform / block 语义分发：链式改写 value。

    - 回调返回 None = 不改写（notify）；返回新值 = 替换，继续进下一个回调
    - ExtensionBlock 原样穿透——block 的落点（回模型 / 作回答）由内核
      调用处决定，本函数不越权
    - 其他异常 = I16 降级：告警后该回调视同 notify
    """
    for ext_name, cb in _hooks.get(event, []):
        try:
            out = cb(value, *args)
        except ExtensionBlock:
            raise
        except Exception as e:
            print(f"  [ext:{ext_name}] {event} 回调异常"
                  f"（{type(e).__name__}: {e}），已忽略")
            continue
        if out is not None:
            value = out
    return value


def discover(directory: Path = EXTENSIONS_DIR) -> list[Path]:
    """发现候选扩展：目录不存在返回空（AC16 零扩展零开销）；
    下划线开头视为私有辅助模块不加载；文件名排序保证加载顺序确定。"""
    if not directory.is_dir():
        return []
    return sorted(p for p in directory.glob("*.py")
                  if not p.name.startswith("_"))


def load_all(commands: dict, directory: Path = EXTENSIONS_DIR) -> list[str]:
    """发现并加载全部扩展，返回成功加载的名字列表。

    每个扩展拿到独立的 ExtensionAPI（name = 文件名）；setup 抛任何异常
    都只跳过该扩展（I16）——一个坏扩展不能拖死整个内核的启动。
    """
    loaded = []
    for path in discover(directory):
        name = path.stem
        try:
            # 模块名加前缀防与真实模块撞名；importlib 按路径加载，
            # extensions/ 不需要在 sys.path 上
            spec = importlib.util.spec_from_file_location(
                f"agentkeel_ext_{name}", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            setup = getattr(module, "setup", None)
            if callable(setup):
                setup(ExtensionAPI(name, commands))
            loaded.append(name)
            _loaded.append(name)
            print(f"[extensions] 已加载扩展：{name}")
        except Exception as e:
            print(f"[extensions] 警告：扩展 {name} 加载失败"
                  f"（{type(e).__name__}: {e}），已跳过")
    return loaded


def _reset() -> None:
    """清空钩子注册表与加载留痕（单测隔离用，生产代码不调用）。"""
    _hooks.clear()
    _loaded.clear()
