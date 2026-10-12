"""guard —— 示例扩展：bash 危险命令拦截（v0.9 随库发布，v0.10 收编清单）。

这是 Extensions 机制"形态 B 事件钩子 + block 语义"的最小真实用例：
不改任何内核代码，一个 setup() 就给 bash 工具加了一道策略门。

v0.10 变化：危险清单本体收编进内核 tools.check_dangerous——"免确认档位
（/approve all）下危险命令仍要被过滤"是项目级需求，而扩展是可卸载的
（删掉本文件就没了），安全底线不能住在可选件里。本扩展保留两级价值：
1. 演示形态 B 钩子 + block 语义（教学主体不变）
2. 在 execute_tool 的**确认门之前**触发——被拦截的命令连弹确认框的
   机会都没有；内核层在确认门后还会再拦一次，同一份清单两层防御
   （本扩展被删时内核层独立兜底）

演示要点（与素材库 7.6 对应）：
- block 用 ExtensionBlock(reason) 抛出，reason 会被内核作为**工具结果
  回填给模型**（I18）——模型知道被拦以及为什么，可以调整方案
- 对非 bash 工具返回 None（notify）——一个钩子函数可以只对感兴趣
  的事件子集表态；扩展组合内核能力（import tools）是合法且常见的形态

诚实说明：正则清单挡不住变形（引号拼接/变量间接），它是一道"防手滑"
的闸，不是安全边界本身——详见 tools.DANGEROUS_RULES 的注释。
"""
from extensions import ExtensionBlock
from tools import check_dangerous


def setup(api):
    """订阅 tool_call 事件：bash 命令命中危险清单时 block，其余放行。"""

    def guard_tool_call(arguments, name):
        # 回调签名 (arguments, name)：arguments 是工具入参字典（可 transform
        # ——本扩展只观察不修改），name 是工具名
        if name != "bash":
            return None   # notify：非 bash 工具不表态
        command = str(arguments.get("command", ""))
        reason = check_dangerous(command)
        if reason:
            # reason 里带上命令原文：拦截反馈要能让模型与用户一眼对上
            # "是哪条命令、踩了哪条规则"（I18）
            raise ExtensionBlock(
                f"命令「{command}」命中危险模式（{reason}），"
                f"已被 guard 扩展在确认门前拦截。"
                f"如确有需要，请向用户说明意图，由用户手动执行。")
        return None   # notify：放行，参数原样

    api.on("tool_call", guard_tool_call)
