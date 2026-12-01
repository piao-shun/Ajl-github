import json

from app.core import agent
from app.core.agent import run_agent

PROFILE = {
    "education": [{"text": "珠海科技学院", "source": "珠海科技学院 通信工程"}],
    "internships": [],
    "projects": [],
    "skills": [],
    "numbers": [],
}

FINAL_JSON = json.dumps(
    {
        "summary": "第一轮工具调用后给出结论",
        "table": [{"index": 1, "item": "any", "level": "partial", "evidence": "", "note": "n"}],
        "priorities": [],
    },
    ensure_ascii=False,
)


def _tool_call_msg(call_id="call_1", name="read_profile", arguments='{"section": "education"}'):
    return {
        "role": "assistant",
        "tool_calls": [
            {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}
        ],
    }


def _text_msg(content):
    return {"role": "assistant", "content": content}


def test_agent_tool_then_final_json(monkeypatch):
    responses = [_tool_call_msg(), _text_msg(FINAL_JSON)]
    calls = []

    def fake_chat_raw(messages, tools=None, temperature=0.3):
        calls.append(tools)
        return responses[len(calls) - 1]

    monkeypatch.setattr(agent, "chat_raw", fake_chat_raw)
    result = run_agent(PROFILE, "backend")

    # 第 1 轮调工具、第 2 轮给结论：chat_raw 恰好 2 次，trace 记 1 次工具调用
    assert len(calls) == 2
    assert len(result["trace"]) == 1
    assert result["trace"][0]["tool"] == "read_profile"
    assert result["table"]
    assert "error" not in result


def test_agent_blocks_duplicate_call(monkeypatch):
    exec_names = []
    tool_contents = []
    responses = [_tool_call_msg(), _tool_call_msg(), _text_msg(FINAL_JSON)]
    state = {"n": 0}

    def fake_execute_tool(name, args, profile):
        exec_names.append(name)
        return {"section": "education", "items": []}

    def fake_chat_raw(messages, tools=None, temperature=0.3):
        # 顺便累计看到的 tool 回填消息，用于断言第 2 次回填含"重复调用"
        tool_contents.extend(m["content"] for m in messages if m.get("role") == "tool")
        idx = state["n"]
        state["n"] += 1
        return responses[idx] if idx < len(responses) else responses[-1]

    monkeypatch.setattr(agent, "chat_raw", fake_chat_raw)
    monkeypatch.setattr(agent, "execute_tool", fake_execute_tool)
    result = run_agent(PROFILE, "backend")

    # 相同工具 + 相同参数只真正执行 1 次，第 2 次被拦截
    assert exec_names == ["read_profile"]
    assert any("重复调用" in c for c in tool_contents)
    assert result["trace"][1]["blocked"] is True
    assert "error" not in result


def test_agent_chat_error_returns_error_dict(monkeypatch):
    def boom(messages, tools=None, temperature=0.3):
        raise RuntimeError("网络炸了")

    monkeypatch.setattr(agent, "chat_raw", boom)
    result = run_agent(PROFILE, "backend")

    # 异常在边界被捕获成 error dict，不向上抛
    assert "网络炸了" in result["error"]

def test_agent_finalize_when_rounds_exhausted(monkeypatch):
    # 用例 D：轮数用完仍在调工具 → 强制收尾，最后一轮不再带 tools
    responses = [_tool_call_msg(), _text_msg(FINAL_JSON)]
    tools_seen = []
    state = {"n": 0}

    def fake_chat_raw(messages, tools=None, temperature=0.3):
        tools_seen.append(tools)
        idx = state["n"]
        state["n"] += 1
        return responses[idx] if idx < len(responses) else responses[-1]

    monkeypatch.setattr(agent, "chat_raw", fake_chat_raw)
    result = run_agent(PROFILE, "backend", max_rounds=1)

    assert len(tools_seen) == 2
    assert tools_seen[0] == agent.TOOL_DEFINITIONS
    assert tools_seen[1] is None
    assert result["table"]
    assert "error" not in result
    assert result["trace"][-1]["tool"] == "__finalize__"
    assert result["trace"][-1]["round"] == 2


def test_agent_aborts_on_third_duplicate(monkeypatch):
    # 用例 E：同一 tool_call 连续 3 次 → 返回 DEDUP_ABORT，不再继续
    responses = [_tool_call_msg(), _tool_call_msg(), _tool_call_msg(), _text_msg(FINAL_JSON)]
    state = {"n": 0}

    def fake_chat_raw(messages, tools=None, temperature=0.3):
        idx = state["n"]
        state["n"] += 1
        return responses[idx] if idx < len(responses) else responses[-1]

    monkeypatch.setattr(agent, "chat_raw", fake_chat_raw)
    result = run_agent(PROFILE, "backend")

    assert result["error"] == agent.DEDUP_ABORT
    assert "trace" in result


def test_agent_bad_args_skips_execution(monkeypatch):
    # 用例 F：参数非法 → 不执行工具，回填"不是合法 JSON"，trace 标 arg_error
    exec_names = []
    tool_contents = []

    def fake_execute_tool(name, args, profile):
        exec_names.append(name)
        return {"section": "education", "items": []}

    bad = _tool_call_msg(call_id="call_bad", arguments='{"section": education}')
    responses = [bad, _text_msg(FINAL_JSON)]
    state = {"n": 0}

    def fake_chat_raw(messages, tools=None, temperature=0.3):
        tool_contents.extend(m["content"] for m in messages if m.get("role") == "tool")
        idx = state["n"]
        state["n"] += 1
        return responses[idx] if idx < len(responses) else responses[-1]

    monkeypatch.setattr(agent, "chat_raw", fake_chat_raw)
    monkeypatch.setattr(agent, "execute_tool", fake_execute_tool)
    result = run_agent(PROFILE, "backend")

    assert exec_names == []
    assert any("不是合法 JSON" in c for c in tool_contents)
    assert result["trace"][0]["arg_error"] is True
    assert "error" not in result


def test_agent_arg_error_not_counted_as_duplicate(monkeypatch):
    # 用例 G：错参数不计入重复——错 2 次 + 对 1 次，只真正执行正确那次
    exec_calls = []
    bad = _tool_call_msg(call_id="call_1", arguments='{"section": education}')
    good = _tool_call_msg(call_id="call_2")
    responses = [bad, bad, good, _text_msg(FINAL_JSON)]
    state = {"n": 0}

    def fake_execute_tool(name, args, profile):
        exec_calls.append((name, args))
        return {"section": "education", "items": []}

    def fake_chat_raw(messages, tools=None, temperature=0.3):
        idx = state["n"]
        state["n"] += 1
        return responses[idx] if idx < len(responses) else responses[-1]

    monkeypatch.setattr(agent, "chat_raw", fake_chat_raw)
    monkeypatch.setattr(agent, "execute_tool", fake_execute_tool)
    result = run_agent(PROFILE, "backend")

    assert exec_calls == [("read_profile", {"section": "education"})]
    assert [entry["arg_error"] for entry in result["trace"]] == [True, True, False]