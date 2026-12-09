<template>
  <div class="planner-page">
    <a-card :bordered="false" class="planner-shell">
      <div class="planner-mode-strip">
        <a-segmented v-model:value="activeMode" :options="modeOptions" class="mode-bar" />
        <div class="planner-mode-current">
          <span>当前模块</span>
          <strong>{{ currentModeLabel }}</strong>
        </div>
      </div>

      <section v-if="activeMode === 'test'" class="workspace">
        <div class="config-panel">
          <a-card title="掌握测试配置" :bordered="false" size="small">
            <div class="form-grid">
              <div class="field field-wide">
                <span class="field-label">测试模式</span>
                <a-segmented v-model:value="testConfig.testMode" :options="testModeOptions" @change="resetPreview" />
              </div>
              <div class="field">
                <span class="field-label">学科</span>
                <a-select v-model:value="testConfig.subject" :options="subjectOptions" @change="onTestSubjectChange" />
              </div>
              <div class="field">
                <span class="field-label">年级</span>
                <a-select v-model:value="testConfig.grade" :options="gradeOptions" @change="resetPreview" />
              </div>
              <div class="field">
                <span class="field-label">试卷份数</span>
                <a-input-number :value="paperCount" disabled />
                <small v-if="showRoundedBookHint" class="field-hint">
                  已选 {{ enabledBookCount }} 本，简易版按 {{ roundedBookCount }} 本计算
                </small>
              </div>
              <div class="field">
                <span class="field-label">地区 / 卷型</span>
                <a-select v-model:value="testConfig.regionRule" :options="testRegionRuleOptions" @change="onRegionRuleChange" />
              </div>
              <div class="field">
                <span class="field-label">每份题数</span>
                <a-input-number :value="testConfig.questionsPerPaper" disabled />
                <small class="field-hint">{{ testPaperFormatText }}</small>
              </div>
              <div class="field">
                <span class="field-label">难度策略</span>
                <a-select v-model:value="testConfig.difficulty" :options="difficultyOptions" @change="resetPreview" />
              </div>
            </div>

            <div class="book-range">
              <div class="section-label">教材范围</div>
              <div class="book-list">
                <label v-for="book in testBooks" :key="book.id" class="book-check" :class="{ disabled: book.disabled }">
                  <a-checkbox v-model:checked="book.checked" :disabled="book.disabled" @change="resetPreview" />
                  <span>{{ book.name }}</span>
                  <small>{{ book.disabled ? '不参与' : '参与测试' }}</small>
                </label>
              </div>
            </div>

            <div class="switch-row">
              <span>排除学生已经练习过的题目</span>
              <a-switch v-model:checked="testConfig.excludePracticed" @change="resetPreview" />
            </div>

            <div class="action-row">
              <a-button :loading="loadingBooks" @click="loadBooks">刷新教材</a-button>
              <a-button :loading="previewLoading" @click="runPreview">覆盖预检</a-button>
              <a-button type="primary" :loading="generateLoading" :disabled="!previewReady || !canGenerate || generatedPapers.length > 0" @click="generateTest">
                生成掌握测试
              </a-button>
            </div>
          </a-card>

          <a-card title="生成规则" :bordered="false" size="small">
            <ul class="rule-list">
              <li>{{ modeRuleText }}</li>
              <li>优先命中知识图谱展示的小节；题位不足时，先合并同一父知识点下的子知识点。</li>
              <li>知识点重要性按试卷库候选题数量评估，题目多的测试单元优先获得额外题位；最终组卷必须满足所选地区卷型的题型结构。</li>
              <li>合并时优先选择候选题重叠更高、题量相对较少的同父节点知识点。</li>
              <li>竞赛知识点默认不参与掌握测试。</li>
            </ul>
          </a-card>
        </div>

        <div class="preview-panel">
          <a-card title="覆盖预检" :bordered="false" size="small">
            <div class="summary-grid">
              <div class="summary-item"><strong>{{ enabledBookCount }}</strong><span>教材</span></div>
              <div class="summary-item"><strong>{{ paperCount }}</strong><span>试卷</span></div>
              <div class="summary-item"><strong>{{ totalSlots }}</strong><span>总题位</span></div>
              <div class="summary-item"><strong>{{ totalLeafCount }}</strong><span>一层子节</span></div>
              <div class="summary-item"><strong>{{ totalUncovered }}</strong><span>牺牲覆盖</span></div>
            </div>

            <a-table
              :columns="coverageColumns"
              :data-source="paperUnits"
              :loading="previewLoading"
              :pagination="false"
              row-key="key"
              size="small"
            >
              <template #bodyCell="{ column, record }">
                <template v-if="column.key === 'books'">
                  <a-space wrap>
                    <a-tag v-for="book in record.books" :key="book.id">{{ book.name }}</a-tag>
                  </a-space>
                </template>
                <template v-if="column.key === 'status'">
                  <a-tag :color="record.selectedCount >= testConfig.questionsPerPaper && record.formatOk ? (record.uncovered ? 'orange' : 'green') : 'red'">
                    {{ record.status }}
                  </a-tag>
                </template>
              </template>
            </a-table>

            <a-collapse v-if="mergePreview.length" class="merge-preview" ghost>
              <a-collapse-panel key="merge" header="查看合并测试单元">
                <div class="merge-list">
                  <div v-for="item in mergePreview" :key="item.key" class="merge-item">
                    <div><strong>{{ item.paperTitle }}</strong><span>{{ item.name }}</span></div>
                    <div class="merge-meta">
                      <a-tag color="blue">关联度 {{ item.score }}</a-tag>
                      <a-tag>可用候选题 {{ item.available }}</a-tag>
                      <span>{{ item.children.join(' + ') }}</span>
                    </div>
                  </div>
                </div>
              </a-collapse-panel>
            </a-collapse>
          </a-card>

          <a-card title="生成结果" :bordered="false" size="small">
            <div v-if="generatedPapers.length" class="generated-list">
              <div v-for="paper in generatedPapers" :key="paper.bookId" class="generated-item">
                <div>
                  <strong>{{ paper.title }}</strong>
                  <p>{{ paper.questionCount }} 题，已放入“学习资料 → AI生成”</p>
                </div>
                <a-tag color="purple">AI练习题</a-tag>
              </div>
            </div>
            <a-empty v-else description="完成覆盖预检后生成测试任务" />
          </a-card>
        </div>
      </section>

      <section v-else-if="activeMode === 'remedial'" class="remedial-workspace">
        <div class="remedial-layout">
          <div class="remedial-left">
            <a-card title="补差训练参数" :bordered="false" size="small">
              <div class="form-grid remedial-form-grid">
                <div class="field">
                  <span class="field-label">学科</span>
                  <a-select v-model:value="remedialConfig.subject" :options="subjectOptions" @change="onRemedialSubjectChange" />
                </div>
                <div class="field">
                  <span class="field-label">地区 / 卷型</span>
                  <a-select v-model:value="remedialConfig.regionRule" :options="remedialRegionRuleOptions" @change="onRemedialRegionRuleChange" />
                </div>
                <div class="field">
                  <span class="field-label">训练天数 / 份数</span>
                  <a-input-number v-model:value="remedialConfig.paperCount" :min="1" :max="10" @change="resetRemedialPreview" />
                </div>
                <div class="field">
                  <span class="field-label">每天题数</span>
                  <a-input-number :value="remedialConfig.questionsPerPaper" disabled />
                  <small class="field-hint">{{ remedialPaperFormatText }}</small>
                </div>
                <div class="field">
                  <span class="field-label">模块保底题量</span>
                  <a-input-number v-model:value="remedialConfig.minQuestionsPerModule" :min="1" :max="12" @change="resetRemedialPreview" />
                </div>
                <div class="field">
                  <span class="field-label">每天至少模块数</span>
                  <a-input-number v-model:value="remedialConfig.minModulesPerPaper" :min="1" :max="10" @change="resetRemedialPreview" />
                </div>
                <div class="field">
                  <span class="field-label">同章每天最多</span>
                  <a-input-number v-model:value="remedialConfig.maxSameChapterPerPaper" :min="1" :max="remedialConfig.questionsPerPaper" @change="resetRemedialPreview" />
                </div>
                <div class="field">
                  <span class="field-label">同模块每天最多</span>
                  <a-input-number v-model:value="remedialConfig.maxSameModulePerPaper" :min="1" :max="remedialConfig.questionsPerPaper" @change="resetRemedialPreview" />
                </div>
              </div>

              <div class="switch-list">
                <div class="switch-row remedial-switch-row">
                  <span>排除学生已经做过的题目</span>
                  <a-switch v-model:checked="remedialConfig.excludePracticed" @change="resetRemedialPreview" />
                </div>
                <div class="switch-row remedial-switch-row">
                  <span>排除已经生成过的补差题</span>
                  <a-switch v-model:checked="remedialConfig.excludeGenerated" @change="resetRemedialPreview" />
                </div>
                <div class="switch-row remedial-switch-row">
                  <span>模块较多时自动扩展份数</span>
                  <a-switch v-model:checked="remedialConfig.autoExpand" @change="resetRemedialPreview" />
                </div>
              </div>

              <div class="action-row remedial-action-row">
                <a-button :loading="remedialPreviewLoading" @click="previewRemedialTraining">生成预览</a-button>
                <a-button
                  type="primary"
                  :loading="remedialGenerateLoading"
                  :disabled="!remedialHasPreview || !remedialSelectedCount || !remedialCanGenerate || remedialCreatedBooks.length > 0"
                  @click="generateRemedialTraining"
                >
                  正式生成补差训练
                </a-button>
              </div>
            </a-card>

            <a-card title="生成规则" :bordered="false" size="small">
              <ul class="rule-list">
                <li>先从学习报告中找到低于阈值的薄弱知识点，再上升到“章下面第一层子节”作为训练模块。</li>
                <li>题量分配同时参考学生问题严重程度和模块题库题量权重：问题严重程度占 60%，题库题量权重占 40%。</li>
                <li>每个进入周期的薄弱模块默认至少 3 题，权重高的模块会获得更多题位。</li>
                <li>每份训练按所选地区卷型生成，并限制同一章、同一模块不要过度集中。</li>
                <li>候选题会排除学生已做题，并按单选、填空、解答等固定顺序排列，同时尽量跨试卷、跨题型、跨难度、跨叶子知识点选题。</li>
              </ul>
            </a-card>
          </div>

          <div class="remedial-right">
            <a-alert
              v-if="remedialError"
              type="error"
              show-icon
              class="report-block"
              :message="remedialError"
            />

            <a-card title="补差训练预览" :bordered="false" size="small">
              <template v-if="remedialHasPreview">
                <div class="summary-grid remedial-summary-grid">
                  <div class="summary-item"><strong>{{ remedialPlan.paper_count || 0 }}</strong><span>训练份数</span></div>
                  <div class="summary-item"><strong>{{ remedialPlan.questions_per_paper || 0 }}</strong><span>每份题数</span></div>
                  <div class="summary-item"><strong>{{ remedialSelectedCount }}</strong><span>已选题</span></div>
                  <div class="summary-item"><strong>{{ remedialPlan.weak_module_count || 0 }}</strong><span>薄弱模块</span></div>
                  <div class="summary-item"><strong>{{ formatPercent(remedialPlan.threshold_rate) }}</strong><span>薄弱阈值</span></div>
                </div>

                <div class="remedial-extra-summary">
                  <a-tag color="cyan">{{ remedialPlan.region_label || currentRemedialPaperFormat.label }}：{{ remedialPaperFormatText }}</a-tag>
                  <a-tag color="blue">已排除做过题 {{ remedialPlan.excluded_practiced_count || 0 }}</a-tag>
                  <a-tag color="purple">已排除生成题 {{ remedialPlan.excluded_generated_count || 0 }}</a-tag>
                  <a-tag color="orange">同章最多 {{ remedialMixConstraints.max_same_chapter_per_paper || remedialConfig.maxSameChapterPerPaper }}</a-tag>
                  <a-tag color="orange">同模块最多 {{ remedialMixConstraints.max_same_module_per_paper || remedialConfig.maxSameModulePerPaper }}</a-tag>
                  <a-tag color="green">每天至少 {{ remedialMixConstraints.min_modules_per_paper || remedialConfig.minModulesPerPaper }} 模块</a-tag>
                </div>

                <a-table
                  :columns="remedialModuleColumns"
                  :data-source="remedialModules"
                  :pagination="{ pageSize: 8 }"
                  row-key="module_key"
                  size="small"
                  class="remedial-table"
                  table-layout="fixed"
                >
                  <template #bodyCell="{ column, record, index }">
                    <template v-if="column.key === 'rank'">{{ index + 1 }}</template>
                    <template v-else-if="column.key === 'section_name'">
                      <div class="module-name-cell">
                        <strong>{{ record.section_name || '未命名模块' }}</strong>
                        <span>{{ record.section_path || '-' }}</span>
                      </div>
                    </template>
                    <template v-else-if="column.key === 'score_rate'">
                      <div class="mastery-bar" :style="masteryBarStyle(record.score_rate, record.status)">
                        <span>{{ formatPercent(record.score_rate) }}</span>
                      </div>
                    </template>
                    <template v-else-if="column.key === 'available_count'">
                      {{ record.candidate_count || 0 }} / {{ record.available_count || 0 }}
                    </template>
                    <template v-else-if="column.key === 'allocated_count'">
                      <a-tag color="blue">{{ record.allocated_count || 0 }} 题</a-tag>
                    </template>
                    <template v-else-if="column.key === 'weights'">
                      <div class="weight-cell">
                        <span>问题 {{ formatPercent(record.problem_weight) }}</span>
                        <span>题库 {{ formatPercent(record.bank_weight) }}</span>
                        <span>综合 {{ formatPercent(record.training_weight) }}</span>
                      </div>
                    </template>
                    <template v-else-if="column.key === 'weak_knowledge_names'">
                      <div class="weak-kp-cell">
                        <a-tag
                          v-for="name in compactWeakKnowledge(record.weak_knowledge_names)"
                          :key="name"
                          color="error"
                        >
                          {{ name }}
                        </a-tag>
                        <span v-if="weakKnowledgeExtraCount(record.weak_knowledge_names)" class="weak-kp-more">
                          +{{ weakKnowledgeExtraCount(record.weak_knowledge_names) }}
                        </span>
                      </div>
                    </template>
                  </template>
                </a-table>
              </template>
              <a-empty v-else description="点击“生成预览”后查看模块权重、题量分配和每日混排结果" />
            </a-card>

            <a-card v-if="remedialPapers.length" title="每日训练安排" :bordered="false" size="small" class="report-block">
              <a-collapse accordion>
                <a-collapse-panel v-for="paper in remedialPapers" :key="paper.paper_index" :header="paperHeader(paper)">
                  <div class="paper-meta-row">
                    <a-tag color="blue">覆盖模块 {{ paper.module_count || 0 }}</a-tag>
                    <a-tag color="purple">覆盖章节 {{ paper.chapter_count || 0 }}</a-tag>
                    <a-tag color="green">题量 {{ paper.question_count || 0 }}</a-tag>
                    <a-tag :color="paper.format_ok === false ? 'red' : 'cyan'">{{ paper.format_status || '题型结构匹配' }}</a-tag>
                  </div>

                  <div class="paper-distribution">
                    <div>
                      <h4>模块分布</h4>
                      <a-tag v-for="item in paper.module_distribution || []" :key="item.module_key" color="blue">
                        {{ item.module_name || '未命名模块' }}：{{ item.count }}题
                      </a-tag>
                    </div>
                    <div>
                      <h4>章节分布</h4>
                      <a-tag v-for="item in paper.chapter_distribution || []" :key="item.chapter_id" color="purple">
                        {{ item.chapter_name || '未命名章节' }}：{{ item.count }}题
                      </a-tag>
                    </div>
                  </div>

                  <div class="selected-question-list">
                    <div v-for="(q, qIndex) in paper.selected_questions || []" :key="`${paper.paper_index}-${q.qid}`" class="selected-question-item">
                      <span class="question-order">{{ qIndex + 1 }}</span>
                      <div>
                        <strong>{{ q.module_name || '未命名模块' }}</strong>
                        <p>{{ q.chapter_name || '未命名章节' }} · {{ q.question_type || '题型未知' }} · qid: {{ q.qid }}</p>
                      </div>
                    </div>
                  </div>
                </a-collapse-panel>
              </a-collapse>
            </a-card>

            <a-card v-if="remedialCreatedBooks.length" title="已生成补差训练" :bordered="false" size="small" class="report-block">
              <div class="generated-list remedial-created-list">
                <div v-for="book in remedialCreatedBooks" :key="book.book_id" class="generated-item">
                  <div>
                    <strong>{{ book.title }}</strong>
                    <p>内容 ID：{{ book.book_id }}，共 {{ book.question_count }} 题。请到“学习资料 → AI生成”中查看。</p>
                  </div>
                  <a-tag color="green">已生成</a-tag>
                </div>
              </div>
            </a-card>
          </div>
        </div>
      </section>

      <section v-else-if="activeMode === 'advanced'" class="remedial-workspace">
        <div class="remedial-layout">
          <div class="remedial-left">
            <a-card title="培优训练参数" :bordered="false" size="small">
              <div class="form-grid remedial-form-grid">
                <div class="field">
                  <span class="field-label">学科</span>
                  <a-select v-model:value="advancedConfig.subject" :options="subjectOptions" @change="onAdvancedSubjectChange" />
                </div>
                <div class="field">
                  <span class="field-label">地区 / 卷型</span>
                  <a-select v-model:value="advancedConfig.regionRule" :options="advancedRegionRuleOptions" @change="onAdvancedRegionRuleChange" />
                </div>
                <div class="field">
                  <span class="field-label">训练份数</span>
                  <a-input-number v-model:value="advancedConfig.paperCount" :min="1" :max="10" @change="resetAdvancedPreview" />
                </div>
                <div class="field">
                  <span class="field-label">每份题数</span>
                  <a-input-number :value="advancedConfig.questionsPerPaper" disabled />
                  <small class="field-hint">{{ advancedPaperFormatText }}</small>
                </div>
                <div class="field field-wide">
                  <span class="field-label">最多纳入优势知识点</span>
                  <a-input-number v-model:value="advancedConfig.knowledgeLimit" :min="1" :max="50" @change="resetAdvancedPreview" />
                </div>
              </div>

              <div class="switch-list">
                <div class="switch-row remedial-switch-row">
                  <span>排除学生已经做过的题目</span>
                  <a-switch v-model:checked="advancedConfig.excludePracticed" @change="resetAdvancedPreview" />
                </div>
                <div class="switch-row remedial-switch-row">
                  <span>排除已经生成过的培优题</span>
                  <a-switch v-model:checked="advancedConfig.excludeGenerated" @change="resetAdvancedPreview" />
                </div>
              </div>

              <div class="action-row remedial-action-row">
                <a-button :loading="advancedPreviewLoading" @click="previewAdvancedTraining">生成预览</a-button>
                <a-button
                  type="primary"
                  :loading="advancedGenerateLoading"
                  :disabled="!advancedHasPreview || !advancedCanGenerate || advancedCreatedBooks.length > 0"
                  @click="generateAdvancedTraining"
                >
                  正式生成培优训练
                </a-button>
              </div>
            </a-card>

            <a-card title="生成规则" :bordered="false" size="small">
              <ul class="rule-list">
                <li>只使用达到培优阈值的优势知识点，不会用低掌握知识点兜底冒充培优内容。</li>
                <li>优先选择高分值、综合性强的题目，并在不同来源试卷和题型之间分散取题。</li>
                <li>可排除学生已做题以及此前已生成的培优题，避免重复训练。</li>
                <li>每份训练按单选、多选、填空、实验、解答、其他的固定顺序写入。</li>
                <li>一次生成多份时，会在“学习资料 → AI生成”下建立批次文件夹统一收纳。</li>
              </ul>
            </a-card>
          </div>

          <div class="remedial-right">
            <a-alert v-if="advancedError" type="error" show-icon class="report-block" :message="advancedError" />

            <a-card title="培优训练预览" :bordered="false" size="small">
              <template v-if="advancedHasPreview">
                <div class="summary-grid remedial-summary-grid">
                  <div class="summary-item"><strong>{{ advancedPlan.requested_paper_count || 0 }}</strong><span>训练份数</span></div>
                  <div class="summary-item"><strong>{{ advancedPlan.questions_per_paper || 0 }}</strong><span>每份题数</span></div>
                  <div class="summary-item"><strong>{{ advancedSelectedCount }}</strong><span>已选题</span></div>
                  <div class="summary-item"><strong>{{ advancedModules.length }}</strong><span>优势知识点</span></div>
                  <div class="summary-item"><strong>{{ formatPercent(advancedPlan.threshold_rate) }}</strong><span>培优阈值</span></div>
                </div>
                <div class="remedial-extra-summary">
                  <a-tag color="cyan">{{ advancedPlan.region_label || currentAdvancedPaperFormat.label }}：{{ advancedPaperFormatText }}</a-tag>
                  <a-tag color="purple">已排除生成题 {{ advancedPlan.excluded_generated_count || 0 }}</a-tag>
                  <a-tag :color="advancedCanGenerate ? 'green' : 'red'">{{ advancedCanGenerate ? '题量充足，可以生成' : '候选题不足，暂不能生成' }}</a-tag>
                </div>

                <a-table
                  :columns="advancedModuleColumns"
                  :data-source="advancedModules"
                  :pagination="{ pageSize: 8 }"
                  row-key="knowledge_id"
                  size="small"
                  class="remedial-table"
                  table-layout="fixed"
                >
                  <template #bodyCell="{ column, record, index }">
                    <template v-if="column.key === 'rank'">{{ record.rank || index + 1 }}</template>
                    <template v-else-if="column.key === 'knowledge_name'">
                      <div class="module-name-cell"><strong>{{ record.knowledge_name || '未命名知识点' }}</strong></div>
                    </template>
                    <template v-else-if="column.key === 'mastery_score'">
                      <div class="mastery-bar" :style="masteryBarStyle(record.mastery_score, '良好')">
                        <span>{{ formatPercent(record.mastery_score) }}</span>
                      </div>
                    </template>
                    <template v-else-if="column.key === 'selected_count'">
                      <a-tag color="green">{{ record.selected_count || 0 }} 题</a-tag>
                    </template>
                    <template v-else-if="column.key === 'last_practiced'">{{ formatPracticeTime(record.last_practiced) }}</template>
                  </template>
                </a-table>
              </template>
              <a-empty v-else description="点击“生成预览”后查看优势知识点和候选题安排" />
            </a-card>

            <a-card v-if="advancedPapers.length" title="培优试卷安排" :bordered="false" size="small" class="report-block">
              <a-collapse accordion>
                <a-collapse-panel
                  v-for="paper in advancedPapers"
                  :key="paper.paper_index || paper.index"
                  :header="`${paper.title || 'AI培优训练'}：${paper.question_count || 0}题`"
                >
                  <div class="paper-meta-row">
                    <a-tag color="cyan">{{ paper.region_label || advancedPlan.region_label }}</a-tag>
                    <a-tag :color="paper.format_ok ? 'green' : 'red'">{{ paper.format_status || '候选题量不足' }}</a-tag>
                    <a-tag v-for="item in paper.question_type_distribution || []" :key="item.question_type" color="blue">
                      {{ item.question_type }} {{ item.count }}题
                    </a-tag>
                  </div>
                  <div class="selected-question-list">
                    <div v-for="(q, qIndex) in paper.selected_questions || []" :key="`${paper.paper_index || paper.index}-${q.qid}`" class="selected-question-item">
                      <span class="question-order">{{ qIndex + 1 }}</span>
                      <div>
                        <strong>{{ q.question_type || q.qtype || '其他' }}</strong>
                        <p>分值 {{ formatNumber(q.score) }} · 来源 {{ q.paper_id || '-' }} · qid: {{ q.qid }}</p>
                      </div>
                    </div>
                  </div>
                </a-collapse-panel>
              </a-collapse>
            </a-card>

            <a-card v-if="advancedCreatedBooks.length" title="已生成培优训练" :bordered="false" size="small" class="report-block">
              <div class="generated-list remedial-created-list">
                <div v-for="book in advancedCreatedBooks" :key="book.book_id" class="generated-item">
                  <div>
                    <strong>{{ book.title }}</strong>
                    <p>内容 ID：{{ book.book_id }}，共 {{ book.question_count }} 题。请到“学习资料 → AI生成”中查看。</p>
                  </div>
                  <a-tag color="green">已生成</a-tag>
                </div>
              </div>
            </a-card>
          </div>
        </div>
      </section>

      <section v-else-if="activeMode === 'report'" class="report-workspace">
        <a-spin :spinning="reportLoading">
          <div class="report-actions">
              <div>
                <h2>AI阶段学习报告</h2>
                <p>答题总览来自历史练习，知识点诊断直接复用知识图谱累计掌握度。</p>
            </div>
            <div class="report-action-controls">
              <span class="field-label">报告学科</span>
              <a-select
                v-model:value="reportSubject"
                :options="reportSubjectOptions"
                class="report-subject-select"
                :disabled="reportLoading || reportPdfLoading"
                @change="changeReportSubject"
              />
              <a-button
                type="primary"
                :loading="reportPdfLoading"
                :disabled="!stageReport?.has_report"
                @click="downloadStageReportPdf"
              >
                生成学习报告PDF版
              </a-button>
            </div>
          </div>

          <a-alert
            v-if="reportError"
            type="error"
            show-icon
            class="report-block"
            :message="reportError"
          />

          <a-empty v-else-if="!stageReport?.has_report" description="暂无可用于生成阶段学习报告的练习记录" />

          <template v-else>
            <a-card title="1. 报告总览" :bordered="false" size="small" class="report-block">
              <div class="overview-grid">
                <div class="overview-item">
                  <span>累计得分</span>
                  <strong>{{ formatNumber(reportOverview.score) }}</strong>
                </div>
                <div class="overview-item">
                  <span>累计满分</span>
                  <strong>{{ formatNumber(reportOverview.total_score) }}</strong>
                </div>
                <div class="overview-item">
                  <span>阶段得分率</span>
                  <strong>{{ formatPercent(reportOverview.score_rate) }}</strong>
                </div>
                <div class="overview-item">
                  <span>综合等级</span>
                  <a-tag :color="statusColor(reportOverview.level)">{{ reportOverview.level || '-' }}</a-tag>
                </div>
              </div>
            </a-card>

            <a-card title="2. 题型表现" :bordered="false" size="small" class="report-block">
              <a-table
                :columns="questionTypeColumns"
                :data-source="questionTypeStats"
                :pagination="false"
                row-key="question_type"
                size="small"
              >
                <template #bodyCell="{ column, record }">
                  <template v-if="column.key === 'score'">
                    {{ formatNumber(record.score) }} / {{ formatNumber(record.total_score) }}
                  </template>
                  <template v-else-if="column.key === 'score_rate'">
                    <div class="rate-cell">
                      <a-progress :percent="percentNumber(record.score_rate)" size="small" :show-info="false" />
                      <span>{{ formatPercent(record.score_rate) }}</span>
                    </div>
                  </template>
                  <template v-else-if="column.key === 'status'">
                    <a-tag :color="statusColor(record.status)">{{ record.status }}</a-tag>
                  </template>
                </template>
              </a-table>
            </a-card>

            <a-card title="3. 知识点掌握情况" :bordered="false" size="small" class="report-block">
              <p class="report-hint">
                <a-tag color="blue">知识图谱同步数据</a-tag>
                直接读取知识图谱累计掌握度，按掌握度由低到高排序；总览按“教材 → 第一层章节 → 章下直接子节”汇总，细节展示每个知识点的完整教材来源。
              </p>
              <a-tabs size="small">
                <a-tab-pane key="overview" tab="教材章节子节总览">
                  <a-table
                    :columns="knowledgeSectionColumns"
                    :data-source="knowledgeSectionOverview"
                    :pagination="{ pageSize: 8 }"
                    class="knowledge-table section-overview-table"
                    row-key="section_key"
                    size="small"
                    table-layout="fixed"
                  >
                    <template #bodyCell="{ column, record }">
                      <template v-if="column.key === 'mastery_score'">
                        <div class="rate-cell">
                          <a-progress :percent="percentNumber(record.mastery_score)" size="small" :show-info="false" />
                          <span>{{ formatPercent(record.mastery_score) }}</span>
                        </div>
                      </template>
                      <template v-else-if="column.key === 'status'">
                        <a-tag :color="statusColor(record.status)">{{ record.status }}</a-tag>
                      </template>
                    </template>
                  </a-table>
                </a-tab-pane>

                <a-tab-pane key="detail" tab="详细知识点">
                  <a-table
                    :columns="knowledgeColumns"
                    :data-source="knowledgeStats"
                    :pagination="{ pageSize: 8 }"
                    class="knowledge-table detail-knowledge-table"
                    row-key="knowledge_id"
                    size="small"
                    table-layout="fixed"
                  >
                    <template #bodyCell="{ column, record }">
                      <template v-if="column.key === 'mastery_score'">
                        <div class="rate-cell">
                          <a-progress :percent="percentNumber(record.mastery_score)" size="small" :show-info="false" />
                          <span>{{ formatPercent(record.mastery_score) }}</span>
                        </div>
                      </template>
                      <template v-else-if="column.key === 'status'">
                        <a-tag :color="statusColor(record.status)">{{ record.status }}</a-tag>
                      </template>
                      <template v-else-if="column.key === 'section_contexts'">
                        <div class="section-context-list">
                          <div
                            v-for="ctx in normalizedSectionContexts(record)"
                            :key="sectionContextKey(ctx)"
                            class="section-context-item section-context-full"
                          >
                            <div class="section-full-path">{{ fullSectionPath(ctx) }}</div>
                            <div class="section-level-tags">
                              <span><b>教材：</b>{{ ctx.book_name || '未关联教材' }}</span>
                              <span><b>章节：</b>{{ ctx.chapter_name || '未关联章节' }}</span>
                              <span><b>子节：</b>{{ ctx.direct_child_section_name || ctx.section_name || '未关联子节' }}</span>
                              <span v-if="ctx.section_name && ctx.section_name !== ctx.direct_child_section_name">
                                <b>具体小节：</b>{{ ctx.section_name }}
                              </span>
                            </div>
                          </div>
                        </div>
                      </template>
                      <template v-else-if="column.key === 'last_practiced'">
                        {{ formatPracticeTime(record.last_practiced) }}
                      </template>
                    </template>
                  </a-table>
                </a-tab-pane>
              </a-tabs>
            </a-card>

            <a-card title="4. 薄弱知识点" :bordered="false" size="small" class="report-block">
              <a-table
                :columns="weakColumns"
                :data-source="weakKnowledgePoints"
                :pagination="false"
                row-key="knowledge_id"
                size="small"
              >
                <template #bodyCell="{ column, record, index }">
                  <template v-if="column.key === 'rank'">{{ index + 1 }}</template>
                  <template v-else-if="column.key === 'mastery_score'">{{ formatPercent(record.mastery_score) }}</template>
                  <template v-else-if="column.key === 'last_practiced'">{{ formatPracticeTime(record.last_practiced) }}</template>
                </template>
              </a-table>
            </a-card>

            <a-card title="5. 主要失分题" :bordered="false" size="small" class="report-block">
              <a-table
                :columns="lostQuestionColumns"
                :data-source="lostQuestions"
                :pagination="false"
                row-key="question_id"
                size="small"
              >
                <template #bodyCell="{ column, record }">
                  <template v-if="column.key === 'question_no'">
                    第{{ record.question_no || '-' }}题
                  </template>
                  <template v-else-if="column.key === 'score'">
                    {{ formatNumber(record.score) }} / {{ formatNumber(record.total_score) }}
                  </template>
                  <template v-else-if="column.key === 'knowledge_names'">
                    <a-space wrap>
                      <a-tag v-for="name in record.knowledge_names" :key="name">{{ name }}</a-tag>
                    </a-space>
                  </template>
                </template>
              </a-table>
            </a-card>

            <a-card title="6. 下一步建议" :bordered="false" size="small" class="report-block">
              <p class="report-hint">
                按知识点掌握度分流：低于阈值的知识点先做补差，达到或高于阈值的知识点进入培优。
              </p>
              <div class="suggestion-grid">
                <div class="suggestion-card suggestion-card-remedial">
                  <div class="suggestion-card-main">
                    <div class="suggestion-card-head">
                      <div>
                        <h3>{{ remedialSuggestion.title || '补差训练' }}</h3>
                        <p>{{ remedialSuggestion.threshold_text || `掌握度 < ${suggestionThresholdText}` }}</p>
                      </div>
                      <a-tag color="red">{{ remedialSuggestion.target_count || 0 }} 个知识点</a-tag>
                    </div>
                    <div class="suggestion-card-desc">
                      {{ remedialSuggestion.reason || '低于阈值的知识点优先补差，先补齐基础概念、基本方法和常见题型。' }}
                    </div>
                    <div v-if="remedialSuggestionTargets.length" class="suggestion-targets">
                      <a-tag
                        v-for="item in remedialSuggestionTargets"
                        :key="`remedial-${item.knowledge_id}`"
                        color="error"
                      >
                        {{ item.knowledge_name }} {{ formatPercent(item.score_rate) }}
                      </a-tag>
                    </div>
                    <a-empty v-else :image="null" description="暂无低于阈值的补差知识点" />
                  </div>
                  <div class="suggestion-card-action">
                    <a-button type="primary" @click="goRemedial">生成补差训练</a-button>
                  </div>
                </div>

                <div class="suggestion-card suggestion-card-advanced">
                  <div class="suggestion-card-main">
                    <div class="suggestion-card-head">
                      <div>
                        <h3>{{ advancedSuggestion.title || '培优训练' }}</h3>
                        <p>{{ advancedSuggestion.threshold_text || `掌握度 ≥ ${suggestionThresholdText}` }}</p>
                      </div>
                      <a-tag color="green">{{ advancedSuggestion.target_count || 0 }} 个知识点</a-tag>
                    </div>
                    <div class="suggestion-card-desc">
                      {{ advancedSuggestion.reason || '达到或高于阈值的知识点进入培优，重点做综合迁移、变式训练和跨章节应用。' }}
                    </div>
                    <div v-if="advancedSuggestionTargets.length" class="suggestion-targets">
                      <a-tag
                        v-for="item in advancedSuggestionTargets"
                        :key="`advanced-${item.knowledge_id}`"
                        color="success"
                      >
                        {{ item.knowledge_name }} {{ formatPercent(item.score_rate) }}
                      </a-tag>
                    </div>
                    <a-empty v-else :image="null" description="暂无达到阈值的培优知识点" />
                  </div>
                  <div class="suggestion-card-action">
                    <a-button type="primary" @click="goAdvanced">生成培优训练</a-button>
                  </div>
                </div>
              </div>
            </a-card>
          </template>
        </a-spin>
      </section>

      <section v-else class="coming-soon">
        <a-card :bordered="false">
          <template #title>{{ currentModeLabel }}</template>
          <div class="feature-grid">
            <div v-for="item in placeholderCards" :key="item.title" class="feature-card">
              <h3>{{ item.title }}</h3>
              <p>{{ item.desc }}</p>
            </div>
          </div>
          <a-alert type="info" show-icon message="下一阶段接入" description="当前补差训练已接入真实生成接口，培优训练后续按相同方式接入。" />
        </a-card>
      </section>
    </a-card>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { message } from 'ant-design-vue'
import request from '@/api/request'
import { SUBJECTS } from '@/api/report'
import { useSession } from '@/stores/session'
import { aiPaperFormat, aiPaperRegionOptions } from '@/utils/aiPaperFormats'
import { readStudentViewPreferences, writeStudentViewPreferences } from '@/utils/viewPreferences'

type ModeKey = 'test' | 'remedial' | 'advanced' | 'report'
type TestMode = 'one-book' | 'two-books'
type TestBook = { id: string; name: string; checked: boolean; disabled?: boolean }
type MergeUnit = { key: string; paperTitle: string; name: string; score: string; available: number; children: string[] }
type GeneratedPaper = { bookId: number; title: string; questionCount: number }
type StageReport = {
  has_report?: boolean
  subject_id?: number
  subject_name?: string
  overview?: any
  diagnosis_text?: string
  diagnosis_status?: string
  question_type_stats?: any[]
  knowledge_data_source?: string
  knowledge_scope_note?: string
  knowledge_graph_summary?: { knowledge_point_count?: number; practice_count?: number }
  knowledge_section_overview?: any[]
  knowledge_stats?: any[]
  weak_knowledge_points?: any[]
  advantage_knowledge_points?: any[]
  lost_questions?: any[]
  next_suggestions?: any
}

const session = useSession()
const activeMode = ref<ModeKey>('test')
const previewReady = ref(false)
const previewLoading = ref(false)
const generateLoading = ref(false)
const loadingBooks = ref(false)
const previewData = ref<any>(null)
const generatedPapers = ref<GeneratedPaper[]>([])
let testPreviewController: AbortController | null = null
let remedialPreviewController: AbortController | null = null
let advancedPreviewController: AbortController | null = null
const testGenerationRequestId = ref('')
const testBooks = ref<TestBook[]>([])
const reportLoading = ref(false)
const reportPdfLoading = ref(false)
const reportError = ref('')
const stageReport = ref<StageReport | null>(null)
const reportSubject = ref(82)

const remedialPreviewLoading = ref(false)
const remedialGenerateLoading = ref(false)
const remedialError = ref('')
const remedialData = ref<any>(null)
const remedialCreatedBooks = ref<any[]>([])
const remedialGenerationRequestId = ref('')
const advancedPreviewLoading = ref(false)
const advancedGenerateLoading = ref(false)
const advancedError = ref('')
const advancedData = ref<any>(null)
const advancedCreatedBooks = ref<any[]>([])
const advancedGenerationRequestId = ref('')

function createGenerationRequestId() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  return `generation-${Date.now()}-${Math.random().toString(36).slice(2)}`
}

const remedialConfig = reactive({
  subject: 82,
  paperCount: 7,
  regionRule: 'beijing',
  questionsPerPaper: 21,
  minQuestionsPerModule: 3,
  maxSameChapterPerPaper: 8,
  maxSameModulePerPaper: 5,
  minModulesPerPaper: 4,
  excludePracticed: true,
  excludeGenerated: true,
  autoExpand: true,
})

const advancedConfig = reactive({
  subject: 82,
  paperCount: 3,
  regionRule: 'beijing',
  questionsPerPaper: 21,
  knowledgeLimit: 20,
  excludePracticed: true,
  excludeGenerated: true,
})

const modeOptions = [
  { label: '掌握测试', value: 'test' },
  { label: '补差训练', value: 'remedial' },
  { label: '培优训练', value: 'advanced' },
  { label: '学习报告', value: 'report' },
]
const testModeOptions = [
  { label: '完整版', value: 'one-book' },
  { label: '简易版', value: 'two-books' },
]
const reportSubjectOptions = SUBJECTS
  .filter((subject) => [82, 84, 85, 86].includes(subject.id))
  .map((subject) => ({ label: subject.name, value: subject.id }))
const subjectOptions = reportSubjectOptions
const gradeOptions = ['高一', '高二', '高三'].map((value) => ({ label: value, value }))
const difficultyOptions = [
  { label: '标准渐进', value: 'progressive' },
  { label: '基础诊断', value: 'basic' },
  { label: '偏难诊断', value: 'hard' },
]

const testConfig = reactive({
  testMode: 'one-book' as TestMode,
  subject: 82,
  grade: '高三',
  questionsPerPaper: 21,
  regionRule: 'beijing',
  difficulty: 'progressive',
  excludePracticed: true,
})

const coverageColumns = [
  { title: '试卷', dataIndex: 'title', key: 'title', width: 180 },
  { title: '包含教材', dataIndex: 'books', key: 'books', width: 220 },
  { title: '一层子节', dataIndex: 'leafCount', key: 'leafCount', width: 120 },
  { title: '测试单元', dataIndex: 'unitCount', key: 'unitCount', width: 100 },
  { title: '合并组', dataIndex: 'mergeGroups', key: 'mergeGroups', width: 80 },
  { title: '牺牲覆盖', dataIndex: 'uncovered', key: 'uncovered', width: 90 },
  { title: '可用题', dataIndex: 'available', key: 'available', width: 90 },
  { title: '已选题', dataIndex: 'selectedCount', key: 'selectedCount', width: 90 },
  { title: '状态', dataIndex: 'status', key: 'status', width: 110 },
]
const placeholderCards = [
  { title: '补差训练', desc: '根据错题知识点、练习周期、每日练习时间和题型范围生成练习。' },
  { title: '培优训练', desc: '围绕学生选择的知识点生成训练，并参考这些知识点下的错题。' },
  { title: '学习报告', desc: '支持测试诊断报告和基于历史练习的学情洞察报告。' },
]
const questionTypeColumns = [
  { title: '题型', dataIndex: 'question_type', key: 'question_type', width: 120 },
  { title: '完成题数', dataIndex: 'question_count', key: 'question_count', width: 100 },
  { title: '累计得分', dataIndex: 'score', key: 'score', width: 130 },
  { title: '得分率', dataIndex: 'score_rate', key: 'score_rate', width: 180 },
  { title: '状态', dataIndex: 'status', key: 'status', width: 110 },
]
const knowledgeSectionColumns = [
  { title: '教材', dataIndex: 'book_name', key: 'book_name', width: 82 },
  { title: '章节', dataIndex: 'chapter_name', key: 'chapter_name', width: 170 },
  { title: '子节', dataIndex: 'section_name', key: 'section_name', width: 250 },
  { title: '知识点', dataIndex: 'knowledge_count', key: 'knowledge_count', width: 72 },
  { title: '练习记录', dataIndex: 'practice_count', key: 'practice_count', width: 82 },
  { title: '掌握度', dataIndex: 'mastery_score', key: 'mastery_score', width: 150 },
  { title: '状态', dataIndex: 'status', key: 'status', width: 86 },
]
const knowledgeColumns = [
  { title: '知识点', dataIndex: 'knowledge_name', key: 'knowledge_name', width: 160 },
  { title: '完整来源层级', dataIndex: 'section_contexts', key: 'section_contexts', width: 360 },
  { title: '练习记录', dataIndex: 'practice_count', key: 'practice_count', width: 74 },
  { title: '掌握度', dataIndex: 'mastery_score', key: 'mastery_score', width: 135 },
  { title: '最近练习', dataIndex: 'last_practiced', key: 'last_practiced', width: 120 },
  { title: '状态', dataIndex: 'status', key: 'status', width: 82 },
]
const weakColumns = [
  { title: '优先级', dataIndex: 'rank', key: 'rank', width: 80 },
  { title: '薄弱知识点', dataIndex: 'knowledge_name', key: 'knowledge_name' },
  { title: '练习记录', dataIndex: 'practice_count', key: 'practice_count', width: 100 },
  { title: '掌握度', dataIndex: 'mastery_score', key: 'mastery_score', width: 100 },
  { title: '最近练习', dataIndex: 'last_practiced', key: 'last_practiced', width: 150 },
]
const lostQuestionColumns = [
  { title: '题号', dataIndex: 'question_no', key: 'question_no', width: 90 },
  { title: '题型', dataIndex: 'question_type', key: 'question_type', width: 100 },
  { title: '得分', dataIndex: 'score', key: 'score', width: 120 },
  { title: '失分', dataIndex: 'lost_score', key: 'lost_score', width: 100 },
  { title: '关联知识点', dataIndex: 'knowledge_names', key: 'knowledge_names' },
]

const remedialModuleColumns = [
  { title: '优先级', dataIndex: 'rank', key: 'rank', width: 58 },
  { title: '补差模块', dataIndex: 'section_name', key: 'section_name', width: 220 },
  { title: '掌握度', dataIndex: 'score_rate', key: 'score_rate', width: 92 },
  { title: '失分', dataIndex: 'lost_score', key: 'lost_score', width: 58 },
  { title: '候选/可用', dataIndex: 'available_count', key: 'available_count', width: 78 },
  { title: '题量', dataIndex: 'allocated_count', key: 'allocated_count', width: 70 },
  { title: '权重', dataIndex: 'weights', key: 'weights', width: 104 },
  { title: '问题知识点', dataIndex: 'weak_knowledge_names', key: 'weak_knowledge_names', width: 150 },
]
const advancedModuleColumns = [
  { title: '优先级', dataIndex: 'rank', key: 'rank', width: 70 },
  { title: '优势知识点', dataIndex: 'knowledge_name', key: 'knowledge_name' },
  { title: '掌握度', dataIndex: 'mastery_score', key: 'mastery_score', width: 110 },
  { title: '练习记录', dataIndex: 'practice_count', key: 'practice_count', width: 90 },
  { title: '入选题', dataIndex: 'selected_count', key: 'selected_count', width: 82 },
  { title: '最近练习', dataIndex: 'last_practiced', key: 'last_practiced', width: 145 },
]

const enabledBooks = computed(() => testBooks.value.filter((book) => book.checked && !book.disabled))
const enabledBookCount = computed(() => enabledBooks.value.length)
const roundedBookCount = computed(() => testConfig.testMode !== 'two-books' ? enabledBookCount.value : enabledBookCount.value + (enabledBookCount.value % 2))
const showRoundedBookHint = computed(() => testConfig.testMode === 'two-books' && enabledBookCount.value % 2 === 1)
const paperCount = computed(() => testConfig.testMode === 'two-books' ? Math.ceil(roundedBookCount.value / 2) : enabledBookCount.value)
const totalSlots = computed(() => paperCount.value * testConfig.questionsPerPaper)
const paperUnits = computed(() => {
  const raw = previewData.value?.paper_units
  if (!Array.isArray(raw)) return []
  return raw.map((item: any) => ({
    key: String(item.key),
    title: String(item.title || ''),
    books: Array.isArray(item.books) ? item.books.map((book: any) => ({ id: String(book.id), name: String(book.name) })) : [],
    leafCount: Number(item.leaf_count || 0),
    unitCount: Number(item.unit_count || 0),
    mergeGroups: Number(item.merge_groups || 0),
    uncovered: Number(item.uncovered || 0),
    available: Number(item.available || 0),
    selectedCount: Number(item.selected_count || 0),
    status: String(item.format_status || item.status || ''),
    rawStatus: String(item.status || ''),
    formatOk: item.format_ok !== false,
    formatStatus: String(item.format_status || ''),
    questionTypeQuota: Array.isArray(item.question_type_quota) ? item.question_type_quota : [],
    questionTypeDistribution: Array.isArray(item.question_type_distribution) ? item.question_type_distribution : [],
    mergePreview: Array.isArray(item.merge_preview)
      ? item.merge_preview.map((unit: any, index: number) => ({
          key: `${item.key}-${index}`,
          paperTitle: String(item.title || ''),
          name: String(unit.name || ''),
          score: unit.merge_score == null ? '-' : Number(unit.merge_score).toFixed(2),
          available: Number(unit.available_question_count || 0),
          children: Array.isArray(unit.children) ? unit.children.map(String) : [],
        }))
      : [],
  }))
})
const totalLeafCount = computed(() => Number(previewData.value?.summary?.total_leaf_count ?? 0))
const totalUncovered = computed(() => Number(previewData.value?.summary?.total_uncovered ?? 0))
const canGenerate = computed(() => paperUnits.value.length > 0 && paperUnits.value.every((row) => row.selectedCount >= testConfig.questionsPerPaper && row.formatOk))
const currentModeLabel = computed(() => modeOptions.find((item) => item.value === activeMode.value)?.label || '')
const modeRuleText = computed(() => testConfig.testMode === 'two-books'
  ? '简易版：两本教材合并生成一套测试；如果选择奇数本教材，份数自动进位。'
  : '完整版：每本教材单独生成一套掌握测试。')
const mergePreview = computed<MergeUnit[]>(() => {
  const global = previewData.value?.global_merge_preview
  if (Array.isArray(global)) {
    return global.slice(0, 40).map((unit: any, index: number) => ({
      key: `global-${index}`,
      paperTitle: '全局统筹',
      name: String(unit.name || ''),
      score: unit.merge_score == null ? '-' : Number(unit.merge_score).toFixed(2),
      available: Number(unit.available_question_count || 0),
      children: Array.isArray(unit.children) ? unit.children.map(String) : [],
    }))
  }
  return paperUnits.value.flatMap((paper) => paper.mergePreview).slice(0, 40)
})

const reportOverview = computed(() => stageReport.value?.overview || {})
const questionTypeStats = computed(() => Array.isArray(stageReport.value?.question_type_stats) ? stageReport.value!.question_type_stats! : [])
const asKnowledgeGraphRows = (rows: any[]) => rows.map((row) => ({
  ...row,
  mastery_score: Number(row?.mastery_score ?? row?.score_rate ?? 0),
  practice_count: Number(row?.practice_count ?? row?.question_count ?? 0),
}))
const knowledgeSectionOverview = computed(() => sortByMastery(asKnowledgeGraphRows(Array.isArray(stageReport.value?.knowledge_section_overview) ? stageReport.value!.knowledge_section_overview! : [])))
const knowledgeStats = computed(() => sortByMastery(asKnowledgeGraphRows(Array.isArray(stageReport.value?.knowledge_stats) ? stageReport.value!.knowledge_stats! : [])))
const weakKnowledgePoints = computed(() => sortByMastery(asKnowledgeGraphRows(Array.isArray(stageReport.value?.weak_knowledge_points) ? stageReport.value!.weak_knowledge_points! : [])))
const lostQuestions = computed(() => Array.isArray(stageReport.value?.lost_questions) ? stageReport.value!.lost_questions! : [])
const nextSuggestions = computed(() => stageReport.value?.next_suggestions || {})
const remedialSuggestion = computed(() => nextSuggestions.value?.remedial || {})
const advancedSuggestion = computed(() => nextSuggestions.value?.advanced || {})
const remedialSuggestionTargets = computed(() => Array.isArray(remedialSuggestion.value?.targets) ? remedialSuggestion.value.targets : [])
const advancedSuggestionTargets = computed(() => Array.isArray(advancedSuggestion.value?.targets) ? advancedSuggestion.value.targets : [])
const suggestionThresholdText = computed(() => {
  const policyRate = Number((stageReport.value as any)?.mastery_policy?.weak_max_exclusive)
  const percent = Number(
    nextSuggestions.value?.threshold_percent
      ?? (Number.isFinite(policyRate) ? policyRate * 100 : Number.NaN),
  )
  if (!Number.isFinite(percent)) return '-'
  return `${Number(percent.toFixed(1))}%`
})

function paperFormatText(format: { typeCounts: { question_type: string; count: number }[] }) {
  return (format.typeCounts || [])
    .filter((item) => Number(item.count || 0) > 0)
    .map((item) => `${item.question_type}${item.count}题`)
    .join(' / ')
}
const testRegionRuleOptions = computed(() => aiPaperRegionOptions(testConfig.subject))
const remedialRegionRuleOptions = computed(() => aiPaperRegionOptions(remedialConfig.subject))
const advancedRegionRuleOptions = computed(() => aiPaperRegionOptions(advancedConfig.subject))
const currentTestPaperFormat = computed(() => aiPaperFormat(testConfig.subject, testConfig.regionRule))
const currentRemedialPaperFormat = computed(() => aiPaperFormat(remedialConfig.subject, remedialConfig.regionRule))
const currentAdvancedPaperFormat = computed(() => aiPaperFormat(advancedConfig.subject, advancedConfig.regionRule))
const testPaperFormatText = computed(() => paperFormatText(currentTestPaperFormat.value))
const remedialPaperFormatText = computed(() => paperFormatText(currentRemedialPaperFormat.value))
const advancedPaperFormatText = computed(() => paperFormatText(currentAdvancedPaperFormat.value))
function applyTestRegionRule() {
  testConfig.questionsPerPaper = currentTestPaperFormat.value.total
}
function applyRemedialRegionRule() {
  remedialConfig.questionsPerPaper = currentRemedialPaperFormat.value.total
  remedialConfig.maxSameChapterPerPaper = Math.min(remedialConfig.maxSameChapterPerPaper || 8, remedialConfig.questionsPerPaper)
  remedialConfig.maxSameModulePerPaper = Math.min(remedialConfig.maxSameModulePerPaper || 5, remedialConfig.questionsPerPaper)
  remedialConfig.minModulesPerPaper = Math.min(remedialConfig.minModulesPerPaper || 4, remedialConfig.questionsPerPaper)
}
function applyAdvancedRegionRule() {
  advancedConfig.questionsPerPaper = currentAdvancedPaperFormat.value.total
}

const remedialPlan = computed(() => remedialData.value?.plan || {})
const remedialModules = computed(() => Array.isArray(remedialPlan.value?.modules) ? remedialPlan.value.modules : [])
const remedialPapers = computed(() => Array.isArray(remedialPlan.value?.papers) ? remedialPlan.value.papers : [])
const remedialMixConstraints = computed(() => remedialPlan.value?.mix_constraints || {})
const remedialSelectedCount = computed(() => Number(remedialPlan.value?.selected_count || 0))
const remedialCanGenerate = computed(() => remedialPapers.value.length > 0 && remedialPapers.value.every((paper: any) => paper?.format_ok !== false && Number(paper?.question_count || 0) >= Number(remedialPlan.value?.questions_per_paper || remedialConfig.questionsPerPaper)))
const remedialHasPreview = computed(() => Boolean(remedialData.value?.plan && Object.keys(remedialData.value.plan || {}).length))
const advancedPlan = computed(() => advancedData.value?.plan || {})
const advancedModules = computed(() => Array.isArray(advancedPlan.value?.strong_modules) ? advancedPlan.value.strong_modules : [])
const advancedPapers = computed(() => Array.isArray(advancedPlan.value?.papers) ? advancedPlan.value.papers : [])
const advancedSelectedCount = computed(() => Number(advancedPlan.value?.selected_count || 0))
const advancedHasPreview = computed(() => Boolean(advancedData.value?.plan && Object.keys(advancedData.value.plan || {}).length))
const advancedCanGenerate = computed(() => Boolean(advancedPlan.value?.can_generate))

function requestPayload() {
  return {
    student_id: session.studentId,
    subject: testConfig.subject,
    grade: testConfig.grade,
    test_mode: testConfig.testMode,
    region_rule: testConfig.regionRule,
    question_type_quota: currentTestPaperFormat.value.typeCounts,
    questions_per_paper: testConfig.questionsPerPaper,
    difficulty: testConfig.difficulty,
    exclude_practiced: testConfig.excludePracticed,
    book_ids: enabledBooks.value.map((book) => book.id),
    generation_request_id: testGenerationRequestId.value || undefined,
  }
}
function resetPreview() {
  testPreviewController?.abort()
  testPreviewController = null
  previewLoading.value = false
  previewReady.value = false
  previewData.value = null
  generatedPapers.value = []
  testGenerationRequestId.value = ''
}
function onRegionRuleChange() {
  applyTestRegionRule()
  resetPreview()
}
async function onTestSubjectChange() {
  testConfig.regionRule = 'beijing'
  applyTestRegionRule()
  resetPreview()
  await loadBooks()
}
function onRemedialRegionRuleChange() {
  applyRemedialRegionRule()
  resetRemedialPreview()
}
function onRemedialSubjectChange() {
  remedialConfig.regionRule = 'beijing'
  applyRemedialRegionRule()
  resetRemedialPreview()
}
function onAdvancedRegionRuleChange() {
  applyAdvancedRegionRule()
  resetAdvancedPreview()
}
function onAdvancedSubjectChange() {
  advancedConfig.regionRule = 'beijing'
  applyAdvancedRegionRule()
  resetAdvancedPreview()
}
async function loadBooks() {
  loadingBooks.value = true
  try {
    const res: any = await request.get('/report/books', { params: { subject: testConfig.subject }, timeout: 45000 })
    const books = res?.data?.books || res?.books || []
    testBooks.value = books.map((item: any) => {
      const id = String(item.id)
      const name = String(item.name || '')
      const disabled = name.includes('竞赛') || id === '8207'
      return { id, name, checked: !disabled, disabled }
    })
    resetPreview()
  } catch (error: any) {
    message.error(error?.message || '教材加载失败')
  } finally {
    loadingBooks.value = false
  }
}
async function runPreview() {
  if (previewLoading.value) return
  if (!enabledBooks.value.length) {
    message.warning('请至少选择一本教材')
    return
  }
  const controller = new AbortController()
  testPreviewController = controller
  previewLoading.value = true
  generatedPapers.value = []
  try {
    await session.ensureReady()
    const res: any = await request.post('/ai-learning/test/preview', requestPayload(), {
      timeout: 120000,
      signal: controller.signal,
    })
    if (testPreviewController !== controller) return
    previewData.value = res?.data || res
    previewReady.value = true
    testGenerationRequestId.value = createGenerationRequestId()
    message.success(canGenerate.value ? '预检完成，可以生成' : '预检完成，当前可用题不足')
  } catch (error: any) {
    if (isCanceledRequest(error, controller)) return
    message.error(errorText(error, '覆盖预检失败'))
  } finally {
    if (testPreviewController === controller) {
      testPreviewController = null
      previewLoading.value = false
    }
  }
}
async function generateTest() {
  if (!previewReady.value || !canGenerate.value) return
  generateLoading.value = true
  try {
    const res: any = await request.post('/ai-learning/test/generate', requestPayload(), { timeout: 120000 })
    const created = res?.data?.created_books || []
    generatedPapers.value = created.map((item: any) => ({
      bookId: Number(item.book_id),
      title: String(item.title || ''),
      questionCount: Number(item.question_count || 0),
    }))
    message.success(`已生成 ${generatedPapers.value.length} 个 AI练习题组`)
  } catch (error: any) {
    message.error(errorText(error, '生成失败'))
  } finally {
    generateLoading.value = false
  }
}


function remedialPayload() {
  return {
    student_id: session.studentId,
    subject_id: remedialConfig.subject,
    region_rule: remedialConfig.regionRule,
    question_type_quota: currentRemedialPaperFormat.value.typeCounts,
    paper_count: remedialConfig.paperCount,
    questions_per_paper: remedialConfig.questionsPerPaper,
    min_questions_per_module: remedialConfig.minQuestionsPerModule,
    max_same_chapter_per_paper: remedialConfig.maxSameChapterPerPaper,
    max_same_module_per_paper: remedialConfig.maxSameModulePerPaper,
    min_modules_per_paper: remedialConfig.minModulesPerPaper,
    exclude_practiced: remedialConfig.excludePracticed,
    exclude_generated: remedialConfig.excludeGenerated,
    auto_expand: remedialConfig.autoExpand,
    generation_request_id: remedialGenerationRequestId.value || undefined,
  }
}
function resetRemedialPreview() {
  remedialPreviewController?.abort()
  remedialPreviewController = null
  remedialPreviewLoading.value = false
  remedialData.value = null
  remedialCreatedBooks.value = []
  remedialError.value = ''
  remedialGenerationRequestId.value = ''
}
function errorText(error: any, fallback: string) {
  if (error?.code === 'ECONNABORTED' || /timeout/i.test(String(error?.message || ''))) {
    return `${fallback}：后台计算用时过长，请稍后重试`
  }
  return error?.response?.data?.detail || error?.response?.data?.error || error?.message || fallback
}
function isCanceledRequest(error: any, controller: AbortController) {
  return controller.signal.aborted || error?.code === 'ERR_CANCELED' || error?.name === 'CanceledError'
}
async function previewRemedialTraining() {
  if (remedialPreviewLoading.value) return
  const controller = new AbortController()
  remedialPreviewController = controller
  remedialPreviewLoading.value = true
  remedialError.value = ''
  remedialCreatedBooks.value = []
  try {
    await session.ensureReady()
    const res: any = await request.post('/ai-learning/remedial/preview', remedialPayload(), {
      timeout: 180000,
      signal: controller.signal,
    })
    if (remedialPreviewController !== controller) return
    const payload = res?.data || res
    if (payload?.ok === false) {
      throw new Error(payload?.detail || payload?.error || '补差训练预览失败')
    }
    remedialData.value = payload?.data || payload
    remedialGenerationRequestId.value = createGenerationRequestId()
    const msg = remedialData.value?.message || '补差训练预览已生成'
    message.success(msg)
  } catch (error: any) {
    if (isCanceledRequest(error, controller)) return
    remedialError.value = errorText(error, '补差训练预览失败')
    message.error(remedialError.value)
  } finally {
    if (remedialPreviewController === controller) {
      remedialPreviewController = null
      remedialPreviewLoading.value = false
    }
  }
}
async function generateRemedialTraining() {
  remedialGenerateLoading.value = true
  remedialError.value = ''
  try {
    await session.ensureReady()
    const res: any = await request.post('/ai-learning/remedial/generate', remedialPayload(), { timeout: 180000 })
    const payload = res?.data || res
    if (payload?.ok === false) {
      throw new Error(payload?.detail || payload?.error || '补差训练生成失败')
    }
    remedialData.value = payload?.data || payload
    remedialCreatedBooks.value = Array.isArray(remedialData.value?.created_books) ? remedialData.value.created_books : []
    message.success(`已生成 ${remedialCreatedBooks.value.length} 个补差训练，可在“学习资料 → AI生成”中查看`)
  } catch (error: any) {
    remedialError.value = errorText(error, '补差训练生成失败')
    message.error(remedialError.value)
  } finally {
    remedialGenerateLoading.value = false
  }
}
function advancedPayload() {
  return {
    student_id: session.studentId,
    subject_id: advancedConfig.subject,
    region_rule: advancedConfig.regionRule,
    paper_count: advancedConfig.paperCount,
    questions_per_paper: advancedConfig.questionsPerPaper,
    knowledge_limit: advancedConfig.knowledgeLimit,
    exclude_practiced: advancedConfig.excludePracticed,
    exclude_generated: advancedConfig.excludeGenerated,
    generation_request_id: advancedGenerationRequestId.value || undefined,
  }
}
function resetAdvancedPreview() {
  advancedPreviewController?.abort()
  advancedPreviewController = null
  advancedPreviewLoading.value = false
  advancedData.value = null
  advancedCreatedBooks.value = []
  advancedError.value = ''
  advancedGenerationRequestId.value = ''
}
async function previewAdvancedTraining() {
  if (advancedPreviewLoading.value) return
  const controller = new AbortController()
  advancedPreviewController = controller
  advancedPreviewLoading.value = true
  advancedError.value = ''
  advancedCreatedBooks.value = []
  try {
    await session.ensureReady()
    const res: any = await request.post('/ai-learning/advanced/preview', advancedPayload(), {
      timeout: 180000,
      signal: controller.signal,
    })
    if (advancedPreviewController !== controller) return
    const payload = res?.data || res
    if (payload?.ok === false) throw new Error(payload?.detail || payload?.error || '培优训练预览失败')
    advancedData.value = payload?.data || payload
    advancedGenerationRequestId.value = createGenerationRequestId()
    message.success(advancedData.value?.message || '培优训练预览已生成')
  } catch (error: any) {
    if (isCanceledRequest(error, controller)) return
    advancedError.value = errorText(error, '培优训练预览失败')
    message.error(advancedError.value)
  } finally {
    if (advancedPreviewController === controller) {
      advancedPreviewController = null
      advancedPreviewLoading.value = false
    }
  }
}
async function generateAdvancedTraining() {
  if (!advancedCanGenerate.value) return
  advancedGenerateLoading.value = true
  advancedError.value = ''
  try {
    await session.ensureReady()
    const res: any = await request.post('/ai-learning/advanced/generate', advancedPayload(), { timeout: 180000 })
    const payload = res?.data || res
    if (payload?.ok === false) throw new Error(payload?.detail || payload?.error || '培优训练生成失败')
    advancedData.value = payload?.data || payload
    advancedCreatedBooks.value = Array.isArray(advancedData.value?.created_books) ? advancedData.value.created_books : []
    message.success(`已生成 ${advancedCreatedBooks.value.length} 个培优训练，可在“学习资料 → AI生成”中查看`)
  } catch (error: any) {
    advancedError.value = errorText(error, '培优训练生成失败')
    message.error(advancedError.value)
  } finally {
    advancedGenerateLoading.value = false
  }
}
function paperHeader(paper: any) {
  const region = paper?.region_label ? `${paper.region_label}，` : ''
  return `${paper?.title || `AI补差训练第${paper?.paper_index || '-'}套`}：${region}${paper?.question_count || 0}题，覆盖${paper?.module_count || 0}个模块`
}

function formatNumber(value: any) {
  const n = Number(value || 0)
  if (!Number.isFinite(n)) return '0'
  return Number.isInteger(n) ? String(n) : n.toFixed(1)
}
function percentNumber(value: any) {
  const n = Number(value || 0) * 100
  if (!Number.isFinite(n)) return 0
  return Math.max(0, Math.min(100, Number(n.toFixed(1))))
}
function formatPercent(value: any) {
  return `${percentNumber(value).toFixed(1)}%`
}
function masteryBarStyle(value: any, status: any) {
  const percent = percentNumber(value)
  const color = statusColor(status)
  const fillColor = color === 'green' ? '#22c55e' : ['blue', 'gold', 'orange'].includes(color) ? '#f59e0b' : '#ef4444'
  return {
    background: `linear-gradient(90deg, ${fillColor} ${percent}%, #eef2f7 ${percent}%)`,
  }
}
function compactWeakKnowledge(value: any) {
  if (!Array.isArray(value)) return []
  return value.slice(0, 2)
}
function weakKnowledgeExtraCount(value: any) {
  if (!Array.isArray(value)) return 0
  return Math.max(0, value.length - 2)
}
function formatQuestionNos(value: any) {
  if (!Array.isArray(value) || !value.length) return '-'
  return value.map((item) => `第${item}题`).join('、')
}
function formatPracticeTime(value: any) {
  const text = String(value || '').trim()
  if (!text) return '-'
  return text.replace('T', ' ').slice(0, 16)
}
function sortByMastery(rows: any[]) {
  return [...rows].sort((a, b) => {
    const ar = Number(a?.mastery_score ?? a?.score_rate ?? 0)
    const br = Number(b?.mastery_score ?? b?.score_rate ?? 0)
    if (ar !== br) return ar - br
    const al = Number(a?.lost_score ?? 0)
    const bl = Number(b?.lost_score ?? 0)
    if (al !== bl) return bl - al
    const ac = Number(a?.practice_count ?? a?.question_count ?? a?.knowledge_count ?? 0)
    const bc = Number(b?.practice_count ?? b?.question_count ?? b?.knowledge_count ?? 0)
    return bc - ac
  })
}
function normalizedSectionContexts(record: any): any[] {
  const contexts = Array.isArray(record?.section_contexts) ? record.section_contexts : []
  if (contexts.length) {
    return contexts.map((ctx: any) => ({
      book_id: ctx?.book_id ?? 0,
      chapter_id: ctx?.chapter_id ?? 0,
      section_id: ctx?.section_id ?? 0,
      direct_child_section_id: ctx?.direct_child_section_id ?? ctx?.section_id ?? 0,
      book_name: String(ctx?.book_name || '').trim() || '未关联教材',
      chapter_name: String(ctx?.chapter_name || '').trim() || '未关联章节',
      direct_child_section_name: String(ctx?.direct_child_section_name || '').trim(),
      section_name: String(ctx?.section_name || '').trim() || '未关联小节',
      section_full_path: String(ctx?.section_full_path || ctx?.section_path || '').trim(),
    }))
  }
  const paths = Array.isArray(record?.section_paths) ? record.section_paths : []
  if (paths.length) {
    return paths.map((path: any, index: number) => ({
      book_id: 0,
      chapter_id: 0,
      section_id: index,
      direct_child_section_id: index,
      book_name: String(path || '').trim() || '未关联教材',
      chapter_name: '未拆分章节',
      direct_child_section_name: '',
      section_name: '未拆分小节',
      section_full_path: String(path || '').trim() || '未关联章节小节',
    }))
  }
  return [{
    book_id: 0,
    chapter_id: 0,
    section_id: 0,
    direct_child_section_id: 0,
    book_name: '未关联教材',
    chapter_name: '未关联章节',
    direct_child_section_name: '',
    section_name: '未关联小节',
    section_full_path: '未关联章节小节',
  }]
}
function fullSectionPath(ctx: any): string {
  const preset = String(ctx?.section_full_path || '').trim()
  if (preset) return preset
  const parts = [
    ctx?.book_name,
    ctx?.chapter_name,
    ctx?.direct_child_section_name,
    ctx?.section_name && ctx?.section_name !== ctx?.direct_child_section_name ? ctx.section_name : '',
  ]
    .map((item) => String(item || '').trim())
    .filter(Boolean)
  return parts.length ? parts.join(' / ') : '未关联章节小节'
}
function sectionContextKey(ctx: any): string {
  return [
    ctx?.book_id ?? 0,
    ctx?.chapter_id ?? 0,
    ctx?.direct_child_section_id ?? 0,
    ctx?.section_id ?? 0,
    ctx?.book_name ?? '',
    ctx?.chapter_name ?? '',
    ctx?.direct_child_section_name ?? '',
    ctx?.section_name ?? '',
  ].join('-')
}
function statusColor(status: any) {
  const text = String(status || '')
  if (text.includes('良好')) return 'green'
  if (text.includes('基本')) return 'blue'
  if (text.includes('巩固')) return 'gold'
  if (text === '薄弱') return 'orange'
  return 'red'
}
async function loadStageReport() {
  reportLoading.value = true
  reportError.value = ''
  try {
    await session.ensureReady()
    const studentId = session.studentId || '11400002'
    const res: any = await request.get('/ai-learning/report/stage', {
      params: {
        student_id: studentId,
        subject_id: reportSubject.value,
        // 网页版阶段报告暂不展示 AI 诊断，避免每次刷新都调用大模型；
        // 后端诊断能力保留，后续生成 PDF 报告时传 include_diagnosis=1 即可启用。
        include_diagnosis: 0,
      },
      timeout: 120000,
    })
    const payload = res?.data || res
    if (payload?.ok === false) {
      throw new Error(payload?.detail || payload?.error || '学习报告加载失败')
    }
    stageReport.value = payload?.data || payload
  } catch (error: any) {
    reportError.value = error?.message || '学习报告加载失败'
    message.error(reportError.value)
  } finally {
    reportLoading.value = false
  }
}

function reportSubjectName() {
  return reportSubjectOptions.find((item) => item.value === reportSubject.value)?.label || '学习'
}

async function changeReportSubject() {
  stageReport.value = null
  reportError.value = ''
  writeStudentViewPreferences(session, 'ai-planner-report', {
    subjectId: reportSubject.value,
  })
  await loadStageReport()
}

async function reportDownloadErrorMessage(error: any): Promise<string> {
  const data = error?.response?.data
  if (data instanceof Blob) {
    try {
      const payload = JSON.parse(await data.text())
      return payload?.detail || payload?.error || 'PDF报告生成失败'
    } catch {}
  }
  return data?.detail || error?.message || 'PDF报告生成失败'
}

async function downloadStageReportPdf() {
  reportPdfLoading.value = true
  try {
    await session.ensureReady()
    const studentId = session.studentId || '11400002'
    const blob: any = await request.get('/ai-learning/report/stage/pdf', {
      params: {
        student_id: studentId,
        subject_id: reportSubject.value,
      },
      responseType: 'blob',
      timeout: 180000,
    })

    const pdfBlob = blob instanceof Blob ? blob : new Blob([blob], { type: 'application/pdf' })
    const url = window.URL.createObjectURL(pdfBlob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${reportSubjectName()}AI阶段学情诊断报告_${studentId}.pdf`
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    window.URL.revokeObjectURL(url)
    message.success('PDF报告已生成')
  } catch (error: any) {
    message.error(await reportDownloadErrorMessage(error))
  } finally {
    reportPdfLoading.value = false
  }
}
async function goRemedial() {
  activeMode.value = 'remedial'
  await nextTick()
  if (!remedialHasPreview.value && !remedialPreviewLoading.value) {
    previewRemedialTraining()
  }
}
async function goAdvanced() {
  activeMode.value = 'advanced'
  advancedConfig.subject = reportSubject.value
  advancedConfig.regionRule = 'beijing'
  applyAdvancedRegionRule()
  await nextTick()
  if (!advancedHasPreview.value && !advancedPreviewLoading.value) {
    previewAdvancedTraining()
  }
}
watch(activeMode, (mode) => {
  if (mode === 'report' && !stageReport.value && !reportLoading.value) {
    loadStageReport()
  }
})

onMounted(async () => {
  applyTestRegionRule()
  applyRemedialRegionRule()
  applyAdvancedRegionRule()
  await session.ensureReady()
  const preferences = readStudentViewPreferences(session, 'ai-planner-report', { subjectId: 82 })
  const preferredSubject = Number(preferences.subjectId || 82)
  if (reportSubjectOptions.some((item) => item.value === preferredSubject)) {
    reportSubject.value = preferredSubject
  }
  await loadBooks()
})

onBeforeUnmount(() => {
  testPreviewController?.abort()
  remedialPreviewController?.abort()
  advancedPreviewController?.abort()
})
</script>

<style scoped>
.planner-page {
  min-height: 100%;
}

.planner-shell {
  min-height: calc(100vh - 120px);
  border: 0;
  border-radius: 0;
  background: transparent;
  box-shadow: none;
}

.planner-shell :deep(.ant-card-body) {
  padding: 0;
}

.planner-title, .switch-row, .action-row, .merge-meta, .generated-item { display: flex; align-items: center; gap: 10px; }
.planner-mode-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  width: 100%;
  margin-bottom: 16px;
  padding: 8px 12px;
  border: 1px solid #e5edf8;
  border-radius: 8px;
  background: #fff;
  box-shadow: 0 4px 14px rgba(15, 23, 42, .04);
}

.mode-bar {
  flex: 0 1 auto;
  min-width: 0;
  padding: 4px;
  background: #f6f9fd;
}

.mode-bar :deep(.ant-segmented-item-label) {
  min-width: 108px;
  height: 36px;
  padding: 0 18px;
  font-size: 15px;
  font-weight: 600;
  line-height: 36px;
}

.planner-mode-current {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 0 0 auto;
  padding: 0 4px;
  color: #64748b;
  font-size: 13px;
  white-space: nowrap;
}

.planner-mode-current strong {
  height: 28px;
  padding: 0 12px;
  border: 1px solid #b9d6ff;
  border-radius: 7px;
  background: #eef6ff;
  color: #145fd7;
  font-size: 13px;
  line-height: 26px;
  font-weight: 700;
}

.workspace { display: grid; grid-template-columns: minmax(430px, 0.42fr) minmax(0, 1fr); gap: 18px; align-items: start; }
.config-panel, .preview-panel, .merge-list { display: flex; flex-direction: column; gap: 16px; }

.config-panel :deep(.ant-card),
.preview-panel :deep(.ant-card),
.remedial-left :deep(.ant-card),
.remedial-right :deep(.ant-card),
.coming-soon :deep(.ant-card),
.report-block {
  border: 1px solid #e5edf8;
  border-radius: 8px;
  background: #fff;
  box-shadow: 0 4px 14px rgba(15, 23, 42, .04);
  overflow: hidden;
}

.config-panel :deep(.ant-card-small > .ant-card-head),
.preview-panel :deep(.ant-card-small > .ant-card-head),
.remedial-left :deep(.ant-card-small > .ant-card-head),
.remedial-right :deep(.ant-card-small > .ant-card-head),
.report-block :deep(.ant-card-head) {
  min-height: 48px;
  border-bottom-color: #eef2f7;
  background: #f8fbff;
}

.config-panel :deep(.ant-card-small > .ant-card-head > .ant-card-head-wrapper > .ant-card-head-title),
.preview-panel :deep(.ant-card-small > .ant-card-head > .ant-card-head-wrapper > .ant-card-head-title),
.remedial-left :deep(.ant-card-small > .ant-card-head > .ant-card-head-wrapper > .ant-card-head-title),
.remedial-right :deep(.ant-card-small > .ant-card-head > .ant-card-head-wrapper > .ant-card-head-title),
.report-block :deep(.ant-card-head-title) {
  padding: 13px 0;
  color: #111827;
  font-size: 16px;
  font-weight: 700;
}

.config-panel :deep(.ant-card-small > .ant-card-body),
.preview-panel :deep(.ant-card-small > .ant-card-body),
.remedial-left :deep(.ant-card-small > .ant-card-body),
.remedial-right :deep(.ant-card-small > .ant-card-body) {
  padding: 16px;
}

.form-grid, .book-list { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
.field { display: flex; flex-direction: column; gap: 6px; }
.field-wide { grid-column: 1 / -1; }
.field-label, .section-label { color: #52627a; font-size: 13px; font-weight: 600; }
.field-hint { color: #f59e0b; font-size: 12px; line-height: 1.4; }
.field :deep(.ant-select), .field :deep(.ant-input-number) { width: 100%; }
.field :deep(.ant-select-selector),
.field :deep(.ant-input-number),
.field :deep(.ant-segmented) {
  min-height: 42px;
  border-radius: 7px;
}
.book-range, .merge-preview { margin-top: 16px; }
.book-check { display: flex; align-items: center; gap: 8px; min-height: 46px; padding: 9px 12px; border: 1px solid #e5edf8; border-radius: 7px; background: #fbfdff; }
.book-check small { margin-left: auto; color: #6b7280; }
.book-check.disabled { color: #9ca3af; background: #f9fafb; }
.switch-row { justify-content: space-between; margin-top: 16px; padding: 10px 12px; border: 1px solid #e5edf8; border-radius: 7px; background: #f8fbff; }
.action-row { justify-content: flex-end; margin-top: 16px; padding-top: 14px; border-top: 1px solid #eef2f7; }
.action-row :deep(.ant-btn) { min-width: 96px; height: 38px; border-radius: 7px; font-weight: 600; }
.rule-list { margin: 0; padding-left: 18px; color: #374151; line-height: 1.75; }
.summary-grid { display: grid; grid-template-columns: repeat(5, minmax(90px, 1fr)); gap: 12px; margin-bottom: 14px; }
.summary-item { padding: 14px 16px; border: 1px solid #dce8f7; border-radius: 8px; background: #f8fbff; }
.summary-item strong { display: block; margin-bottom: 4px; color: #111827; font-size: 24px; line-height: 1.1; }
.summary-item span, .generated-item p { color: #6b7280; font-size: 12px; }
.merge-item, .generated-item, .feature-card { padding: 14px; border: 1px solid #e5edf8; border-radius: 8px; background: #fff; }
.merge-item strong { margin-right: 8px; }
.merge-meta { flex-wrap: wrap; margin-top: 8px; color: #6b7280; }
.generated-list, .feature-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.generated-item { justify-content: space-between; }
.generated-item p, .feature-card p { margin: 4px 0 0; line-height: 1.6; }
.preview-panel :deep(.ant-table-wrapper) {
  border: 1px solid #eef2f7;
  border-radius: 8px;
  overflow: hidden;
}
.preview-panel :deep(.ant-table-thead > tr > th) {
  background: #f8fafc;
  color: #334155;
  font-weight: 700;
}
.preview-panel :deep(.ant-table-tbody > tr > td) {
  padding-top: 12px;
  padding-bottom: 12px;
}
.preview-panel :deep(.ant-empty) {
  min-height: 152px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
}
.coming-soon { max-width: 980px; }
.feature-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); margin-bottom: 16px; }
.feature-card h3 { margin: 0 0 8px; font-size: 15px; }
.report-workspace {
  width: 100%;
}
.report-actions { display: flex; align-items: center; justify-content: space-between; gap: 16px; margin-bottom: 16px; padding: 16px 18px; border: 1px solid #e5edf8; border-radius: 8px; background: #fff; box-shadow: 0 4px 14px rgba(15, 23, 42, .04); }
.report-actions h2 { margin: 0; font-size: 18px; }
.report-actions p { margin: 4px 0 0; color: #6b7280; }
.report-action-controls { display: flex; align-items: center; gap: 10px; flex: 0 0 auto; }
.report-subject-select { width: 126px; }
.report-block { margin-bottom: 16px; }
.overview-grid { display: grid; grid-template-columns: repeat(4, minmax(120px, 1fr)); gap: 12px; }
.overview-item { padding: 14px 16px; border: 1px solid #dce8f7; border-radius: 8px; background: #f8fbff; }
.overview-item span { display: block; margin-bottom: 8px; color: #6b7280; font-size: 13px; }
.overview-item strong { color: #111827; font-size: 24px; line-height: 1.1; }
.diagnosis-text { margin: 0; color: #374151; line-height: 1.9; white-space: pre-wrap; }
.report-hint { margin: 0 0 12px; color: #64748b; font-size: 13px; }

.rate-cell { display: flex; align-items: center; gap: 6px; min-width: 0; }
.rate-cell :deep(.ant-progress) { flex: 1 1 auto; min-width: 42px; margin-bottom: 0; }
.rate-cell span { flex: 0 0 auto; font-size: 12px; color: #111827; }
.knowledge-table { width: 100%; }
.knowledge-table :deep(.ant-table) { table-layout: fixed; }
.knowledge-table :deep(.ant-table-cell) { white-space: normal; word-break: break-word; line-height: 1.55; padding: 10px 10px; }
.knowledge-table :deep(.ant-table-thead > tr > th) { white-space: nowrap; padding: 10px 10px; }
.section-overview-table :deep(.ant-table-cell) { vertical-align: top; }
.detail-knowledge-table :deep(.ant-table-cell) { vertical-align: top; }
.section-context-list { display: flex; flex-direction: column; gap: 6px; }
.section-context-item { line-height: 1.6; }
.section-context-full { padding: 2px 0; }
.section-full-path { color: #111827; font-weight: 600; line-height: 1.55; word-break: break-all; }
.section-level-tags { display: flex; flex-wrap: wrap; gap: 4px 12px; margin-top: 2px; font-size: 12px; color: #6b7280; }
.section-context-item span { color: #374151; }
.section-context-item b { color: #111827; }
.suggestion-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
  align-items: stretch;
}

.suggestion-card {
  position: relative;
  display: flex;
  flex-direction: column;
  min-height: 300px;
  padding: 0;
  border: 1px solid #e5edf8;
  border-radius: 8px;
  background: #fff;
  overflow: hidden;
}

.suggestion-card::before {
  content: "";
  position: absolute;
  inset: 0 auto 0 0;
  width: 4px;
}

.suggestion-card-main {
  display: flex;
  flex: 1 1 auto;
  min-width: 0;
  flex-direction: column;
  padding: 18px 20px 14px 22px;
}

.suggestion-card-action {
  display: flex;
  justify-content: flex-end;
  padding: 14px 20px 18px;
  border-top: 1px solid #eef2f7;
  background: #fbfdff;
}

.suggestion-card-action :deep(.ant-btn) {
  min-width: 148px;
  height: 40px;
  border-radius: 7px;
  font-weight: 700;
}

.suggestion-card-remedial::before { background: #ff4d4f; }
.suggestion-card-advanced::before { background: #52c41a; }

.suggestion-card-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
  margin-bottom: 12px;
}

.suggestion-card-head h3 {
  margin: 0 0 6px;
  color: #111827;
  font-size: 18px;
  line-height: 26px;
  font-weight: 800;
}

.suggestion-card-head p {
  margin: 0;
  color: #64748b;
  font-size: 13px;
}

.suggestion-card-head :deep(.ant-tag) {
  margin-inline-end: 0;
  padding: 2px 10px;
  border-radius: 999px;
  font-weight: 700;
}

.suggestion-card-desc {
  min-height: 52px;
  margin-bottom: 14px;
  color: #334155;
  line-height: 1.7;
}

.suggestion-targets {
  display: flex;
  align-content: flex-start;
  flex-wrap: wrap;
  gap: 8px;
  min-height: 88px;
  padding: 12px;
  border: 1px solid #eef2f7;
  border-radius: 8px;
  background: #f8fafc;
}

.suggestion-targets :deep(.ant-tag) {
  margin-inline-end: 0;
  max-width: 100%;
  border-radius: 6px;
  line-height: 1.6;
  padding: 2px 8px;
  white-space: normal;
}

.remedial-workspace { max-width: 1420px; }
.remedial-layout { display: grid; grid-template-columns: minmax(430px, 0.42fr) minmax(0, 1fr); gap: 18px; align-items: start; }
.remedial-left, .remedial-right { display: flex; flex-direction: column; gap: 16px; }
.remedial-form-grid { grid-template-columns: 1fr 1fr; }
.switch-list { margin-top: 12px; display: flex; flex-direction: column; gap: 10px; }
.remedial-switch-row { margin-top: 0; padding: 10px 12px; border: 1px solid #e5edf8; border-radius: 7px; background: #f8fbff; }
.remedial-action-row { gap: 10px; justify-content: flex-end; }
.remedial-summary-grid { grid-template-columns: repeat(5, minmax(95px, 1fr)); }
.remedial-extra-summary { display: flex; flex-wrap: wrap; gap: 8px; margin: 0 0 12px; }
.remedial-extra-summary :deep(.ant-tag) { margin-inline-end: 0; }
.remedial-table { margin-top: 8px; }
.remedial-table :deep(.ant-table) { width: 100%; table-layout: fixed; }
.remedial-table :deep(.ant-table-cell) { vertical-align: middle; white-space: normal; word-break: break-word; padding: 10px 8px; }
.remedial-table :deep(.ant-table-thead > tr > th) { white-space: nowrap; padding: 10px 8px; background: #f8fafc; color: #334155; font-weight: 700; }
.remedial-table :deep(.ant-table-container) { overflow: hidden; border: 1px solid #eef2f7; border-radius: 8px; }
.module-name-cell { display: flex; flex-direction: column; gap: 3px; }
.module-name-cell strong { color: #111827; }
.module-name-cell span { color: #64748b; font-size: 12px; line-height: 1.5; }
.weight-cell { display: flex; flex-direction: column; gap: 1px; color: #475569; font-size: 12px; line-height: 1.35; }
.mastery-bar {
  position: relative;
  width: 78px;
  height: 22px;
  border-radius: 5px;
  overflow: hidden;
  border: 1px solid #dbeafe;
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.45);
}
.mastery-bar span {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #111827;
  font-size: 12px;
  font-weight: 600;
  line-height: 22px;
  text-shadow: 0 1px 0 rgba(255, 255, 255, 0.55);
}
.weak-kp-cell { display: flex; flex-wrap: wrap; gap: 4px; align-items: center; max-width: 100%; overflow: hidden; }
.weak-kp-cell :deep(.ant-tag) {
  max-width: 62px;
  margin-inline-end: 0;
  padding: 0 5px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12px;
}
.weak-kp-more { color: #ef4444; font-size: 12px; font-weight: 600; }
.paper-meta-row { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; }
.paper-meta-row :deep(.ant-tag), .paper-distribution :deep(.ant-tag) { margin-inline-end: 0; }
.paper-distribution { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 14px; }
.paper-distribution h4 { margin: 0 0 8px; color: #111827; font-size: 14px; }
.paper-distribution > div { padding: 10px; border: 1px solid #e5e7eb; border-radius: 8px; background: #fafafa; }
.selected-question-list { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.selected-question-item { display: grid; grid-template-columns: 28px minmax(0, 1fr); gap: 8px; align-items: start; padding: 8px; border: 1px solid #e5e7eb; border-radius: 8px; background: #fff; }
.question-order { width: 24px; height: 24px; display: inline-flex; align-items: center; justify-content: center; border-radius: 999px; background: #eff6ff; color: #2563eb; font-weight: 700; font-size: 12px; }
.selected-question-item strong { display: block; color: #111827; font-size: 13px; line-height: 1.5; }
.selected-question-item p { margin: 2px 0 0; color: #64748b; font-size: 12px; line-height: 1.5; word-break: break-all; }
.remedial-created-list { grid-template-columns: 1fr; }
@media (max-width: 1180px) { .workspace, .remedial-layout { grid-template-columns: 1fr; } }
@media (max-width: 760px) {
  .planner-mode-strip {
    align-items: stretch;
    flex-direction: column;
    gap: 10px;
  }

  .mode-bar,
  .mode-bar :deep(.ant-segmented-group) {
    width: 100%;
  }

  .mode-bar :deep(.ant-segmented-group) {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .mode-bar :deep(.ant-segmented-item-label) {
    min-width: 0;
    padding: 0 8px;
  }

  .planner-mode-current {
    justify-content: flex-end;
  }

  .form-grid, .book-list, .summary-grid, .generated-list, .feature-grid, .overview-grid, .suggestion-grid, .remedial-form-grid, .paper-distribution, .selected-question-list { grid-template-columns: 1fr; }
  .suggestion-card { grid-template-columns: 1fr; }
  .suggestion-card-action { justify-content: center; align-self: auto; padding-top: 14px; }
  .report-actions { align-items: flex-start; flex-direction: column; }
  .report-action-controls { width: 100%; flex-wrap: wrap; }
  .report-subject-select { flex: 1 1 120px; }
  .report-action-controls :deep(.ant-btn) { flex: 1 1 190px; }
}
</style>
