# 并发检查

手段：脚本，多客户端/线程通过 Barrier 同时开始，使用临时真实 SQLite。

对象：批改请求幂等和任务领取。

判据：同键返回同一任务；异键只有一次受理；多工作线程只调用一次模型、只生成一个完成报告。

命令：`python -m pytest tests/test_high_risk.py -q -k concurrency`

结果：3 项通过。4 个同键请求均 202；4 个异键请求为 202/409/409/409；4 工作线程仅调用一次测试模型。证据 `reports/evidence/gate-green-risk.txt`。这是功能竞争检查，不是吞吐量压测。
