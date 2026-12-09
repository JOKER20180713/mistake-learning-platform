# 评审02：Windows资源字节一致性

手段：脚本发现＋AI定位。对象：复用资源校验与.git属性。

判据：同一资源在Windows干净checkout后，与登记原始资源逐字节一致；不得改用放宽后的哈希。

发现：[前次核心job](https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48330755937/job/148398290387)报告2 failed、178 passed。失败来自tests/test_identity.py、tests/test_learning.py中资源字节一致性断言，Windows换行转换改变文本资源字节。

修复：.gitattributes统一文本LF，既有二进制与逐字节保护规则保留。没有修改预期哈希或删除失败测试。

复测：[核心job](https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48336419832/job/148418623939)182项通过，0失败、0错误、0跳过；五核心模块覆盖率91.09%，高于75%门槛。本轮来源：https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48336419832（attempt 1）；PR head 622317dca2ea82c451c403ef3f5fd595f3817940；实际 checkout 合并引用 50f8a1831ed978f18bed190aa76769cb8693e290。CI 在执行前清除旧证据，仅记录本轮输出。原始结构化结果：reports/github-final-evidence.json。

命令：`python -m pytest tests/test_identity.py tests/test_learning.py -q`；`make check`。
