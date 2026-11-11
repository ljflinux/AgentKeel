"""慢启动 modern server（v0.17 patch 夹具）——复现 uvx fetch 三连翻车。

背景（素材库 5.10.8 默认档段补遗）：Windows 上 uvx 拉起的 modern fetch
server 启动耗时（温启 2-7s、冷启 10-30s）输给 DISCOVER_TIMEOUT=3s 的
探测窗 → 客户端误判 legacy → 发 initialize → server 醒来后按 modern
设计拒绝握手（实测 -32022）。本夹具把这条时间线浓缩到测试尺度。

argv: <boot_delay 秒> [initialize 拒绝码，默认 -32022]
行为：启动先睡 boot_delay（模拟 uvx 冷/温启动），醒来再处理积压请求
——discover 正常应答（modern 本相），initialize 回指定码拒绝（换码
可测自愈分支的否决面：非 -32022 照常上抛）。

手工冒烟：
  python tests/fixtures/mcp_slow_modern_server.py 0.5
然后喂：
  {"jsonrpc":"2.0","id":1,"method":"server/discover","params":{}}
  {"jsonrpc":"2.0","id":2,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}
预期：第一行睡 0.5s 后回 discover 响应；第二行回 -32022 拒绝。
"""
import json
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")
sys.stdin.reconfigure(encoding="utf-8")

BOOT = float(sys.argv[1]) if len(sys.argv) > 1 else 1.2
REJECT = int(sys.argv[2]) if len(sys.argv) > 2 else -32022

SERVER_INFO = {"name": "slow-modern-fixture", "version": "1.0.0"}


def _send(msg_id, payload):
    sys.stdout.write(json.dumps(
        {"jsonrpc": "2.0", "id": msg_id, **payload}, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> None:
    time.sleep(BOOT)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(msg, dict) or "method" not in msg or msg.get("id") is None:
            continue
        method = msg["method"]
        msg_id = msg["id"]
        params = msg.get("params") or {}
        if method == "server/discover":
            _send(msg_id, {"result": {"supportedVersions": ["2026-07-28"],
                                      "capabilities": {"tools": {}},
                                      "ttlMs": 300000,
                                      "_meta": {"io.modelcontextprotocol/serverInfo": SERVER_INFO}}})
        elif method == "initialize":
            # 照抄实测 fetch server 的拒绝形状（code + message + data）
            _send(msg_id, {"error": {
                "code": REJECT,
                "message": "connection is serving the 2026-07-28 protocol; "
                           "the initialize handshake is not accepted",
                "data": {"supported": ["2026-07-28"],
                         "requested": params.get("protocolVersion")}}})
        elif method == "tools/list":
            _send(msg_id, {"result": {"tools": []}})
        else:
            _send(msg_id, {"error": {"code": -32601,
                                     "message": "Method not found"}})


if __name__ == "__main__":
    main()
