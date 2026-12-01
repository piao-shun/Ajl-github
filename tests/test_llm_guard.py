from app.core import llm

LONG_TEXT = "这是一份足够长的简历文本，用来确认正常流程。" * 20


def test_short_text_never_calls_model(monkeypatch):
    calls = []

    def fake_chat(*args, **kwargs):
        calls.append(kwargs)
        return "{}"

    monkeypatch.setattr(llm, "chat", fake_chat)

    result = llm.analyze_resume("太短")

    assert "error" in result
    assert calls == []


def test_normal_text_calls_model_once(monkeypatch):
    calls = []

    def fake_chat(*args, **kwargs):
        calls.append(kwargs)
        return '{"overall": "结构清晰"}'

    monkeypatch.setattr(llm, "chat", fake_chat)

    result = llm.analyze_resume(LONG_TEXT)

    assert len(calls) == 1
    # analyze_resume 只透传模型 JSON，新输出结构里已无 score
    assert result["overall"] == "结构清晰"
    assert "score" not in result