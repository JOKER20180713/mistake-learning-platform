# 现有 PR 检查说明

本批继续使用主分支已有的 `project-check / check`。PR 更新后，GitHub Actions 检查合并候选版本，运行现有并发、事务和权限风险测试。测试命令为 `python -m pytest tests/test_high_risk.py -q --tb=short`。

本次仅接通旧检查，不扩展测试范围；通过不等于完整业务验收。合并仍须另一位成员真实批准。
