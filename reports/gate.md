# 远端门禁与真实红绿证据

2026-12-09；仅针对本 PR 最小服务端切片的 8 项集成测试。完整本地项目另有 142 项测试，通过结果不混算。

## 失败与恢复

原缺陷先在本地发现并修复。为验证远端 CI，在草稿分支明确回放旧实现，再恢复修复代码；没有回退本机运行代码，也没有合并到 main。

- 回放提交：`b26e342f4b1236ab96b96c5213101f34594c90b9`
- 失败 CI：https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48196241759
- 实际结果：2 failed、6 passed；make check 返回 2。
- 恢复提交：`276cf7878f15b3ab13b57f5ec7d9985c0b350517`
- 通过 CI：https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48196585528
- 实际结果：8 passed，job check 成功。

## 分支保护

用户配置后通过 branches/main API 读取：protected=true；必需状态检查 check，来源 GitHub Actions（app_id 15368）；enforcement_level=everyone。失败时 PR mergeable_state=blocked，但 PR 也是草稿，不能把该字段单独作为仅由检查阻止合并的证据。没有尝试合并。详细 protection 接口返回 403，因此 strict 和 force-push 子设置未通过 API 独立核验。

## 复跑

```sh
python -m pip install -r requirements-gate.txt
make check
```

仅检查历史失败版本可创建独立 checkout 到上述回放提交，再运行相同命令；不要把缺陷版本部署到演示环境。学生资料均为测试生成；模型和 PDF 渲染使用替身。

## 未完成交付

≤3 分钟命令与功能录屏、性能压测、依赖漏洞审计未完成。PPT 和 CI 日志不代替课程要求的演示录屏。
