# 双端登录验收

来源：GitHub Actions，run 48336419832，job 148418624034，PR head 622317dca2ea82c451c403ef3f5fd595f3817940。

结果：[独立门户与登录job](https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48336419832/job/148418624034)success。三名合成学生登录及授权范围、教师登录与代传范围、公共知识目录、真实PDF均通过。

Chromium分别打开/student/与/teacher/，填写实际合成账号密码并提交；等待已登录页面，刷新保持；点击退出，等待登录框，再刷新确认保持退出。学生与教师四项浏览器断言全部通过。截图在该运行full-portal-evidence制品中的student-login.png、student-logout.png、teacher-login.png、teacher-logout.png。

复跑：GitHub该job的Re-run jobs；运行脚本scripts/verify_portal.py；环境配置.github/workflows/portal-runtime.yml。使用临时PostgreSQL17与独立解压制品，未依赖本机学生数据库。

真实结果JSON：reports/github-login-evidence.json。该job成功不自动代表整次汇总check成功，汇总以PR的实际状态为准。
