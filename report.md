# AI新苗学习平台｜第11课项目报告

仓库：[JOKER20180713/mistake-learning-platform ](https://github.com/JOKER20180713/mistake-learning-platform)　实现与报告：[PR #114](https://github.com/JOKER20180713/mistake-learning-platform/pull/114)。本轮依据：[GitHub Actions 48336419832](https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48336419832)，验证提交`622317dca2ea`；复跑与版本记录见[reports/reproduce.md](https://github.com/JOKER20180713/mistake-learning-platform/blob/codex/github-final-acceptance/reports/reproduce.md)。

网盘下载：通过网盘分享的文件“互联网作业”；[百度网盘链接](https://pan.baidu.com/s/1zGzIXqWkfxj6POTPKNXTAQ?pwd=z4vd)，提取码：**z4vd**。

**成员分工：**司浩鸣负责后端、数据、权限与集成；孙翌程负责前端页面与交互；周潇洋负责公共工程、模型与检查交付。对应PR及文件见[reports/member-contributions.md](https://github.com/JOKER20180713/mistake-learning-platform/blob/codex/github-final-acceptance/reports/member-contributions.md)。

## 1 一句话介绍

**AI新苗学习平台帮助学生记录平时练习记录，提供针对性练习，规划长期学习路径。**学生上传整页练习照片，查看逐题核对、错题解释及“速查表＋详细解析”PDF，通过错题本、知识图谱定位薄弱内容，再进入练习和规划。教师从授权学生档案代传、组织练习与复核。正确、错误及订正历史共同保留，一次答对不直接认定长期掌握。练习反馈规约与门户验收说明：[openspec/specs/practice-feedback/spec.md](https://github.com/JOKER20180713/mistake-learning-platform/blob/codex/github-final-acceptance/openspec/specs/practice-feedback/spec.md)、[docs/workflows/github-portal-verification.md](https://github.com/JOKER20180713/mistake-learning-platform/blob/codex/github-final-acceptance/docs/workflows/github-portal-verification.md)。

## 2 AI 写了什么

代码与规约由AI辅助生成，并复用既有项目。Harness为Codex：读取规则与需求、审查差异、执行命令并归档证据。代码与规约之外的产出包括：协作规则`AGENTS.md`；行为用例`tests/`；三份评审`reports/final-review-01.md`至`03.md`；压测脚本`scripts/bench_matrix.py`；检查编排`scripts/check.py`、`Makefile`；运行说明`README.md`及`reports/reproduce.md`。七类核查的对象、手段、判据与结果见[reports/checklist.md](https://github.com/JOKER20180713/mistake-learning-platform/blob/codex/github-final-acceptance/reports/checklist.md)。AI自审形成问题与依据，脚本执行断言，人工负责业务语义、接口约定和风险取舍；本轮由负责人审阅，真实Review以PR记录为准。

## 3 审核记录

**交付资源：**GitHub独立初始化暴露Logo及入口资源遗漏。补齐现有资源并增加入口断言后，回归和浏览器主流程通过。**跨平台一致性：**Windows换行转换导致两项资源哈希断言失败；统一LF并保留预期哈希后，182项回归全部通过。**并发性能：**20并发写入曾超阈值；调整数据库并发配置、保留同步保障并增加回归后，写入P95降至526.013ms。三份记录均来自AI/脚本，分别写清对象、方法、判据、发现、修复及复测命令：[reports/final-review-01.md](https://github.com/JOKER20180713/mistake-learning-platform/blob/codex/github-final-acceptance/reports/final-review-01.md)、[reports/final-review-02.md](https://github.com/JOKER20180713/mistake-learning-platform/blob/codex/github-final-acceptance/reports/final-review-02.md)、[reports/final-review-03.md](https://github.com/JOKER20180713/mistake-learning-platform/blob/codex/github-final-acceptance/reports/final-review-03.md)。

## 4 高风险三查

**并发（3项）：**4个客户端同时提交、4个worker同时领取；同键同任务、异键仅一次受理，模型调用一次，断言通过。**事务（4项）：**注入文件写入、SQLite ABORT及PDF登记失败；验证行数回滚、无孤立文件、无虚假下载地址，通过。**权限（1项）：**原图与PDF本人/授权教师200，匿名401，撤权教师404，本人仍200，通过。三类使用真实临时数据库与文件，均纳入本轮GitHub回归。命令：`python -m pytest tests/test_high_risk.py -q`；按类别加`-k concurrency`、`-k transaction`或`-k authz`。详情：[reports/risk-concurrency.md](https://github.com/JOKER20180713/mistake-learning-platform/blob/codex/github-final-acceptance/reports/risk-concurrency.md)、[reports/risk-transaction.md](https://github.com/JOKER20180713/mistake-learning-platform/blob/codex/github-final-acceptance/reports/risk-transaction.md)、[reports/risk-authz.md](https://github.com/JOKER20180713/mistake-learning-platform/blob/codex/github-final-acceptance/reports/risk-authz.md)。

## 5 门禁与演示

**GitHub本轮结果：**[core](https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48336419832/job/148418623939)执行`make check`，182项通过、0失败、0跳过；五核心模块覆盖率91.09%，超过75%阈值。`make check-security`为78项通过，与回归有重叠，不相加。Python依赖审计、两端npm审计及构建通过。Chromium实际输入教师/学生账号，完成教师发布、学生上传、作答、订正和PDF下载五步；[双端登录验收](https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48336419832/job/148418624034)在GitHub独立制品上通过：三名学生及教师HTTP登录、授权范围、真实PDF，以及Chromium双端输入账号密码、刷新保持登录、退出后刷新保持退出。合成账号用于验证流程。

**性能与可复核证据：**[performance](https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48336419832/job/148418622974)中查询、检索、写入20并发各60秒，分别24481/24756/4270次请求，均零错误；P95为75.055/74.597/526.013ms，满足500/500/1000ms阈值。验收目标为20并发，80并发记录作为边界探测保留。XML、JSON、页面截图和PDF在本次Artifacts，索引见[reports/report-evidence-index.md](https://github.com/JOKER20180713/mistake-learning-platform/blob/codex/github-final-acceptance/reports/report-evidence-index.md)。

**合并流程：**变更留在PR，保留必需`check`与失败阻断；[资源缺失红灯](https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48329948140)和本轮核心绿色job构成修复复测证据。门户启动修复后，双端登录及全部必需job通过，汇总check为success；结果已在GitHub留证，PR仍待本人审阅，未合并main。网盘分享链接与提取码见报告开头。

## 6 复盘

代价最大的一次返工是迁移范围与交付清单没有及时收拢：先带入过多题库附件，又需按展示范围筛选题目和讲义、核对学生归属、分离私有数据；GitHub干净环境复测进一步发现资源和运行依赖遗漏。代价体现为重复整理、补交资源、重新构建和回归。改进是先列发布白名单，再从独立checkout验证；把资源完整性、跨平台一致性和登录作为持续回归。后续报告均绑定GitHub运行与提交SHA，避免把本机缓存或旧结果当成交付证据。
