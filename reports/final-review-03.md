# 评审03：三接口并发与延迟

手段：GitHub Actions HTTP压测＋AI比较日志。对象：scripts/bench_matrix.py、server/db.py。

判据：20并发，每接口60秒，错误为0；查询/检索P95≤500ms，写入P95≤1000ms。1和80并发另作10秒边界探测，不改20并发验收阈值。

发现：[前次性能job](https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48330755937/job/148398291870)20并发写入P95为2986.197ms，超出1000ms。

修复：调整SQLite读写并发配置并保留FULL同步，增加提交可见性与回滚断言。本次Windows runner使用SQLite 3.55.0，旧版本回退到兼容日志模式；版本与同步级别有回归断言。

复测：[性能job](https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48336419832/job/148418622974)在4核Windows runner、Python3.12.10、Waitress24线程、合成库中执行。20并发：查询24481请求，P95=75.055ms，407.76QPS；检索24756请求，P95=74.597ms，412.36QPS；写入4270请求，P95=526.013ms，70.39QPS；三者错误均0。

边界：80并发写入P95=1413.089ms，原始结果保留passed=false，本报告只确认20并发目标。本轮来源：https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48336419832（attempt 1）；PR head 622317dca2ea82c451c403ef3f5fd595f3817940；实际 checkout 合并引用 50f8a1831ed978f18bed190aa76769cb8693e290。CI 在执行前清除旧证据，仅记录本轮输出。原始结构化结果：reports/github-final-evidence.json。

命令：`python scripts/bench_matrix.py`。完整结果见reports/github-final-evidence.json。
