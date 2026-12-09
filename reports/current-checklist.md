# 当前交付版的七类核查

审查工具为 Codex、pytest、Node、Chromium、pip-audit 和 k6。执行入口和范围逐行列出。GitHub 必需检查只选取八个高风险场景。

|类别|核查问题与方法|判据和观察结果|
|---|---|---|
|接口入口|教师、学生、匿名调用材料与反馈接口时，资源归属是否逐次校验？运行 `tests/test_identity.py` 和 `tests/test_high_risk.py`，录屏后用同一浏览器会话核对响应。|授权请求可读；其他学生资源返回 404；清除登录态后返回 401。见 `reports/evidence/browser/result.json`。|
|业务逻辑|同一错题从原图走到图谱时，能否保存学生原答、复核结论及关联知识点？运行 `scripts/browser_acceptance.py` 并核对六个操作节点。|完成教师登录、上传、离线提示、原答确认、结论保存、图谱回看；页面未报告 JavaScript 异常。|
|数据库|第二次写图或 PDF 登记失败后是否留下多余记录？按 `reports/risk-transaction.md` 执行事务用例；用 EXPLAIN 对照素材详情查询的索引计划。|四项事务检查通过。查询计划与压力测试范围见 `reports/bench.md`。|
|公共函数|题面选项、分题和图片接收规则是否保持一致？执行 Node 共享模块测试。对五个服务端模块测覆盖率。|前端 12 项通过；服务端覆盖率低限 75%，交付版本次为 91.09%。见 `reports/evidence/current-05_shared.txt` 和 `reports/evidence/local-full.txt`。|
|错误处理|部分写入、重复请求、缺少模型服务时能否给出可处理状态？AI 跟踪分支，pytest 对异常后的文件、数据库和响应做断言，浏览器核验离线提示。|修复后上传错误可清理，两种旧失败均转绿；离线时仍保留原图、可人工复核。见 `reports/review-01.md`。|
|安全|公开源码扫描是否有凭据问题？声明的 Python 依赖是否命中已知漏洞？资源权限是否按预期执行？运行 `make check-security`。|当前范围内源码扫描未报问题，78 项检查通过，pip-audit 查询时未报告已知漏洞。范围为指定 Python 依赖和仓库扫描范围。见 `reports/evidence/local-security.txt`。|
|性能|同一数据集和同一脚本保留或移除索引时，P95、吞吐与错误率怎样变化？用 k6 对两份临时数据库分别施压。|参数、样本、阈值及完整结果见 `reports/bench.md`。本地单接口的观察不能直接推算线上容量。|
