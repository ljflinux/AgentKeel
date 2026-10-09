"""ReAct 独立入口（v0.1 历史形态；v0.4 起内核在 react.py，本文件只剩 REPL 壳）。

保留本文件的目的：图书需要版本演进的活标本——读者先读这个"没有 Router"
的入口，再对照 v0.4 统一入口 main.py，才能体会"用户自己选范式"的痛点，
以及路由器为什么值得存在。

内核实现：react.run_react()——循环机制逐行注释见 react.py。

版本轨迹：
- v0.1 初版：最小循环，无 system prompt
- v0.3：client 由 provider 层按 .env 配置创建（OpenAI 兼容协议，换厂商只改配置）；
  每次调用前过上下文窗口守卫（fit_context）
- v0.4：循环体抽到 react.py（可被 Router 派发）；system prompt 注入环境信息
  （日期/工作目录），get_current_time 工具随之移除
"""
import os

# 必须在所有 print 之前调用
from console import setup_utf8_console
setup_utf8_console()

from provider import create_client, load_provider_config
from react import run_react


def main():
    cfg = load_provider_config()
    client = create_client(cfg)
    max_iter = int(os.getenv("MAX_ITERATIONS", "10"))

    print(f"[Agent v0.1 — ReAct] provider={cfg.provider} | model={cfg.model} "
          f"| context_window={cfg.context_window}")
    print("[Agent] 输入内容开始对话，输入 q 退出。\n")

    while True:
        user_input = input("你: ").strip()
        if user_input.lower() in {"q", "quit", "exit"}:
            break
        if not user_input:
            continue

        answer = run_react(user_input, client, cfg, max_iter)
        print(f"\nAgent: {answer}\n")


if __name__ == "__main__":
    main()
