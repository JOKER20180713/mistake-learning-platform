# 索引前后的同参数 k6 压测

接口为 `GET /api/v1/uploads/target`。两轮使用同一台 Mac、相同脚本、同一生成规则的 50,000 条合成文件、20 个虚拟用户和 60 秒窗口。每个虚拟用户核对响应中的材料 ID 和文件数，再停顿 80 ms。通过本机 HTTP 请求 Flask / SQLite，比较已存在的索引；两轮各自创建临时数据库，不使用学生数据。负载驱动为 Grafana k6 v2.4.0。

|条件|请求数|P95|吞吐|HTTP 错误率|响应断言成功率|SQL 查询计划|
|---|---:|---:|---:|---:|---:|---|
|移除索引|13,679|14.04 ms|227.67 次/秒|0.00%|100.00%|SCAN learning_files；USE TEMP B-TREE FOR ORDER BY|
|保留索引|14,088|11.49 ms|234.59 次/秒|0.00%|100.00%|SEARCH learning_files USING INDEX learning_files_upload_order (upload_id=?)|

P95 从 14.04 ms 变为 11.49 ms。优化后能够按 `learning_files_upload_order` 定位材料并保持页序。阈值为 P95 小于 500 ms、吞吐大于 10 次/秒、HTTP 错误为 0、响应断言全部成功。优化后的结果满足这四项条件。本轮为一次前后对照，客户端有固定停顿，吞吐量不代表饱和负载下的服务器上限。

## 复跑

先按 `reports/reproduce.md` 安装依赖，并安装 k6 v2.4.0。两轮依次运行，维持相同的机器与参数。

```sh
python scripts/course_load.py before
python scripts/course_load.py after
```

原始汇总在 `reports/evidence/k6-before.json`、`reports/evidence/k6-after.json`；查询计划在 `reports/evidence/k6-before-plan.json`、`reports/evidence/k6-after-plan.json`。

另行运行仓库已有的 Python 压测器时，每次请求重新打开 TCP 连接，在这台 Mac 上出现客户端地址分配错误（OSError 49）。这两次运行没有通过零错误阈值，也不能用其总尝试量换算成功吞吐。原始结果在 `reports/evidence/bench-before.json` 和 `reports/evidence/bench-after.json`。上表只引用 k6 的同参数结果。
