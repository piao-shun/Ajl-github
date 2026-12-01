from app.core.profile import SECTIONS, build_profile, profile_to_text

SAMPLE = """教育经历
珠海科技学院 通信工程 本科（2024-2028 在读）
实习经历
北京宜通华瑞 通信前台工程师 2026.06-2026.09
项目经历
炬途 AI 校园科创助手 纯前端项目架构。
技能清单
C 语言、Git、Python
自我评价
完成 182 个单元测试，覆盖率 90%
"""


def test_build_profile_source_found_in_raw_text():
    profile = build_profile(SAMPLE)
    assert set(profile) == set(SECTIONS)
    for section in SECTIONS:
        for entry in profile[section]:
            # source 必须是原文逐字片段（等价于 raw_text.find(source) >= 0）
            assert 0 < len(entry["source"]) <= 80
            assert entry["source"] in SAMPLE
            assert 0 < len(entry["text"]) <= 60
    # 分类规则至少能命中四个主要分节
    assert profile["education"]
    assert profile["internships"]
    assert profile["projects"]
    assert profile["skills"]
    assert profile["numbers"][0]["value"] == "182"


def test_build_profile_empty_text_returns_empty_structure():
    empty = {section: [] for section in SECTIONS}
    assert build_profile("") == empty
    # None 也不抛异常
    assert build_profile(None) == empty


def test_profile_to_text_truncated_within_max_chars():
    entry = {"text": "x" * 60, "source": "s"}
    profile = {
        "education": [],
        "internships": [],
        "projects": [],
        "skills": [entry] * 200,
        "numbers": [],
    }
    out = profile_to_text(profile, max_chars=500)
    assert 0 < len(out) <= 500
    assert out.startswith("【技能】")


def test_section_chapter_beats_line_keyword():
    # "项目"二字出现在实习章节里，行归属应跟随章节而不是行内关键词
    # 行尾句号 + 超过 24 字，避免该行被 parser 的章节标题判定误吞
    text = """实习经历
北京宜通华瑞 通信前台工程师 2026.06-2026.09
参与通信项目资产盘点，整理了 300 条资产记录。
"""
    profile = build_profile(text)
    intern_texts = [entry["text"] for entry in profile["internships"]]
    assert any("通信项目资产盘点" in t for t in intern_texts)
    assert profile["projects"] == []

PROSE = """珠海科技学院 通信工程 本科（2024-2028 在读），主修信号与系统。
北京宜通华瑞 通信前台工程师 2026.06-2026.09，负责设备巡检与台账整理。
掌握 C 语言、Git、Python。
累计输出分析报告 12 份。
"""


def test_prose_text_falls_back_to_classify():
    # 无章节标题的散文：全部行落"基本信息"章节，逐行走 _classify 兜底
    # 每行都以句号结尾或超过 24 字，避免被 parser 的标题判定误吞
    profile = build_profile(PROSE)
    assert profile["education"]
    assert profile["internships"]
    assert profile["skills"]
    assert profile["numbers"]
    assert profile["numbers"][0]["value"] == "12"
    assert profile["numbers"][0]["section"] == ""


def test_orphan_heading_is_rescued_as_entry():
    # 孤立标题（后面没有内容行）也要成为一条条目，不能丢
    profile = build_profile("技能：C 语言、Git、Python")
    assert len(profile["skills"]) == 1
    assert profile["skills"][0]["source"] == "技能：C 语言、Git、Python"

def test_section_title_map_relaxed():
    # 放宽后的章节映射：科研/实践→projects，培训→education，荣誉/证书/奖项→skills
    text = """科研经历
参与通信信号建模课题。
培训经历
参加嵌入式系统培训。
荣誉奖项
获得校级一等奖学金。
"""
    profile = build_profile(text)
    assert any("通信信号建模" in e["text"] for e in profile["projects"])
    assert any("嵌入式系统培训" in e["text"] for e in profile["education"])
    assert any("一等奖学金" in e["text"] for e in profile["skills"])