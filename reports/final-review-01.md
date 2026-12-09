# 评审01：独立交付资源

手段：AI审查＋GitHub Actions脚本。对象：web/ai-xinmiao-logo.png、web/app.js、web/app.css、tests/test_release_assets.py。

判据：独立checkout初始化成功；入口引用资源存在；登录后可完成真实浏览器业务操作。

发现：[红灯运行](https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48329948140)在核心初始化和性能任务中发现Logo缺失；核心3 failed、78 passed、99 errors。追查静态引用后同时补齐app.js和app.css。

修复：复用已有资源，加入入口回归；没有删除原断言。公共启动目录也纳入交付检查。

复测：[核心job](https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48336419832/job/148418623939)182项通过，Chromium教师发布、学生上传、作答、订正、PDF下载五步通过。本轮来源：https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48336419832（attempt 1）；PR head 622317dca2ea82c451c403ef3f5fd595f3817940；实际 checkout 合并引用 50f8a1831ed978f18bed190aa76769cb8693e290。CI 在执行前清除旧证据，仅记录本轮输出。原始结构化结果：reports/github-final-evidence.json。

命令（环境准备见reports/reproduce.md）：`python -m pytest tests/test_release_assets.py -q`；`python scripts/e2e_demo.py --ci`。
