"""Agent 主循环：让模型带工具多轮决策，直到给出最终 JSON。

本轮只做循环、判重与强制收尾；不 import streamlit，保持可测。
"""

import json

from app import config
from app.core.job_profile import load_profiles, normalize_direction_result
from app.core.llm import _safe_json, chat_raw
from app.core.prompts import AGENT_SYSTEM_PROMPT, build_agent_prompt
from app.core.profile import profile_to_text
from app.core.tools import TOOL_DEFINITIONS, execute_tool

DEDUP_BLOCK = "重复调用：该工具与参数上一轮已执行过，请改用其他工具或直接给结论"
DEDUP_ABORT = "检测到重复调用，已中断"


def run_agent(profile: dict, direction: str, max_rounds: int | None = None) -> dict:
    """跑一轮「工具循环 + 汇总」诊断。所有异常在边界一处捕获，绝不向上抛。"""
    trace = []
    try:
        if max_rounds is None:
            max_rounds = config.AGENT_MAX_ROUNDS

        profiles = load_profiles()
        job_profile = profiles.get(direction)
        if job_profile is None:
            return {"error": f"未知方向：{direction}", "trace": trace}
        core_items = [entry.get("item", "") for entry in job_profile.get("core", [])]

        messages = [
            {"role": "system", "content": AGENT_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": build_agent_prompt(
                    profile_to_text(profile), job_profile.get("name", ""), core_items
                ),
            },
        ]

        counts = {}
        msg = {}
        for round_no in range(1, max_rounds + 1):
            msg = chat_raw(messages, tools=TOOL_DEFINITIONS)
            messages.append(msg)
            tool_calls = msg.get("tool_calls") or []
            if not tool_calls:
                break
            for tc in tool_calls:
                name = tc["function"]["name"]
                raw_args = str(tc["function"].get("arguments") or "")
                arg_error = False
                try:
                    args = json.loads(raw_args or "{}")
                except json.JSONDecodeError:
                    args = {}
                    arg_error = True
                # 指纹判重：参数解析失败时用原始串，避免不同的错参数被当成同一个
                if arg_error:
                    fp = f"{name}::raw::{raw_args}"
                else:
                    fp = f"{name}::{json.dumps(args, sort_keys=True, ensure_ascii=False)}"
                counts[fp] = counts.get(fp, 0) + 1
                if counts[fp] == 2:
                    content = {"error": DEDUP_BLOCK}
                elif counts[fp] >= 3:
                    return {"error": DEDUP_ABORT, "trace": trace}
                else:
                    content = execute_tool(name, args, profile)
                # 回填必须紧跟带 tool_calls 的 assistant 消息，且 tool_call_id 一一对应
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": json.dumps(content, ensure_ascii=False),
                    }
                )
                trace.append(
                    {
                        "round": round_no,
                        "tool": name,
                        "args_hash": fp[:8],
                        "blocked": counts[fp] > 1,
                    }
                )
        else:
            # 轮数用完模型仍在调工具：强制收尾，最后一轮不给 tools
            messages.append(
                {
                    "role": "user",
                    "content": "轮数已用完，请基于已有信息直接输出最终 JSON，不要再调用工具。",
                }
            )
            msg = chat_raw(messages, tools=None)

        data = _safe_json(msg.get("content") or "")
        if not isinstance(data, dict) or not data:
            return {"error": "模型未返回可解析的 JSON", "trace": trace}
        result = normalize_direction_result(data, direction, job_profile)
        result["trace"] = trace
        return result
    except Exception as exc:
        return {"error": str(exc), "trace": trace}