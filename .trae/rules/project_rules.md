# 简历助手 JL 项目规则（Trae）

完整准则见仓库根目录 AGENTS.md。核心要求：

- 只改必须改的行，不顺手重构；禁止 git add -A；路径从文件系统复制。
- Key 只在服务端环境变量 / Streamlit Secrets，禁止进代码、前端、日志。
- 输入边界：5MB、15000 字截断需 warning、少于 50 字中止且不调用模型。
- 模型只用原文事实；rewrite 里原文没有的内容标注【需你补充】；每条建议带 evidence 逐字引用。
- 能力四档：have / partial / missing / unknown，unknown 不得当成 missing。
- 输出结构校验失败先重试一次，仍失败返回 error，不渲染成"全部未体现"。
- prompt 注入当天日期；date.today() 必须在函数体内求值。
- 交付自证：pytest 原始输出、git status --porcelain、每条改动的文件:行号。
- 说"已推送"必须贴 git status -sb 第一行且含 origin/分支名。
- 简历是 PII：不落盘、不打印原文、导出返回 BytesIO。
