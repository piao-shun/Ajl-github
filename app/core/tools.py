"""Agent 工具注册表：definition（给模型看）与 handler（真执行）写在同一个对象里。

模型知道的工具和代码能跑的工具永远一致，不允许两处维护。
handler 内部一律不许调用 llm.chat（模型套模型，成本翻倍且不可控）。
"""

from app.core.job_profile import load_profiles
from app.core.profile import SECTIONS


def _section_parameters():
    return {
        "type": "object",
        "properties": {
            "section": {
                "type": "string",
                "enum": list(SECTIONS),
                "description": "profile 的分节名",
            }
        },
        "required": ["section"],
    }


def _read_profile(args, profile):
    section = str(args.get("section") or "")
    if section not in SECTIONS:
        raise ValueError(f"未知分节：{section}")
    items = [dict(entry) for entry in (profile.get(section) or []) if isinstance(entry, dict)]
    return {"section": section, "items": items}


def _get_job_profile(args, profile):
    direction = str(args.get("direction") or "")
    data = load_profiles().get(direction)
    if data is None:
        raise ValueError(f"未知方向：{direction}")
    return {
        "name": data.get("name", ""),
        "core": list(data.get("core") or []),
        "bonus": list(data.get("bonus") or []),
    }


def _check_evidence(args, profile):
    section = str(args.get("section") or "")
    if section not in SECTIONS:
        raise ValueError(f"未知分节：{section}")
    items = []
    for entry in profile.get(section) or []:
        if not isinstance(entry, dict):
            continue
        source = str(entry.get("source") or "")
        items.append(
            {
                "text": str(entry.get("text") or ""),
                # 去掉首尾空白后至少 4 字才认作有原文依据
                "has_source": len(source.strip()) >= 4,
                "source": source,
            }
        )
    return {"section": section, "items": items}


TOOLS = [
    {
        "name": "read_profile",
        "definition": {
            "type": "function",
            "function": {
                "name": "read_profile",
                "description": "读取候选人事实库 profile 的指定分节，返回该节的条目列表（含原文依据 source）。",
                "parameters": _section_parameters(),
            },
        },
        "handler": _read_profile,
    },
    {
        "name": "get_job_profile",
        "definition": {
            "type": "function",
            "function": {
                "name": "get_job_profile",
                "description": "读取指定求职方向的行业标准清单，返回 {name, core, bonus}。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "direction": {
                            "type": "string",
                            "enum": ["backend", "frontend", "embedded", "qa", "ai_app"],
                            "description": "求职方向",
                        }
                    },
                    "required": ["direction"],
                },
            },
        },
        "handler": _get_job_profile,
    },
    {
        "name": "check_evidence",
        "definition": {
            "type": "function",
            "function": {
                "name": "check_evidence",
                "description": "逐条检查 profile 指定分节的条目是否有原文依据（source），返回每条的 has_source。",
                "parameters": _section_parameters(),
            },
        },
        "handler": _check_evidence,
    },
]

TOOL_DEFINITIONS = [t["definition"] for t in TOOLS]
HANDLERS = {t["name"]: t["handler"] for t in TOOLS}


def execute_tool(name: str, args: dict, profile: dict) -> dict:
    """查表分发。未知工具返回 {"error": "未知工具：xxx"}，不抛异常。

    只有边界处这一处 try/except，handler 内部错误统一在此捕获成 error dict。
    profile 由调用方（agent）显式注入，不读全局状态。
    """
    handler = HANDLERS.get(name)
    if handler is None:
        return {"error": f"未知工具：{name}"}
    try:
        return handler(args or {}, profile or {})
    except Exception as exc:
        return {"error": str(exc)}