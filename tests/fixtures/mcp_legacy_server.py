"""最小 legacy 代 MCP server（2025-06-18 形状）——离线测试夹具。

手工冒烟（不经测试框架，直接喂一行 JSON）：
  echo '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}' | python tests/fixtures/mcp_legacy_server.py
预期输出一行 initialize 响应 JSON。

--silence 开关：对 server/discover 探测保持沉默——模拟不规范的旧 server
（不回 -32601 也不响应），逼 client 走超时回退路径（spec §6 分支③）。
--bad-result 开关：对 initialize 回字符串 result——逼 client 的 request 以 McpProtocolError 拒收（M4 的靶子）。
"""
import json
import sys
import threading
import time

# 钉死管道编码：中文 Windows 裸跑（无 PYTHONUTF8）时管道默认 GBK，
# 不钉死的话中文会两头乱码（stdout 出去的是 GBK 字节，进来的 UTF-8
# 被当 GBK 解）——两个方向都要钉
sys.stdout.reconfigure(encoding="utf-8")
sys.stdin.reconfigure(encoding="utf-8")

SERVER_INFO = {"name": "legacy-fixture", "version": "1.0.0"}

TOOLS = [
    {
        "name": "echo",
        "description": "原样返回输入文本（readOnly 工具）",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string", "description": "要回显的文本"}},
            "required": ["text"],
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "boom",
        "description": "恒以 isError 返回（工具级失败路径）",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "probe_client",
        "description": "向 client 发一个请求原语，回显 client 的回绝码",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _send(msg_id, result):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg_id,
                                 "result": result}, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _send_error(msg_id, code, message):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg_id,
                                 "error": {"code": code, "message": message}},
                                ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> None:
    silence = "--silence" in sys.argv
    flood = "--flood" in sys.argv
    garbage = "--garbage" in sys.argv
    bad_error = "--bad-error" in sys.argv
    bad_result = "--bad-result" in sys.argv
    garbage_done = False
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(msg, dict):
            continue                  # 非 object 行跳过（str 的 in 是子串匹配，会误判）
        if "method" not in msg:
            continue                      # 响应不会出现在 server 侧
        if msg.get("id") is None:
            continue                      # notification：默默消化
        method = msg["method"]
        msg_id = msg["id"]
        if flood:
            def _flood() -> None:
                # 灌 3s notification（0.05s × 60 条）后闭嘴——client 的
                # 超时窗口若被非匹配项反复重置就永远等不到头（I1 的靶子）
                for _ in range(60):
                    sys.stdout.write(json.dumps(
                        {"jsonrpc": "2.0", "method": "notifications/flood"}) + "\n")
                    sys.stdout.flush()
                    time.sleep(0.05)
            threading.Thread(target=_flood, daemon=True).start()
            continue                      # 请求本身永不回答
        if garbage and not garbage_done:
            # 首个请求先吐一行非 JSON——client 读线程坏行分类的钉子（M3）
            sys.stdout.write("this line is not json\n")
            sys.stdout.flush()
            garbage_done = True
        if method == "initialize":
            if bad_result:
                # M4 的靶子：result 是字符串不是对象——client 的 request
                # 必须以 McpProtocolError 收场而非把裸 str 传给调用方
                sys.stdout.write(json.dumps(
                    {"jsonrpc": "2.0", "id": msg_id, "result": "boom-string"}) + "\n")
                sys.stdout.flush()
                continue
            if bad_error:
                # M2 的靶子：error 是字符串不是对象——client 必须以
                # McpProtocolError 收场而非裸 AttributeError
                sys.stdout.write(json.dumps(
                    {"jsonrpc": "2.0", "id": msg_id, "error": "boom-string"}) + "\n")
                sys.stdout.flush()
                continue
            _send(msg_id, {"protocolVersion": "2025-06-18",
                           "capabilities": {"tools": {}},
                           "serverInfo": SERVER_INFO})
        elif method == "tools/list":
            # 故意先推一条 notification 再回响应——测 client 的 id 配对与
            # notification 跳过（规范允许 server 在响应前任意插通知）
            sys.stdout.write(json.dumps(
                {"jsonrpc": "2.0", "method": "notifications/tools/list_changed"}) + "\n")
            sys.stdout.flush()
            _send(msg_id, {"tools": TOOLS})
        elif method == "tools/call":
            params = msg.get("params") or {}
            if params.get("name") == "probe_client":
                # 先向 client 发一个请求（client 原语——按 spec §9 应被
                # -32601 回绝），收回绝后把回绝码回显进工具结果
                sys.stdout.write(json.dumps(
                    {"jsonrpc": "2.0", "id": 77,
                     "method": "sampling/createMessage", "params": {}}) + "\n")
                sys.stdout.flush()
                reply = json.loads(sys.stdin.readline())
                code = (reply.get("error") or {}).get("code")
                _send(msg_id, {"content": [{"type": "text",
                                            "text": f"probe={code}"}],
                               "isError": False})
            elif params.get("name") == "boom":
                _send(msg_id, {"content": [{"type": "text", "text": "boom 炸了"}],
                               "isError": True})
            else:
                text = (params.get("arguments") or {}).get("text", "")
                _send(msg_id, {"content": [{"type": "text", "text": text}],
                               "isError": False})
        elif method == "server/discover":
            if silence:
                continue                  # 沉默：超时回退路径的靶子
            _send_error(msg_id, -32601, "Method not found")
        else:
            _send_error(msg_id, -32601, "Method not found")


if __name__ == "__main__":
    main()
