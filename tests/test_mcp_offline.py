"""v0.15 MCP 客户端离线单测——夹具 server 真 spawn、真 stdio 管道。

双跑惯例：pytest tests/test_mcp_offline.py -q
         或 PYTHONUTF8=1 python tests/test_mcp_offline.py
（__main__ 块逐个跑全部 test_ 函数，PASS/FAIL 汇总，非零退出码表失败。
因此本文件刻意不用 pytest 专属设施——fixture/tmp_path/capsys 一概不用，
隔离用显式调用 mcp._reset_for_test()，临时目录用 tempfile。
顶部的 commands/extensions/soul/tools import 与 FIXTURES/LEGACY_SERVER/
SILENT_SERVER/MODERN_SERVER 常量为 Task 3+（夹具 server 与会话联测）预留，
Task 2 阶段未用到，勿当死代码清理。）
"""
import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))   # standalone 双跑的 import 路径

import commands
import extensions
import mcp
import soul
import tools

FIXTURES = Path(__file__).parent / "fixtures"
LEGACY_SERVER = [sys.executable, str(FIXTURES / "mcp_legacy_server.py")]
SILENT_SERVER = [sys.executable, str(FIXTURES / "mcp_legacy_server.py"), "--silence"]
MODERN_SERVER = [sys.executable, str(FIXTURES / "mcp_modern_server.py")]


def _write_config(servers: dict) -> Path:
    """写一个临时 .mcp.json 返回路径（测试间互不污染）。"""
    td = tempfile.mkdtemp(prefix="mcp_test_")
    p = Path(td) / ".mcp.json"
    p.write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")
    return p


# ── 配置解析（Task 2）──────────────────────────────────────────

def test_load_config_missing():
    # 不存在的路径 = MCP 整体关闭（零开销语义，spec §5）
    assert mcp.load_config(Path("Z:/definitely/not/here/.mcp.json")) == {}


def test_load_config_ok():
    p = _write_config({"fetch": {"command": "uvx", "args": ["mcp-server-fetch"],
                                 "env": {"K": "V"}}})
    cfg = mcp.load_config(p)
    assert cfg["fetch"]["command"] == "uvx"
    assert cfg["fetch"]["args"] == ["mcp-server-fetch"]
    assert cfg["fetch"]["env"] == {"K": "V"}
    assert cfg["fetch"]["cwd"] is None


def test_load_config_malformed_json():
    td = tempfile.mkdtemp(prefix="mcp_test_")
    p = Path(td) / ".mcp.json"
    p.write_text("{oops", encoding="utf-8")
    try:
        mcp.load_config(p)
        assert False, "畸形 JSON 必须抛 McpConfigError"
    except mcp.McpConfigError:
        pass


def test_load_config_entry_without_command():
    p = _write_config({"x": {"args": []}})
    try:
        mcp.load_config(p)
        assert False, "缺 command 必须抛 McpConfigError"
    except mcp.McpConfigError:
        pass


def test_load_config_args_not_list():
    # 手写配置忘加方括号：args 是字符串。若不设防会被迭代成单字符列表，
    # 错误推迟到 spawn 阶段才费解爆出（评审实测复现）。
    p = _write_config({"x": {"command": "uvx", "args": "mcp-server-fetch"}})
    try:
        mcp.load_config(p)
        assert False, "args 为字符串必须抛 McpConfigError"
    except mcp.McpConfigError:
        pass


def test_load_config_args_null():
    # "args": null 若不设防会裸抛 TypeError 逃出 load_config，
    # 绕过 McpConfigError→警告 翻译路径，崩主程序。
    p = _write_config({"x": {"command": "uvx", "args": None}})
    try:
        mcp.load_config(p)
        assert False, "args 为 null 必须抛 McpConfigError"
    except mcp.McpConfigError:
        pass


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception as e:
                failed += 1
                print(f"FAIL {name}: {type(e).__name__}: {e}")
    sys.exit(1 if failed else 0)
