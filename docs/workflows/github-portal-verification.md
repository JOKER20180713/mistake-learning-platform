# 给老师查看的完整门户 Actions 验证

本次目标是GitHub Actions启动和测试记录，不是GitHub Pages静态托管，也不需要Codespaces。工作流：`.github/workflows/portal-runtime.yml`，显示名 **Full portal startup and verification**。

## 它实际执行什么

1. 启动独立PostgreSQL17服务，安装声明依赖和Chromium，构建三个前端。
2. 生成完整运行ZIP，解压到runner临时目录。
3. 从空表结构和公共知识目录初始化3个合成学生、1个合成教师；再次初始化验证不会重置数据。
4. 在解压目录启动学生端、教师端及同进程照片工作线程，不读取J盘、原venv或本机学生库。
5. 实测页面、登录、批改入口隔离、教材目录及真实PDF；做健康门禁，失败返回非零。
6. 保存启动日志、检查JSON、制品摘要和ZIP到Actions artifacts。没有模型密钥时不做付费模型调用。

老师进入仓库 **Actions → Full portal startup and verification → 一次运行**，可展开各步骤，查看Summary与Artifacts。未实际执行成功之前，不能把本地结果写成GitHub通过。

## 不用SMTP的失败通知

采用GitHub原生通知，无需发信密码、机器人或额外令牌。

- 打开 https://github.com/settings/notifications 。
- 在 **System → Actions** 选择 **On GitHub**；需要邮件时同时启用 **Email**。
- 可选择 **Only notify for failed workflows**。
- 触发工作流后可收到相应状态通知；是否真正收到应由账号所有者核对，代码不能替用户启用个人通知。

官方依据：https://docs.github.com/en/subscriptions-and-notifications/how-tos/managing-github-actions-notifications 。当前通知覆盖验收工作流失败，不冒称正在持续监控一台已部署服务器。

## 本地完整运行

前提：Python3.12、Node22、PostgreSQL17和Chrome/Playwright Chromium。
用单独空数据库设置 `DATABASE_URL`；将 `PORTAL_DATA_DIR`、`PHOTO_DATA_DIR` 指向新目录；`PORTAL_SECRET_KEY` 至少32字符，`DEMO_PASSWORD` 至少12字符。不要直接指向真实学生库运行合成初始化。

```text
python -m pip install -r requirements-portal.txt
python scripts/init_portal_demo.py
python run_portal.py
python scripts/verify_portal.py
python scripts/monitor_gate.py --base http://127.0.0.1:8080
```

学生账号 `student_1`、`student_2`、`student_3`，教师 `teacher_demo`，密码来自本次环境设置。默认只监听127.0.0.1；这是验收环境配置，不是互联网生产部署授权。真实数据未进入制品。

## 真人反馈

`.github/ISSUE_TEMPLATE/user-trial.yml`提供实际试用反馈表单。三位使用者须自己操作并填写时间、版本、步骤、预期、实际和影响；维护者记录修复链接和回访结果。没有收到反馈时保持未完成，不能把CI三个账号或AI自评记为三位真人。
