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

# 历史拼进 Planner user 消息的字符上限：历史是"理解背景"的参考而不是
# 无损回放，超长会话不能把 Planner 这条单消息撑爆（L1 截断思想在
# prompt 组装处的应用——react 有 fit_context 兜底，Planner 没有）
PLANNER_HISTORY_LIMIT = 6000


PLANNER_SYSTEM = """你是任务规划器。根据用户目标，拆分成 3-7 个可独立执行的子任务。

可用工具（你可以假设执行器能调用这些）：
- tavily_search: 联网搜索（query, max_results）
- qweather_now: 查询城市当前天气（location）
- list_dir: 列出目录内容（path）
- read_file: 读取文件内容（path, max_lines, start_line）
- write_file: 写入文件，覆盖写（path, content）——需要用户确认
- bash: 执行 shell 命令（command）——需要用户确认，命令要具体、可一条完成
- delegate: 派专家执行子任务（soul=专家名，task=任务描述）——专家独立执行，只回传结论
- remember: 把事实/用户偏好存入长期记忆（content, category）——跨会话可查
- recall: 按关键词检索长期记忆（query, top_k），返回带来源的条目
- load_skill: 装载技能说明书（name）——【可用技能】目录里的技能与本子任务相关时，执行器应先装载再动手

要求：
1. 每个子任务必须具体、可验证、可用上述工具之一完成
2. 子任务之间按合理顺序排列（可能有依赖，后面的任务可能用到前面任务的结果）
3. 如果用户问题很简单（1 步能完成），就只生成 1 个子任务
4. 子任务粒度宁粗勿细：同一主题的多问（如"查询并交叉核验""查找酒店并查报价"）合并为一步，不要拆成"先查一次、再核验一次"式串联——每个子任务从零冷启动（不继承其他子任务的过程发现），拆得越细、重复劳动越多
5. 只输出 JSON 数组，不要其他文字、解释、Markdown

输出格式（严格 JSON）：
[
  {"id": 1, "task": "具体的子任务描述"},
  {"id": 2, "task": "..."},
  ...
]
"""


def create_plan(client, cfg, goal: str, history: list[dict] | None = None) -> list[dict]:
    """生成任务计划，返回 [{"id": 1, "task": "..."}, ...]

    system 用 build_system_prompt 包装：角色设定（PLANNER_SYSTEM）+ 环境注入
    （当前日期等）——保证 plan 内核的首条消息也是 system 且含环境信息（AC7）。

    history（v0.7）：--resume 恢复的历史问答，作为规划参考拼进 user 消息
    ——Planner 知道"之前聊过什么"才能拆出接得上前文的子任务；显式标注
    "仅供参考、不要重复回答"，避免规划器自作主张替历史收尾。
    """
    user_content = f"用户目标：{goal}\n\n请输出规划："
    if history:
        lines = ["以下是本会话此前已完成的历史问答（仅供理解背景，"
                 "规划时不要重复回答其中已解决的问题）："]
        for m in history:
            who = "用户" if m["role"] == "user" else "Agent"
            lines.append(f"{who}: {m['content']}")
        # 保尾弃头：Planner 要"接上前文"，最新几轮最有价值——保头留住的
        # 是最旧的轮次，裁掉的恰是最相关的部分
        user_content = ("\n".join(lines)[-PLANNER_HISTORY_LIMIT:]
                        + "\n\n" + user_content)

    response = chat_completion(
        client, cfg,
        messages=[
            {"role": "system", "content": build_system_prompt(PLANNER_SYSTEM)},
            {"role": "user", "content": user_content},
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