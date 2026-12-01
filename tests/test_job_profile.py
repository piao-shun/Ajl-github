import json

import pytest

from app.core import job_profile, prompts
from app.core.job_profile import (
    _normalize_text,
    load_profiles,
    match_direction,
    match_job,
    normalize_direction_result,
    search_url,
)


def test_all_profiles_pass_validation():
    profiles = load_profiles()

    assert len(profiles) == 5
    for direction, profile in profiles.items():
        assert profile["direction"] == direction
        assert profile["name"]
        assert profile["core"]
        assert profile["search_keywords"]


def test_missing_field_raises(tmp_path):
    bad = {"backend": {"name": "缺字段示例", "aliases": [], "core": [{"item": "A"}]}}
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(ValueError):
        load_profiles(path)


def test_core_has_at_least_three_items():
    profiles = load_profiles()

    for direction, profile in profiles.items():
        assert len(profile["core"]) >= 3, direction


def test_invalid_level_is_normalized_to_unknown():
    profile = {"core": [{"item": "A"}, {"item": "B"}]}
    data = {
        "summary": "测试",
        "table": [
            {"item": "A", "level": "totally_made_up", "evidence": "原文", "note": "说明"},
        ],
        "priorities": [],
    }

    result = normalize_direction_result(data, "backend", profile)

    assert result["table"][0]["level"] == "unknown"
    assert result["table"][1]["level"] == "unknown"
    assert [row["item"] for row in result["table"]] == ["A", "B"]


def test_priorities_outside_table_are_kept_as_unknown():
    profile = {"core": [{"item": "A"}, {"item": "B"}]}
    data = {
        "summary": "测试",
        "table": [{"item": "A", "level": "have"}],
        "priorities": [
            {"item": "A", "reason": "r", "how": "h"},
            {"item": "表外项", "reason": "r", "how": "h"},
        ],
    }

    result = normalize_direction_result(data, "backend", profile)

    # 匹配上的绑定表格条目；匹配不上的保留原文，绝不静默丢弃
    assert [entry["item"] for entry in result["priorities"]] == ["A", "表外项"]
    assert result["priorities"][0]["level"] == "have"
    assert result["priorities"][1]["level"] == "unknown"


def test_priority_index_binds_table_row():
    # A：index 正确 → 绑定对应行，item 换成 profile 的标准文字
    profile = {"core": [{"item": "数据库与 SQL"}, {"item": "HTTP / REST"}, {"item": "编程语言"}]}
    data = {
        "summary": "测试",
        "table": [
            {"index": 1, "item": "数据库与SQL", "level": "missing", "evidence": "", "note": ""}
        ],
        "priorities": [{"index": 1, "item": "随便写的描述", "reason": "r", "how": "h"}],
    }

    result = normalize_direction_result(data, "backend", profile)

    assert result["priorities"][0]["item"] == "数据库与 SQL"
    assert result["priorities"][0]["level"] == "missing"


def test_priority_out_of_range_index_falls_back_to_fuzzy_match():
    # B：index 越界 + item 差一个空格 → 宽松匹配命中
    profile = {"core": [{"item": "数据库与 SQL"}, {"item": "HTTP / REST"}, {"item": "编程语言"}]}
    data = {
        "summary": "测试",
        "table": [
            {"index": 1, "item": "数据库与SQL", "level": "missing", "evidence": "", "note": ""}
        ],
        "priorities": [{"index": 9, "item": "数据库与 SQL", "reason": "r", "how": "h"}],
    }

    result = normalize_direction_result(data, "backend", profile)

    assert result["priorities"][0]["item"] == "数据库与 SQL"
    assert result["priorities"][0]["level"] == "missing"


def test_priority_unmatched_is_kept_not_dropped():
    # C：index 与 item 都不匹配 → 保留原文，level 标 unknown
    profile = {"core": [{"item": "数据库与 SQL"}, {"item": "HTTP / REST"}, {"item": "编程语言"}]}
    data = {
        "summary": "测试",
        "table": [
            {"index": 1, "item": "数据库与SQL", "level": "missing", "evidence": "", "note": ""}
        ],
        "priorities": [{"item": "补一个可运行的后端项目", "reason": "r", "how": "h"}],
    }

    result = normalize_direction_result(data, "backend", profile)

    assert len(result["priorities"]) == 1
    assert result["priorities"][0]["level"] == "unknown"
    assert result["priorities"][0]["item"] == "补一个可运行的后端项目"


def test_direction_prompt_does_not_regress_jd_prompt():
    resume = "张三 通信工程 某大学 中国移动实习 " * 20

    base = prompts.build_analysis_prompt(resume)
    with_jd = prompts.build_analysis_prompt(resume, jd="岗位要求")

    assert "level" not in base
    assert "table" not in base
    # match_score 字段已删除，JD prompt 里不应再出现
    assert "match_score" not in with_jd

    profile = {
        "direction": "backend",
        "name": "后端开发工程师",
        "core": [{"item": "数据库与 SQL", "expect": "能写查询"}],
    }
    direction_prompt = prompts.build_direction_prompt(resume, profile)
    assert "direction" in direction_prompt
    assert "数据库与 SQL" in direction_prompt


def test_search_url_encodes_chinese():
    url = search_url("后端开发 实习")

    assert url.startswith("https://www.zhipin.com/web/geek/job?query=")
    assert "%" in url
    assert " " not in url

def test_missing_table_rows_are_labeled_as_model_omission():
    profile = {"core": [{"item": name} for name in ["A", "B", "C", "D", "E"]]}
    data = {
        "summary": "测试",
        "table": [
            {"item": "A", "level": "have", "evidence": "a", "note": "n"},
            {"item": "B", "level": "partial", "evidence": "b", "note": "n"},
            {"item": "C", "level": "missing", "evidence": "", "note": "n"},
        ],
        "priorities": [],
    }

    result = normalize_direction_result(data, "backend", profile)

    assert len(result["table"]) == 5
    missing_rows = result["table"][3:]
    assert [row["item"] for row in missing_rows] == ["D", "E"]
    for row in missing_rows:
        assert row["level"] == "unknown"
        assert row["evidence"] == ""
        assert "模型未返回" in row["note"]

def test_item_with_space_difference_still_matches():
    profile = {"core": [{"item": "HTTP 与 REST 接口"}, {"item": "数据库与 SQL"}]}
    data = {
        "summary": "测试",
        "table": [
            {"index": 1, "item": "HTTP与REST接口", "level": "have", "evidence": "e", "note": "n"},
        ],
        "priorities": [],
    }

    result = normalize_direction_result(data, "backend", profile)

    assert result["table"][0]["item"] == "HTTP 与 REST 接口"
    assert result["table"][0]["level"] == "have"
    assert "模型未返回" not in result["table"][0]["note"]


def test_alternate_requirement_key_still_matches():
    profile = {"core": [{"item": "数据库与 SQL"}]}
    data = {
        "summary": "测试",
        "table": [
            {"index": 1, "要求": "数据库与SQL", "level": "partial", "evidence": "e", "note": "n"}
        ],
        "priorities": [],
    }

    result = normalize_direction_result(data, "backend", profile)

    assert result["table"][0]["level"] == "partial"
    assert "模型未返回" not in result["table"][0]["note"]


def test_index_alignment_wins_even_if_text_differs():
    profile = {"core": [{"item": "A"}, {"item": "B"}, {"item": "C"}]}
    data = {
        "summary": "测试",
        "table": [
            {"index": 1, "item": "完全不同的描述", "level": "missing", "evidence": "", "note": "n"},
            {"index": 3, "item": "写歪的第三项", "level": "have", "evidence": "e", "note": "n"},
        ],
        "priorities": [],
    }

    result = normalize_direction_result(data, "backend", profile)

    assert result["table"][0]["level"] == "missing"
    assert result["table"][1]["level"] == "unknown"
    assert "模型未返回" in result["table"][1]["note"]
    assert result["table"][2]["level"] == "have"

def test_normalization_keeps_plus_and_hash():
    assert _normalize_text("C++") != _normalize_text("C")
    assert _normalize_text("C#") != _normalize_text("C")

PROFILE = {
    "direction": "backend",
    "name": "后端开发工程师",
    "core": [
        {"item": "A"},
        {"item": "B"},
        {"item": "C"},
        {"item": "D"},
        {"item": "E"},
    ],
}


def _full_table():
    return {
        "summary": "正常",
        "table": [
            {"index": i, "item": name, "level": "have", "evidence": "e", "note": "n"}
            for i, name in enumerate(["A", "B", "C", "D", "E"], 1)
        ],
        "priorities": [],
    }


def test_retry_once_then_success(monkeypatch):
    responses = [
        json.dumps({"summary": "缺表格"}, ensure_ascii=False),
        json.dumps(_full_table(), ensure_ascii=False),
    ]
    calls = []

    def fake_chat(messages, **kwargs):
        calls.append(messages)
        return responses[len(calls) - 1]

    monkeypatch.setattr(job_profile, "chat", fake_chat)

    result = match_direction("简历" * 20, "backend", PROFILE)

    assert len(calls) == 2
    assert "error" not in result
    assert len(result["table"]) == 5


def test_retry_twice_invalid_returns_error_without_table(monkeypatch):
    def fake_chat(messages, **kwargs):
        return json.dumps({"summary": "一直缺表格"}, ensure_ascii=False)

    monkeypatch.setattr(job_profile, "chat", fake_chat)

    result = match_direction("简历" * 20, "backend", PROFILE)

    assert "error" in result
    assert "table" not in result
    assert result["debug"]["problems"]


def test_valid_first_time_no_retry(monkeypatch):
    calls = []

    def fake_chat(messages, **kwargs):
        calls.append(messages)
        return json.dumps(_full_table(), ensure_ascii=False)

    monkeypatch.setattr(job_profile, "chat", fake_chat)

    result = match_direction("简历" * 20, "backend", PROFILE)

    assert len(calls) == 1
    assert len(result["table"]) == 5

def _table_with_rows(count):
    names = ["A", "B", "C", "D", "E"][:count]
    return {
        "summary": "部分",
        "table": [
            {"index": i, "item": name, "level": "have", "evidence": "e", "note": "n"}
            for i, name in enumerate(names, 1)
        ],
        "priorities": [],
    }


def test_retry_fills_missing_rows(monkeypatch):
    responses = [
        json.dumps(_table_with_rows(3), ensure_ascii=False),
        json.dumps(_table_with_rows(5), ensure_ascii=False),
    ]
    calls = []

    def fake_chat(messages, **kwargs):
        calls.append(messages)
        return responses[len(calls) - 1]

    monkeypatch.setattr(job_profile, "chat", fake_chat)

    result = match_direction("简历" * 20, "backend", PROFILE)

    assert len(calls) == 2
    assert "error" not in result
    assert result.get("partial") is not True
    assert len(result["table"]) == 5


def _job_table(n, level="have"):
    return {
        "summary": "岗位诊断",
        "table": [
            {"index": i, "item": f"能力{i}", "level": level, "evidence": "e", "note": "n"}
            for i in range(1, n + 1)
        ],
        "priorities": [],
        "match": None,
    }


def test_match_job_without_jd_returns_null_match(monkeypatch):
    # A：无 JD → table 5 行、match 必须是 null
    monkeypatch.setattr(
        job_profile, "chat", lambda messages, **kwargs: json.dumps(_job_table(5), ensure_ascii=False)
    )

    result = match_job("简历" * 30, "后端开发", "")

    assert "error" not in result
    assert len(result["table"]) == 5
    assert result["match"] is None
    assert result["direction"] == "后端开发"


def test_match_job_with_jd_returns_hits_and_gaps(monkeypatch):
    # B：有 JD → table 5 行、match 不含 score、jd_hits/jd_gaps 是字符串列表
    def fake_chat(messages, **kwargs):
        data = _job_table(5)
        data["match"] = {"jd_hits": ["熟悉 MySQL"], "jd_gaps": ["有 Docker 经验"]}
        return json.dumps(data, ensure_ascii=False)

    monkeypatch.setattr(job_profile, "chat", fake_chat)

    result = match_job("简历" * 30, "后端开发", "要求熟悉 MySQL，有 Docker 经验")

    assert "error" not in result
    assert len(result["table"]) == 5
    match = result["match"]
    assert "score" not in match
    for field in ("jd_hits", "jd_gaps"):
        assert isinstance(match[field], list)
        assert all(isinstance(x, str) for x in match[field])
    assert match["jd_hits"]


def test_build_job_prompt_includes_title_and_jd():
    # C：prompt 里确实包含岗位名、JD 与简历原文
    prompt = prompts.build_job_prompt("简历正文内容", "通信工程师", "负责基站设备维护")

    assert "通信工程师" in prompt
    assert "负责基站设备维护" in prompt
    assert "简历正文内容" in prompt


def test_match_job_retries_when_table_short(monkeypatch):
    # D：第一次只返回 4 行 → 附问题描述重试一次后成功
    responses = [
        json.dumps(_job_table(4), ensure_ascii=False),
        json.dumps(_job_table(5), ensure_ascii=False),
    ]
    calls = []

    def fake_chat(messages, **kwargs):
        calls.append(messages)
        return responses[len(calls) - 1]

    monkeypatch.setattr(job_profile, "chat", fake_chat)

    result = match_job("简历" * 30, "后端开发", "")

    assert len(calls) == 2
    assert "error" not in result
    assert len(result["table"]) == 5


def test_match_job_two_failures_returns_error_without_table(monkeypatch):
    # E：两次都只有 4 行 → 返回 error，且结果里没有 table
    monkeypatch.setattr(
        job_profile, "chat", lambda messages, **kwargs: json.dumps(_job_table(4), ensure_ascii=False)
    )

    result = match_job("简历" * 30, "后端开发", "")

    assert result["error"] == "模型返回格式异常，请重试"
    assert "table" not in result
    assert "match" not in result


def test_match_job_unusual_job_still_five_rows(monkeypatch):
    # F：冷门岗位 → 模型仍按 schema 返回 5 行 unknown，接口不抛异常
    monkeypatch.setattr(
        job_profile,
        "chat",
        lambda messages, **kwargs: json.dumps(_job_table(5, level="unknown"), ensure_ascii=False),
    )

    result = match_job("简历" * 30, "殡葬礼仪师", "")

    assert "error" not in result
    assert len(result["table"]) == 5
    assert all(row["level"] == "unknown" for row in result["table"])


def test_partial_when_both_attempts_incomplete(monkeypatch):
    def fake_chat(messages, **kwargs):
        return json.dumps(_table_with_rows(3), ensure_ascii=False)

    monkeypatch.setattr(job_profile, "chat", fake_chat)

    result = match_direction("简历" * 20, "backend", PROFILE)

    assert "error" not in result
    assert result["partial"] is True
    assert len(result["missing"]) == 2
    assert len(result["table"]) == 5

def test_duplicate_index_does_not_count_as_complete(monkeypatch):
    duplicated = {
        "summary": "重复 index",
        "table": [
            {"index": 1, "item": "A", "level": "have", "evidence": "e", "note": "n"},
            {"index": 1, "item": "A", "level": "have", "evidence": "e", "note": "n"},
            {"index": 2, "item": "B", "level": "have", "evidence": "e", "note": "n"},
            {"index": 2, "item": "B", "level": "have", "evidence": "e", "note": "n"},
            {"index": 3, "item": "C", "level": "have", "evidence": "e", "note": "n"},
        ],
        "priorities": [],
    }
    responses = [
        json.dumps(duplicated, ensure_ascii=False),
        json.dumps(_table_with_rows(5), ensure_ascii=False),
    ]
    calls = []

    def fake_chat(messages, **kwargs):
        calls.append(messages)
        return responses[len(calls) - 1]

    monkeypatch.setattr(job_profile, "chat", fake_chat)

    result = match_direction("简历" * 20, "backend", PROFILE)

    assert len(calls) == 2
    assert "error" not in result
    assert result.get("partial") is not True
    assert len(result["table"]) == 5