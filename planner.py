"""规划器（Planner）。

把用户目标拆成 3-7 个可独立执行的子任务列表。

设计要点：
- Planner 不带 tools，纯推理：把"做什么"想清楚
- 输出严格 JSON 数组，便于程序解析
- 每个子任务应该能用现有工具完成，否则会失败
"""
import json
import re

from provider import chat_completion
from runtime import build_system_prompt


PLANNER_SYSTEM = """你是任务规划器。根据用户目标，拆分成 3-7 个可独立执行的子任务。

可用工具（你可以假设执行器能调用这些）：
- tavily_search: 联网搜索（query, max_results）
- qweather_now: 查询城市当前天气（location）
- list_dir: 列出目录内容（path）
- read_file: 读取文件内容（path, max_lines, start_line）
- write_file: 写入文件，覆盖写（path, content）——需要用户确认
- bash: 执行 shell 命令（command）——需要用户确认，命令要具体、可一条完成
- delegate: 派专家执行子任务（soul=专家名，task=任务描述）——专家独立执行，只回传结论

要求：
1. 每个子任务必须具体、可验证、可用上述工具之一完成
2. 子任务之间按合理顺序排列（可能有依赖，后面的任务可能用到前面任务的结果）
3. 如果用户问题很简单（1 步能完成），就只生成 1 个子任务
4. 只输出 JSON 数组，不要其他文字、解释、Markdown

输出格式（严格 JSON）：
[
  {"id": 1, "task": "具体的子任务描述"},
  {"id": 2, "task": "..."},
  ...
]
"""


def create_plan(client, cfg, goal: str) -> list[dict]:
    """生成任务计划，返回 [{"id": 1, "task": "..."}, ...]

    system 用 build_system_prompt 包装：角色设定（PLANNER_SYSTEM）+ 环境注入
    （当前日期等）——保证 plan 内核的首条消息也是 system 且含环境信息（AC7）。
    """
    response = chat_completion(
        client, cfg,
        messages=[
            {"role": "system", "content": build_system_prompt(PLANNER_SYSTEM)},
            {"role": "user", "content": f"用户目标：{goal}\n\n请输出规划："},
        ],
        temperature=0.3,
    )
    content = (response.choices[0].message.content or "").strip()
    return _parse_plan(content, fallback_goal=goal)


def _parse_plan(content: str, fallback_goal: str) -> list[dict]:
    """从 LLM 输出中提取 JSON 数组；解析失败时退化为单任务计划。"""
    # 去掉 markdown 代码块包裹
    text = content
    if "```" in text:
        # 提取最后一个 ``` 块里的内容
        matches = re.findall(r"```(?:json)?\s*(\[.*?\])\s*```", text, re.DOTALL)
        if matches:
            text = matches[-1]
        else:
            # 退化：去掉所有 ```
            text = text.replace("```", "").strip()

    # 尝试找到第一个 [ 和最后一个 ]
    start = text.find("[")
    end = text.rfind("]")
    if start != -1 and end != -1 and end > start:
        text = text[start:end + 1]

    try:
        plan = json.loads(text)
    except json.JSONDecodeError:
        return [{"id": 1, "task": fallback_goal}]

    if not isinstance(plan, list) or not plan:
        return [{"id": 1, "task": fallback_goal}]

    # 规范化：确保每个项有 id 和 task
    normalized = []
    for i, item in enumerate(plan, 1):
        if isinstance(item, dict) and item.get("task"):
            normalized.append({"id": item.get("id", i), "task": item["task"]})
        elif isinstance(item, str):
            normalized.append({"id": i, "task": item})
    if not normalized:
        return [{"id": 1, "task": fallback_goal}]
    return normalized[:10]  # 硬上限 10 个子任务