# 高风险检查最小发布

按用户要求，仅发布 8 项高风险集成测试所需服务端代码、SQL 结构、合成数据夹具及 CI；不发布完整门户、题库、真实学生数据、数据库、照片或凭据。

`make check` 运行 `tests/test_high_risk.py` 的 8 项测试：4 客户端同键/异键并发、4 工作线程竞争领取、文件写入失败及部分写入、数据库失败、PDF 登记失败回滚、图片/PDF 授权撤销。数据库和图片由 pytest 临时目录生成，模型与 PDF 渲染使用测试替身，无付费调用。这不是整个产品的测试或视觉验收。

发现：上传第二张图片写入失败时，旧实现在异常清理区之外写文件，遗留第一张或部分第二张文件。修复：文件写入纳入 try/finally，写前登记路径，以清理部分写入。完整本地项目已通过 142 项测试，指定 3 个核心模块覆盖率 89.63%；该结果与本 PR 的 8 项 CI 范围分别计算。

安装：`python -m pip install -r requirements-gate.txt`。Linux/macOS：`make check`；Windows 可直接运行 `python -m pytest tests/test_high_risk.py -q --tb=short`。

GitHub job 名为 `check`。main 应要求 PR 和此状态检查（strict=true），禁止强推和删除。已读取确认：main protected=true，必需 check，对 everyone 执行。真实远端红绿证据见 [门禁记录](gate.md)。PR 保持草稿，不自动合并。
