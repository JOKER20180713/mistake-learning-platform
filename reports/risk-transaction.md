# 事务检查

手段：脚本故障注入；Path.write_bytes 抛错及 SQLite trigger 使用 RAISE(ABORT)。

对象：多图上传的文件与数据库、报告 PDF 的登记与文件落盘。

判据：失败上传不新增文件或记录；PDF 登记失败清理 PDF，保留已完成 AI 结果并标记 pdf_failed，不返回下载地址。

命令：`python -m pytest tests/test_high_risk.py -q -k transaction`

结果：4 项通过；修复前其中 2 项失败，发现上传孤儿文件。证据 `reports/evidence/gate-red.txt` 与 `reports/evidence/gate-green-risk.txt`。未覆盖进程强杀/断电。
