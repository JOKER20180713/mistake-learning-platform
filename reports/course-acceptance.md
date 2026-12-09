# 第 10、11 课验收对照

日期 2026-12-09。源代码基线为 `9e553c7`，独立交付分支补回演示所需资源并记录复跑证据。录屏使用合成图片与教师测试账号。

## 第 10 课 · 交付与运行

|课程要求|核验结果与证据|
|---|---|
|坏提交使一键检查失败，恢复后转绿|已验证。远端回放旧实现得到 2 failed、6 passed，恢复后 8 passed。主干受保护并要求检查 `check`。见 `reports/gate.md`。|
|干净目录 Compose 三服务健康|尚缺整项证据。仓库根目录 `compose.yaml` 只定义一个 app 服务，当前电脑的 Docker daemon 未连接。核心演示可以从干净源码目录重建，不能据此认定三个 Compose 服务全部就绪。修复后已能调度实际 job，[本次门户验证运行](https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48319882254) 的结论为 failure，失败步骤为「Initialize synthetic database and start isolated artifact」。日志确认已创建并再次识别合成 PostgreSQL 数据，随后连接 8080 失败；学生与教师门户联验及健康探针被跳过。基线缺失哪些门户源码依赖见 `reports/portal-dependencies.md`。|
|推送触发构建，镜像编号可反查提交|主干推送已触发 `project-check`；`Dockerfile` 接受 REVISION 并写入镜像标签。没有查到本次推送自动发布的镜像摘要和对应注册表记录。|
|线上面板分技能显示调用、错误、P95 和队列|本仓库有 `server/observability.py` 和 `/ops`，测试覆盖采样和告警；合成事故证据见 `reports/evidence/operations-alert.json`。尚缺可访问的线上面板及队列深度时间曲线、告警到人的证据。|
|同脚本 k6，20 VU、60 秒优化前后对照|已实测。两轮在 50,000 条合成记录上查同一份材料，分别记录 P95、吞吐、错误率和索引计划。见 `reports/bench.md`。|
|至少三位真实用户走完流程并记录改进|尚缺真实用户原始反馈及对应改进任务。现有 `reports/feedback.md` 标明缺口；浏览器自动化证明操作链可以执行。|

## 第 11 课 · 展示与复盘

|课程要求|交付材料|
|---|---|
|根目录一份报告、六节、一至两页|根目录 `report.md`；Word 和 PDF 两页。报告逐节链接三份评审、三项风险记录、七类核查、红绿证据。|
|三人实际分工与审核记录|已核对 111 个 PR 的合并时间、作者和 reviewDecision，每个 PR 均可查到批准记录。见 `reports/pr-inventory.md`。|
|3 分钟以内的功能录屏|时长 146.10 秒，普通话男声和同步中文字幕。开场一句话后实跑报告中的两条命令，第 15.20 秒进入教师登录。教师演示上传、核对原答、保存判错依据和订正建议；学生从整数加法节点回看原图与人工复核历史。真实操作共 130.84 秒。分章时间见 `reports/evidence/narrated-video.json`，两种角色的实录断言见 `reports/evidence/video-flow.json`。|
|五分钟上台汇报|六节依次讲解，三人各讲本人负责的部分。分段、时间及现场提示见 `reports/classroom.md`。课堂当天由小组完成现场汇报。|
|两处报告一致，视频在指定网盘可下载|本地独立文件和交付包内的报告按字节比对一致。尚待实际百度／北大网盘分享链接、课堂派课程入口及提交回执。获得链接后应把链接写入同一份 `report.md` 再提交。|

[第 10 课原要求](https://devops.hello1023.com/课件/第10课-课件-测试交付与运行验证/index.html)　[第 11 课原要求](https://devops.hello1023.com/课件/第11课-课件-展示与复盘/index.html)
