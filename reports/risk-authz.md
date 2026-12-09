# 权限检查

手段：脚本，通过真实接口和临时数据库撤销教师班级授权。

对象：学生上传原图与反馈 PDF 下载。

判据：本人和授权教师为 200；匿名为 401；撤销授权后的教师为 404；学生本人访问仍为 200。

命令：`python -m pytest tests/test_high_risk.py -q -k authz`

结果：1 项通过，逐资源断言以上响应。证据 `reports/evidence/gate-green-risk.txt`。授权逻辑不依赖隐藏按钮；该项不替代其他机构/班级权限矩阵。
