import hmac
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import streamlit as st

BASE_DIR = Path(__file__).resolve().parents[2]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

# 输入边界：文件最大 5MB，简历正文最多分析前 15000 字
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_CHARS = 15000

# 云端部署时，Streamlit Secrets 不会自动变成环境变量，这里手动搬运一次
# （只做搬运，绝不打印或展示 Key 的内容）
try:
    _secrets = dict(st.secrets)
except Exception:
    _secrets = {}

for _secret_key in ("DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL", "ACCESS_CODE"):
    if _secret_key in _secrets:
        os.environ[_secret_key] = str(_secrets[_secret_key])

from app import config
from app.core.agent import run_agent
from app.core.exporter import build_docx, build_pdf
from app.core.job_profile import load_profiles, match_direction, match_job, search_url
from app.core.llm import analyze_resume
from app.core.parser import parse_resume
from app.core.profile import build_profile

st.set_page_config(page_title="简历助手 jl", layout="wide")
st.title("简历助手 jl")
st.caption("上传简历 → AI 给出针对性修改意见 → 导出 Word / PDF")


# 访问口令：只有设置了 ACCESS_CODE 才生效，本地不设则完全跳过
_access_code = os.getenv("ACCESS_CODE", "").strip()
if _access_code and not st.session_state.get("_authed"):
    _input_code = st.text_input("访问口令", type="password")
    if not _input_code:
        # 没输入口令时停在当前页，不渲染后面的上传界面
        st.stop()
    if hmac.compare_digest(_input_code.encode("utf-8"), _access_code.encode("utf-8")):
        st.session_state["_authed"] = True
        st.rerun()
    else:
        st.error("访问口令不正确")
        st.stop()

# 方向标准加载失败时直接报错，不静默跳过
try:
    profiles = load_profiles()
except Exception as exc:
    st.error(f"方向配置加载失败：{exc}")
    st.stop()

LEVEL_LABELS = {
    "have": "✅ 已具备",
    "partial": "⚠️ 部分具备",
    "missing": "❌ 缺失",
    "unknown": "❓ 未体现",
}


def render_analysis(analysis):
    score = analysis.get("score")
    if score is not None:
        st.metric("综合评分", f"{score} / 100")
    match_score = analysis.get("match_score")
    if match_score is not None:
        st.metric("JD 匹配度", f"{match_score} / 100")
    if analysis.get("overall"):
        st.subheader("总体评价")
        st.write(analysis["overall"])

    jd_hits = analysis.get("jd_hits") or []
    jd_gaps = analysis.get("jd_gaps") or []
    if jd_hits or jd_gaps:
        hit_col, gap_col = st.columns(2)
        with hit_col:
            st.subheader("已命中要求")
            for item in jd_hits:
                st.markdown(f"- {item}")
        with gap_col:
            st.subheader("缺失要求")
            for item in jd_gaps:
                st.markdown(f"- {item}")

    suggestions = analysis.get("suggestions") or []
    if suggestions:
        st.subheader("逐条修改意见")
        for i, item in enumerate(suggestions, 1):
            with st.expander(f"{i}. {item.get('section', '')}", expanded=(i == 1)):
                if item.get("problem"):
                    st.markdown(f"**问题：** {item['problem']}")
                if item.get("evidence"):
                    st.caption(f"原文依据：{item['evidence']}")
                if item.get("advice"):
                    st.markdown(f"**建议：** {item['advice']}")
                if item.get("rewrite"):
                    st.success(f"改写示例：{item['rewrite']}")
    if analysis.get("keywords_missing"):
        st.subheader("缺失关键词")
        st.write("、".join(str(k) for k in analysis["keywords_missing"]))
    if analysis.get("next_steps"):
        st.subheader("下一步优先做")
        for step in analysis["next_steps"]:
            st.markdown(f"- {step}")


def render_agent_trace(trace):
    # Agent 轨迹：它到底跑了几步、哪次被拦截、哪次参数错了
    rows = [
        {
            "轮次": entry.get("round"),
            "工具": entry.get("tool"),
            "参数指纹": entry.get("args_hash", ""),
            "拦截": "是" if entry.get("blocked") else "否",
            "参数错误": "是" if entry.get("arg_error") else "否",
        }
        for entry in trace
    ]
    with st.expander("Agent 轨迹"):
        st.table(rows)



def render_job_result(result):
    st.subheader(f"岗位诊断：{result.get('direction', '')}")
    if result.get("summary"):
        st.write(result["summary"])
    rows = [
        {
            "能力": row.get("item", ""),
            "状态": LEVEL_LABELS.get(row.get("level"), LEVEL_LABELS["unknown"]),
            "依据": row.get("evidence", ""),
            "说明": row.get("note", ""),
        }
        for row in result.get("table", [])
    ]
    st.table(rows)
    st.caption("能力项由模型按该岗位的招聘要求判断，仅供参考")
    priorities = result.get("priorities") or []
    if priorities:
        st.subheader("优先补什么")
        for entry in priorities:
            st.markdown(f"**{entry.get('item', '')}**")
            st.markdown(f"- 为什么：{entry.get('reason', '')}")
            st.markdown(f"- 怎么补：{entry.get('how', '')}")
    elif any(row.get("level") in ("missing", "partial") for row in result.get("table", [])):
        st.info("模型没有给出补强建议，可点重新诊断")


def render_agent_review(result):
    """Agent 复核结果的渲染：报错只提示一行不影响主结果，成功渲染表格与轨迹。"""
    if "error" in result:
        st.warning(result["error"])
        if result.get("trace"):
            render_agent_trace(result["trace"])
        return
    if result.get("summary"):
        st.write(result["summary"])
    rows = [
        {
            "能力": row.get("item", ""),
            "状态": LEVEL_LABELS.get(row.get("level"), LEVEL_LABELS["unknown"]),
            "依据": row.get("evidence", ""),
            "说明": row.get("note", ""),
        }
        for row in result.get("table", [])
    ]
    st.table(rows)
    priorities = result.get("priorities") or []
    if priorities:
        st.subheader("优先补什么（Agent）")
        for entry in priorities:
            st.markdown(f"**{entry.get('item', '')}**")
            st.markdown(f"- 为什么：{entry.get('reason', '')}")
            st.markdown(f"- 怎么补：{entry.get('how', '')}")
    if result.get("trace"):
        render_agent_trace(result["trace"])


with st.sidebar:
    st.header("当前配置")
    st.write(f"模型：`{config.MODEL}`")
    st.write(f"接口地址：`{config.BASE_URL}`")
    if not config.API_KEY:
        st.warning("未检测到 API Key，请在 .env 或平台 Secrets 里填写 DEEPSEEK_API_KEY")

uploaded = st.file_uploader("上传简历（.docx 或 .pdf）", type=["docx", "pdf"])

if not uploaded:
    st.info("先上传一份简历开始。")
    st.stop()

# 先卡文件大小，避免超大文件把解析撑爆
if uploaded.size > MAX_UPLOAD_BYTES:
    st.error("文件超过 5MB，请压缩后重试")
    st.stop()

# 上传文件放进临时目录，解析完就自动删除，云端不留下任何简历文件
try:
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir) / Path(uploaded.name).name
        tmp_path.write_bytes(uploaded.getbuffer())
        parsed = parse_resume(tmp_path)
except Exception as exc:
    st.error(f"解析失败：{exc}")
    st.stop()

# 换文件时清空上一份的分析结果（必须发生在渲染结果之前，否则这一帧还会闪旧数据）
previous_file_id = st.session_state.get("uploaded_file_id")
current_file_id = getattr(uploaded, "file_id", None)
if config.should_reset_session(previous_file_id, current_file_id):
    config.clear_result_state(st.session_state)
st.session_state["uploaded_file_id"] = current_file_id

for warning in parsed.get("warnings", []):
    st.warning(warning)

# 文本太短直接中止：拿空文本让模型分析，只会得到凭空编造的建议
if len(parsed["raw_text"].strip()) < config.MIN_TEXT_CHARS:
    page_count = parsed.get("page_count")
    st.error("没能从这份文件里提取到可用文字，已停止分析，避免模型凭空编造。")
    st.markdown(
        f"""
**诊断信息**

- 页数：{page_count if page_count is not None else "未知（.docx 没有页数概念）"}
- 提取字符数：{parsed['char_count']}
- 检测到图片：{parsed.get('image_count', 0)} 张

**可能原因**

1. 扫描件（图片型 PDF）
2. 文字转曲（设计软件导出，文字被转成矢量轮廓）
3. 加密或权限限制

**建议**：用 Word 打开后另存为 PDF 再上传，或直接上传 .docx。
"""
    )
    st.stop()

left, right = st.columns([1, 1])
with left:
    st.subheader("解析结果")
    st.caption(f"文件：{parsed['filename']}　字符数：{parsed['char_count']}")
    st.text_area("简历原文", parsed["raw_text"], height=420, disabled=True)
with right:
    st.subheader("目标岗位")

    job_title = st.text_input("目标岗位", key="job_title")
    job_jd = st.text_area("岗位 JD（选填）", key="job_jd", height=220)
    background = st.text_area("你的背景 / 想做什么职业", height=200)

    job_title_value = (job_title or "").strip()
    start_disabled = not job_title_value
    if start_disabled:
        st.caption("请先填目标岗位")
    use_agent = st.checkbox("用 Agent 复核（慢约 10 秒，会自己翻简历）", key="use_agent")
    action_cols = st.columns(2)
    with action_cols[0]:
        if st.button("开始分析", type="primary", disabled=start_disabled):
            if not config.API_KEY:
                st.error("缺少 API Key，无法调用模型。请在 .env 或 Secrets 中填写后重启。")
            else:
                raw_text = parsed["raw_text"]
                if len(raw_text) > MAX_CHARS:
                    raw_text = raw_text[:MAX_CHARS]
                    st.warning("简历较长，仅分析前 15000 字")
                jd_text, jd_truncated = config.prepare_jd(job_jd)
                if jd_truncated:
                    st.warning("JD 较长，仅比对前 3000 字")
                with st.spinner("AI 正在分析岗位匹配..."):
                    st.session_state["job_result"] = match_job(raw_text, job_title_value, jd_text)
                    st.session_state["job_fingerprint"] = config.jd_fingerprint(jd_text)
                    st.session_state["job_title_used"] = job_title_value
                    st.session_state["active_view"] = "job"
                if use_agent:
                    # Agent 复核：报错不影响主结果，只会在结果下方提示一行
                    with st.spinner("Agent 正在复核（自主翻简历，约 10 秒）..."):
                        try:
                            # run_agent 的第一参数是 build_profile 的事实库，不是原文
                            agent_profile = build_profile(raw_text)
                            st.session_state["agent_result"] = run_agent(agent_profile, job_title_value)
                        except Exception as exc:
                            st.session_state["agent_result"] = {"error": f"Agent 复核失败：{exc}"}
                else:
                    # 不勾时清掉上一次的复核结果，避免旧内容混进本轮渲染
                    st.session_state.pop("agent_result", None)
    with action_cols[1]:
        if st.button("生成修改意见", type="primary"):
            if not config.API_KEY:
                st.error("缺少 API Key，无法调用模型。请在 .env 或 Secrets 中填写后重启。")
            else:
                raw_text = parsed["raw_text"]
                if len(raw_text) > MAX_CHARS:
                    raw_text = raw_text[:MAX_CHARS]
                    st.warning("简历较长，仅分析前 15000 字")
                jd_text, jd_truncated = config.prepare_jd(job_jd)
                if jd_truncated:
                    st.warning("JD 较长，仅比对前 3000 字")
                with st.spinner("AI 正在分析简历..."):
                    st.session_state["analysis"] = analyze_resume(
                        raw_text, job_title_value, background, jd_text
                    )
                    st.session_state["source_name"] = parsed["filename"]
                    st.session_state["jd_fingerprint"] = config.jd_fingerprint(jd_text)
                    st.session_state["active_view"] = "jd"

active_view = st.session_state.get("active_view")

job_result = st.session_state.get("job_result")
if active_view == "job" and job_result:
    st.divider()
    if "error" in job_result:
        # 失败态绝不渲染表格或分数
        st.error(job_result["error"])
        error_debug = job_result.get("debug") or {}
        if error_debug:
            with st.expander("查看模型原始返回（调试）"):
                st.write(f"问题：{error_debug.get('problems', [])}")
                st.write("第一次返回（截断 800 字）：")
                st.text(error_debug.get("raw_first", ""))
                if error_debug.get("raw_second"):
                    st.write("第二次返回（截断 800 字）：")
                    st.text(error_debug.get("raw_second", ""))
    else:
        result_tabs = st.tabs(["能力诊断", "JD 匹配"])
        with result_tabs[0]:
            render_job_result(job_result)
            agent_result = st.session_state.get("agent_result")
            if agent_result:
                st.divider()
                st.subheader("Agent 复核")
                render_agent_review(agent_result)
        with result_tabs[1]:
            match = job_result.get("match")
            if match:

                hit_col, gap_col = st.columns(2)
                with hit_col:
                    st.subheader("已命中要求")
                    for item in match.get("jd_hits") or []:
                        st.markdown(f"- {item}")
                with gap_col:
                    st.subheader("缺失要求")
                    for item in match.get("jd_gaps") or []:
                        st.markdown(f"- {item}")
            else:
                st.info("未提供 JD，无法做逐条匹配；把招聘信息粘进来即可")

analysis = st.session_state.get("analysis")
if active_view == "jd" and analysis:
    st.divider()
    if st.session_state.get("jd_fingerprint", ""):
        stored_jd_fp = st.session_state.get("jd_fingerprint", "")
        if config.jd_changed(stored_jd_fp, job_jd):
            # JD 改了但没重新分析：明确提示，避免用户以为结果还是最新的
            st.info("JD 已修改，请重新分析")
        else:
            st.caption("本次分析基于岗位 JD")
    if "error" in analysis:
        # 模型或解析出错时只展示错误，不渲染残缺结果
        st.error(analysis["error"])
    else:
        render_analysis(analysis)

        st.divider()
        st.subheader("导出")
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        # 直接生成字节流，不写入 data/outputs，适配云端临时文件系统
        docx_bytes = build_docx(analysis, st.session_state.get("source_name", ""))
        pdf_bytes = build_pdf(analysis, st.session_state.get("source_name", ""))

        col1, col2 = st.columns(2)
        with col1:
            st.download_button(
                "下载 Word",
                data=docx_bytes,
                file_name=f"简历修改建议_{stamp}.docx",
                mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        with col2:
            st.download_button(
                "下载 PDF",
                data=pdf_bytes,
                file_name=f"简历修改建议_{stamp}.pdf",
                mime="application/pdf",
            )