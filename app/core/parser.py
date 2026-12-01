from pathlib import Path

import pdfplumber
from docx import Document

SECTION_HINTS = (
    "教育", "学历", "实习", "工作", "项目", "科研", "技能", "荣誉", "获奖",
    "证书", "自我评价", "个人", "校园", "实践", "经历", "培训",
)


def _is_heading(line: str) -> bool:
    text = line.strip()
    if not text or len(text) > 24:
        return False
    if text[-1] in "。.;；,，:：":
        return False
    return any(hint in text for hint in SECTION_HINTS)


def _split_sections(lines):
    sections = []
    current_title = "基本信息"
    current = []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if _is_heading(line):
            if current:
                sections.append({"title": current_title, "content": "\n".join(current)})
            current_title = line
            current = []
        else:
            current.append(line)
    if current:
        sections.append({"title": current_title, "content": "\n".join(current)})
    return sections


def split_text_sections(raw_text: str) -> dict:
    """把纯文本按章节切开，键名与 SECTION_HINTS 一致。

    返回 {章节标题: [该章节下的行, ...]}；同名章节的行合并进同一个键。
    标题判定复用 _is_heading；与 _split_sections 的差别：标题后没有内容行时，
    该章节以空列表保留（标题行信息不丢，由 build_profile 的空章节回填兜底），
    因此这里不复用 _split_sections（它会把孤立标题整个丢掉），但判定规则同源。
    """
    grouped = {}
    current_title = "基本信息"
    for raw in str(raw_text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if _is_heading(line):
            # 给上一个标题留位置：若它一直没等到内容行，就以空章节保留
            if current_title != "基本信息":
                grouped.setdefault(current_title, [])
            current_title = line
        else:
            grouped.setdefault(current_title, []).append(line)
    if current_title != "基本信息":
        grouped.setdefault(current_title, [])
    return grouped


def _read_docx(path: Path):
    doc = Document(str(path))
    lines = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                lines.append(" | ".join(cells))
    # .docx 没有可靠的页数概念，返回 None；图片数统计内联图片
    image_count = len(doc.inline_shapes)
    return lines, None, image_count


def _read_pdf(path: Path):
    lines = []
    image_count = 0
    with pdfplumber.open(str(path)) as pdf:
        page_count = len(pdf.pages)
        for page in pdf.pages:
            text = page.extract_text() or ""
            lines.extend(text.splitlines())
            image_count += len(page.images)
    return lines, page_count, image_count


def parse_resume(path):
    path = Path(path)
    suffix = path.suffix.lower()
    warnings = []

    if suffix == ".docx":
        lines, page_count, image_count = _read_docx(path)
    elif suffix == ".pdf":
        lines, page_count, image_count = _read_pdf(path)
    elif suffix == ".doc":
        raise ValueError("旧版 .doc 暂不支持，请用 Word 另存为 .docx 后再上传")
    else:
        raise ValueError(f"不支持的文件类型：{suffix}")

    raw_text = "\n".join(line for line in (l.strip() for l in lines) if line)
    if not raw_text.strip():
        warnings.append("没有解析到文字，可能是扫描版 PDF（图片）或文字已转曲，需要 OCR 才能读取")

    return {
        "filename": path.name,
        "kind": suffix.lstrip("."),
        "raw_text": raw_text,
        "sections": _split_sections(lines),
        "char_count": len(raw_text),
        "page_count": page_count,
        "image_count": image_count,
        "warnings": warnings,
    }