# 高风险核查：并发

手段：脚本集成测试。检查对象：tests/test_high_risk.py中的test_concurrency_feedback_submission_is_single_task及test_concurrency_worker_claim_calls_model_once。方法：Barrier同步4个客户端提交、4个worker抢占；真实SQLite存储。

判据：同键返回同一任务，异键只有一次受理，模型只调用一次。

结果：该文件全部8项包含于本轮182项完整回归及78项安全集合；本类别3项通过。两集合重叠，不相加计算。并发、事务验证使用真实临时SQLite与文件系统，模型为合成替身。

证据：[核心job](https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48336419832/job/148418623939)及其core-evidence-1中的check-tests.xml、security-tests.xml。本轮来源：https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48336419832（attempt 1）；PR head 622317dca2ea82c451c403ef3f5fd595f3817940；实际 checkout 合并引用 50f8a1831ed978f18bed190aa76769cb8693e290。CI 在执行前清除旧证据，仅记录本轮输出。原始结构化结果：reports/github-final-evidence.json。

复跑：`python -m pytest tests/test_high_risk.py -q -k concurrency`。依赖准备见reports/reproduce.md。

范围：证明上述断言，不替代所有门户接口、断电恢复或真实模型准确率验收。
