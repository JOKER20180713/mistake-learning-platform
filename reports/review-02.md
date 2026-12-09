# 评审 02：并发幂等与任务领取

日期：2026-12-09。方式：AI 自审 + 真实 SQLite 多线程集成检查。

对象：批改任务受理和工作线程领取。判据：同一材料并发受理只创建一个 job/report；同键请求返回相同 job；不同键只有一个被接受；工作线程竞争时模型只执行一次。

执行：`python -m pytest tests/test_high_risk.py -q -k concurrency`。

四个客户端由 Barrier 同步开始，同键返回 4 个 202 且 job_id 相同；不同键返回一个 202、三个 409。四个工作线程竞争同一 job，模型调用计数为 1，完成报告计数为 1。

结果：3 项通过，包含于 `reports/evidence/gate-green-risk.txt` 的 8 项中。未发现这三个场景下的重复创建或重复执行。仅为四线程单机 SQLite 检查，不等于分布式或负载性能保证。
