# 评审 01：上传异常的文件清理

日期：2026-12-09。方式：AI 代码审查 + 脚本故障注入。

对象：`server/learning.py:create_upload`。判据：第二张图片写入失败（包括部分写入）时，数据库记录和文件集合都必须与请求前一致。

执行：`python -m pytest tests/test_high_risk.py -q -k upload_write_failure`。

发现：旧实现把写文件放在 try/finally 外，第二次写入抛出 OSError 后遗留第一张文件；部分写入也会遗留。真实修复前日志见 `reports/evidence/gate-red.txt`：2 failed、6 passed，make 返回非零。

修复：写入进入异常清理区域，写前登记路径；finally 清理本次已分配文件。修复后 `reports/evidence/gate-green-risk.txt`：8 passed。

范围：模拟磁盘写入异常，不覆盖断电或进程被强杀；不能据此声称所有崩溃情形都已恢复。
