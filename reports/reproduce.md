# 本地复跑与课堂材料

项目报告在仓库根目录 `report.md`。基线提交为 `9e553c7`；本交付的补充文件、历史 CI 结果及边界见 `reports/current-review.md`。源码交付 ZIP 附带本次构建的前端页面、MathJax 渲染资源、Word、PDF、成片及中文字幕。仓库版本可按下面的命令从锁文件构建相同入口。课堂三人分段讲稿在 `reports/classroom.md`。

使用 Python 3.12、Node 22 或兼容版本、npm、make，运行以下命令。SQLite 数据仅写入本地演示目录；首次启动时生成合成照片和本机演示账号。

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt -r requirements-check.txt
python -m playwright install chromium
npm ci
npm run build
python scripts/setup_local_assets.py --source node_modules/mathjax-full/es5

make check
node --test student-reference/question-block-shared/*.test.mjs
make check-full
make check-security
python scripts/browser_acceptance.py
```

若本机已有兼容 Chromium，可设置 `CHROMIUM_EXECUTABLE` 指向浏览器的实际可执行文件。回归里的 PDF 用例会真正启动 Chromium。

手动演示使用 `python run_demo.py --data-dir .work/classroom --port 8095`，打开 `http://127.0.0.1:8095`。教师、学生账号和各自的随机密码在本机的 `.work/classroom/local-access.json`。视频录制使用无模型凭据的临时目录；复现同一路径时关闭终端中的模型服务配置。录屏依次展示登录、选学生、上传、识别内容确认、人工复核、知识图谱回看。最后切换学生账号，进入自己的档案，在知识图谱中选择「整数加法」、展开第 1 题，点击「查看原图、AI评价与人工复核历史」，再打开「查看审核与订正历史」中的人工复核条目。压测另见 `reports/bench.md`。
