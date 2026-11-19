"""v0.15 MCP 客户端离线单测——夹具 server 真 spawn、真 stdio 管道。

双跑惯例：pytest tests/test_mcp_offline.py -q
         或 PYTHONUTF8=1 python tests/test_mcp_offline.py
（__main__ 块逐个跑全部 test_ 函数，PASS/FAIL 汇总，非零退出码表失败。
因此本文件刻意不用 pytest 专属设施——fixture/tmp_path/capsys 一概不用，
隔离用显式调用 mcp._reset_for_test()，临时目录用 tempfile。
顶部的 commands/extensions/soul/subagent/tools import 与 FIXTURES/LEGACY_SERVER/
SILENT_SERVER/MODERN_SERVER/GARBAGE_SERVER/FLOOD_SERVER/BAD_ERROR_SERVER
常量为 Task 3+（夹具 server 与会话联测）预留，Task 2 阶段未用到，勿当死
代码清理。）
"""
import contextlib
import io
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))   # standalone 双跑的 import 路径

import commands
import extensions
import mcp
import soul
import subagent
import tools

FIXTURES = Path(__file__).parent / "fixtures"
LEGACY_SERVER = [sys.executable, str(FIXTURES / "mcp_legacy_server.py")]
SILENT_SERVER = [sys.executable, str(FIXTURES / "mcp_legacy_server.py"), "--silence"]
GARBAGE_SERVER = [sys.executable, str(FIXTURES / "mcp_legacy_server.py"), "--garbage"]
FLOOD_SERVER = [sys.executable, str(FIXTURES / "mcp_legacy_server.py"), "--flood"]
BAD_ERROR_SERVER = [sys.executable, str(FIXTURES / "mcp_legacy_server.py"), "--bad-error"]
BAD_RESULT_SERVER = [sys.executable, str(FIXTURES / "mcp_legacy_server.py"), "--bad-result"]
MODERN_SERVER = [sys.executable, str(FIXTURES / "mcp_modern_server.py")]
SLOW_MODERN_SERVER = [sys.executable, str(FIXTURES / "mcp_slow_modern_server.py")]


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


def test_load_config_cwd_not_string():
    # "cwd": 123 若不设防会原样透传给 Popen(cwd=...)——spawn 阶段裸抛
    # TypeError，既非传输层 OSError 也非 McpError，两层兜底都接不住，
    # 异常穿出 load_tools 崩启动（同 args null 的教训）。
    p = _write_config({"x": {"command": "uvx", "cwd": 123}})
    try:
        mcp.load_config(p)
        assert False, "cwd 为非字符串必须抛 McpConfigError"
    except mcp.McpConfigError:
        pass


# ── stdio 会话（Task 4）────────────────────────────────────────

def _session(cmd: list, **kw) -> "mcp._Session":
    """起一个指向夹具 server 的会话（cfg 用 load_config 的规范化形状）。"""
    s = mcp._Session("t", {"command": cmd[0], "args": cmd[1:],
                           "env": {}, "cwd": None}, **kw)
    s.start()
    return s


def test_transport_roundtrip_and_notification_skip():
    s = _session(LEGACY_SERVER)
    try:
        result = s.request("initialize", {"protocolVersion": "2025-06-18",
                                          "capabilities": {},
                                          "clientInfo": {"name": "x", "version": "1"}},
                           timeout=5.0)
        assert result["serverInfo"]["name"] == "legacy-fixture"
        # tools/list 故意先插一条 notification——id 配对必须跳过它不炸
        t = s.request("tools/list", timeout=5.0)
        assert any(x["name"] == "echo" for x in t["tools"])
    finally:
        s.stop()


def test_timeout_on_silence():
    # 注意打的是 server/discover——夹具只在 discover 分支沉默（这是
    # spec §6 分支③的靶子）；tools/list 在沉默模式照常响应
    s = _session(SILENT_SERVER)
    try:
        try:
            s.request("server/discover", timeout=0.5)
            assert False, "沉默 server 必须超时"
        except mcp.McpTimeout:
            pass
    finally:
        s.stop()


def test_jsonrpc_error_raises_protocol_error():
    s = _session(LEGACY_SERVER)
    try:
        try:
            s.request("no_such_method", timeout=5.0)
            assert False, "-32601 必须抛 McpProtocolError"
        except mcp.McpProtocolError as e:
            assert "-32601" in str(e)
    finally:
        s.stop()


def test_process_death_raises_protocol_error():
    s = _session(LEGACY_SERVER)
    s._proc.kill()
    s._proc.wait(timeout=3)
    try:
        s.request("initialize", {}, timeout=5.0)
        assert False, "进程已死必须抛 McpProtocolError 而非傻等超时"
    except mcp.McpProtocolError:
        pass
    finally:
        s.stop()


def test_notification_flood_cannot_starve_timeout():
    # I1 的靶子：queue.get 超时是单次调用级，非匹配项 continue 重置整窗——
    # 修前 --flood 连灌 3s，1.0s 预算被反复重置（探针实测可无限饥饿）；
    # 修后单调 deadline，1s 必须超时。夹具灌 3s 后闭嘴，红态也能自然收敛。
    s = _session(FLOOD_SERVER)
    try:
        t0 = time.monotonic()
        try:
            s.request("tools/list", timeout=1.0)
            assert False, "灌 notification 的 server 必须超时"
        except mcp.McpTimeout:
            pass
        assert time.monotonic() - t0 < 2.0, "超时窗口被 notification 重置了"
    finally:
        s.stop()


def test_bad_line_raises_protocol_error():
    # --garbage：首条响应前先吐一行非 JSON——读线程按坏行入队，request()
    # 必须以 McpProtocolError 收场（读线程分类学的钉子；现行代码已具备，
    # 本条是特征测试，红态预期 PASS）
    s = _session(GARBAGE_SERVER)
    try:
        try:
            s.request("initialize", {"protocolVersion": "2025-06-18",
                                     "capabilities": {},
                                     "clientInfo": {"name": "x", "version": "1"}},
                      timeout=5.0)
            assert False, "坏行必须抛 McpProtocolError"
        except mcp.McpProtocolError as e:
            assert ("非法" in str(e)) or ("非 JSON" in str(e)), \
                f"必须经坏行路径收场，实际消息：{e}"
    finally:
        s.stop()


def test_malformed_error_payload_raises_protocol_error():
    # --bad-error：error 载荷是字符串——修前 err.get 裸 AttributeError 逃逸
    s = _session(BAD_ERROR_SERVER)
    try:
        try:
            s.request("initialize", {"protocolVersion": "2025-06-18",
                                     "capabilities": {},
                                     "clientInfo": {"name": "x", "version": "1"}},
                      timeout=5.0)
            assert False, "畸形 error 载荷必须抛 McpProtocolError"
        except mcp.McpProtocolError as e:
            assert "boom-string" in str(e)
    finally:
        s.stop()


def test_request_after_stop_raises_protocol_error():
    # M1：stop() 置空 _proc 后再 request——修前裸 AttributeError 逃逸 F5
    s = _session(LEGACY_SERVER)
    s.stop()
    try:
        s.request("initialize", {}, timeout=1.0)
        assert False, "会话已关闭必须抛 McpProtocolError"
    except mcp.McpProtocolError:
        pass


def test_stop_with_shim_tree_returns_promptly():
    # C1 的钉子：npx/uvx 是 .cmd shim，进程树三层——修前 terminate 只杀
    # shim 层，孙进程活着持写端，读线程堵在 ReadFile，本线程 close(p.stdout)
    # 等同一把锁 → stop() 挂到孙进程退场（实测 >60s）。修后树杀秒回。
    # 孙进程睡 20s：红态本用例 ~17-20s 后 FAIL，绿态 <2s。
    td = tempfile.mkdtemp(prefix="mcp_shim_")
    shim = Path(td) / "shim.cmd"
    shim.write_text(f'@"{sys.executable}" -c "import time; time.sleep(20)"\r\n',
                    encoding="utf-8")
    s = _session([str(shim)])
    time.sleep(0.5)   # 让树长出来：terminate 必须输掉与 cmd.exe 拉起孙进程的
                      # 赛跑，否则旧 stop() 侥幸秒回，钉子咬不住缺陷（红态实测
                      # 探针：spawn 后 sleep 0.5s 再 terminate，close 阻塞 17.8s）
    try:
        t0 = time.monotonic()
        s.stop()
        elapsed = time.monotonic() - t0
        assert elapsed < 10.0, f"stop() 耗时 {elapsed:.1f}s——树杀未生效"
    finally:
        s.stop()


def test_request_rejects_non_dict_result():
    s = _session(BAD_RESULT_SERVER)
    try:
        try:
            s.request("initialize", timeout=5.0)
            assert False, "非 dict result 必须抛 McpProtocolError"
        except mcp.McpProtocolError as e:
            assert "非对象" in str(e)          # 锁路径专属文案
    finally:
        s.stop()


# ── legacy 握手（Task 5）──────────────────────────────────────

def test_legacy_handshake_shape():
    s = _session(LEGACY_SERVER)
    try:
        s._legacy_handshake()
        assert s.era == "legacy"
        assert s.protocol_version == "2025-06-18"
        assert s.server_info["name"] == "legacy-fixture"
    finally:
        s.stop()


# ── 双代握手状态机（Task 7）────────────────────────────────────

def test_handshake_modern_direct():
    s = _session(MODERN_SERVER)
    try:
        s.handshake()
        assert s.era == "modern"
        assert s.protocol_version == mcp.MODERN_VERSION
        assert s.server_info["name"] == "modern-fixture"
        assert s.capabilities["tools"] == {"listChanged": False}
    finally:
        s.stop()


def test_handshake_error_falls_back_to_legacy():
    # 规范的 legacy server 对 discover 回 -32601 → 立即回退，不等超时
    s = _session(LEGACY_SERVER, discover_timeout=2.0)
    t0 = time.monotonic()
    try:
        s.handshake()
        assert time.monotonic() - t0 < 1.0    # 即败回退：若退化成等满 2s 超时必越线
        assert s.era == "legacy"
        assert s.protocol_version == "2025-06-18"
    finally:
        s.stop()


def test_handshake_silence_falls_back_to_legacy():
    # 沉默的旧 server：discover 超时（0.6s 控测试时长）→ initialize 成功
    s = _session(SILENT_SERVER, discover_timeout=0.6)
    try:
        s.handshake()
        assert s.era == "legacy"
    finally:
        s.stop()


# ── 慢启动 modern server 的自愈（v0.17 patch，live uvx fetch 三连翻车）──

def test_discover_timeout_covers_slow_boots():
    """v0.17 patch：探测窗必须盖住 uvx/npx 在 Windows 上的真实启动耗时
    （温启 2-7s、冷启 10-30s，live 实测）——3s 的"极宽裕"假设被 uvx
    打破：超时窗口的宽度不是协议属性，是启动链属性。红态：对 3.0 证 FAIL。"""
    assert mcp.DISCOVER_TIMEOUT >= 10.0, mcp.DISCOVER_TIMEOUT


def test_handshake_slow_modern_self_heals():
    """uvx fetch 时间线浓缩复现：server 睡 1.2s（> 0.5s 探测窗）→ 误判
    legacy → initialize 被拒（-32022，server 亲口说在服务 modern 协议）
    → 自愈：重发 discover（此时 server 已醒，秒回）→ era=modern。
    旧状态机对这条路径直接上抛 McpProtocolError 标 failed——红态证 FAIL。"""
    s = _session(SLOW_MODERN_SERVER + ["1.2"], discover_timeout=0.5)
    try:
        s.handshake()
        assert s.era == "modern", (s.era, s.error)
        assert s.protocol_version == mcp.MODERN_VERSION
        assert s.server_info["name"] == "slow-modern-fixture"
    finally:
        s.stop()


def test_handshake_non_modern_rejection_propagates():
    """自愈分支的否决面：initialize 被拒但 code 不是 -32022（server 没
    声明自己是 modern）——照常上抛标 failed，不许把一切拒绝都当迟到。"""
    s = _session(SLOW_MODERN_SERVER + ["1.2", "-32000"], discover_timeout=0.5)
    try:
        try:
            s.handshake()
        except mcp.McpProtocolError:
            pass
        else:
            raise AssertionError("非 -32022 拒绝应上抛，不应自愈")
        assert s.era is None, s.era
    finally:
        s.stop()


# ── 工具发现与三表注册（Task 8）────────────────────────────────

def test_adapt_tool_levels():
    # readOnlyHint → read
    schema, level = mcp._adapt_tool("s", {"name": "a",
                                          "annotations": {"readOnlyHint": True}})
    assert level == "read"
    assert schema["function"]["name"] == "mcp__s__a"
    assert schema["type"] == "function"          # OpenAI 格式适配
    assert schema["function"]["parameters"]["type"] == "object"
    # 矛盾标注（readOnly + destructive 同时 true）→ 从严 execute
    _, lvl = mcp._adapt_tool("s", {"name": "b",
                                   "annotations": {"readOnlyHint": True,
                                                   "destructiveHint": True}})
    assert lvl == "execute"
    # 无标注 → write（从严需确认档，spec D5）
    _, lvl = mcp._adapt_tool("s", {"name": "c"})
    assert lvl == "write"


def test_adapt_tool_non_dict_annotations_tolerated():
    # 畸形 server 把 annotations 发成字符串——按无标注从严 write，不炸整表
    schema, level = mcp._adapt_tool("s", {"name": "x", "annotations": "oops"})
    assert level == "write"
    assert schema["function"]["name"] == "mcp__s__x"


def test_manager_loads_legacy_tools():
    p = _write_config({"t": {"command": sys.executable,
                             "args": [str(FIXTURES / "mcp_legacy_server.py")]}})
    registered = mcp.manager.load_tools(path=p)
    try:
        assert [x["function"]["name"] for x in registered] == \
            ["mcp__t__echo", "mcp__t__boom", "mcp__t__probe_client"]
        # 三表与来源全部就位（I17 原子注册的投影）
        assert "mcp__t__echo" in tools.TOOL_FUNCTIONS
        assert tools.TOOL_PERMISSION["mcp__t__echo"] == "read"    # readOnlyHint
        assert tools.TOOL_PERMISSION["mcp__t__boom"] == "write"   # 无标注从严
        assert tools._TOOL_ORIGIN["mcp__t__echo"] == "mcp"
        assert mcp.manager._routes["mcp__t__echo"] == ("t", "echo")   # 路由表：T9 call_tool 的命脉
        sess = mcp.manager.sessions["t"]
        assert sess.era == "legacy" and sess.error is None
    finally:
        mcp._reset_for_test()


def test_manager_failed_server_visible_not_fatal():
    p = _write_config({"nope": {"command": "definitely-not-a-real-cmd-xyz",
                                "args": []}})
    registered = mcp.manager.load_tools(path=p)
    try:
        assert registered == []
        s = mcp.manager.sessions["nope"]
        assert s.error                       # 失败原因可见（管理面不静默）
        assert s.era is None
    finally:
        mcp._reset_for_test()


def test_manager_config_error_disables_mcp():
    td = tempfile.mkdtemp(prefix="mcp_test_")
    p = Path(td) / ".mcp.json"
    p.write_text("{oops", encoding="utf-8")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        registered = mcp.manager.load_tools(path=p)
    assert registered == []
    assert "警告" in buf.getvalue()          # 一行警告，不崩主程序


# ── 工具执行路径（Task 9）──────────────────────────────────────

def _load_legacy_manager():
    """测试公共步：挂 legacy 夹具并断言连上（era=legacy）——连接失败
    在这里就炸，不把错误带到下游断言里变成谜语。"""
    mcp._reset_for_test()
    p = _write_config({"t": {"command": sys.executable,
                             "args": [str(FIXTURES / "mcp_legacy_server.py")]}})
    mcp.manager.load_tools(path=p)
    assert mcp.manager.sessions["t"].era == "legacy"


def test_call_roundtrip_via_execute_tool():
    _load_legacy_manager()
    try:
        # read 级免确认——execute_tool 走既有确认门管道（内核零改动）
        out = tools.execute_tool("mcp__t__echo", {"text": "你好"},
                                 allowed_tools={"mcp__t__echo"})
        assert out == "你好"
    finally:
        mcp._reset_for_test()


def test_call_is_error_returns_text():
    _load_legacy_manager()
    try:
        # boom 无标注 → write 级需确认：显式传 confirm（pytest 无 stdin，
        # 不传会落到 _default_confirm 的 input() 直接 ERROR）
        out = tools.execute_tool("mcp__t__boom", {},
                                 confirm=lambda _d, name, args: True,
                                 allowed_tools={"mcp__t__boom"})
        # F5：server 侧工具错误是模型要观察的事实——文本回填，不抛异常
        assert out.startswith("[MCP 工具错误]") and "boom 炸了" in out
    finally:
        mcp._reset_for_test()


def test_call_unknown_tool_returns_text():
    mcp._reset_for_test()
    out = mcp.manager.call_tool("mcp__ghost__x", {})
    assert out.startswith("[MCP 错误]")


def test_call_after_server_death_returns_text():
    _load_legacy_manager()
    try:
        sess = mcp.manager.sessions["t"]
        sess._proc.kill()
        sess._proc.wait(timeout=3)
        out = tools.execute_tool("mcp__t__echo", {"text": "hi"},
                                 allowed_tools={"mcp__t__echo"})
        assert out.startswith("[MCP 错误]") and "已退出" in out
        assert sess.error                       # 死亡回填：/mcp 必须能看到真相
    finally:
        mcp._reset_for_test()


def test_modern_call_stamps_meta():
    mcp._reset_for_test()
    p = _write_config({"m": {"command": sys.executable,
                             "args": [str(FIXTURES / "mcp_modern_server.py")]}})
    mcp.manager.load_tools(path=p)
    try:
        assert mcp.manager.sessions["m"].era == "modern"
        out = tools.execute_tool("mcp__m__echo", {"text": "hi"},
                                 allowed_tools={"mcp__m__echo"})
        # 夹具把请求 _meta 的 protocolVersion 戳回显——每请求盖章的端到端证明
        assert out == "hi [meta.pv=2026-07-28]"
    finally:
        mcp._reset_for_test()


def test_server_request_gets_32601_rejection():
    # server→client 的请求原语（spec §9/§11 边界）：-32601 回绝且会话不受扰
    # （夹具 probe_client 先发 sampling/createMessage 请求，再把收到的回绝码回显）
    _load_legacy_manager()
    try:
        out = tools.execute_tool("mcp__t__probe_client", {},
                                 confirm=lambda d, name, args: True,
                                 allowed_tools={"mcp__t__probe_client"})
        assert out == "probe=-32601"
    finally:
        mcp._reset_for_test()


# ── SubAgent 默认拒绝 MCP（Task 10，spec §7）──────────────────

class _NoWhitelist:
    allowed_tools = None            # 无白名单 soul（frontmatter 不写 tools:）


class _Whitelist:
    allowed_tools = ["mcp__t__echo", "read_file"]


class _WhitelistWithDelegate:
    allowed_tools = ["mcp__t__echo", "delegate"]    # 深度到顶时 delegate 必须被裁


def _register_fake_mcp_tool():
    schema = {"type": "function", "function": {
        "name": "mcp__t__echo", "description": "x",
        "parameters": {"type": "object", "properties": {}}}}
    extensions.ExtensionAPI("mcp").register_tool(schema, lambda a: "ok",
                                                 permission="read")


def test_tools_for_soul_default_denies_mcp():
    mcp._reset_for_test()
    try:
        _register_fake_mcp_tool()
        schema_out, funcs_out = soul.tools_for_soul(_NoWhitelist(), depth=0)
        # 现机制对无白名单 soul 返回全量双表——v0.15 起剥离 mcp__*（默认拒绝）。
        # 双表出自同一 names 集合的两条推导式——schema/函数两侧都钉，
        # 防未来只改一条推导式时另一侧悄悄漏回去。
        assert not any(t["function"]["name"].startswith("mcp__")
                       for t in schema_out)
        assert not any(n.startswith("mcp__") for n in funcs_out)
        assert "bash" in funcs_out               # 其余工具照旧全量
    finally:
        mcp._reset_for_test()   # 假工具不过夜——下游套件对三表精确数数


def test_tools_for_soul_whitelist_opts_in_mcp():
    mcp._reset_for_test()
    try:
        _register_fake_mcp_tool()
        schema_out, funcs_out = soul.tools_for_soul(_Whitelist(), depth=1)
        # 白名单显式写 mcp__ 名 → 放开；schema 侧同步钉死（同上，双表同源）
        assert any(t["function"]["name"] == "mcp__t__echo" for t in schema_out)
        assert "mcp__t__echo" in funcs_out
        assert "read_file" in funcs_out          # 非 mcp 对照项行为不变
    finally:
        mcp._reset_for_test()


def test_tools_for_soul_whitelist_mcp_survives_max_depth():
    # 深度到顶只裁 delegate、白名单已放行的 mcp 不受波及——白名单裁剪与
    # 深度裁剪两步过滤相互独立，动其中一步不能扰动另一步的结论。
    # delegate 平时不在三表（subagent 运行期才注册）——本用例自注册自还原
    # （v0.13 教训），mcp._reset_for_test 只摘 mcp__*，摘不动它。
    mcp._reset_for_test()
    saved = (list(tools.TOOL_SCHEMA), dict(tools.TOOL_FUNCTIONS),
             dict(tools.TOOL_PERMISSION), dict(tools._TOOL_ORIGIN))
    try:
        _register_fake_mcp_tool()
        subagent.register()
        _, funcs_out = soul.tools_for_soul(
            _WhitelistWithDelegate(), depth=soul.max_subagent_depth())
        assert "delegate" not in funcs_out       # 到顶就裁，白名单写了也不给
        assert "mcp__t__echo" in funcs_out       # 白名单已放行的 mcp 与深度无关
    finally:
        tools.TOOL_SCHEMA[:] = saved[0]
        tools.TOOL_FUNCTIONS.clear()
        tools.TOOL_FUNCTIONS.update(saved[1])
        tools.TOOL_PERMISSION.clear()
        tools.TOOL_PERMISSION.update(saved[2])
        tools._TOOL_ORIGIN.clear()
        tools._TOOL_ORIGIN.update(saved[3])
        mcp._reset_for_test()


# ── /mcp 命令与状态投影（Task 11）──────────────────────────────

def test_mcp_command_registered():
    assert "/mcp" in commands.COMMANDS


def test_status_report_lists_servers_and_tools():
    _load_legacy_manager()
    try:
        out = mcp.status_report()
        assert "legacy" in out and "mcp__t__echo" in out
        assert "read" in out                       # 每工具带安全级别（spec §8）
        detail = mcp.status_report("t")
        assert "legacy-fixture" in detail          # serverInfo 可见
        assert "原样返回" in detail                # 工具 schema 摘要可见（spec §8）
        assert mcp.status_report("ghost").startswith("server ghost")
    finally:
        mcp._reset_for_test()


def test_status_report_empty():
    mcp._reset_for_test()
    assert "无已连接" in mcp.status_report()       # 管理面不静默


def test_mcp_command_handler_prints():
    _load_legacy_manager()
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            commands.COMMANDS["/mcp"][1](None, None, [], "")
        assert "mcp__t__echo" in buf.getvalue()
    finally:
        mcp._reset_for_test()


def test_status_report_lists_failed_server():
    p = _write_config({"nope": {"command": "definitely-not-a-real-cmd-xyz",
                                "args": []}})
    mcp.manager.load_tools(path=p)
    try:
        assert "nope · failed" in mcp.status_report()
        assert "未协商" in mcp.status_report("nope")
    finally:
        mcp._reset_for_test()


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
