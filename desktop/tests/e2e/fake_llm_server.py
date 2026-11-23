"""E2E 假 LLM server：进程外 OpenAI 兼容流式端点。

sidecar 是真 main.py——serve_fake.py 的进程内假 client 机制不适用，
假在 HTTP 层：sidecar 经 LLM_BASE_URL 指到本进程。帧形态对齐真 GLM 流
（content delta 单字下发 + 空 choices 的 usage 帧 + [DONE] 终止）。

用法：python fake_llm_server.py <port>（缺省 8123）
"""
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

REPLY = "E2E 假回答：链路全通。"


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for ch in REPLY:
            frame = {
                "id": "chatcmpl-e2e", "object": "chat.completion.chunk",
                "model": "fake",
                "choices": [{"index": 0,
                             "delta": {"content": ch},
                             "finish_reason": None}],
            }
            self.wfile.write(
                f"data: {json.dumps(frame, ensure_ascii=False)}\n\n".encode()
            )
        usage = {
            "id": "chatcmpl-e2e", "object": "chat.completion.chunk",
            "model": "fake", "choices": [],
            "usage": {"prompt_tokens": 10, "completion_tokens": 12,
                      "prompt_tokens_details": None},
        }
        self.wfile.write(f"data: {json.dumps(usage)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")

    def log_message(self, *a):  # 静默——E2E 输出只留 playwright 的
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8123
    HTTPServer(("127.0.0.1", port), Handler).serve_forever()
