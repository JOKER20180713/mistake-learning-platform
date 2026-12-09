# 合并版本的三人分工复核

复核日期为 2026-12-09。基线为 `9e553c7501aede3a3a09ef2e7603538d1603b6b3`。仓库历史评审保留原日期和范围，本记录补充集成后的实际结果。

|职责与对象|本轮方法与判据|观察|
|---|---|---|
|孙翌程 · 上传、共享题面与图谱页面|从锁文件构建 React 和 Vue 前端；在 Chromium 通过登录表单和实际按钮上传，确认录入的原答、人工复核和图谱条目；执行 Node 公共组件测试。|12 项通过；浏览器走通六个业务步骤，未捕获 JavaScript 异常。原图用合成练习，现场操作见视频。|
|司浩鸣 · 后端、数据与交付|运行 CI 的八项检查；在干净依赖环境运行完整回归，查看数据库初始化、文件来源和门户工作流的失败信息。|基线全测暴露缺失启动图片。交付版补入本地演示标志，标明来源并校验其摘要，恢复便携入口缺少的 JS 和 CSS，接入真实 Chromium 后全测 179 项通过。|
|周潇洋 · 模型、检索及公共工程|核对离线提示、教师是否仍能复核，以及 `server/feedback.py` 中测试提供者与真实模型调用的分支；运行含反馈记录、失败恢复和练习生命周期的全测。|无在线模型凭据时，原图仍保存并给出人工复核入口。记录可追踪到知识点。本轮没有测量在线模型准确率、题库真实召回率或线上推理延迟。|

## 当前主干与交付版

- `main` 的必需检查在 [GitHub Actions](https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48315016189) 通过，工作流只运行 `tests/test_high_risk.py`。历史红绿运行见 `reports/gate.md`。GitHub 把历史失败 PR 标记为 blocked 时该 PR 同时是草稿，不能从这个字段单独推断唯一阻止因素。
- 基线的 `make check-full` 首次结果为 77 passed、3 failed、99 errors。初始化直接读取缺失的 `web/ai-xinmiao-logo.png`，该缺失导致大量夹具在执行测试前失败。另有两项真实 Chromium PDF 渲染测试失败。见 `reports/evidence/main-full-summary.txt`。
- 交付版明确采用此前交付中的替代图标，保留原文件声明的摘要，测试仍实际核对新素材字节。两份便携入口静态文件取自同一版本。教师演示夹具使用临时 SQLite 与动态生成的账号，完整回归使用实际 Chromium 渲染 PDF。见 `reports/evidence/local-full.txt`、`reports/evidence/browser/result.json`。
- 基线的[门户工作流](https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48315013710)在启动 job 之前即失败。GitHub 报 `portal-runtime.yml` 第 21、22 行在 job 环境变量里无法识别 `runner.temp`。交付版在首个 shell 步骤通过 `$RUNNER_TEMP`、`$GITHUB_ENV` 设置两个目录。工作流解析修复与托管 PostgreSQL 完整门户验收分开记录。

- 在课程分支重新启动门户流水线后，前端构建与制品打包通过，[第一次分支运行](https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48319487732)在初始化 PostgreSQL 时报告缺少课程字典。初始化器还引用缺失的可见数学图谱。交付版增加两份仅含一个演示年级、数学教材和整数加法知识点的合成夹具：`deploy/seed/public-curriculum.json`、`deploy/seed/math-visible-graph.json`。最终远端结果见 `reports/course-acceptance.md`。
