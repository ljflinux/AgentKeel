"""MCP 客户端（v0.15）——手写最小双代 stdio 客户端。

设计文档：docs/superpowers/specs/2026-10-15-mcp-client-design.md
教材定位：协议时代协商（2026-07-28 无状态化 vs 2025-06-18 有状态）、
探测-回退（probe-and-fallback）、信任边界（hints 不是保证）。

分层（tests/test_structure_offline.py LAYERS）：本模块属组装层 L2——
load_tools 内部经 extensions.register_tool 三表原子注册（与 subagent
同款：内置功能走扩展通道），commands → mcp 为 L2 层内互依。

模块结构（自上而下，按任务逐段填充）：
    常量与异常 → 配置解析 → _Session（stdio 会话+双代握手）→ MCPManager
"""
