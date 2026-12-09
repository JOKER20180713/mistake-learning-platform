# 完整学校门户的启动差异

学生工作台是本次成片的入口，干净源码重建后六个业务操作通过。独立学校门户使用 PostgreSQL 和 `run_portal.py`，另行验证。

1. [主干的原运行](https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48315013710)在解析工作流时失败。
2. [修正环境变量后的运行](https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48319487732)完成构建和打包，在数据库初始化时找不到 `deploy/seed/public-curriculum.json`。
3. [加入合成课程数据后的运行](https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48319882254)完成建库，并验证重复初始化不会清空数据。启动后连续探测 8080 失败，门户登录与 PDF 联验被跳过。

对照当前提交中的 `student-reference/school-platform/app/__init__.py` 和包目录，下面这些导入在该目录下没有对应模块或包。记录来自静态核对；学校门户联验仍待恢复缺失依赖后重跑。旧交付目录中的同名实现需要确认来源、版本和授权，再经独立评审合入。

|行号|导入对象|
|---:|---|
|14|`services.ailearning.study_planning`|
|15|`services.codex_upload_processor`|
|16|`services.mastery_hierarchy_cache`|
|17|`services.ailearning.candidate_cache`|
|27|`routes.leaf_kps`|
|31|`routes.ai_plan`|
|32|`routes.ai_learning`|
|35|`routes.report`|
|41|`routes.school_teacher.knowledge`|
|44|`routes.school_teacher.question_bank_review`|
|49|`xuexiao.class_mastery`|
|52|`xuexiao.knowledge_api`|
|53|`xuexiao.recommend_api`|
|55|`xuexiao.student_mastery`|
|288|`start_retriever`|
