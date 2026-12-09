# 七类核查清单

以下只记录已实际执行的范围，不将未来目标标为通过。

| 类别 | 检查手段与判据 | 状态与证据 |
|---|---|---|
| 接口输入 | pytest 非法输入、会话及字段验证 | 已纳入本地 142 项；tests/test_student_workspace.py、test_feedback.py |
| 业务逻辑 | 幂等、版本与报告失败恢复断言 | 本地通过；reports/evidence/gate-full.txt |
| 数据库 | SQLite trigger 故障及行数/文件回滚断言 | 4 项事务检查通过；risk-transaction.md；慢查询检测未做 |
| 公共函数 | 核心三模块覆盖率阈值 75% | 实测 89.63%；coverage.json；不代表整个迁移项目 |
| 错误处理 | 写盘失败、数据库失败、PDF 失败注入 | 通过；review-01.md、risk-transaction.md |
| 安全 | 发布范围密钥模式扫描、未登录/授权撤销反例 | 已执行并通过；依赖漏洞审计未执行，不声明高危为零 |
| 性能 | 固定负载 P95/吞吐量阈值 | 未执行；并发功能测试不能代替压测 |
