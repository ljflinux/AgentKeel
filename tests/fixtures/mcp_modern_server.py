"""最小 modern 代 MCP server（2026-07-28 形状）——离线测试夹具。

server/discover 响应形状对照 spec §2.2：supportedVersions / capabilities /
ttlMs / _meta 里的 serverInfo。tools/call 会把请求 _meta 里的
protocolVersion 戳回显进结果文本——client 是否每请求盖章，一测便知。

手工冒烟（不经测试框架，直接喂一行 JSON）：
  echo '{"jsonrpc":"2.0","id":1,"method":"server/discover","params":{}}' | python tests/fixtures/mcp_modern_server.py
  echo '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"echo","arguments":{"text":"你好"},"_meta":{"io.modelcontextprotocol/protocolVersion":"2026-07-28"}}}' | python tests/fixtures/mcp_modern_server.py
预期：前者回一行 discover 响应（supportedVersions/_meta.serverInfo）；后者文本带 [meta.pv=2026-07-28] 戳。
"""
import json
import sys

# 钉死管道编码（理由同 legacy 夹具）：不钉死中文两头乱码——
# stdout 出去的编码、stdin 进来的解码，两个方向都要钉
sys.stdout.reconfigure(encoding="utf-8")
sys.stdin.reconfigure(encoding="utf-8")

SERVER_INFO = {"name": "modern-fixture", "version": "1.0.0"}
PV = "io.modelcontextprotocol/protocolVersion"

TOOLS = [
    {
        "name": "echo",
        "description": "回显文本并附请求 _meta 的 protocolVersion 戳",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
        "annotations": {"readOnlyHint": True},
    },
]


def _send(msg_id, result):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg_id,
                                 "result": result}, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> None:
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
        if "method" not in msg or msg.get("id") is None:
            continue                  # 无 id 的是 notification，无 method 的是响应（server 侧不处理）——静默消化
        method = msg["method"]
        msg_id = msg["id"]
        params = msg.get("params") or {}
        meta = params.get("_meta") or {}
        if method == "server/discover":
            _send(msg_id, {"supportedVersions": ["2026-07-28"],
                           "capabilities": {"tools": {"listChanged": False}},
                           "ttlMs": 300000,
                           "cacheScope": "process",
                           "_meta": {"io.modelcontextprotocol/serverInfo": SERVER_INFO}})
        elif method == "tools/list":
            _send(msg_id, {"tools": TOOLS})
        elif method == "tools/call":
            args = params.get("arguments") or {}
            text = args.get("text", "") + f" [meta.pv={meta.get(PV)}]"
            _send(msg_id, {"content": [{"type": "text", "text": text}],
                           "isError": False})
        else:
            sys.stdout.write(json.dumps(
                {"jsonrpc": "2.0", "id": msg_id,
                 "error": {"code": -32601, "message": "Method not found"}},
                ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
