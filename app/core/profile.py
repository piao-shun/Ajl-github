import hashlib
import json
import re

from app import config
from app.core.parser import split_text_sections

# 五个固定分节；SECTION_KEYWORDS 的书写顺序即分类优先级，一行只进第一个命中的节
SECTIONS = ("education", "internships", "projects", "skills", "numbers")

SECTION_LABELS = {
    "education": "教育",
    "internships": "实习",
    "projects": "项目",
    "skills": "技能",
    "numbers": "数字",
}

SECTION_KEYWORDS = {
    "education": ("教育", "学历", "学校", "大学", "学院", "本科", "专科", "硕士", "研究生", "博士", "学士", "gpa"),
    "internships": ("实习", "工作经历", "任职", "在职", "工程师", "助理", "专员", "经理", "前台", "运营", "岗位", "职责"),
    "projects": ("项目", "比赛", "竞赛", "作品", "开源", "课题", "实践", "github"),
    "skills": ("技能", "技术栈", "掌握", "熟悉", "熟练", "了解", "工具", "编程", "框架", "证书", "英语", "cet"),
}

SOURCE_MAX_CHARS = 80
TEXT_MAX_CHARS = 60

# 章节标题 -> 主节映射；没命中映射的章节（如基本信息）里的行退回 _classify 行级分类
SECTION_TITLE_MAP = (
    (("教育", "学历"), "education"),
    (("实习", "工作"), "internships"),
    (("项目", "科研", "实践"), "projects"),
    (("技能",), "skills"),
    (("培训",), "education"),
    (("荣誉", "证书", "奖项"), "skills"),
)


def _classify(line):
    # 先按关键词归节；都不命中且含数字的行归入 numbers，其余丢弃（宁漏勿错）
    low = line.lower()
    for section, keywords in SECTION_KEYWORDS.items():
        if any(keyword in low for keyword in keywords):
            return section
    if re.search(r"\d", line):
        return "numbers"
    return ""


def _clean_text(line):
    # 连续空白压成单个空格再截断，是给人看的一句话摘要
    return re.sub(r"\s+", " ", line).strip()[:TEXT_MAX_CHARS]


def _section_from_title(title):
    for keywords, section in SECTION_TITLE_MAP:
        if any(keyword in title for keyword in keywords):
            return section
    return ""


def build_profile(raw_text: str) -> dict:
    """把简历原文切成结构化块。不调用模型，纯规则切分。

    先按章节切分（复用 parser 的章节识别），章节内的行归属由章节决定；
    只有落在未映射章节（如基本信息）里的行，才退回 _classify 关键词分类；
    空章节（孤立标题）回填：把标题本身当一个条目，归到上一个非空章节；
    numbers 兜底仍然对全文逐行生效：含数字但没进任何主节的行归入 numbers。
    """
    profile = {section: [] for section in SECTIONS}
    seen = set()

    def add(section, line, origin=""):
        # source 直接取原文行的切片，保证 raw_text.find(source) >= 0 恒成立
        source = line[:SOURCE_MAX_CHARS]
        if source in seen:
            return
        seen.add(source)
        if section == "numbers":
            match = re.search(r"\d+(?:\.\d+)?", line)
            profile["numbers"].append(
                {
                    "text": _clean_text(line),
                    "value": match.group(0) if match else "",
                    # 数字来源的章节归属（映射后的键），不在任何已映射章节时为空
                    "section": origin,
                    "source": source,
                }
            )
        else:
            profile[section].append({"text": _clean_text(line), "source": source})

    last_section = ""
    for title, lines in split_text_sections(str(raw_text or "")).items():
        section = _section_from_title(title)
        if not lines:
            # 空章节回填：标题本身当一个条目，优先归到上一个非空章节
            if last_section:
                add(last_section, title, origin=last_section)
            elif section:
                add(section, title, origin=section)
            else:
                classified = _classify(title)
                if classified:
                    add(classified, title)
            continue
        for line in lines:
            if section:
                add(section, line, origin=section)
            else:
                classified = _classify(line)
                if classified:
                    add(classified, line, origin=section)
        last_section = section
    return profile


def profile_to_text(profile: dict, max_chars: int = 1500) -> str:
    """压成给模型看的文本，超长按节截断。"""
    if not isinstance(profile, dict):
        return ""
    out = ""
    for section in SECTIONS:
        entries = [entry for entry in (profile.get(section) or []) if isinstance(entry, dict)]
        if not entries:
            continue
        header = f"【{SECTION_LABELS[section]}】"
        candidate = f"{out}\n{header}" if out else header
        if len(candidate) > max_chars:
            # 连节标题都放不下：前面的节完整保留，到此为止
            break
        out = candidate
        for entry in entries:
            line = f"- {str(entry.get('text') or '')}"
            next_out = f"{out}\n{line}"
            if len(next_out) > max_chars:
                break
            out = next_out
    return out


def to_json(profile: dict) -> str:
    data = {section: list((profile or {}).get(section) or []) for section in SECTIONS}
    return json.dumps(data, ensure_ascii=False, indent=2)


def from_json(text: str) -> dict:
    """解析失败抛 ValueError（含 JSONDecodeError），由调用方决定怎么提示。"""
    data = json.loads(str(text or ""))
    if not isinstance(data, dict):
        raise ValueError("profile 必须是 JSON 对象")
    return {section: list(data.get(section) or []) for section in SECTIONS}


def save_profile_if_enabled(raw_text: str, profile: dict) -> str:
    """LOCAL_STORE=1 时落盘到 data/profiles/<md5 前 8 位>.json，返回路径；关闭时返回空串。

    Streamlit Cloud 文件系统是临时的，云端默认不落盘，主存是 session_state。
    """
    if not config.LOCAL_STORE:
        return ""
    key = hashlib.md5(str(raw_text or "").encode("utf-8")).hexdigest()[:8]
    config.PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    path = config.PROFILE_DIR / f"{key}.json"
    path.write_text(to_json(profile), encoding="utf-8")
    return str(path)