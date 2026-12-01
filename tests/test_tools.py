from app.core.tools import HANDLERS, TOOL_DEFINITIONS, execute_tool

EMPTY_PROFILE = {"education": [], "internships": [], "projects": [], "skills": [], "numbers": []}


def test_tool_definitions_shape():
    assert len(TOOL_DEFINITIONS) == 3
    for definition in TOOL_DEFINITIONS:
        assert definition["type"] == "function"
        function = definition["function"]
        assert function["name"]
        assert "parameters" in function
        # parameters 必须是标准 JSON Schema 对象
        assert function["parameters"].get("type") == "object"
        assert "properties" in function["parameters"]


def test_handlers_match_definitions():
    assert set(HANDLERS) == {d["function"]["name"] for d in TOOL_DEFINITIONS}


def test_execute_tool_unknown_name_returns_error():
    result = execute_tool("no_such_tool", {}, EMPTY_PROFILE)
    # 未知工具名不抛异常，返回 error dict
    assert "error" in result
    assert "no_such_tool" in result["error"]


def test_check_evidence_flags_missing_source():
    profile = {
        "education": [
            {"text": "珠海科技学院", "source": "珠海科技学院 通信工程"},
            {"text": "没有依据的条目", "source": ""},
        ],
        "internships": [],
        "projects": [],
        "skills": [],
        "numbers": [],
    }
    result = execute_tool("check_evidence", {"section": "education"}, profile)
    items = result["items"]
    assert items[0]["has_source"] is True
    assert items[1]["has_source"] is False