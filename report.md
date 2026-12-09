# AI 新苗错题学习平台 · 项目报告

**仓库**　[JOKER20180713/mistake-learning-platform](https://github.com/JOKER20180713/mistake-learning-platform)

**演示视频**　交付包内附《AI新苗_项目验收演示.mp4》。百度网盘或北大网盘下载地址待取得。

**版本与分工**　2026 年 12 月 9 日，基于主干 `9e553c7`。孙翌程负责上传、审核和图谱交互（35 个 PR）；司浩鸣负责后端、数据与门禁（44 个 PR，含门禁 1 个）；周潇洋负责模型、检索及公共工程（32 个 PR）。逐项合入记录见 `reports/pr-inventory.md`。

## 1　为谁解决什么问题

学生订正错题、教师追踪学习情况时，可以在同一份记录里核对作答原图、判错依据和相关知识点，避免只看到一个分数却找不到当时的作答。教师使用的入口在 `frontend/workspace.jsx`。

## 2　AI 写了什么

除业务代码与规约外，AI 辅助形成了项目规则 `AGENTS.md`、高风险用例 `tests/test_high_risk.py`、检查编排 `Makefile`、持续集成配置 `.github/workflows/check.yml` 和压测脚本 `scripts/course_load.js`。本次以 Codex 按项目规则读取源码、检查差异，由 pytest、Node 和 Chromium 给出可复跑的结果。接口、业务逻辑、数据库、公共函数、错误处理、安全、性能七类问题及判据列在 `reports/current-checklist.md`。

## 3　三次评审发现了什么

第一次由 AI 跟踪上传异常，脚本证实第二张图写入失败后会遗留文件，修复后两项失败转绿；第二次用四个客户端同时提交，同键拿到同一任务，四个工作线程也只调用一次测试模型；第三次核对本地入口、GitHub 检查和分支保护，确认主干要求通过名为 `check` 的检查。对象、判据和证据分别见 `reports/review-01.md`、`reports/review-02.md`、`reports/review-03.md`。本轮对合并版本新增的启动、浏览器与工作流复核见 `reports/current-review.md`。

## 4　并发、事务和权限怎样核验

并发检查要求同一材料只有一个有效任务。事务检查同时核对数据库和磁盘，上传失败后两边都须恢复；PDF 登记失败则保留可重试的批改记录。权限检查逐个请求原图与 PDF，要求本人可访问、未登录返回 401、撤销班级授权后返回 404。本轮运行同一组八项检查，三项并发、四项事务和一项权限均通过。复跑方法及观察结果分别见 `reports/risk-concurrency.md`、`reports/risk-transaction.md`、`reports/risk-authz.md`。

## 5　门禁挡住了什么，录屏展示了什么

远端草稿分支回放旧上传逻辑时，两项失败、六项通过；恢复修复后，八项通过。两次运行见 `reports/gate.md`。录屏先实跑 `make check`（8 项通过），再实跑 `node --test student-reference/question-block-shared/*.test.mjs`（12 项通过）。教师登录后上传「1 + 1 = 3」的合成作答，对照原图确认原答，保存判错证据和订正建议。随后换学生账号，从整数加法知识点回到原图并展开复核历史。离线模型提示保留在画面中。交付版另有 179 项服务端回归通过，五个指定模块覆盖率 91.09%。同参数 k6 压测中，材料查询 P95 从 14.04 ms 降至 11.49 ms，两轮均无 HTTP 错误。部署与真人试用的验收状态见 `reports/course-acceptance.md`。

## 6　哪一次返工代价最大

上传原先只盯数据库是否回滚，第二张图片写失败时，第一张已经落盘。要解决它，需要把文件路径登记提前，把写入和清理放进同一个异常处理范围，再补「第二张写失败」和「写到一半失败」两种回归，在远端重新跑红、绿两次。此后评审上传改动时，要同时核对数据库新增的记录和磁盘新增的文件。修复前后的原始输出见 `reports/evidence/gate-red.txt` 和 `reports/evidence/gate-green-risk.txt`。
