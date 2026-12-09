# 七类核查清单（本轮GitHub验收）

本轮来源：https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48336419832（attempt 1）；PR head 622317dca2ea82c451c403ef3f5fd595f3817940；实际 checkout 合并引用 50f8a1831ed978f18bed190aa76769cb8693e290。CI 在执行前清除旧证据，仅记录本轮输出。原始结构化结果：reports/github-final-evidence.json。

| 类别 | 对象与怎么查 | 判据 | 本轮结果 |
|---|---|---|---|
| 接口入口 | tests/test_identity.py、tests/test_learning.py，非法参数/未登录/跨学生请求 | 与各接口契约一致，不泄露内容 | 完整回归182项集合通过 |
| 业务逻辑 | tests/test_feedback.py、tests/test_student_workspace.py与scripts/e2e_demo.py，对照上传/反馈/练习场景 | 正误与订正保留，PDF可下载，操作状态符合断言 | 完整回归及浏览器五步通过 |
| 数据库 | tests/test_high_risk.py、tests/test_database_durability.py，ABORT与提交回滚 | 失败无孤立行/文件，成功可读取 | 事务4项及持久性回归通过 |
| 公共函数 | make check的五模块覆盖率与边界用例 | 覆盖率≥75%，空值及边界断言通过 | 91.09%，1094/1201语句 |
| 错误处理 | tests/test_feedback.py、tests/test_high_risk.py，模型/存储故障注入 | 失败状态与业务码正确，不伪造下载成功 | 完整回归通过 |
| 安全 | scripts/source_audit.py、make check-security、Python/npm依赖审计 | 检测命令成功、审计无已知漏洞、越权反例通过 | 78项安全测试通过；两端及Python审计通过 |
| 性能 | scripts/bench_matrix.py，三接口20并发各60秒 | 0错误，读P95≤500ms/写≤1000ms | 75.055/74.597/526.013ms，通过 |

源码检查与声明依赖审计的对象以脚本及锁文件为准；安全集合与完整回归重叠。独立门户启动单列，不能用两端构建结果替代登录测试。
