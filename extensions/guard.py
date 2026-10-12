"""guard —— 示例扩展：bash 危险命令拦截（v0.9 随库发布）。

这是 Extensions 机制"形态 B 事件钩子 + block 语义"的最小真实用例：
不改任何内核代码，一个 setup() 就给 bash 工具加了一道策略门。

演示要点（与素材库 7.6 对应）：
- tool_call 钩子在 execute_tool 的**确认门之前**触发——被拦截的命令
  连弹确认框的机会都没有，用户不会被无意义的 y/N 打扰
- block 用 ExtensionBlock(reason) 抛出，reason 会被内核作为**工具结果
  回填给模型**（I18）——模型知道被拦以及为什么，可以调整方案，而不是
  看到一个裸异常
- 对非 bash 工具返回 None（notify）——一个钩子函数可以只对感兴趣
  的事件子集表态

诚实说明：DANGEROUS_PATTERNS 是教学示意清单（子串匹配，可被变形绕过，
如引号/变量拼接）；生产级命令防护应做成可配置规则库（参考 Octop 的
tool_guard 允许/拒绝规则）。这里的重点是机制，不是清单的完备性。
"""
from extensions import ExtensionBlock

# 命令含这些子串即拦截（大小写不敏感）。匹配前统一转小写。
DANGEROUS_PATTERNS = (
    "rm -rf /",         # Unix：递归强删根目录
    "mkfs",             # Unix：格式化文件系统
    "dd if=",           # Unix：磁盘直写
    "> /dev/sda",       # Unix：设备直写
    "format ",          # Windows：格式化盘符
    "rd /s /q c:\\",    # Windows：递归删 C 盘
    "diskpart",         # Windows：磁盘分区工具
)


def setup(api):
    """订阅 tool_call 事件：bash 命令含危险模式时 block，其余放行。"""

    def guard_tool_call(arguments, name):
        # 回调签名 (arguments, name)：arguments 是工具入参字典（可 transform
        # ——本扩展只观察不修改），name 是工具名
        if name != "bash":
            return None   # notify：非 bash 工具不表态
        command = str(arguments.get("command", "")).lower()
        for pat in DANGEROUS_PATTERNS:
            if pat in command:
                raise ExtensionBlock(
                    f"命令包含危险模式「{pat}」，已被 guard 扩展拦截。"
                    f"如确有需要，请向用户说明意图，由用户手动执行。")
        return None   # notify：放行，参数原样

    api.on("tool_call", guard_tool_call)
