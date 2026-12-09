# 评审 03：本地通过与合并门禁的差距

日期：2026-12-09。方式：AI 配置审查、仓库读取和实际 GitHub Actions 运行。

对象：检查入口、CI 和 main 分支设置。判据：同一命令本地/CI 执行，失败返回非零；main 要求状态检查通过才能合并。

发现：原远端只有规范文档，没有工作流，main 未受保护。仅保存本地测试日志无法证明门禁生效。

处理：用户要求小范围发布，建立最小高风险测试切片和 `make check`，草稿 PR #1。新干净目录运行 8 项通过；GitHub Actions 的 pull_request 运行也成功。

- PR：https://github.com/JOKER20180713/mistake-learning-platform/pull/1
- CI：https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48194187879
- 提交：`2dfb0fc35262a24ac759b6ea1884240ac8b9a4d2`

结论：CI 已运行通过；用户保存后已读取确认：main protected=true，必需检查 check，enforcement_level=everyone。详细 protection 接口受集成权限限制，strict/force-push 子设置未独立核验。不得把草稿状态或 CI 成功写成“门禁已全部完成”。本地 142 项与远端 8 项属于不同检查范围。
