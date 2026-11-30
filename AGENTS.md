# AGENTS.md — 简历助手 JL

## 0. 项目速览

- 路径：本仓库根目录；仓库 https://github.com/piao-shun/Ajl-github（Public）
- 技术栈：Python 3.12 + Streamlit（界面）+ FastAPI（app/main.py，预留未部署）+ openai SDK 调 DeepSeek + python-docx / pdfplumber / reportlab
- 线上：https://jl-resume.streamlit.app/ （Streamlit Community Cloud，免费层休眠，冷启动约 30 秒）
- 目录：app/config.py、app/core/{parser,llm,prompts,exporter,job_profile}.py、app/ui/streamlit_app.py、data/{job_profiles.json,samples}、tests/
- 它只做三件事：解析简历 → 按方向或 JD 给差距诊断 → 导出 Word/PDF

## 1. 沟通

- 不要迎合。判断错了直接说错了，第一句给结论。
- 先检查问题本身有没有错误前提；不确定就说不确定，不要用确定语气猜。
- 编码前说明假设；有歧义先问。

## 2. 动手前

- 先读文件再改，不要凭记忆写代码。
- 多步骤任务先给计划：[步骤] → 验证方式。
- 只做被要求的事，不顺手重构、不新增依赖。

## 3. 改动纪律

- 只碰必须碰的行；匹配现有风格（中文注释、类型注解、Path 拼接）。
- 禁止 git add -A / git add .：只 add 具体文件。
- 路径从文件系统复制，不手打。
- 发现无关问题：写进报告，不要动。

## 4. 安全与隐私（本项目最重要）

- 模型 Key 只从环境变量或 Streamlit Secrets 读取；禁止写进代码、禁止下发给前端、禁止写进日志。
- 线上必须配置 ACCESS_CODE；口令比较用 hmac.compare_digest 且两边 encode("utf-8")。
- 输入边界必须存在：上传 ≤5MB（server.maxUploadSize 也要设）、正文 ≤15000 字并 warning、少于 50 字直接中止且不调用模型。
- 简历是 PII：不落盘、导出返回 BytesIO、日志与报错不打印简历原文。
- 禁止在没有口令的情况下把应用设为公开。

## 5. 模型输出

- prompt 必须注入当天日期（date.today() 在函数体内求值，不要在模块导入时算）。
- 只能使用简历原文中的事实：新增的公司、数字、技术栈一律不允许出现在 rewrite 里；原文没有的内容用【需你补充】标注。
- 每条建议必须带 evidence，且为原文逐字引用；界面与导出都要显示 evidence。
- 能力诊断只有四档：have / partial / missing / unknown。unknown 专指"简历没提但用户可能有"，不要与 missing 混用。
- 输出结构必须校验：字段缺失、行数不足 → 重试一次并附修复提示 → 仍不合格返回 {"error": ...}，绝不渲染成"全部未体现"。
- 三态：成功 / 部分成功 / 失败。部分成功要告诉用户缺了哪几项。

## 6. 交付与自证（本项目完成标准）

- `python -m pytest -q` 原始输出，且总数不得少于上一轮。
- `git status --porcelain` 为空。
- 每条改动：文件:行号 + 改前/改后 3-5 行。
- 涉界面的改动：写清"用户会看到什么"，并给出对应代码的 文件:行号。
- 说"已推送"必须贴 `git status -sb` 第一行且含 origin/分支名。
- 最后一节「我没做到 / 不确定的」，如实写。

## 7. 部署

- Streamlit Cloud：Secrets 放 DEEPSEEK_API_KEY 与 ACCESS_CODE（TOML 格式）；改完必须 Manage app → Reboot app。
- 分支保持 main；.gitignore 不能忽略 .streamlit/config.toml（只忽略 .streamlit/secrets.toml）。
- 部署后先用真实简历走一遍；免费层冷启动 30 秒属正常，不要当故障。

## 8. 禁止

- 禁止提交 .env、.streamlit/secrets.toml、data/uploads/、data/outputs/ 下的真实文件。
- 禁止在 prompt 或代码里引入"预训练/微调"之类本项目没有的能力描述。
