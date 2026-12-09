# 错题诊断与个性化练习平台

## 当前 GitHub 提交状态（2026-12-09）

项目正按成员和功能拆分 PR 提交，自动 CI 当前只执行旧的 8 项并发、事务与权限检查（`check`）。该检查通过不等于完整门户、全部回归或容器构建通过。以下日期记录中的“只在本地”“尚未上传”描述当时状态，不能作为当前发布状态；最新以对应 PR 的文件、提交和 Actions 记录为准。完整门户工作流保留供手动验证。


2026-12-09最新交付：[完整门户独立运行与Actions说明](docs/workflows/github-portal-verification.md)、[本轮部署验证](reports/deployment-readiness.md)。已独立验证学生/教师门户、PostgreSQL、照片入口和PDF；用户最终选择暂不发布，因此Actions配置只在本地，不能声称远端已通过。下方课程审查段为较早基线，最新核心回归175项、本轮部署相关回归27项分别见报告，不混算。

2026-12-09课程规范审查：[逐项清单](docs/verification/course-10-11-audit.md)、[修复与实测结果](reports/course-audit-results.md)、[场景对应表](reports/traceability.md)、[六节报告草稿](report.md)。本地主项目152项回归通过，78项安全检查通过，声明依赖审计无已知漏洞；这些结论不覆盖整个迁移代码库或生产环境。当前工作树未发布，真实录屏/完整制品/全量门禁仍待完成。升级依赖只验证于隔离环境，现有运行服务尚未切换。

2026-12-09本地入口：学生 [上传批改](http://127.0.0.1:8097/student/feedback)，教师 [上传批改](http://127.0.0.1:8097/teacher/#feedback)。教师先进入学生档案；两端复用已有照片、AI反馈和历史PDF。首次从旧登录状态进入可能需重新登录一次，沿用门户账号。见[需求](docs/product/portal-photo-feedback.md)和[验证记录](docs/verification/2026-12-09-portal-photo-feedback.md)。

当前批准记录：用户已于 2026-12-08 确认 PDF 格式需求 v0.1 并要求实施、测试。此前暂停说明已被该授权取代，历史草案不代表已通过验收。

面向培训机构，由教师组织学生完成“上传与确认—错因分析—针对性练习—结果反馈—复习”的学习流程。正确与错误作答共同关联知识点，教师可查看授权教学范围内的学习记录。

## 项目成员

| 成员 | 主责 | 规范维护范围 |
| --- | --- | --- |
| 孙翌程 | 产品交互与前端 | 产品设计、页面与术语；参与端到端验收 |
| 司浩鸣 | 后端业务与数据 | 后端、安全、数据、部署运维 |
| 周潇洋 | 模型分析与检索 | AI 应用、模型评测与推荐质量 |
| 三人共同 | 联调、评审与交付 | 测试规范、完成定义、变更评审与证据归档 |

以上为职责分工，不表示已邀请 GitHub 协作者或配置 CODEOWNERS；GitHub 用户名映射待补充。

## 当前阶段

当前按已确认的[批改反馈 PDF 格式需求 v0.1](docs/product/pdf-feedback-format-requirements.md)实施照片直接批改。工作台入口为 http://127.0.0.1:8095/ ：从学生档案上传照片后自动生成PDF，已有材料点击“AI 批改与 PDF”。先显示速查表，随后展开错题详解；原图保留在网页对照。本轮只在本地更新。

新增本地[学生档案与知识图谱工作台](http://127.0.0.1:8095/)：新库内按学生隔离，教师从授权学生详情代传；原图/LaTeX并排核对，SVG题图重建，原Vue图谱页面和大模型直接按网页末级节点评价。账号位置为私有`data/student-platform/本机测试账号.txt`。本轮仍只改本地，尚未推送GitHub。接口与实际边界见[新学生工作台契约](docs/contracts/student-workspace.md)。

启动：`python run_student_workspace.py`。首次接线已复用J盘目录；页面构建：`python scripts/prepare_graph_frontend.py`、`node scripts/build-workspace.mjs`。原图谱与树组件的复用来源和适配摘要保存在`frontend/knowledge/reuse-manifest.json`。独立检查：`python -X utf8 -m pytest tests/test_student_workspace.py -q`。

2026-12-08 已完成本地可测试的“登录权限—整图识别确认—人工／AI审核—教师复核—原题库选题发布—PDF与逐题反馈—学习记录”流程。复用用户提供的审核界面、公式预览、PDF渲染及学校平台授权逻辑，原项目保持只读。本轮未提交或上传 GitHub。

页面入口：[学习工作台](http://127.0.0.1:8094/learning)。首次打开先登录，再点击“整图审核与学习练习”。学生A1中已有一份合成多题图片及练习，可直接查看或自行上传JPG/PNG。

当前实现以[本地学习接口](docs/contracts/learning-local.md)和[本轮验证记录](docs/verification/2026-12-08-learning.md)为准，完整平台规范中的生产部署、向量检索等目标尚未全部实现。详细[复用设计](docs/product/whole-image-review-design.md)继续保留。

## 本地运行与验证

Python 3.12、Node.js 22，在本目录运行。以下为核心演示启动步骤；拆分 PR 尚未全部合入时，需要先取得包含入口、前端源码和依赖清单的集成版本。它不导入 J 盘题库，也不包含真实学生资料：

```powershell
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
npm ci
.venv/Scripts/python scripts/setup_local_assets.py --source node_modules/mathjax-full/es5
npm run build
.venv/Scripts/python -m playwright install chromium
.venv/Scripts/python run_portable.py
```

打开 <http://127.0.0.1:8080/>。默认仅绑定 loopback，演示数据写入本项目忽略入库的 `data/portable-demo/`。Linux/macOS 将上述 `.venv/Scripts/python` 换为 `.venv/bin/python`。完整门户另按部署文档启动，不与本节核心演示混同。

| 身份 | 演示账号 | 演示密码 | 范围 |
| --- | --- | --- | --- |
| 教师 | `teacher_a` | `TeacherDemo123!` | 机构 A 的 A 班 |
| 教师 | `teacher_other` | `TeacherDemo123!` | 机构 A 的其他班 |
| 教师 | `teacher_b` | `TeacherDemo123!` | 机构 B 的 B 班 |
| 学生 | `student_a1`、`student_a2` | `StudentDemo123!` | 各自资料，不能互看 |
| 学生 | `student_other`、`student_b1` | `StudentDemo123!` | 其他班、机构 B 的本人资料 |

以上全为合成账号。学生A1测试整图识别与自评；教师A测试复核、选题与发布。注册/找回/账号管理暂不开放。原作者本地演示曾导入36道数学题，公开源码不随附这批题库；全新演示中的题库为空时需另行导入授权或合成题目。按知识点和关键词匹配，不冒称向量推荐。真实练习下载为PDF，首页旧TXT仍仅为权限演示附件。

构建使用 `npm ci` 安装的本目录 node_modules；PDF 依赖 Chromium、Node 与本地 MathJax。百炼读取已授权的本机视觉配置或DASHSCOPE_API_KEY，不向前端传递密钥。记录模型调用与用量，不设置本地每日固定次数限制；单次超时与不自动重试保留，人工审核不依赖模型。

```powershell
python -X utf8 -m pytest tests/test_identity.py tests/test_learning.py -q
```

首次创建独立演示数据库，重启不会覆盖已有绑定或重置账号。Cookie 为 HttpOnly/SameSite=Strict，HTTPS 时 Secure；令牌不进入 localStorage。参见 [复用清单与接入说明](docs/reuse-school-platform.md) 和 [本地验证记录](docs/verification/2026-12-08-local-auth.md)。

## 阅读入口

1. [产品定位与范围](docs/product/brief.md)、[角色与权限](docs/product/roles-and-access.md)。
2. [术语表](docs/product/glossary.md)、[状态与流程](docs/product/states-and-flows.md)。
3. [八类规范索引](docs/standards/README.md)。
4. [接口契约](docs/contracts/api.md)、[数据字典](docs/contracts/data.md)。
5. [协作流程](CONTRIBUTING.md)、[检查入口与实施状态](docs/verification/checks.md)。
6. [待决事项](docs/decisions/open-questions.md)、[全部文档索引](docs/README.md)。

## 规范与规约如何配合

- `docs/standards/`：长期遵守的八类工程要求，每条有编号和检查方式。
- `openspec/specs/`：产品行为的目标基线，保存可验收场景。
- `openspec/changes/`：当前变更的动因、设计、增量规约和任务。
- `docs/workflows/`：一次变更、发布、迁移和模型调整的执行步骤。
- `docs/verification/`：检查能力清单和真实执行证据。

采用 OpenSpec 风格组织文件；当前没有安装或配置 OpenSpec CLI，不宣称通过 `/opsx-validate` 等工具校验。

## 本轮交付

历史文档基线见 [10 月变更](openspec/changes/2026-10-28-standards-baseline/proposal.md)。当前本地开发见 [登录复用变更](openspec/changes/2026-12-08-reuse-school-auth/proposal.md)，尚待后续分批发布、团队评审和归档。

当前可运行登录/权限接口检查及 `git diff --check`；后者仅检查补丁格式。其余业务测试、模型评测和 CI 的未实现状态统一记录在检查清单中。

## 内容与公开范围

本仓库为公开仓库，面向老师与协作者开放规范。真实学生作答、个人信息、密钥、机构私有题库和未获授权的资料不得提交。公开可读不等于授予开源许可；项目许可证与题库授权安排见待决事项。

课程参考链接列于 [来源与采用说明](docs/references.md)。规范按本项目业务编写；本地代码复用范围另见复用清单。源码公开范围将在后续 GitHub 发布时逐项核对。

## 用户与场景（当前本地页面）

学生访问本人材料；教师在授权班级选择学生并进入档案后代传。角色、触发操作与页面见[当前页面清单](docs/product/page-catalog.json)，学生7项、教师6项。画像按钮是批改入口的快捷方式。学生未知路径显示404页；教师未知hash回知识图谱。

按课件检查见[产品规范逐项核查](docs/product/product-standard-audit.md)。执行 `python scripts/check_product_catalog.py` 可反查菜单与场景及验证遗漏检测。
