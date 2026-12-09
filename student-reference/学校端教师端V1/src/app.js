const API_KEY = "local_demo_teacher_api_base";
import { createQuestionBlockRenderer } from "./question-block-renderer.js";
import "mathjax-full/es5/tex-chtml.js";

const TOKEN_KEY = "local_demo_teacher_token";
const REFRESH_KEY = "local_demo_teacher_refresh_token";
const USER_KEY = "local_demo_teacher_user";
const LAST_LOGIN_ACCOUNT_KEY = "local_demo_teacher_last_login_account";
const VIEW_PREFERENCES_KEY_PREFIX = "local_demo_teacher_view_preferences_v1:";
const NATURAL_TITLE_COLLATOR = new Intl.Collator("zh-CN", { numeric: true, sensitivity: "base" });

const DEFAULT_API_BASE = "/api";

// Keep the portrait knowledge graph aligned with the student app. This scope is
// intentionally independent from the teacher workspace subject selector.
const STUDENT_KNOWLEDGE_SUBJECTS = [
  { id: "81", name: "语文" },
  { id: "82", name: "数学" },
  { id: "83", name: "英语" },
  { id: "84", name: "物理" },
  { id: "85", name: "化学" },
  { id: "86", name: "生物" },
];

const MODULES = [
  { id: 'feedback', label: '上传批改', subtitle: '先进入学生档案，上传作答照片并查看批改反馈 PDF' },
  {
    id: "knowledge",
    label: "知识图谱",
    subtitle: "按知识结构定位全班薄弱模块与学生名单",
  },
  {
    id: "student",
    label: "学生画像",
    subtitle: "单个学生的成绩、知识、错题和练习情况",
  },
  {
    id: "homework",
    label: "学业规划",
    subtitle: "为全班或指定学生生成每日、每周个性化学习计划",
  },
  {
    id: "questionbank",
    label: "自建题库",
    subtitle: "学校题库资料上传、管理与分发",
  },
  {
    id: "manage",
    label: "班级管理",
    subtitle: "班级信息、学生名册、账号绑定与数据接入状态",
  },
];

function teacherPreferenceOwner(teacher) {
  return String(
    teacher?.id
    || teacher?.teacher_id
    || teacher?.account_key
    || teacher?.username
    || "anonymous",
  );
}

function readTeacherViewPreferences(teacher) {
  return readJson(`${VIEW_PREFERENCES_KEY_PREFIX}${teacherPreferenceOwner(teacher)}`) || {};
}

const initialTeacher = readJson(USER_KEY);
const initialRoute = normalizeRoute(location.hash.replace("#", "") || "knowledge");
let teacherViewPreferences = readTeacherViewPreferences(initialTeacher);
const initialSubjectByRoute = teacherViewPreferences.subjectByRoute || {};
const initialBookByRoute = teacherViewPreferences.bookByRoute || {};
const hasInitialRouteSubject = Object.prototype.hasOwnProperty.call(initialSubjectByRoute, initialRoute);
const initialPlanningDate = new Date().toLocaleDateString("en-CA");
const initialPlanningRange = planningSuggestedRange("weekdays", initialPlanningDate);

const state = {
  apiBase: localStorage.getItem(API_KEY) || DEFAULT_API_BASE,
  token: localStorage.getItem(TOKEN_KEY) || "",
  refreshToken: localStorage.getItem(REFRESH_KEY) || "",
  teacher: initialTeacher,
  authMode: "login",
  route: initialRoute,
  feedback: { url: '', name: '', loading: false, error: '' },
  knowledgeTrainingOpen: false,
  loading: false,
  error: "",
  activeClassId: String(teacherViewPreferences.activeClassId || ""),
  activeStudentId: String(teacherViewPreferences.activeStudentId || ""),
  activeSubjectId: hasInitialRouteSubject ? String(initialSubjectByRoute[initialRoute] ?? "") : "",
  activeBookId: String(initialBookByRoute[initialRoute] || ""),
  activeKpUid: "",
  collapsedKpIds: new Set(),
  studentKnowledge: {
    subjectId: String(teacherViewPreferences.studentKnowledge?.subjectId || "82"),
    bookId: String(teacherViewPreferences.studentKnowledge?.bookId || ""),
    kpUid: "",
    collapsedKpIds: new Set(),
    books: [],
    treeRoot: null,
    treeNodes: [],
    practiceRecords: [],
    bookPracticeCorrect: 0,
    bookPracticeTotal: 0,
    specialTrainingOpen: false,
    specialTrainingLoading: false,
    specialTrainingCount: 10,
    specialTrainingExcludeDone: true,
    notice: "",
  },
  expandedPracticeQid: "",
  practiceRecordFilter: "all",
  examKeyword: "",
  activeExamId: "",
  studentTag: "全部",
  manageLayer: "全部",
  manageStatus: "全部",
  activeClassBindKey: null,
  activeClassBindKeys: [],
  copiedClassKey: "",
  setup: {
    provinceCode: "",
    cityCode: "",
    countyCode: "",
    schoolName: "",
    schoolBindKey: "",
    latestSchoolBindKey: "",
    className: "",
    studentName: "",
    teacherClassKey: "",
    latestTeacherClassKey: "",
    latestTeacherClassId: "",
    schoolCandidates: [],
    schoolCandidateName: "",
    isSchoolModalOpen: false,
  },
  questionBank: {
    scopes: ["school"],
    sourceCategory: String(teacherViewPreferences.questionBank?.sourceCategory || "all"),
    nodeKind: String(teacherViewPreferences.questionBank?.nodeKind || "all"),
    keyword: String(teacherViewPreferences.questionBank?.keyword || ""),
    selectedNodeUid: "",
    parentNodeUid: "",
    nodePath: [],
    currentNode: null,
    targetScope: "school",
    targetParentNodeUid: "",
    newFolderTitle: "",
    uploadTitle: "",
    uploadKind: "album",
    standardFolderPath: "",
    uploadFiles: [],
    uploadSelectionLabel: "尚未选择文件夹",
    copyKey: "node_uid",
    copyValue: "",
    distributionClassIds: new Set(),
    distributionStudentIds: new Set(),
    distributionTargetType: "class",
    modal: "",
    previewNodeUid: "",
    previewData: null,
    previewLoading: false,
    previewAnswersExpanded: false,
    pendingPreviewNodeUid: "",
    expandedNodeUids: new Set(),
    loadingNodeUids: new Set(),
  },
  wizardStep: 1,
  wizard: {
    type: "补差巩固",
    scope: "全班",
    questionMode: "混合题型",
    paperSize: "标准卷 19 题",
    difficulty: "基础 50% / 中档 35% / 综合 15%",
    source: "班级薄弱 + 高频错题",
    limit: 19,
    reviewOlderThanDays: 30,
    reviewKnowledgeLimit: 8,
    kpUids: [],
    kpBookIds: {},
    previewStudentId: "",
  },
  publish: {
    taskId: "",
    busy: false,
    action: "",
    downloadingTaskId: "",
    message: "",
  },
  studyPlanning: {
    page: "create",
    datePreset: "weekdays",
    startDate: initialPlanningRange.startDate,
    endDate: initialPlanningRange.endDate,
    goal: "综合规划",
    comprehensiveTrack: "remedial",
    dailyMinutes: 30,
    customDurationOpen: false,
    selectedSubjectIds: new Set(),
    studentSelectionMode: "all",
    selectedLayers: new Set(["A", "B", "C"]),
    studentsOpen: false,
    selectedStudentIds: new Set(),
    resources: [],
    resourceProgressMatrices: [],
    resourcesLoading: false,
    resourcesRequestKey: "",
    expandedResourceUids: new Set(),
    resourceFilesByNodeUid: {},
    resourceFilesLoading: new Set(),
    resourceSelectionModeBySubject: {},
    selectedResourceUidsBySubject: {},
    plans: [],
    expandedPlanIds: new Set(),
    planDetailsById: {},
    planDetailsLoading: new Set(),
    detailsInitializedClassId: "",
    busy: false,
    message: "",
  },
  draftNote: "",
  data: {
    grades: [],
    classes: [],
    students: [],
    subjects: [],
    exams: [],
    rankings: [],
    scores: [],
    papers: [],
    books: [],
    knowledgeRoots: [],
    classKnowledge: [],
    classMastery: [],
    classMasterySummary: null,
    studentMasteryTree: [],
    nodePracticeRecords: [],
    studentProfileSummary: null,
    questionCache: {},
    practiceBooks: [],
    recommendations: [],
    recommendationMeta: null,
    aiTasks: [],
    teacherExams: [],
    examAnalysis: null,
    questionBankSummary: null,
    questionBankNodes: [],
    questionBankChildren: [],
    questionBankChildrenByNodeUid: {},
    questionBankTypes: null,
    regions: { provinces: [], cities: [], counties: [] },
  },
};

const sharedQuestionBlockRenderer = createQuestionBlockRenderer({
  getApiBase: () => state.apiBase || DEFAULT_API_BASE || "/api",
  getToken: () => state.token || "",
});

const app = document.querySelector("#app");

window.addEventListener("hashchange", async () => {
  const previousRoute = state.route;
  const previousSubjectId = state.activeSubjectId;
  const previousBookId = state.activeBookId;
  rememberTeacherViewPreferences(previousRoute);
  state.route = normalizeRoute(location.hash.replace("#", ""));
  restoreTeacherRoutePreferences(state.route);
  rememberTeacherViewPreferences(state.route);
  render();
  if (!state.token) return;
  if (state.route === "questionbank") {
    await loadQuestionBank(true);
    if (state.questionBank.pendingPreviewNodeUid) {
      const nodeUid = state.questionBank.pendingPreviewNodeUid;
      state.questionBank.pendingPreviewNodeUid = "";
      await openQuestionBankPreview(nodeUid);
    }
  } else if (state.route === "homework") {
    syncStudyPlanningStudents();
    await Promise.all([loadClassStudyPlans(true), loadPlanningResources(false)]);
  } else if (
    previousSubjectId !== state.activeSubjectId
    || previousBookId !== state.activeBookId
  ) {
    await refreshRestoredTeacherScope();
  }
});

function readJson(key) {
  try {
    return JSON.parse(localStorage.getItem(key) || "null");
  } catch {
    return null;
  }
}

function rememberTeacherViewPreferences(route = state.route) {
  if (!state.teacher) return;
  const subjectByRoute = { ...(teacherViewPreferences.subjectByRoute || {}) };
  const bookByRoute = { ...(teacherViewPreferences.bookByRoute || {}) };
  subjectByRoute[route] = String(state.activeSubjectId ?? "");
  bookByRoute[route] = String(state.activeBookId ?? "");
  teacherViewPreferences = {
    ...teacherViewPreferences,
    activeClassId: String(state.activeClassId || ""),
    activeStudentId: String(state.activeStudentId || ""),
    subjectByRoute,
    bookByRoute,
    studentKnowledge: {
      subjectId: String(state.studentKnowledge.subjectId || ""),
      bookId: String(state.studentKnowledge.bookId || ""),
    },
    questionBank: {
      sourceCategory: String(state.questionBank.sourceCategory || "all"),
      nodeKind: String(state.questionBank.nodeKind || "all"),
      keyword: String(state.questionBank.keyword || ""),
    },
  };
  try {
    localStorage.setItem(
      `${VIEW_PREFERENCES_KEY_PREFIX}${teacherPreferenceOwner(state.teacher)}`,
      JSON.stringify(teacherViewPreferences),
    );
  } catch {}
}

function restoreTeacherRoutePreferences(route = state.route) {
  const subjectByRoute = teacherViewPreferences.subjectByRoute || {};
  const bookByRoute = teacherViewPreferences.bookByRoute || {};
  const hasSavedSubject = Object.prototype.hasOwnProperty.call(subjectByRoute, route);
  state.activeSubjectId = hasSavedSubject
    ? String(subjectByRoute[route] ?? "")
    : route === "questionbank"
      ? ""
      : String(state.teacher?.subject_id || state.data.subjects[0]?.id || "");
  if (
    state.activeSubjectId
    && state.data.subjects.length
    && !state.data.subjects.some((subject) => String(subject.id) === state.activeSubjectId)
  ) {
    state.activeSubjectId = route === "questionbank"
      ? ""
      : String(state.teacher?.subject_id || state.data.subjects[0]?.id || "");
  }
  state.activeBookId = String(bookByRoute[route] || "");
}

function syncStudyPlanningStudents(forceAll = false) {
  const rosterIds = classStudents().map((student) => String(getStudentId(student))).filter(Boolean);
  const current = state.studyPlanning.selectedStudentIds || new Set();
  const valid = new Set([...current].filter((id) => rosterIds.includes(String(id))));
  if (forceAll || (!valid.size && rosterIds.length)) {
    state.studyPlanning.selectedStudentIds = new Set(rosterIds);
  } else {
    state.studyPlanning.selectedStudentIds = valid;
  }
}

function syncStudyPlanningSubjects() {
  const available = new Set(state.data.subjects.map((subject) => String(subject.id || subject.subject_id)).filter(Boolean));
  const valid = new Set([...(state.studyPlanning.selectedSubjectIds || new Set())].filter((id) => available.has(String(id))));
  if (!valid.size) {
    const fallback = String(state.activeSubjectId || state.teacher?.subject_id || state.data.subjects[0]?.id || "");
    if (fallback && available.has(fallback)) valid.add(fallback);
  }
  state.studyPlanning.selectedSubjectIds = valid;
}

function planningDateValue(value) {
  const date = new Date(`${String(value || initialPlanningDate).slice(0, 10)}T12:00:00`);
  return Number.isNaN(date.getTime()) ? new Date(`${initialPlanningDate}T12:00:00`) : date;
}

function planningDateText(date) {
  return date.toLocaleDateString("en-CA");
}

function planningSuggestedRange(preset, anchorValue) {
  const anchor = planningDateValue(anchorValue);
  const day = anchor.getDay();
  const addDays = (value, count) => {
    const result = new Date(value);
    result.setDate(result.getDate() + count);
    return result;
  };
  if (preset === "day") {
    const value = planningDateText(anchor);
    return { startDate: value, endDate: value };
  }
  if (preset === "week") {
    return {
      startDate: planningDateText(anchor),
      endDate: planningDateText(addDays(anchor, 6)),
    };
  }
  if (preset === "weekend") {
    const mondayOffset = day === 0 ? -6 : 1 - day;
    const start = addDays(anchor, mondayOffset + 5);
    return { startDate: planningDateText(start), endDate: planningDateText(addDays(start, 1)) };
  }
  const mondayOffset = day === 0 ? -6 : 1 - day;
  const start = addDays(anchor, mondayOffset);
  return { startDate: planningDateText(start), endDate: planningDateText(addDays(start, 4)) };
}

function planningRangeDays() {
  const start = planningDateValue(state.studyPlanning.startDate);
  const end = planningDateValue(state.studyPlanning.endDate);
  return Math.max(1, Math.round((end.getTime() - start.getTime()) / 86400000) + 1);
}

function planningTaskStatusMeta(status) {
  return ({
    completed: { label: "已完成", className: "is-completed" },
    in_progress: { label: "进行中", className: "is-in-progress" },
    pending: { label: "待完成", className: "is-pending" },
  })[String(status || "")] || { label: "待完成", className: "is-pending" };
}

function planningTaskStrategyLabel(task) {
  return ({
    remedial: "补差巩固",
    advanced: "培优拓展",
    targeted: "专项训练",
    retention: "星火回望",
  })[String(task?.source_strategy || task?.task_type || "")] || task?.title || "学习任务";
}

function planningDurationText(minutes) {
  const total = Math.max(0, Number(minutes || 0));
  if (!total) return "0 分钟";
  if (total < 60) return `${total} 分钟`;
  const hours = Math.floor(total / 60);
  const rest = total % 60;
  return `${hours} 小时${rest ? ` ${rest} 分钟` : ""}`;
}

function planningDateHeading(value) {
  const text = String(value || "").slice(0, 10);
  const parsed = new Date(`${text}T00:00:00`);
  const weekday = Number.isNaN(parsed.getTime()) ? "" : `周${"日一二三四五六"[parsed.getDay()]}`;
  return { date: text.slice(5), weekday };
}

function planningStudentLayer(student) {
  const text = String(resolvedStudentLayer(student) || "").trim().toUpperCase();
  return ["A", "B", "C"].find((layer) => text.startsWith(layer)) || "未分层";
}

function applyPlanningStudentMode() {
  const planning = state.studyPlanning;
  const students = classStudents();
  if (planning.studentSelectionMode === "all") {
    planning.selectedStudentIds = new Set(students.map((student) => String(getStudentId(student))).filter(Boolean));
    return;
  }
  if (planning.studentSelectionMode === "layer") {
    const layers = planning.selectedLayers || new Set();
    planning.selectedStudentIds = new Set(students
      .filter((student) => layers.has(planningStudentLayer(student)))
      .map((student) => String(getStudentId(student)))
      .filter(Boolean));
  }
}

function planningResourceScope() {
  return state.studyPlanning.studentSelectionMode === "custom" ? "personal" : "class";
}

function planningSubjectResources(subjectId) {
  return safeArray(state.studyPlanning.resources).filter((item) => String(item.subject_id) === String(subjectId));
}

function planningResourceSelectionMode(subjectId) {
  return state.studyPlanning.resourceSelectionModeBySubject?.[String(subjectId)] === "manual" ? "manual" : "auto";
}

function planningSelectedResourceUids(subjectId) {
  const id = String(subjectId);
  const rows = planningSubjectResources(id);
  if (planningResourceSelectionMode(id) === "auto") {
    const recommended = rows.filter((item) => item.recommended);
    return new Set((recommended.length ? recommended : rows).map((item) => String(item.node_uid)));
  }
  return new Set(safeArray(state.studyPlanning.selectedResourceUidsBySubject?.[id]).map(String));
}

function planningResourceExpandKey(subjectId, nodeUid) {
  return `${String(subjectId)}:${String(nodeUid)}`;
}

function planningResourceFiles(resource, subjectId) {
  const key = planningResourceExpandKey(subjectId, resource?.node_uid);
  if (Object.prototype.hasOwnProperty.call(state.studyPlanning.resourceFilesByNodeUid || {}, key)) {
    return [...safeArray(state.studyPlanning.resourceFilesByNodeUid[key])]
      .sort((left, right) => NATURAL_TITLE_COLLATOR.compare(String(left?.title || ""), String(right?.title || "")));
  }
  return [...safeArray(resource?.files)]
    .sort((left, right) => NATURAL_TITLE_COLLATOR.compare(String(left?.title || ""), String(right?.title || "")));
}

async function loadPlanningResourceFiles(nodeUid, subjectId) {
  const uid = String(nodeUid || "").trim();
  const key = planningResourceExpandKey(subjectId, uid);
  if (!uid || state.studyPlanning.resourceFilesLoading?.has(key)) return;
  if (Object.prototype.hasOwnProperty.call(state.studyPlanning.resourceFilesByNodeUid || {}, key)) return;
  const loading = new Set(state.studyPlanning.resourceFilesLoading || []);
  loading.add(key);
  state.studyPlanning.resourceFilesLoading = loading;
  render();
  try {
    const visited = new Set();
    const files = [];
    const walk = async (parentUid) => {
      if (!parentUid || visited.has(parentUid)) return;
      visited.add(parentUid);
      const params = new URLSearchParams({ bank_scopes: "school", subject_id: String(subjectId || "") });
      if (state.teacher?.school_id) params.set("school_id", String(state.teacher.school_id));
      const payload = await request(`/school/question-bank/nodes/${encodeURIComponent(parentUid)}/children?${params.toString()}`).then(unwrap);
      for (const child of safeArray(payload?.items || payload)) {
        if (child.node_kind === "file") files.push({
          node_uid: String(child.node_uid || ""),
          title: child.title || "未命名文件",
          paper_id: String(child.resource_id || ""),
        });
        else if (child.node_kind === "folder") await walk(String(child.node_uid || ""));
      }
    };
    await walk(uid);
    const uniqueFiles = [...new Map(files.filter((file) => file.node_uid).map((file) => [file.node_uid, file])).values()]
      .sort((left, right) => NATURAL_TITLE_COLLATOR.compare(String(left.title || ""), String(right.title || "")));
    state.studyPlanning.resourceFilesByNodeUid = {
      ...(state.studyPlanning.resourceFilesByNodeUid || {}),
      [key]: uniqueFiles,
    };
  } catch (err) {
    state.studyPlanning.message = err.message || String(err);
    state.studyPlanning.resourceFilesByNodeUid = {
      ...(state.studyPlanning.resourceFilesByNodeUid || {}),
      [key]: [],
    };
  } finally {
    const nextLoading = new Set(state.studyPlanning.resourceFilesLoading || []);
    nextLoading.delete(key);
    state.studyPlanning.resourceFilesLoading = nextLoading;
    render();
  }
}

async function loadPlanningResources(showLoading = false) {
  const planning = state.studyPlanning;
  const studentIds = [...(planning.selectedStudentIds || new Set())].map(String).filter(Boolean).sort();
  if (!state.activeClassId || !studentIds.length) {
    planning.resources = [];
    planning.resourceProgressMatrices = [];
    planning.resourcesRequestKey = "";
    return;
  }
  const resourceScope = planningResourceScope();
  const requestKey = `${state.activeClassId}:${resourceScope}:${studentIds.join(",")}`;
  planning.resourcesRequestKey = requestKey;
  planning.resourcesLoading = true;
  if (showLoading) render();
  try {
    const query = new URLSearchParams({
      class_id: state.activeClassId,
      resource_scope: resourceScope,
      student_ids: studentIds.join(","),
    });
    const payload = await request(`/school/question-bank/planning-resources?${query.toString()}`).then(unwrap);
    if (planning.resourcesRequestKey !== requestKey) return;
    planning.resources = safeArray(payload?.items);
    planning.resourceProgressMatrices = safeArray(payload?.progress_matrices);
    const initialFiles = {};
    planning.resources.forEach((item) => {
      if (Array.isArray(item.files)) {
        initialFiles[planningResourceExpandKey(item.subject_id, item.node_uid)] = item.files;
      }
    });
    planning.resourceFilesByNodeUid = {
      ...(planning.resourceFilesByNodeUid || {}),
      ...initialFiles,
    };
    const validBySubject = {};
    planning.resources.forEach((item) => {
      const subjectId = String(item.subject_id);
      const valid = (validBySubject[subjectId] ||= new Set());
      valid.add(String(item.node_uid));
      planningResourceFiles(item, subjectId).forEach((file) => valid.add(String(file.node_uid)));
    });
    Object.entries(planning.selectedResourceUidsBySubject || {}).forEach(([subjectId, values]) => {
      planning.selectedResourceUidsBySubject[subjectId] = safeArray(values).filter((uid) => validBySubject[subjectId]?.has(String(uid)));
    });
  } catch (err) {
    if (planning.resourcesRequestKey === requestKey) {
      planning.resources = [];
      planning.resourceProgressMatrices = [];
      planning.message = err.message || String(err);
    }
  } finally {
    if (planning.resourcesRequestKey === requestKey) {
      planning.resourcesLoading = false;
      render();
    }
  }
}

function openPlanningResourceInQuestionBank(nodeUid, subjectId) {
  const uid = String(nodeUid || "").trim();
  if (!uid) return;
  state.questionBank.pendingPreviewNodeUid = uid;
  state.questionBank.parentNodeUid = "";
  state.questionBank.nodePath = [];
  state.questionBank.keyword = "";
  teacherViewPreferences.subjectByRoute = {
    ...(teacherViewPreferences.subjectByRoute || {}),
    questionbank: String(subjectId || ""),
  };
  location.hash = "questionbank";
}

async function loadClassStudyPlans(showLoading = false) {
  if (!state.activeClassId) {
    state.studyPlanning.plans = [];
    state.studyPlanning.expandedPlanIds = new Set();
    state.studyPlanning.planDetailsById = {};
    state.studyPlanning.detailsInitializedClassId = "";
    return;
  }
  if (showLoading) {
    state.studyPlanning.busy = true;
    render();
  }
  try {
    const query = new URLSearchParams({ class_id: state.activeClassId });
    const payload = await request(`/ai-learning/teacher/plans?${query.toString()}`);
    const plans = safeArray(unwrap(payload)?.plans);
    state.studyPlanning.plans = plans;
    const validIds = new Set(plans.map((plan) => String(plan.id)));
    state.studyPlanning.expandedPlanIds = new Set(
      [...(state.studyPlanning.expandedPlanIds || new Set())].filter((id) => validIds.has(String(id))),
    );
    state.studyPlanning.planDetailsById = Object.fromEntries(
      Object.entries(state.studyPlanning.planDetailsById || {}).filter(([id]) => validIds.has(String(id))),
    );
    if (state.studyPlanning.detailsInitializedClassId !== String(state.activeClassId)) {
      state.studyPlanning.detailsInitializedClassId = String(state.activeClassId);
      state.studyPlanning.expandedPlanIds = new Set(plans[0] ? [String(plans[0].id)] : []);
    }
  } catch (err) {
    state.studyPlanning.message = err.message || String(err);
  } finally {
    state.studyPlanning.busy = false;
    render();
  }
  const expandedWithoutDetail = [...(state.studyPlanning.expandedPlanIds || new Set())]
    .filter((id) => !state.studyPlanning.planDetailsById?.[String(id)]);
  await Promise.all(expandedWithoutDetail.map((id) => loadClassStudyPlanDetail(id)));
}

async function loadClassStudyPlanDetail(planId) {
  const id = String(planId || "");
  if (!id || state.studyPlanning.planDetailsById?.[id] || state.studyPlanning.planDetailsLoading?.has(id)) return;
  const loading = new Set(state.studyPlanning.planDetailsLoading || []);
  loading.add(id);
  state.studyPlanning.planDetailsLoading = loading;
  render();
  try {
    const detail = unwrap(await request(`/ai-learning/teacher/plans/${encodeURIComponent(id)}`));
    state.studyPlanning.planDetailsById = {
      ...(state.studyPlanning.planDetailsById || {}),
      [id]: detail,
    };
  } catch (err) {
    state.studyPlanning.message = err.message || String(err);
  } finally {
    const nextLoading = new Set(state.studyPlanning.planDetailsLoading || []);
    nextLoading.delete(id);
    state.studyPlanning.planDetailsLoading = nextLoading;
    render();
  }
}

async function deleteClassStudyPlan(planId, title) {
  const id = Number(planId);
  if (!Number.isFinite(id)) return;
  const confirmed = window.confirm(
    `确定删除“${title || "这份学业规划"}”吗？\n\n删除后学生端不再显示该规划；已有答题记录、提交记录和练习本会保留。`,
  );
  if (!confirmed) return;
  state.studyPlanning.busy = true;
  state.studyPlanning.message = "正在删除学业规划…";
  render();
  try {
    await request(`/ai-learning/teacher/plans/${id}`, { method: "DELETE" });
    const expanded = new Set(state.studyPlanning.expandedPlanIds || []);
    expanded.delete(String(id));
    state.studyPlanning.expandedPlanIds = expanded;
    const details = { ...(state.studyPlanning.planDetailsById || {}) };
    delete details[String(id)];
    state.studyPlanning.planDetailsById = details;
    await loadClassStudyPlans(false);
    state.studyPlanning.message = `已删除“${title || "学业规划"}”，历史练习数据已保留`;
  } catch (err) {
    const errorKey = String(err.message || "").split(":")[0];
    state.studyPlanning.message = errorKey === "study_plan_not_found"
      ? "该计划已删除或无权操作，请刷新后重试"
      : err.message || String(err);
  } finally {
    state.studyPlanning.busy = false;
    render();
  }
}

async function publishClassStudyPlan() {
  const selectedIds = [...state.studyPlanning.selectedStudentIds]
    .map((id) => Number(id))
    .filter(Number.isFinite);
  const subjects = state.data.subjects
    .filter((subject) => state.studyPlanning.selectedSubjectIds.has(String(subject.id || subject.subject_id)))
    .map((subject) => {
      const id = Number(subject.id || subject.subject_id);
      const resourceSelectionMode = planningResourceSelectionMode(id);
      return {
        id,
        name: subject.name || subject.title || String(id),
        resource_selection_mode: resourceSelectionMode,
        resource_node_uids: resourceSelectionMode === "manual" ? [...planningSelectedResourceUids(id)] : [],
      };
    });
  if (!state.studyPlanning.startDate || !state.studyPlanning.endDate || state.studyPlanning.endDate < state.studyPlanning.startDate) {
    state.studyPlanning.message = "结束日期不能早于开始日期";
    render();
    return;
  }
  if (planningRangeDays() > 31) {
    state.studyPlanning.message = "单次学业规划最长支持 31 天";
    render();
    return;
  }
  if (!subjects.length) {
    state.studyPlanning.message = "请至少选择一个学科";
    render();
    return;
  }
  if (!state.activeClassId || !selectedIds.length) {
    state.studyPlanning.message = "请至少选择一名学生";
    render();
    return;
  }
  const missingResources = subjects.filter((subject) => {
    const rows = planningSubjectResources(subject.id);
    return !rows.length || (subject.resource_selection_mode === "manual" && !subject.resource_node_uids.length);
  });
  if (missingResources.length) {
    state.studyPlanning.message = `${missingResources.map((subject) => subject.name).join("、")}尚未选择可用资料`;
    render();
    return;
  }
  state.studyPlanning.busy = true;
  state.studyPlanning.message = "正在依据每位学生的学情生成练习…";
  render();
  try {
    const result = unwrap(await request("/ai-learning/teacher/plans", {
      method: "POST",
      body: JSON.stringify({
        class_id: Number(state.activeClassId),
        subjects,
        start_date: state.studyPlanning.startDate,
        end_date: state.studyPlanning.endDate,
        goal: state.studyPlanning.goal,
        comprehensive_track: state.studyPlanning.goal === "综合规划"
          ? state.studyPlanning.comprehensiveTrack
          : undefined,
        daily_minutes: Number(state.studyPlanning.dailyMinutes || 30),
        student_ids: selectedIds,
        resource_scope: planningResourceScope(),
      }),
    }));
    const capacityWarnings = safeArray(result?.capacity_warnings);
    const shortageStudents = new Set(capacityWarnings.map((warning) => String(warning.student_id || warning.student_name || "")).filter(Boolean));
    state.studyPlanning.message = `已发布“${result?.title || "学业规划"}”，覆盖 ${result?.student_count || selectedIds.length} 名学生、${result?.task_count || 0} 个学习任务${capacityWarnings.length ? `；其中 ${shortageStudents.size} 名学生题量不足，已按实际可用题量生成，详情见已发布计划` : ""}`;
    if (result?.plan_id) state.studyPlanning.expandedPlanIds = new Set([String(result.plan_id)]);
    await loadClassStudyPlans(false);
    state.studyPlanning.page = "history";
  } catch (err) {
    const messages = {
      missing_student_ids: "请至少选择一名学生",
      student_scope_mismatch: "所选学生不属于当前班级，请刷新名册后重试",
      class_forbidden: "当前教师没有该班级的发布权限",
      invalid_date_range: "结束日期不能早于开始日期",
      date_range_too_long: "单次学业规划最长支持 31 天",
      planning_resources_unavailable: "当前范围没有可用于规划的资料，请先在自建题库中下发",
      planning_resources_required: "手动选择模式下请至少选择一份资料",
      planning_resource_not_allowed: "所选资料已不在当前班级或学生的资料范围内，请刷新后重试",
      selected_resources_questions_unavailable: "所有所选学生在所选资料中都没有可用于生成的题目，请补充资料或缩短规划日期",
    };
    const errorKey = String(err.message || "").split(":")[0];
    state.studyPlanning.message = messages[errorKey]
      || (errorKey === "student_planning_resources_unavailable" ? "部分学生没有所选学科的个人资料，请调整学生或资料" : err.message || String(err));
  } finally {
    state.studyPlanning.busy = false;
    render();
  }
}

function reloadTeacherViewPreferences() {
  teacherViewPreferences = readTeacherViewPreferences(state.teacher);
  const knowledge = teacherViewPreferences.studentKnowledge || {};
  state.activeClassId = String(teacherViewPreferences.activeClassId || "");
  state.activeStudentId = String(teacherViewPreferences.activeStudentId || "");
  state.studentKnowledge.subjectId = String(knowledge.subjectId || "82");
  state.studentKnowledge.bookId = String(knowledge.bookId || "");
  state.questionBank.sourceCategory = String(teacherViewPreferences.questionBank?.sourceCategory || "all");
  state.questionBank.nodeKind = String(teacherViewPreferences.questionBank?.nodeKind || "all");
  state.questionBank.keyword = String(teacherViewPreferences.questionBank?.keyword || "");
  restoreTeacherRoutePreferences(state.route);
}

async function refreshRestoredTeacherScope() {
  state.loading = true;
  state.error = "";
  render();
  try {
    await loadReportBooks();
    await Promise.allSettled([
      loadClassMastery(),
      loadStudentMastery(),

    ]);
    await Promise.allSettled([loadNodePracticeRecords(), loadStudentProfileSummary()]);
    rememberTeacherViewPreferences();
  } catch (err) {
    state.error = err.message || String(err);
  } finally {
    state.loading = false;
    render();
  }
}

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function safeArray(value) {
  return Array.isArray(value) ? value : [];
}

function unwrap(payload) {
  if (!payload) return [];
  if (Array.isArray(payload)) return payload;
  if (payload.code === 200 && "data" in payload) return payload.data;
  if (payload.ok && "data" in payload) return payload.data;
  if ("data" in payload) return payload.data;
  return payload;
}

function valueOf(result, fallbackValue) {
  return result.status === "fulfilled" ? result.value || fallbackValue : fallbackValue;
}

function pct(value) {
  const n = Number(value || 0);
  return n <= 1 ? `${Math.round(n * 100)}%` : `${Math.round(n)}%`;
}

function pctOrEmpty(value) {
  if (value === null || value === undefined || value === "") return "暂无";
  const n = Number(value);
  if (!Number.isFinite(n)) return "暂无";
  return pct(n);
}

function scoreOrEmpty(value, digits = 0) {
  if (value === null || value === undefined || value === "") return "暂无";
  const n = Number(value);
  if (!Number.isFinite(n)) return "暂无";
  return score(n, digits);
}

function score(value, digits = 1) {
  const n = Number(value || 0);
  if (!Number.isFinite(n)) return "0";
  return n.toFixed(digits).replace(/\.0$/, "");
}

function normalizeRoute(route) {
  return MODULES.some((item) => item.id === route) ? route : "knowledge";
}

function apiUrl(path) {
  const base = String(state.apiBase || "/api").replace(/\/+$/, "");
  const p = String(path).startsWith("/") ? path : `/${path}`;
  return `${base}${p}`;
}

async function request(path, options = {}) {
  return requestWithAuth(path, options, true);
}

async function requestWithAuth(path, options = {}, allowRefresh = true) {
  const configuredTimeout = options.timeoutMs ?? 15000;
  const timeoutMs = configuredTimeout === 0
    ? 0
    : Math.max(1000, Number(configuredTimeout) || 15000);
  const fetchOptions = { ...options };
  delete fetchOptions.timeoutMs;
  const controller = typeof AbortController !== "undefined" && !fetchOptions.signal
    ? new AbortController()
    : null;
  if (controller) fetchOptions.signal = controller.signal;
  const timeoutId = controller && timeoutMs > 0
    ? window.setTimeout(() => controller.abort(), timeoutMs)
    : null;
  const isFormData = typeof FormData !== "undefined" && options.body instanceof FormData;
  const headers = {
    Accept: "application/json",
    ...(options.body && !isFormData ? { "Content-Type": "application/json" } : {}),
    ...(state.token ? { Authorization: `Bearer ${state.token}` } : {}),
    ...(options.headers || {}),
  };
  let res;
  try {
    res = await fetch(apiUrl(path), { ...fetchOptions, headers });
  } catch (err) {
    if (err?.name === "AbortError") throw new Error(`${path} 请求超时`);
    throw err;
  } finally {
    if (timeoutId !== null) window.clearTimeout(timeoutId);
  }
  if (res.status === 401 && allowRefresh && state.refreshToken) {
    const refreshed = await refreshAccessToken();
    if (refreshed) return requestWithAuth(path, options, false);
  }
  const text = await res.text();
  let payload = {};
  try {
    payload = text ? JSON.parse(text) : {};
  } catch {
    payload = { raw: text };
  }
  if (!res.ok) {
    throw new Error(payload?.message || payload?.error || `${path} HTTP ${res.status}`);
  }
  return payload;
}

async function refreshAccessToken() {
  try {
    const res = await fetch(apiUrl("/authteachers/refresh"), {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: state.refreshToken }),
    });
    if (!res.ok) return false;
    const payload = await res.json();
    if (!payload?.token) return false;
    state.token = payload.token;
    localStorage.setItem(TOKEN_KEY, state.token);
    if (payload.user) {
      state.teacher = { ...(state.teacher || {}), ...payload.user };
      localStorage.setItem(USER_KEY, JSON.stringify(state.teacher || {}));
    }
    return true;
  } catch {
    return false;
  }
}

function saveAuth(payload) {
  state.token = payload.token || "";
  state.refreshToken = payload.refresh_token || payload.refreshToken || "";
  state.teacher = payload.user || payload.teacher || null;
  localStorage.setItem(TOKEN_KEY, state.token);
  localStorage.setItem(REFRESH_KEY, state.refreshToken);
  localStorage.setItem(USER_KEY, JSON.stringify(state.teacher || {}));
  reloadTeacherViewPreferences();
}

function clearAuth() {
  state.token = "";
  state.refreshToken = "";
  state.teacher = null;
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(REFRESH_KEY);
  localStorage.removeItem(USER_KEY);
}

function getName(row) {
  return row?.name || row?.title || row?.student_name || row?.studentName || row?.class_name || row?.className || "-";
}

function getStudentId(row) {
  return String(row?.id || row?.student_id || row?.studentId || "");
}

function getClassId(row) {
  return String(row?.id || row?.class_id || row?.classId || "");
}

function classStudents() {
  const students = state.data.students;
  if (!state.activeClassId) return students;
  return students.filter((s) => String(s.class_id || s.classId || "") === String(state.activeClassId));
}

async function loadStudentsForPortraitScope() {
  const params = new URLSearchParams();
  const subjectId = String(state.studentKnowledge.subjectId || "");
  const bookId = String(state.studentKnowledge.bookId || "");
  if (subjectId && bookId) {
    params.set("subject_id", subjectId);
    params.set("book_id", bookId);
  }
  const suffix = params.size ? `?${params.toString()}` : "";
  const rows = safeArray(await request(`/student${suffix}`, { timeoutMs: 5000 }).then(unwrap));
  state.data.students = rows;
  if (!rows.some((student) => getStudentId(student) === String(state.activeStudentId))) {
    state.activeStudentId = getStudentId(classStudents()[0]);
  }
}

function visibleClasses() {
  return safeArray(state.data.classes).sort((a, b) => Number(getClassId(a)) - Number(getClassId(b)));
}

function canManageClass(cls) {
  return Boolean(cls?.is_teacher_class || cls?.can_manage || cls?.teacher_role);
}

function canAddStudentsToClass(cls) {
  return Boolean(cls?.is_created_by_teacher || cls?.can_add_students);
}

function activeStudent() {
  return state.data.students.find((s) => getStudentId(s) === String(state.activeStudentId)) || classStudents()[0] || null;
}

function activeModule() {
  return MODULES.find((item) => item.id === state.route) || MODULES[0];
}

function setupCities() {
  return safeArray(state.data.regions?.cities).filter((item) => String(item.province_code || "") === String(state.setup.provinceCode || ""));
}

function setupCounties() {
  return safeArray(state.data.regions?.counties).filter((item) => String(item.city_code || "") === String(state.setup.cityCode || ""));
}

function ensureSetupRegionDefaults() {
  const provinces = safeArray(state.data.regions?.provinces);
  if (!state.setup.provinceCode || !provinces.some((item) => String(item.code) === String(state.setup.provinceCode))) {
    state.setup.provinceCode = String(provinces[0]?.code || "");
  }
  const cities = setupCities();
  if (!state.setup.cityCode || !cities.some((item) => String(item.code) === String(state.setup.cityCode))) {
    state.setup.cityCode = String(cities[0]?.code || "");
  }
  const counties = setupCounties();
  if (!state.setup.countyCode || !counties.some((item) => String(item.code) === String(state.setup.countyCode))) {
    state.setup.countyCode = String(counties[0]?.code || "");
  }
}

function flattenKps(nodes, depth = 0, out = []) {
  for (const node of safeArray(nodes)) {
    const id = node.id || node.uid || node.kp_uid || node.kpUid;
    const name = node.name || node.title || node.kp_name || node.kpName;
    if (id || name) out.push({ id: String(id || ""), name: String(name || ""), depth, raw: node });
    flattenKps(node.children || [], depth + 1, out);
  }
  return out;
}

function kpSubtreeIds(node, out = []) {
  if (!node) return out;
  const id = String(node.id || node.uid || node.kp_uid || node.kpUid || "");
  if (id) out.push(id);
  safeArray(node.children).forEach((child) => kpSubtreeIds(child, out));
  return out;
}

function normalizeWizardKpAncestors(nodes, selected) {
  const visit = (node) => {
    const id = String(node.id || node.uid || node.kp_uid || node.kpUid || "");
    const children = safeArray(node.children);
    if (!children.length) return Boolean(id && selected.has(id));
    const allChildrenSelected = children.map(visit).every(Boolean);
    if (id) {
      if (allChildrenSelected) selected.add(id);
      else selected.delete(id);
    }
    return allChildrenSelected;
  };
  safeArray(nodes).forEach(visit);
  return selected;
}

function firstKpUid() {
  return flattenKps(state.data.knowledgeRoots).find((x) => x.id)?.id || "";
}

function layerOf(student) {
  return String(student?.layer || student?.layer_label || "暂无层级");
}

function resolvedStudentLayer(student) {
  // 学生画像名单展示学生的总评级。classMastery 是“当前知识节点”的班级
  // 排名数据，可能因为该小节没有练习而返回“暂无层级”，不能覆盖学生
  // 名册中已经计算完成的 A/B/C 总评级。
  return layerOf(student);
}

function nullableNumber(value) {
  if (value === null || value === undefined || value === "") return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function percentNumber(value) {
  const number = nullableNumber(value);
  if (number === null) return null;
  return Math.max(0, Math.min(100, number >= 0 && number <= 1 ? number * 100 : number));
}

function averageMastery(values) {
  const numbers = values.map(percentNumber).filter((value) => value !== null);
  if (!numbers.length) return null;
  return numbers.reduce((sum, value) => sum + value, 0) / numbers.length;
}

function studentPortraitData(student) {
  const summary = state.data.studentProfileSummary || {};
  const tree = state.data.studentMasteryTree.length ? state.data.studentMasteryTree : state.data.knowledgeRoots;
  const kps = flattenKps(tree);
  const topLevel = kps.filter((kp) => kp.depth === 0);
  const mastery = summary.has_textbook_mastery ? nullableNumber(summary.textbook_mastery) : null;
  const classAverage = nullableNumber(summary.class_average);
  const weakCount = Number(summary.weak_count || 0);
  const practiceCount = Number(summary.practice_count || 0);
  const subjectScores = state.data.scores.filter((row) => String(row.studentId || row.student_id || "") === getStudentId(student)
    && (!state.activeSubjectId || String(row.subjectId || row.subject_id || "") === String(state.activeSubjectId)));
  const recentScores = subjectScores.slice(-3).reverse();
  const latestScore = summary.has_latest_score ? nullableNumber(summary.latest_score) : nullableNumber(recentScores[0]?.score);
  const latestExamName = summary.latest_exam_name || recentScores[0]?.examName || recentScores[0]?.exam_name || "";
  const mistakeCount = nullableNumber(summary.mistake_count_6m ?? summary.mistake_count_30d) ?? 0;
  const books = booksForStudent(getStudentId(student));
  const practiceBookCount = nullableNumber(summary.practice_book_count) ?? books.length;
  return {
    kps, mastery, classAverage, weakCount, practiceCount, latestScore, latestExamName,
    mistakeCount, books, practiceBookCount, recentScores,
    layer: summary.has_textbook_mastery
      ? (summary.layer || "暂无层级")
      : "暂无层级",
  };
}

function layerTone(layer) {
  if (layer.startsWith("A")) return "ok";
  if (layer.startsWith("C")) return "danger";
  if (layer.startsWith("暂无")) return "gray";
  return "warn";
}

function booksForStudent(studentId) {
  return state.data.practiceBooks.filter((b) => String(b.student_id || b.studentId || "") === String(studentId));
}

function extractPapers(payload) {
  const d = unwrap(payload);
  if (Array.isArray(d)) return d;
  return safeArray(d?.papers || d?.items || d?.list);
}

function derivePracticeBooks(raw, studentId = "") {
  const books = safeArray(raw?.books || raw);
  return books.map((b) => ({ ...b, student_id: b.student_id || b.studentId || studentId }));
}

function extractRecommendations(payload) {
  const d = unwrap(payload);
  if (Array.isArray(d)) return d;
  const direct = d?.questions || d?.items || d?.results || d?.question_list || d?.recommendations;
  if (Array.isArray(direct)) return direct;
  const found = [];
  const walk = (x) => {
    if (!x) return;
    if (Array.isArray(x)) {
      if (x.some((item) => item && (item.qid || item.question_id || item.questionId))) found.push(...x);
      x.forEach(walk);
    } else if (typeof x === "object") {
      Object.values(x).forEach(walk);
    }
  };
  walk(d);
  return found;
}

function activeSubjectName() {
  const subjects = state.data.subjects;
  const hit = subjects.find((s) => String(s.id || s.subject_id) === String(state.activeSubjectId));
  return hit?.name || hit?.title || "";
}

function activeBookName() {
  const hit = state.data.books.find((b) => String(b.id) === String(state.activeBookId));
  return hit?.name || "";
}

function studentKnowledgeSubjectName() {
  return STUDENT_KNOWLEDGE_SUBJECTS.find((item) => item.id === String(state.studentKnowledge.subjectId))?.name || "";
}

function studentKnowledgeBookName() {
  return state.studentKnowledge.books.find((book) => String(book.id) === String(state.studentKnowledge.bookId))?.name || "";
}

function visibleStudentKnowledgeRows(nodes, depth = 0, out = []) {
  for (const node of safeArray(nodes)) {
    const id = String(node.id || node.uid || node.kp_uid || node.kpUid || "");
    const name = String(node.name || node.title || node.kp_name || node.kpName || "");
    if (id || name) out.push({ id, name, depth, raw: node });
    if (id && state.studentKnowledge.collapsedKpIds.has(id)) continue;
    visibleStudentKnowledgeRows(node.children || [], depth + 1, out);
  }
  return out;
}

function resetStudentKnowledgeExpansion(nodes, selectedId = "") {
  const collapsed = new Set();
  const walk = (items, depth = 0) => {
    for (const node of safeArray(items)) {
      const id = String(node.id || node.uid || node.kp_uid || node.kpUid || "");
      if (depth > 0 && id && safeArray(node.children).length) collapsed.add(id);
      walk(node.children || [], depth + 1);
    }
  };
  walk(nodes);
  const path = findKpPath(nodes, selectedId) || [];
  path.slice(0, -1).forEach((id) => collapsed.delete(id));
  state.studentKnowledge.collapsedKpIds = collapsed;
}

function normalizeBooks(payload) {
  const d = unwrap(payload);
  const rows = Array.isArray(d) ? d : safeArray(d?.books || d?.items || d?.list);
  return rows.map((b) => ({
    id: String(b.id || b.book_id || b.bookId || ""),
    name: String(b.name || b.title || b.book_name || ""),
  })).filter((b) => b.id && b.name);
}

function normalizeReportNode(node) {
  if (!node || typeof node !== "object") return null;
  const id = node.id ?? node.uid ?? node.kp_uid ?? node.kpUid;
  const title = node.title ?? node.name ?? node.kp_name ?? node.kpName;
  const rateValue = node.rate ?? node.mastery_score ?? node.mastery;
  const avgValue = node.avg ?? node.class_avg ?? node.classAvg;
  const rate = rateValue === null || rateValue === undefined || rateValue === "" ? null : Number(rateValue);
  const avg = avgValue === null || avgValue === undefined || avgValue === "" ? null : Number(avgValue);
  return {
    ...node,
    id: String(id ?? ""),
    name: String(title ?? ""),
    title: String(title ?? ""),
    mastery: Number.isFinite(rate) ? rate : null,
    mastery_score: Number.isFinite(rate) ? rate : null,
    avg: Number.isFinite(avg) ? avg : null,
    children: safeArray(node.children).map(normalizeReportNode).filter(Boolean),
  };
}

function normalizeReportTree(payload) {
  const d = unwrap(payload);
  const root = normalizeReportNode(d?.tree || d?.root || d);
  return {
    root,
    nodes: safeArray(root?.children),
    book: d?.book || null,
  };
}

function findNodeById(nodes, id) {
  for (const node of safeArray(nodes)) {
    const nodeId = String(node.id || node.uid || node.kp_uid || node.kpUid || "");
    if (nodeId === String(id)) return node;
    const hit = findNodeById(node.children || [], id);
    if (hit) return hit;
  }
  return null;
}

function pickDefaultChapter(nodes) {
  const flat = flattenKps(nodes);
  return flat.find((kp) => kp.name.includes("第一章")) || flat.find((kp) => safeArray(kp.raw?.children).length) || flat[0] || null;
}

function findKpPath(nodes, id, path = []) {
  for (const node of safeArray(nodes)) {
    const nodeId = String(node.id || node.uid || node.kp_uid || node.kpUid || "");
    const next = [...path, nodeId];
    if (nodeId === String(id)) return next;
    const hit = findKpPath(node.children || [], id, next);
    if (hit) return hit;
  }
  return null;
}

function resetKnowledgeExpansion(nodes, selectedId = "") {
  const collapsed = new Set();
  const walk = (items, depth = 0) => {
    for (const node of safeArray(items)) {
      const id = String(node.id || node.uid || node.kp_uid || node.kpUid || "");
      if (depth > 0 && id && safeArray(node.children).length) collapsed.add(id);
      walk(node.children || [], depth + 1);
    }
  };
  walk(nodes);
  const path = findKpPath(nodes, selectedId) || [];
  path.slice(0, -1).forEach((id) => collapsed.delete(id));
  state.collapsedKpIds = collapsed;
}

async function loadReportBooks() {
  if (!state.activeSubjectId) return;
  const payload = await request(`/report/books?${new URLSearchParams({ subject: state.activeSubjectId }).toString()}`);
  const books = normalizeBooks(payload);
  state.data.books = books;
  if (!books.length) {
    state.activeBookId = "";
    return;
  }
  if (!state.activeBookId || !books.some((b) => String(b.id) === String(state.activeBookId))) {
    const prefer = books.find((b) => b.name.includes("必修一")) || books[0];
    state.activeBookId = String(prefer.id);
  }
}

async function loadClassStudentMasteryForActiveKp() {
  if (!state.activeClassId || !state.activeKpUid) return;
  const students = classStudents();
  if (state.activeSubjectId && state.activeBookId && students.length) {
    const params = new URLSearchParams({
      class_id: state.activeClassId,
      subject: state.activeSubjectId,
      book_id: state.activeBookId,
      node_id: state.activeKpUid,
    });
    try {
      const payload = await request(`/school/knowledge/class-node-ranking?${params.toString()}`).then(unwrap);
      const rows = safeArray(payload?.students || payload);
      if (rows.length) {
        state.data.classMastery = rows;
        state.data.classMasterySummary = payload;
        return;
      }
    } catch {
      /* Fall through to the legacy per-kp endpoint when the school batch API is unavailable. */
    }
    const results = await Promise.allSettled(students.map(async (student) => {
      const studentId = getStudentId(student);
      const treeParams = new URLSearchParams({
        student_id: studentId,
        subject: state.activeSubjectId,
        book_id: state.activeBookId,
      });
      const { root, nodes } = normalizeReportTree(await request(`/report/tree?${treeParams.toString()}`));
      const node = findNodeById(nodes, state.activeKpUid) || root;
      const mastery = Number(node?.mastery_score ?? node?.mastery ?? node?.rate ?? 0);
      return {
        student_id: studentId,
        student_name: getName(student),
        class_name: student.class_name || student.className || "",
        mastery: Number.isFinite(mastery) ? mastery : 0,
        layer: node?.layer || "暂无层级",
      };
    }));
    const perStudentRows = results.filter((r) => r.status === "fulfilled").map((r) => r.value);
    if (perStudentRows.length) {
      state.data.classMastery = perStudentRows;
      state.data.classMasterySummary = null;
      return;
    }
  }
  const legacyPayload = await request("/class-student-mastery", {
    method: "POST",
    body: JSON.stringify({ class_id: state.activeClassId, kp_uids: [state.activeKpUid] }),
  });
  state.data.classMastery = safeArray(unwrap(legacyPayload));
  state.data.classMasterySummary = legacyPayload?.summary || null;
}

async function loadInitialData() {
  state.loading = true;
  state.error = "";
  render();
  try {
    const results = await Promise.allSettled([
      request("/authteachers/profile", { timeoutMs: 5000 }),
      request("/grade", { timeoutMs: 5000 }).then(unwrap),
      request("/class", { timeoutMs: 5000 }).then(unwrap),
      request("/student", { timeoutMs: 5000 }).then(unwrap),
      request("/subject", { timeoutMs: 5000 }).then(unwrap),
      Promise.resolve([]),
      Promise.resolve([]),
      Promise.resolve([]),
      Promise.resolve([]),
      request("/school/regions", { timeoutMs: 5000 }).then(unwrap),
    ]);

    const profile = valueOf(results[0], null);
    if (profile) {
      state.teacher = { ...(state.teacher || {}), ...profile };
      localStorage.setItem(USER_KEY, JSON.stringify(state.teacher || {}));
    }
    state.data.grades = valueOf(results[1], []);
    // 班级列表必须严格限定在当前教师所属学校内。旧版 /class 接口在
    // token 未识别时可能返回全库班级，前端不能把跨学校数据直接展示出来。
    const loadedClasses = valueOf(results[2], []);
    const teacherSchoolId = String(state.teacher?.school_id || state.teacher?.schoolId || "").trim();
    state.data.classes = teacherSchoolId
      ? safeArray(loadedClasses).filter((cls) => String(cls?.school_id || cls?.schoolId || "").trim() === teacherSchoolId)
      : [];
    state.data.students = valueOf(results[3], []);
    state.data.subjects = valueOf(results[4], []);
    state.data.exams = valueOf(results[5], []);
    state.data.rankings = valueOf(results[6], []);
    state.data.scores = valueOf(results[7], []);
    state.data.papers = valueOf(results[8], []);
    state.data.regions = valueOf(results[9], { provinces: [], cities: [], counties: [] });

    const classes = visibleClasses();
    const classStillExists = classes.some((c) => getClassId(c) === String(state.activeClassId));
    if (!classStillExists) state.activeClassId = getClassId(classes[0]);
    const students = classStudents();
    const studentStillExists = students.some((s) => getStudentId(s) === String(state.activeStudentId));
    if (!studentStillExists) state.activeStudentId = getStudentId(students[0]);
    syncStudyPlanningStudents(true);
    const subjectExists = !state.activeSubjectId
      || state.data.subjects.some((subject) => String(subject.id) === String(state.activeSubjectId));
    if (!subjectExists) state.activeSubjectId = "";
    if (state.route !== "questionbank" && !state.activeSubjectId) {
      state.activeSubjectId = String(state.teacher?.subject_id || state.data.subjects[0]?.id || "");
    }
    syncStudyPlanningSubjects();
    ensureSetupRegionDefaults();

    // 基础名册数据已经可用，先结束首屏加载；知识树、考试和练习等详情继续后台补齐。
    state.loading = false;
    render();

    await loadReportBooks().catch(() => {
      state.data.books = [];
      state.activeBookId = "";
    });
    rememberTeacherViewPreferences();
    state.activeKpUid = state.activeKpUid || firstKpUid();
    state.wizard.kpUids = state.wizard.kpUids.length ? state.wizard.kpUids : [state.activeKpUid].filter(Boolean);

    await Promise.allSettled([
      loadClassMastery(),
      loadStudentMastery(),
      loadNodePracticeRecords(),
      loadStudentProfileSummary(),
      loadStudentKnowledgeScope({ reloadBooks: true }),
      loadPracticeBooks(),

    ]);
    await loadStudentsForPortraitScope().catch(() => {
      // Keep the already loaded roster, but never synthesize a cross-subject layer.
    });
    if (state.route === "questionbank") await loadQuestionBank(false);
    if (state.route === "homework") await Promise.all([loadClassStudyPlans(false), loadPlanningResources(false)]);
  } catch (err) {
    state.error = err.message || String(err);
  } finally {
    state.loading = false;
    render();
  }
}

function questionBankContextParams() {
    const params = new URLSearchParams();
    state.questionBank.scopes = ["school"];
    params.set("bank_scopes", "school");
    if (state.teacher?.school_id) params.set("school_id", String(state.teacher.school_id));
    // 空值表示右上角选择了“全部学科”，此时后端不附加学科条件。
    if (state.activeSubjectId) params.set("subject_id", String(state.activeSubjectId));
    return params;
}

async function loadQuestionBank(showLoading = true) {
  if (showLoading) {
    state.loading = true;
    state.error = "";
    render();
  }
  try {
    const params = questionBankContextParams();
    if (state.questionBank.sourceCategory !== "all") params.set("source_category", state.questionBank.sourceCategory);
    if (state.questionBank.nodeKind !== "all") params.set("node_kind", state.questionBank.nodeKind);
    if (state.questionBank.keyword.trim()) params.set("q", state.questionBank.keyword.trim());
    params.set("parent_node_uid", state.questionBank.parentNodeUid || "");
    params.set("limit", "160");
    const [summary, nodes, types] = await Promise.all([
      request(`/school/question-bank/summary?${params.toString()}`).then(unwrap),
      request(`/school/question-bank/nodes?${params.toString()}`).then(unwrap),
      state.data.questionBankTypes ? Promise.resolve(state.data.questionBankTypes) : request("/school/question-bank/source-types").then(unwrap),
    ]);
    state.data.questionBankSummary = summary || null;
    state.data.questionBankNodes = teacherVisibleQuestionBankRows(nodes?.items || nodes);
    state.data.questionBankTypes = types || state.data.questionBankTypes;
    state.questionBank.scopes = ["school"];
    state.questionBank.targetScope = "school";
    if (!state.data.questionBankNodes.some((item) => item.node_uid === state.questionBank.selectedNodeUid)) state.questionBank.selectedNodeUid = "";
    state.data.questionBankChildren = [];
    state.data.questionBankChildrenByNodeUid = {};
    state.questionBank.expandedNodeUids = new Set();
    state.questionBank.loadingNodeUids = new Set();
  } catch (err) {
    state.data.questionBankNodes = [];
    state.data.questionBankChildren = [];
    state.data.questionBankChildrenByNodeUid = {};
    state.error = state.error || err.message || String(err);
  } finally {
    if (showLoading) {
      state.loading = false;
      render();
    }
  }
}

async function loadQuestionBankChildren(showLoading = true) {
  if (!state.questionBank.selectedNodeUid) {
    state.data.questionBankChildren = [];
    return;
  }
  if (showLoading) {
    state.loading = true;
    state.error = "";
    render();
  }
  try {
    const params = questionBankContextParams();
    const payload = await request(`/school/question-bank/nodes/${encodeURIComponent(state.questionBank.selectedNodeUid)}/children?${params.toString()}`).then(unwrap);
    state.data.questionBankChildren = teacherVisibleQuestionBankRows(payload?.items || payload);
  } catch {
    state.data.questionBankChildren = [];
  } finally {
    if (showLoading) {
      state.loading = false;
      render();
    }
  }
}

async function loadQuestionBankNodeChildren(nodeUid) {
  const uid = String(nodeUid || "");
  if (!uid) return [];
  const cached = state.data.questionBankChildrenByNodeUid?.[uid];
  if (cached) return cached;
  state.questionBank.loadingNodeUids.add(uid);
  render();
  try {
    const params = questionBankContextParams();
    const payload = await request(`/school/question-bank/nodes/${encodeURIComponent(uid)}/children?${params.toString()}`).then(unwrap);
    const children = teacherVisibleQuestionBankRows(payload?.items || payload);
    state.data.questionBankChildrenByNodeUid = {
      ...(state.data.questionBankChildrenByNodeUid || {}),
      [uid]: children,
    };
    return children;
  } finally {
    state.questionBank.loadingNodeUids.delete(uid);
  }
}

async function loadTeacherExams(showLoading = true) {
  if (showLoading) {
    state.loading = true;
    state.error = "";
    render();
  }
  try {
    const params = new URLSearchParams();
    if (state.activeClassId) params.set("class_id", state.activeClassId);
    if (state.activeSubjectId) params.set("subject_id", state.activeSubjectId);
    if (state.examKeyword.trim()) params.set("keyword", state.examKeyword.trim());
    const rows = await request(`/teacher/exams?${params.toString()}`).then(unwrap);
    state.data.teacherExams = safeArray(rows);
    if (!state.activeExamId || !state.data.teacherExams.some((e) => String(e.exam_id) === String(state.activeExamId))) {
      state.activeExamId = String(state.data.teacherExams[0]?.exam_id || "");
    }
    if (state.activeExamId) await loadExamAnalysis(state.activeExamId, false);
    else state.data.examAnalysis = null;
  } catch (err) {
    state.data.teacherExams = [];
    state.data.examAnalysis = null;
    if (showLoading || state.route === "exam") state.error = state.error || err.message || String(err);
  } finally {
    if (showLoading) {
      state.loading = false;
      render();
    }
  }
}

async function loadExamAnalysis(examId, showLoading = true) {
  state.activeExamId = String(examId || "");
  if (!state.activeExamId) return;
  if (showLoading) {
    state.loading = true;
    state.error = "";
    render();
  }
  try {
    state.data.examAnalysis = await request(`/teacher/exams/${encodeURIComponent(state.activeExamId)}/analysis`).then(unwrap);
  } catch (err) {
    state.data.examAnalysis = null;
    if (showLoading || state.route === "exam") state.error = state.error || err.message || String(err);
  } finally {
    if (showLoading) {
      state.loading = false;
      render();
    }
  }
}

async function loadClassMastery() {
  if (!state.activeClassId) return;
  try {
    if (!state.data.books.length) await loadReportBooks();
    if (!state.activeSubjectId || !state.activeBookId) return;
    const params = new URLSearchParams({
      class_id: state.activeClassId,
      subject: state.activeSubjectId,
      book_id: state.activeBookId,
    });
    const { nodes } = normalizeReportTree(await request(`/report/tree?${params.toString()}`));
    state.data.knowledgeRoots = nodes;
    state.data.classKnowledge = nodes;
    const selectedStillExists = flattenKps(nodes).some((kp) => kp.id === state.activeKpUid);
    if (!selectedStillExists) {
      state.activeKpUid = pickDefaultChapter(nodes)?.id || firstKpUid();
    }
    resetKnowledgeExpansion(nodes, state.activeKpUid);
    await loadClassStudentMasteryForActiveKp().catch(() => {
      state.data.classMastery = [];
      state.data.classMasterySummary = null;
    });
  } catch (err) {
    if (!state.activeKpUid) state.activeKpUid = firstKpUid();
    if (!state.activeClassId || !state.activeKpUid) throw err;
    const classKnowledge = await request("/class-knowledge-mastery", {
      method: "POST",
      body: JSON.stringify({ class_id: state.activeClassId, kp_uids: [state.activeKpUid] }),
    }).then(unwrap);
    state.data.classKnowledge = safeArray(classKnowledge);
    await loadClassStudentMasteryForActiveKp();
  }
}

async function loadStudentMastery() {
  if (!state.activeStudentId) return;
  try {
    if (!state.data.books.length) await loadReportBooks();
    if (!state.activeSubjectId || !state.activeBookId) return;
    const params = new URLSearchParams({
      student_id: state.activeStudentId,
      subject: state.activeSubjectId,
      book_id: state.activeBookId,
    });
    const { nodes } = normalizeReportTree(await request(`/report/tree?${params.toString()}`));
    state.data.studentMasteryTree = nodes;
  } catch (err) {
    if (!state.activeKpUid) return;
    const payload = await request("/student-knowledge-mastery", {
      method: "POST",
      body: JSON.stringify({ student_id: state.activeStudentId, kp_uids: [state.activeKpUid] }),
    });
    state.data.studentMasteryTree = safeArray(unwrap(payload));
  }
}

async function loadNodePracticeRecords() {
  if (!state.activeStudentId || !state.activeKpUid) {
    state.data.nodePracticeRecords = [];
    return;
  }
  try {
    const params = new URLSearchParams({
      student_id: state.activeStudentId,
      node_id: state.activeKpUid,
    });
    const payload = await request(`/practice/by_node?${params.toString()}`).then(unwrap);
    const rows = safeArray(payload?.items || payload?.list || payload);
    state.data.nodePracticeRecords = rows.map((row) => ({
      qid: String(row.qid || row.question_id || ""),
      ok: typeof row.correct === "boolean" ? row.correct : row.is_correct ?? (Number(row.wrong || 0) === 0),
      time: row.done_at || row.ts || row.time || "",
    })).filter((row) => row.qid);
  } catch {
    state.data.nodePracticeRecords = [];
  }
}

async function loadStudentProfileSummary() {
  if (!state.activeStudentId) {
    state.data.studentProfileSummary = null;
    return;
  }
  try {
    const params = new URLSearchParams({ student_id: state.activeStudentId });
    params.set("days", "180");
    // 学生画像完全跟随画像内部的学科/教材，不受右上角全局学科筛选影响。
    const requestedBookId = String(state.studentKnowledge.bookId || state.activeBookId || "");
    if (requestedBookId) params.set("book_id", requestedBookId);
    const payload = await request(`/school/student-profile-summary?${params.toString()}`).then(unwrap);
    const currentBookId = String(state.studentKnowledge.bookId || state.activeBookId || "");
    if (requestedBookId === currentBookId) {
      state.data.studentProfileSummary = payload && typeof payload === "object" ? payload : null;
    }
  } catch {
    state.data.studentProfileSummary = null;
  }
}

async function loadStudentKnowledgeBooks() {
  const knowledge = state.studentKnowledge;
  const payload = await request(`/report/books?${new URLSearchParams({ subject: knowledge.subjectId }).toString()}`);
  knowledge.books = normalizeBooks(payload);
  if (!knowledge.books.length) {
    knowledge.bookId = "";
    return;
  }
  if (!knowledge.bookId || !knowledge.books.some((book) => String(book.id) === String(knowledge.bookId))) {
    const preferred = knowledge.books.find((book) => book.name.includes("必修一")) || knowledge.books[0];
    knowledge.bookId = String(preferred.id);
  }
}

async function loadStudentKnowledgePractice() {
  const knowledge = state.studentKnowledge;
  if (!state.activeStudentId || !knowledge.kpUid) {
    knowledge.practiceRecords = [];
    return;
  }
  try {
    const params = new URLSearchParams({ student_id: state.activeStudentId, node_id: knowledge.kpUid });
    const payload = await request(`/practice/by_node?${params.toString()}`).then(unwrap);
    const rows = safeArray(payload?.items || payload?.list || payload);
    knowledge.practiceRecords = rows.map((row) => ({
      qid: String(row.qid || row.question_id || ""),
      ok: typeof row.correct === "boolean" ? row.correct : row.is_correct ?? (Number(row.wrong || 0) === 0),
      time: row.done_at || row.ts || row.time || "",
    })).filter((row) => row.qid);
  } catch {
    knowledge.practiceRecords = [];
  }
}

async function loadStudentKnowledgeBookSummary() {
  const knowledge = state.studentKnowledge;
  knowledge.bookPracticeCorrect = 0;
  knowledge.bookPracticeTotal = 0;
  if (!state.activeStudentId || !knowledge.bookId) return;
  try {
    const params = new URLSearchParams({ student_id: state.activeStudentId, book_id: knowledge.bookId, limit: "0" });
    const payload = await request(`/practice/by_book?${params.toString()}`).then(unwrap);
    knowledge.bookPracticeCorrect = Number(payload?.correct_total) || 0;
    knowledge.bookPracticeTotal = Number(payload?.total) || 0;
  } catch {
    /* Keep the student app's zero-value fallback when the summary is unavailable. */
  }
}

async function loadStudentKnowledgeTree() {
  const knowledge = state.studentKnowledge;
  knowledge.treeRoot = null;
  knowledge.treeNodes = [];
  knowledge.practiceRecords = [];
  knowledge.bookPracticeCorrect = 0;
  knowledge.bookPracticeTotal = 0;
  if (!state.activeStudentId || !knowledge.subjectId || !knowledge.bookId) return;
  const params = new URLSearchParams({
    student_id: state.activeStudentId,
    subject: knowledge.subjectId,
    book_id: knowledge.bookId,
  });
  const { root, nodes } = normalizeReportTree(await request(`/report/tree?${params.toString()}`));
  knowledge.treeRoot = root;
  knowledge.treeNodes = nodes;
  const selectedStillExists = flattenKps(nodes).some((kp) => kp.id === knowledge.kpUid);
  if (!selectedStillExists) knowledge.kpUid = pickDefaultChapter(nodes)?.id || "";
  resetStudentKnowledgeExpansion(nodes, knowledge.kpUid);
  await Promise.allSettled([loadStudentKnowledgePractice(), loadStudentKnowledgeBookSummary()]);
}

async function loadStudentKnowledgeScope({ reloadBooks = false } = {}) {
  const knowledge = state.studentKnowledge;
  if (reloadBooks || !knowledge.books.length) await loadStudentKnowledgeBooks();
  if (!knowledge.bookId) {
    knowledge.treeRoot = null;
    knowledge.treeNodes = [];
    knowledge.practiceRecords = [];
    knowledge.bookPracticeCorrect = 0;
    knowledge.bookPracticeTotal = 0;
    return;
  }
  await loadStudentKnowledgeTree();
  await loadStudentProfileSummary();
}

async function loadPracticeBooks() {
  const ids = classStudents().slice(0, 10).map(getStudentId).filter(Boolean);
  const results = await Promise.allSettled(ids.map(async (id) => {
    const payload = await request(`/practice_books?student_id=${encodeURIComponent(id)}`, { timeoutMs: 5000 });
    return derivePracticeBooks(unwrap(payload), id);
  }));
  state.data.practiceBooks = results.flatMap((result) => (
    result.status === "fulfilled" ? safeArray(result.value) : []
  ));
}

async function login(event) {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  const username = String(form.get("username") || "").trim();
  const password = String(form.get("password") || "");
  if (form.get("remember") === "on") {
    localStorage.setItem(LAST_LOGIN_ACCOUNT_KEY, username);
  } else {
    localStorage.removeItem(LAST_LOGIN_ACCOUNT_KEY);
  }
  state.apiBase = localStorage.getItem(API_KEY) || DEFAULT_API_BASE;
  localStorage.setItem(API_KEY, state.apiBase);
  state.loading = true;
  state.error = "";
  render();
  try {
    const payload = await request("/authteachers/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    });
    saveAuth(payload);
    await loadInitialData();
  } catch (err) {
    state.error = err.message || String(err);
    state.loading = false;
    render();
  }
}

async function registerTeacher(event) {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  state.apiBase = localStorage.getItem(API_KEY) || DEFAULT_API_BASE;
  localStorage.setItem(API_KEY, state.apiBase);
  state.loading = true;
  state.error = "";
  render();
  try {
    const payload = await request("/authteachers/register", {
      method: "POST",
      body: JSON.stringify({
        name: form.get("name"),
        username: form.get("username"),
        password: form.get("password"),
        subject_id: form.get("subject_id") || 82,
      }),
    });
    saveAuth(payload);
    await loadInitialData();
  } catch (err) {
    state.error = err.message || String(err);
    state.loading = false;
    render();
  }
}

async function logout() {
  await request('/photo-feedback/logout', { method: 'POST', body: JSON.stringify({ role: 'teacher' }) });
  state.feedback = { url: '', name: '', loading: false, error: '' };
  clearAuth();
  render();
}

async function selectClass(id) {
  state.feedback = { url: '', name: '', loading: false, error: '' };
  state.activeClassId = String(id || "");
  state.activeClassBindKey = null;
  state.activeClassBindKeys = [];
  state.activeStudentId = getStudentId(classStudents()[0]);
  state.studyPlanning.studentSelectionMode = "all";
  state.studyPlanning.studentsOpen = false;
  state.studyPlanning.selectedLayers = new Set(["A", "B", "C"]);
  syncStudyPlanningStudents(true);
  rememberTeacherViewPreferences();
  state.expandedPracticeQid = "";
  state.loading = true;
  render();
  const detailLoad = Promise.allSettled([
    loadClassMastery(),
    loadStudentMastery(),
    loadStudentKnowledgeScope(),
    loadPracticeBooks(),
    loadTeacherExams(false),
    loadPlanningResources(false),
  ]);
  await Promise.race([
    detailLoad,
    new Promise((resolve) => window.setTimeout(resolve, 5000)),
  ]);
  state.loading = false;
  render();
  await detailLoad;
  await Promise.allSettled([loadNodePracticeRecords(), loadStudentProfileSummary()]);
  if (state.route === "homework") await loadClassStudyPlans(false);
  render();
}

async function createClassFromPrompt() {
  const name = window.prompt("请输入班级名称，例如：高一 3 班");
  if (!name || !name.trim()) return;
  state.loading = true;
  state.error = "";
  render();
  try {
    const payload = await request("/school/classes", {
      method: "POST",
      body: JSON.stringify({ name: name.trim(), subject_id: state.activeSubjectId || state.teacher?.subject_id || 82 }),
    }).then(unwrap);
    const newClassId = String(payload?.id || payload?.class_id || "");
    if (newClassId) state.activeClassId = newClassId;
    state.activeStudentId = "";
    await loadInitialData();
    if (newClassId && visibleClasses().some((c) => getClassId(c) === newClassId)) {
      state.activeClassId = newClassId;
    }
  } catch (err) {
    state.error = err.message || String(err);
  } finally {
    state.loading = false;
    render();
  }
}

async function bindSchoolFromPrompt() {
  const name = window.prompt("请输入要关联的学校名称，例如：北京市第一中学");
  if (!name || !name.trim()) return;
  state.loading = true;
  state.error = "";
  render();
  try {
    const payload = await request("/school/teacher/school", {
      method: "POST",
      body: JSON.stringify({ school_name: name.trim() }),
    }).then(unwrap);
    state.teacher = { ...(state.teacher || {}), ...(payload?.user || {}), school_id: payload?.school_id, school_name: payload?.school_name };
    localStorage.setItem(USER_KEY, JSON.stringify(state.teacher || {}));
    await loadInitialData();
  } catch (err) {
    state.error = err.message || String(err);
  } finally {
    state.loading = false;
    render();
  }
}

async function addStudentFromPrompt() {
  if (!state.activeClassId) return;
  const name = window.prompt("请输入学生姓名，例如：沈宁");
  if (!name || !name.trim()) return;
  state.loading = true;
  state.error = "";
  render();
  try {
    const payload = await request(`/school/classes/${encodeURIComponent(state.activeClassId)}/students`, {
      method: "POST",
      body: JSON.stringify({ name: name.trim() }),
    }).then(unwrap);
    state.activeStudentId = String(payload?.id || payload?.student_id || state.activeStudentId || "");
    await loadInitialData();
  } catch (err) {
    state.error = err.message || String(err);
  } finally {
    state.loading = false;
    render();
  }
}

async function bindSchoolFromSetupLegacy() {
  const schoolName = state.setup.schoolName.trim();
  if (!schoolName) {
    state.error = "请先填写学校名称";
    render();
    return;
  }
  state.loading = true;
  state.error = "";
  render();
  try {
    const payload = await request("/school/teacher/school", {
      method: "POST",
      body: JSON.stringify({
        school_name: schoolName,
        province_code: state.setup.provinceCode,
        city_code: state.setup.cityCode,
        county_code: state.setup.countyCode,
        school_bind_key: state.setup.schoolBindKey,
      }),
    }).then(unwrap);
    state.teacher = { ...(state.teacher || {}), ...(payload?.user || {}), school_id: payload?.school_id, school_name: payload?.school_name };
    localStorage.setItem(USER_KEY, JSON.stringify(state.teacher || {}));
    await loadInitialData();
  } catch (err) {
    state.error = err.message || String(err);
  } finally {
    state.loading = false;
    render();
  }
}

async function bindSchoolFromSetup() {
  const schoolName = state.setup.schoolName.trim();
  if (!schoolName) {
    state.error = "请先填写学校名称";
    render();
    return;
  }
  state.loading = true;
  state.error = "";
  render();
  try {
    const params = new URLSearchParams({
      name: schoolName,
      province_code: state.setup.provinceCode,
      city_code: state.setup.cityCode,
      county_code: state.setup.countyCode,
    });
    const payload = await request(`/school/schools/suggestions?${params.toString()}`).then(unwrap);
    const candidates = safeArray(payload?.candidates || payload);
    state.setup.schoolCandidates = candidates;
    state.setup.schoolCandidateName = schoolName;
    if (!candidates.length) {
      await createVirtualSchoolFromSetup();
      return;
    }
  } catch (err) {
    state.error = err.message || String(err);
  } finally {
    state.loading = false;
    render();
  }
}

async function bindExistingSchoolFromSetup(schoolId) {
  const candidate = safeArray(state.setup.schoolCandidates).find((item) => String(item.id) === String(schoolId));
  const schoolName = candidate?.name || state.setup.schoolName.trim();
  state.loading = true;
  state.error = "";
  render();
  try {
    const payload = await request("/school/teacher/school", {
      method: "POST",
      body: JSON.stringify({
        school_name: schoolName,
        school_id: schoolId,
        province_code: state.setup.provinceCode,
        city_code: state.setup.cityCode,
        county_code: state.setup.countyCode,
        school_bind_key: state.setup.schoolBindKey,
      }),
    }).then(unwrap);
    state.setup.schoolCandidates = [];
    state.setup.schoolCandidateName = "";
    state.setup.schoolBindKey = "";
    state.setup.latestSchoolBindKey = payload?.school_bind_key || "";
    state.setup.isSchoolModalOpen = false;
    state.teacher = { ...(state.teacher || {}), ...(payload?.user || {}), school_id: payload?.school_id, school_name: payload?.school_name };
    localStorage.setItem(USER_KEY, JSON.stringify(state.teacher || {}));
    await loadInitialData();
  } catch (err) {
    state.error = err.message || String(err);
  } finally {
    state.loading = false;
    render();
  }
}

async function createVirtualSchoolFromSetup() {
  const schoolName = state.setup.schoolName.trim();
  if (!schoolName) {
    state.error = "请先填写学校名称";
    render();
    return;
  }
  state.loading = true;
  state.error = "";
  render();
  try {
    const payload = await request("/school/teacher/school", {
      method: "POST",
      body: JSON.stringify({
        school_name: schoolName,
        province_code: state.setup.provinceCode,
        city_code: state.setup.cityCode,
        county_code: state.setup.countyCode,
        create_virtual: true,
      }),
    }).then(unwrap);
    state.setup.schoolCandidates = [];
    state.setup.schoolCandidateName = "";
    state.setup.schoolBindKey = "";
    state.setup.latestSchoolBindKey = payload?.school_bind_key || "";
    state.setup.isSchoolModalOpen = false;
    state.teacher = { ...(state.teacher || {}), ...(payload?.user || {}), school_id: payload?.school_id, school_name: payload?.school_name };
    localStorage.setItem(USER_KEY, JSON.stringify(state.teacher || {}));
    await loadInitialData();
  } catch (err) {
    state.error = err.message || String(err);
  } finally {
    state.loading = false;
    render();
  }
}

function schoolCandidateList() {
  const candidates = safeArray(state.setup.schoolCandidates);
  if (!candidates.length) return "";
  return `<div class="school-candidates">
    <div class="school-candidates-head">
      <b>可能已有相似学校</b>
      <span>优先选择真实学校；没有合适的再创建虚拟学校</span>
    </div>
    ${candidates.map((item) => {
      const isVirtual = item.is_virtual || item.school_kind === "virtual";
      return `<div class="school-candidate">
        <div>
          <strong>${esc(item.name)}</strong>
          <span>${esc(item.school_kind_label || (isVirtual ? "虚拟学校" : "真实学校"))}</span>
        </div>
        <button class="btn small" data-bind-existing-school="${esc(item.id)}">选择关联</button>
      </div>`;
    }).join("")}
    <button class="btn small danger ghost" id="setupCreateVirtualSchoolBtn">没有合适的，创建虚拟学校</button>
  </div>`;
}

function currentSchoolStatus() {
  const name = state.teacher?.school_name || "";
  if (!name) {
    return `<div class="current-school-card is-empty"><span>当前关联学校</span><b>暂未关联学校</b></div>`;
  }
  const isVirtual = state.teacher?.school_kind === "virtual" || state.teacher?.is_virtual || state.teacher?.source_type === "teacher_created";
  const deleteAction = canDeleteSchool()
    ? `<button class="btn small danger current-school-delete" id="deleteSchoolBtn" type="button">删除学校</button>`
    : "";
  return `<div class="current-school-card is-active">
    <div>
      <span>当前关联学校</span>
      <b>${esc(name)}</b>
    </div>
    <div class="current-school-side">
      <em class="${isVirtual ? "virtual" : "official"}">${isVirtual ? "虚拟学校" : "真实学校"}</em>
      ${deleteAction}
    </div>
  </div>`;
}

function schoolBindModal() {
  if (!state.setup.isSchoolModalOpen) return "";
  ensureSetupRegionDefaults();
  const provinces = safeArray(state.data.regions?.provinces);
  const cities = setupCities();
  const counties = setupCounties();
  return `
    <div class="modal-backdrop" data-close-school-modal>
      <section class="modal-panel school-bind-modal" role="dialog" aria-modal="true" aria-label="关联学校">
        <div class="modal-head">
          <div>
            <h2>关联学校</h2>
            <span>选择省市县后填写学校名称；系统会先匹配真实学校，没有合适结果时可创建虚拟学校。</span>
          </div>
          <button class="icon-btn" type="button" id="closeSchoolModalBtn" aria-label="关闭">×</button>
        </div>
        <div class="modal-body">
          <div class="setup-form setup-form--school">
            <select id="setupProvince">${setupOptionList(provinces, state.setup.provinceCode)}</select>
            <select id="setupCity">${setupOptionList(cities, state.setup.cityCode)}</select>
            <select id="setupCounty">${setupOptionList(counties, state.setup.countyCode)}</select>
            <input id="setupSchoolName" value="${esc(state.setup.schoolName)}" placeholder="学校名称" />
            <input id="setupSchoolBindKey" value="${esc(state.setup.schoolBindKey)}" placeholder="学校关联密钥，关联已有学校时必填" />
            <button class="btn primary" id="setupBindSchoolBtn">关联学校</button>
          </div>
          ${schoolCandidateList()}
        </div>
      </section>
    </div>
  `;
}

function manageLinkedCard(students, cls) {
  const schoolName = state.teacher?.school_name || "暂未关联学校";
  const isVirtualSchool = state.teacher?.school_kind === "virtual" || state.teacher?.is_virtual || state.teacher?.source_type === "teacher_created";
  const schoolLabel = state.teacher?.school_name ? (isVirtualSchool ? "虚拟学校" : "真实学校") : "未关联";
  const className = getClassId(cls) ? getName(cls) : "暂无班级";
  const classLabel = getClassId(cls)
    ? (canDeleteClass(cls) ? "自建班级" : "真实班级")
    : "未创建";
  const createdStudents = students.filter((item) => canDeleteStudent(item)).length;
  return `
    <article class="panel linked-card">
      <div class="panel-head">
        <h2>已关联信息</h2>
      </div>
      <div class="linked-grid">
        <div class="linked-item">
          <span>学校</span>
          <b>${esc(schoolName)}</b>
          <em class="${isVirtualSchool ? "virtual" : "official"}">${esc(schoolLabel)}</em>
        </div>
        <div class="linked-item">
          <span>班级</span>
          <b>${esc(className)}</b>
          <em>${esc(classLabel)}</em>
        </div>
        <div class="linked-item">
          <span>学生</span>
          <b>${students.length} 人</b>
          <em>自建 ${createdStudents} 人 / 真实 ${Math.max(0, students.length - createdStudents)} 人</em>
        </div>
      </div>
    </article>
  `;
}

async function createClassFromSetup() {
  const name = state.setup.className.trim();
  if (!name) {
    state.error = "请先填写班级名称";
    render();
    return;
  }
  state.loading = true;
  state.error = "";
  render();
  try {
    const payload = await request("/school/classes", {
      method: "POST",
      body: JSON.stringify({ name, subject_id: state.activeSubjectId || state.teacher?.subject_id || 82 }),
    }).then(unwrap);
    const newClassId = String(payload?.id || payload?.class_id || "");
    state.setup.className = "";
    state.setup.latestTeacherClassKey = payload?.teacher_class_bind_key || "";
    state.setup.latestTeacherClassId = newClassId;
    if (newClassId) state.activeClassId = newClassId;
    state.activeStudentId = "";
    await loadInitialData();
    if (newClassId && visibleClasses().some((c) => getClassId(c) === newClassId)) {
      state.activeClassId = newClassId;
    }
  } catch (err) {
    state.error = err.message || String(err);
  } finally {
    state.loading = false;
    render();
  }
}

async function bindTeacherClassFromSetup() {
  const bindKey = state.setup.teacherClassKey.trim();
  if (!bindKey) {
    state.error = "请先填写班级管理密钥";
    render();
    return;
  }
  state.loading = true;
  state.error = "";
  render();
  try {
    const payload = await request("/school/teacher/classes/bind", {
      method: "POST",
      body: JSON.stringify({ bind_key: bindKey }),
    }).then(unwrap);
    state.setup.teacherClassKey = "";
    const classId = String(payload?.class_id || "");
    if (classId) state.activeClassId = classId;
    if (payload?.school_id || payload?.school_name) {
      state.teacher = { ...(state.teacher || {}), school_id: payload.school_id, school_name: payload.school_name };
      localStorage.setItem(USER_KEY, JSON.stringify(state.teacher || {}));
    }
    await loadInitialData();
  } catch (err) {
    state.error = err.message || String(err);
  } finally {
    state.loading = false;
    render();
  }
}

async function addStudentFromSetup() {
  const cls = setupActiveClass();
  const classId = getClassId(cls);
  if (!classId) {
    state.error = "请先创建或选择班级";
    render();
    return;
  }
  if (!canAddStudentsToClass(cls)) {
    state.error = "只有班级创建老师可以添加学生";
    render();
    return;
  }
  state.activeClassId = classId;
  if (!state.activeClassId) {
    state.error = "请先创建或选择班级";
    render();
    return;
  }
  const name = state.setup.studentName.trim();
  if (!name) {
    state.error = "请先填写学生姓名";
    render();
    return;
  }
  state.loading = true;
  state.error = "";
  render();
  try {
    const payload = await request(`/school/classes/${encodeURIComponent(state.activeClassId)}/students`, {
      method: "POST",
      body: JSON.stringify({ name }),
    }).then(unwrap);
    state.setup.studentName = "";
    state.activeStudentId = String(payload?.id || payload?.student_id || state.activeStudentId || "");
    await loadInitialData();
  } catch (err) {
    state.error = err.message || String(err);
  } finally {
    state.loading = false;
    render();
  }
}

async function deleteStudentFromClass(studentId) {
  if (!state.activeClassId || !studentId) return;
  const student = state.data.students.find((item) => getStudentId(item) === String(studentId));
  const name = getName(student || {});
  const ok = window.confirm(`确定要从当前班级删除学生「${name}」吗？\n\n删除后该学生的未使用绑定密钥也会失效。`);
  if (!ok) return;
  state.loading = true;
  state.error = "";
  render();
  try {
    await request(`/school/classes/${encodeURIComponent(state.activeClassId)}/students/${encodeURIComponent(studentId)}`, {
      method: "DELETE",
    }).then(unwrap);
    if (String(state.activeStudentId) === String(studentId)) {
      state.activeStudentId = "";
    }
    await loadInitialData();
  } catch (err) {
    state.error = err.message || String(err);
  } finally {
    state.loading = false;
    render();
  }
}

async function deleteActiveClass() {
  if (!state.activeClassId) return;
  const cls = activeClass();
  const ok = window.confirm(`确定要删除班级「${getName(cls)}」吗？\n\n班级下未绑定账号的学生和未使用密钥会一起清理。`);
  if (!ok) return;
  state.loading = true;
  state.error = "";
  render();
  try {
    await request(`/school/classes/${encodeURIComponent(state.activeClassId)}`, { method: "DELETE" }).then(unwrap);
    state.activeClassId = "";
    state.activeStudentId = "";
    await loadInitialData();
  } catch (err) {
    state.error = err.message || String(err);
  } finally {
    state.loading = false;
    render();
  }
}

async function deleteCurrentSchool() {
  const schoolName = state.teacher?.school_name || "当前学校";
  const ok = window.confirm(`确定要删除学校「${schoolName}」吗？\n\n只能删除老师自建的虚拟学校；如果学校下还有班级，需要先删除班级。`);
  if (!ok) return;
  state.loading = true;
  state.error = "";
  render();
  try {
    const payload = await request("/school/teacher/school", { method: "DELETE" }).then(unwrap);
    state.teacher = { ...(state.teacher || {}), ...(payload?.user || {}), school_id: payload?.school_id, school_name: payload?.school_name };
    localStorage.setItem(USER_KEY, JSON.stringify(state.teacher || {}));
    state.activeClassId = "";
    state.activeStudentId = "";
    await loadInitialData();
  } catch (err) {
    state.error = err.message || String(err);
  } finally {
    state.loading = false;
    render();
  }
}

async function generateClassBindKey() {
  if (!state.activeClassId) return;
  const raw = window.prompt("请输入要生成的密钥数量", "10");
  if (raw === null) return;
  const count = Math.max(1, Math.min(100, Number(raw) || 10));
  state.loading = true;
  state.error = "";
  render();
  try {
    const payload = await request(`/school/classes/${encodeURIComponent(state.activeClassId)}/bind-keys`, {
      method: "POST",
      body: JSON.stringify({ count }),
    }).then(unwrap);
    state.activeClassBindKeys = safeArray(payload?.keys || payload);
    state.activeClassBindKey = state.activeClassBindKeys[0] || null;
  } catch (err) {
    state.error = err.message || String(err);
  } finally {
    state.loading = false;
    render();
  }
}

async function copyClassKey(key) {
  if (!key) return;
  try {
    await navigator.clipboard.writeText(key);
  } catch {
    const input = document.createElement("input");
    input.value = key;
    document.body.appendChild(input);
    input.select();
    document.execCommand("copy");
    input.remove();
  }
  state.copiedClassKey = key;
  render();
  window.setTimeout(() => {
    if (state.copiedClassKey === key) {
      state.copiedClassKey = "";
      render();
    }
  }, 1500);
}

async function selectSubject(id) {
  state.activeSubjectId = String(id || "");
  state.activeBookId = "";
  state.activeKpUid = "";
  // 教材树节点 ID 只在所属学科内有效。切换学科时保留旧选择会把上一
  // 学科的章节继续传给 AI 组卷，导致预览和发布范围与当前学科不一致。
  state.wizard.kpUids = [];
  state.wizard.kpBookIds = {};
  state.wizard.previewStudentId = "";
  state.data.recommendations = [];
  state.data.recommendationMeta = null;
  state.collapsedKpIds.clear();
  rememberTeacherViewPreferences();
  state.loading = true;
  state.error = "";
  render();
  await loadReportBooks().catch((err) => {
    state.data.books = [];
    state.error = err.message || String(err);
  });
  state.expandedPracticeQid = "";
  state.practiceRecordFilter = "all";
  await Promise.allSettled([loadClassMastery(), loadStudentMastery(), loadTeacherExams(false)]);
  await Promise.allSettled([loadNodePracticeRecords(), loadStudentProfileSummary()]);
  if (state.route === "questionbank") await loadQuestionBank(false);
  rememberTeacherViewPreferences();
  state.loading = false;
  render();
}

async function selectBook(id) {
  state.activeBookId = String(id || "");
  state.activeKpUid = "";
  state.collapsedKpIds.clear();
  rememberTeacherViewPreferences();
  state.loading = true;
  state.error = "";
  render();
  state.expandedPracticeQid = "";
  state.practiceRecordFilter = "all";
  await Promise.allSettled([loadClassMastery(), loadStudentMastery()]);
  await Promise.allSettled([loadNodePracticeRecords(), loadStudentProfileSummary()]);
  state.loading = false;
  render();
}

async function ensureWizardKnowledgeData() {
  state.loading = true;
  state.error = "";
  render();
  try {
    if (!state.data.books.length || !state.activeBookId) await loadReportBooks();
    if (!state.activeBookId) throw new Error("当前学科没有可用课本");
    await loadClassMastery();
    if (!state.data.knowledgeRoots.length) throw new Error("当前课本的知识点加载为空，请重试");
  } catch (err) {
    state.error = err.message || String(err);
  } finally {
    state.loading = false;
    render();
  }
}

async function goToWizardStep(step) {
  state.wizardStep = Math.max(state.knowledgeTrainingOpen ? 2 : 1, Math.min(6, Number(step) || 1));
  render();
  if (state.wizardStep === 3) await ensureWizardKnowledgeData();
  if (state.wizardStep === 6) await loadAiTasks(false);
}

async function selectStudent(id) {
  state.activeStudentId = String(id || "");
  rememberTeacherViewPreferences();
  state.expandedPracticeQid = "";
  state.practiceRecordFilter = "all";
  state.loading = true;
  render();
  await loadStudentMastery().catch((err) => {
    state.error = err.message || String(err);
  });
  await Promise.allSettled([loadNodePracticeRecords(), loadStudentProfileSummary(), loadStudentKnowledgeScope()]);
  state.loading = false;
  render();
}

async function selectStudentKnowledgeSubject(id) {
  const knowledge = state.studentKnowledge;
  if (String(knowledge.subjectId) === String(id)) return;
  knowledge.subjectId = String(id || "");
  knowledge.bookId = "";
  knowledge.kpUid = "";
  knowledge.collapsedKpIds.clear();
  rememberTeacherViewPreferences();
  state.expandedPracticeQid = "";
  state.practiceRecordFilter = "all";
  state.loading = true;
  state.error = "";
  render();
  try {
    await loadStudentKnowledgeScope({ reloadBooks: true });
    await loadStudentsForPortraitScope();
  } catch (err) {
    knowledge.books = [];
    knowledge.treeRoot = null;
    knowledge.treeNodes = [];
    knowledge.practiceRecords = [];
    state.error = err.message || String(err);
  } finally {
    state.loading = false;
    render();
  }
}

async function selectStudentKnowledgeBook(id) {
  const knowledge = state.studentKnowledge;
  if (String(knowledge.bookId) === String(id)) return;
  knowledge.bookId = String(id || "");
  knowledge.kpUid = "";
  knowledge.collapsedKpIds.clear();
  rememberTeacherViewPreferences();
  state.expandedPracticeQid = "";
  state.practiceRecordFilter = "all";
  state.loading = true;
  state.error = "";
  render();
  try {
    await loadStudentKnowledgeTree();
    await loadStudentProfileSummary();
    await loadStudentsForPortraitScope();
  } catch (err) {
    knowledge.treeRoot = null;
    knowledge.treeNodes = [];
    knowledge.practiceRecords = [];
    state.error = err.message || String(err);
  } finally {
    state.loading = false;
    render();
  }
}

async function selectStudentKnowledgeKp(id) {
  const knowledge = state.studentKnowledge;
  knowledge.kpUid = String(id || "");
  state.expandedPracticeQid = "";
  state.practiceRecordFilter = "all";
  state.loading = true;
  render();
  await loadStudentKnowledgePractice();
  state.loading = false;
  render();
}

function openStudentSpecialTraining() {
  if (!state.activeStudentId || !state.studentKnowledge.kpUid) return;
  state.studentKnowledge.specialTrainingCount = 10;
  state.studentKnowledge.specialTrainingExcludeDone = true;
  state.studentKnowledge.specialTrainingOpen = true;
  render();
}

function closeStudentSpecialTraining() {
  if (state.studentKnowledge.specialTrainingLoading) return;
  state.studentKnowledge.specialTrainingOpen = false;
  render();
}

async function generateStudentSpecialTraining() {
  const knowledge = state.studentKnowledge;
  const selected = findNodeById(knowledge.treeNodes, knowledge.kpUid);
  const kpId = String(knowledge.kpUid || "").match(/(\d+)$/)?.[1] || "";
  if (!state.activeStudentId || !kpId) return;
  const countInput = document.querySelector("#studentSpecialTrainingCount");
  const excludeInput = document.querySelector("#studentSpecialTrainingExcludeDone");
  knowledge.specialTrainingCount = Math.max(1, Math.min(50, Number(countInput?.value || 10)));
  knowledge.specialTrainingExcludeDone = Boolean(excludeInput?.checked);
  knowledge.specialTrainingLoading = true;
  render();
  try {
    const payload = await request("/books/from_knowledge_point", {
      method: "POST",
      body: JSON.stringify({
        student_id: state.activeStudentId,
        knowledge_point_id: kpId,
        knowledge_point_name: selected?.name || selected?.title || kpId,
        limit: knowledge.specialTrainingCount,
        subject: studentKnowledgeSubjectName(),
        exclude_done: knowledge.specialTrainingExcludeDone,
        term: studentKnowledgeBookName(),
        status: "未复习",
      }),
    }).then(unwrap);
    knowledge.specialTrainingOpen = false;
    knowledge.notice = `已生成专项训练（${Number(payload?.count || knowledge.specialTrainingCount)}题）`;
    await loadPracticeBooks();
    window.setTimeout(() => {
      if (knowledge.notice) {
        knowledge.notice = "";
        render();
      }
    }, 2500);
  } catch (err) {
    state.error = err.message || String(err);
  } finally {
    knowledge.specialTrainingLoading = false;
    render();
  }
}

async function selectKp(id) {
  state.activeKpUid = String(id || "");
  state.wizard.kpUids = [state.activeKpUid].filter(Boolean);
  state.wizard.kpBookIds = state.activeKpUid && state.activeBookId
    ? { [state.activeKpUid]: String(state.activeBookId) }
    : {};
  state.expandedPracticeQid = "";
  state.practiceRecordFilter = "all";
  state.loading = true;
  render();
  await Promise.allSettled([loadClassStudentMasteryForActiveKp(), loadStudentMastery(), loadNodePracticeRecords(), loadStudentProfileSummary()]);
  state.loading = false;
  render();
}

async function previewRecommend() {
  const students = wizardTargetStudents();
  const retention = isRetentionWizard();
  const personalized = isPersonalizedWizard();
  if (!students.length || (!retention && !state.wizard.kpUids.length)) {
    state.error = retention ? "请先选择班级，再预览星火回望。" : "请先选择班级和知识点，再预览 AI 任务。";
    render();
    return;
  }
  state.loading = true;
  state.error = "";
  render();
  try {
    state.wizard.previewStudentId = "";
    const common = {
      subject_id: Number(state.activeSubjectId || state.teacher?.subject_id || 82),
      book_ids: wizardSelectedBookIds(),
      kp_uids: state.wizard.kpUids,
      questions_per_paper: Number(state.wizard.limit || 19),
      region_rule: "national1",
      older_than_days: Number(state.wizard.reviewOlderThanDays || 30),
      knowledge_limit: Number(state.wizard.reviewKnowledgeLimit || 8),
    };
    if (personalized) {
      state.data.recommendations = [];
      state.data.recommendationMeta = {
        endpoint: retention ? "/api/ai-learning/paper/retention/preview" : "/api/ai-learning/remedial/preview",
        mode: "个性化练习",
        studentCount: students.length,
        studentPapers: students.map((student) => {
          const studentId = getStudentId(student);
          return {
            studentId,
            studentName: getName(student),
            className: student.class_name || student.className || activeClass()?.name || "",
            layer: layerOf(student),
            questionCount: Number(state.wizard.limit || 19),
            paperCount: 1,
            sourceCounts: null,
            loaded: false,
          };
        }),
      };
    } else {
      const payload = await request("/ai-learning/test/preview", {
        method: "POST",
        // 组卷耗时随学生、知识点和题量增长，等待后端完成，不在浏览器端强制中断。
        timeoutMs: 0,
        body: JSON.stringify({
          ...common,
          student_id: Number(getStudentId(students[0])),
          test_mode: common.book_ids.length > 1 ? "two-books" : "one-book",
          exclude_practiced: false,
        }),
      });
      state.data.recommendations = await hydrateRecommendationQuestions(extractStudentPracticeQuestions(payload, "standardized"));
      state.data.recommendationMeta = {
        endpoint: "/api/ai-learning/test/preview",
        mode: "规范化练习",
        studentCount: students.length,
      };
    }
    state.wizardStep = 5;
  } catch (err) {
    state.error = err.message || String(err);
  } finally {
    state.loading = false;
    render();
  }
}

async function fetchWizardStudentSelection(student, { hydrate = true } = {}) {
  const id = String(getStudentId(student));
  const retention = isRetentionWizard();
  const payload = await request(retention ? "/ai-learning/paper/retention/preview" : "/ai-learning/remedial/preview", {
      method: "POST",
      timeoutMs: 0,
      body: JSON.stringify({
        subject_id: Number(state.activeSubjectId || state.teacher?.subject_id || 82),
        book_ids: wizardSelectedBookIds(),
        kp_uids: state.wizard.kpUids,
        questions_per_paper: Number(state.wizard.limit || 19),
        region_rule: "national1",
        student_id: Number(id),
        paper_count: 1,
        auto_expand: false,
        older_than_days: Number(state.wizard.reviewOlderThanDays || 30),
        knowledge_limit: Number(state.wizard.reviewKnowledgeLimit || 8),
      }),
  });
  const previewData = unwrap(payload) || {};
  const selected = extractStudentPracticeQuestions(payload, "personalized").map((question) => ({
    ...question,
    student_id: id,
    student_name: getName(student),
  }));
  const questions = hydrate ? await hydrateRecommendationQuestions(selected) : selected;
  if (!questions.length) throw new Error(`${getName(student)} 未选出可用题目`);
  return { id, previewData, questions };
}

async function fetchWizardStudentSelectionBatch(students) {
  const rows = Array.from(students || []).slice(0, 10);
  if (isRetentionWizard()) {
    return Promise.all(rows.map((student) => fetchWizardStudentSelection(student, { hydrate: false })));
  }
  const payload = await request("/ai-learning/remedial/preview-batch", {
    method: "POST",
    timeoutMs: 0,
    body: JSON.stringify({
      subject_id: Number(state.activeSubjectId || state.teacher?.subject_id || 82),
      book_ids: wizardSelectedBookIds(),
      kp_uids: state.wizard.kpUids,
      questions_per_paper: Number(state.wizard.limit || 19),
      region_rule: "national1",
      student_ids: rows.map((student) => Number(getStudentId(student))),
      paper_count: 1,
      auto_expand: false,
    }),
  });
  const batch = unwrap(payload) || {};
  const studentById = new Map(rows.map((student) => [String(getStudentId(student)), student]));
  return safeArray(batch.students).map((previewData) => {
    const id = String(previewData.student_id || previewData?.plan?.student_id || "");
    const student = studentById.get(id);
    const questions = extractStudentPracticeQuestions(previewData, "personalized").map((question) => ({
      ...question,
      student_id: id,
      student_name: getName(student),
    }));
    if (!student || !questions.length) throw new Error(`${getName(student)} 未选出可用题目`);
    return { id, previewData, questions };
  });
}

function applyWizardStudentSelection(result) {
  const meta = state.data.recommendationMeta || {};
  const paper = safeArray(meta.studentPapers).find((item) => String(item.studentId) === result.id);
  state.data.recommendations = [
    ...state.data.recommendations.filter((question) => String(question.student_id) !== result.id),
    ...result.questions,
  ];
  if (!paper) return;
  const sourceCounts = result.questions.reduce((counts, question) => {
    const source = question.selection_source || "mastery";
    counts[source] = Number(counts[source] || 0) + 1;
    return counts;
  }, {});
  Object.assign(paper, {
    loaded: true,
    error: "",
    questionCount: result.questions.length,
    paperCount: new Set(result.questions.map((question) => question.paper_title || "个性化练习卷")).size || 1,
    sourceCounts,
    personalization: result.previewData?.plan?.personalization || {},
  });
}

async function openWizardStudentPaper(studentId) {
  const id = String(studentId || "");
  const meta = state.data.recommendationMeta || {};
  const paper = safeArray(meta.studentPapers).find((item) => String(item.studentId) === id);
  const student = classStudents().find((item) => getStudentId(item) === id);
  if (!paper || !student) return;
  if (paper.loaded) {
    state.wizard.previewStudentId = id;
    render();
    return;
  }
  state.loading = true;
  state.error = "";
  render();
  try {
    const result = await fetchWizardStudentSelection(student);
    applyWizardStudentSelection(result);
    state.wizard.previewStudentId = id;
  } catch (err) {
    paper.error = err.message || String(err);
    state.error = paper.error;
  } finally {
    state.loading = false;
    render();
  }
}

function wizardTargetStudents() {
  const students = classStudents();
  if (state.wizard.scope === "A 层学生") return students.filter((student) => layerOf(student).startsWith("A 层"));
  if (state.wizard.scope === "B 层学生") return students.filter((student) => layerOf(student).startsWith("B 层"));
  if (state.wizard.scope === "C 层学生") return students.filter((student) => layerOf(student).startsWith("C 层"));
  return students;
}

function wizardSelectedBookIds() {
  const selected = new Set(state.wizard.kpUids);
  const ids = [...selected]
    .map((uid) => state.wizard.kpBookIds?.[uid])
    .filter(Boolean)
    .map(String);
  if (!ids.length && state.activeBookId) ids.push(String(state.activeBookId));
  return [...new Set(ids)];
}

function extractStudentPracticeQuestions(payload, mode) {
  const data = unwrap(payload) || {};
  const papers = mode === "personalized"
    ? safeArray(data?.plan?.papers)
    : safeArray(data?.paper_units);
  return papers.flatMap((paper) => safeArray(paper?.selected_questions).map((question) => ({
    ...question,
    paper_id: question.canonical_paper_id
      || question.canonicalPaperId
      || question.paper_id
      || question.paperId
      || question.source_paper_id
      || question.sourcePaperId
      || paper?.canonical_paper_id
      || paper?.paper_id
      || "",
    paper_title: paper?.title || "",
    practice_mode: mode,
  })));
}

async function hydrateRecommendationQuestions(rows) {
  const questions = safeArray(rows);
  const sources = [...new Map(questions.map((question) => {
    const qid = String(question.qid || question.question_id || question.questionId || "").trim();
    const paperId = String(
      question.canonical_paper_id
      || question.canonicalPaperId
      || question.paper_id
      || question.paperId
      || question.source_paper_id
      || question.sourcePaperId
      || "",
    ).trim();
    return [`${paperId}|${qid}`, { qid, paperId }];
  }).filter(([, source]) => source.qid)).values()];
  const missingSources = sources.filter(({ qid, paperId }) => !state.data.questionCache[`${paperId}|${qid}`]?.data);
  await Promise.allSettled(missingSources.map(async ({ qid, paperId }) => {
    const params = new URLSearchParams({ qid });
    if (paperId) params.set("paper_id", paperId);
    const payload = await request(`/questions/by_qid?${params.toString()}`, { timeoutMs: 30000 }).then(unwrap);
    state.data.questionCache[`${paperId}|${qid}`] = { loading: false, data: payload };
  }));
  return questions.map((question) => {
    const qid = String(question.qid || question.question_id || question.questionId || "");
    const paperId = String(
      question.canonical_paper_id
      || question.canonicalPaperId
      || question.paper_id
      || question.paperId
      || question.source_paper_id
      || question.sourcePaperId
      || "",
    );
    const detail = state.data.questionCache[`${paperId}|${qid}`]?.data || {};
    return {
      ...question,
      ...detail,
      qid: detail.qid || question.qid || question.question_id || question.questionId,
      paper_id: detail.canonical_paper_id
        || detail.canonicalPaperId
        || detail.paper_id
        || detail.paperId
        || detail.source_paper_id
        || detail.sourcePaperId
        || paperId,
      paper_title: question.paper_title || detail.paper_title || "",
      practice_mode: question.practice_mode,
      selection_source: question.selection_source,
      student_id: question.student_id,
      student_name: question.student_name,
      type: detail.type || detail.question_type || question.type || question.question_type,
    };
  });
}

async function loadAiTasks(showLoading = false) {
  if (showLoading) {
    state.loading = true;
    render();
  }
  try {
    const params = new URLSearchParams();
    if (state.activeClassId) params.set("class_id", state.activeClassId);
    const payload = await request(`/ai-learning/teacher/tasks?${params.toString()}`, { timeoutMs: 15000 }).then(unwrap);
    state.data.aiTasks = safeArray(payload?.tasks || payload);
  } catch (err) {
    state.error = err.message || String(err);
  } finally {
    if (showLoading) state.loading = false;
    render();
  }
}

function compactPublishQuestion(question) {
  return {
    qid: question.qid || question.question_id || question.questionId,
    type: question.type || question.question_type || question.qtype || "",
    paper_id: question.canonical_paper_id
      || question.canonicalPaperId
      || question.paper_id
      || question.paperId
      || question.source_paper_id
      || question.sourcePaperId
      || "",
  };
}

async function publishWizardTask() {
  const students = wizardTargetStudents();
  if (!students.length) {
    state.error = "当前范围内没有可推送的学生。";
    render();
    return;
  }
  const personalized = isPersonalizedWizard();
  state.publish.busy = true;
  state.publish.action = "push";
  state.publish.message = personalized
    ? "正在生成尚未预览的个性化试卷并推送，请稍候..."
    : "正在向学生端推送统一试卷...";
  state.error = "";
  render();
  try {
    if (personalized) {
      const missingStudents = students.filter((student) => {
        const id = getStudentId(student);
        return !state.data.recommendations.some((question) => String(question.student_id) === String(id));
      });
      if (missingStudents.length) {
        const batchCount = Math.ceil(missingStudents.length / 10);
        for (let offset = 0; offset < missingStudents.length; offset += 10) {
          const batchIndex = Math.floor(offset / 10) + 1;
          const batchStudents = missingStudents.slice(offset, offset + 10);
          state.publish.message = `正在进行第 ${batchIndex}/${batchCount} 批矩阵选题（本批 ${batchStudents.length} 人）...`;
          render();
          const selections = await fetchWizardStudentSelectionBatch(batchStudents);
          if (selections.length !== batchStudents.length) {
            throw new Error("批量选题返回人数不完整，未执行数据库写入");
          }
          selections.forEach(applyWizardStudentSelection);
        }
      }
    }
    const studentQuestions = {};
    if (personalized) {
      students.forEach((student) => {
        const id = getStudentId(student);
        const rows = state.data.recommendations.filter((question) => String(question.student_id) === String(id));
        if (rows.length) studentQuestions[id] = rows.map(compactPublishQuestion);
      });
      if (Object.keys(studentQuestions).length !== students.length) {
        throw new Error("部分学生未选出完整试卷，未执行数据库写入");
      }
      state.publish.message = "全班选题完成，正在一次性写入并推送...";
      render();
    }
    const payload = await request("/ai-learning/teacher/tasks", {
      method: "POST",
      // 发布可能需要为整班补齐个性化试卷，持续等待后端明确返回成功或失败。
      timeoutMs: 0,
      body: JSON.stringify({
        class_id: Number(state.activeClassId || 0),
        subject_id: Number(state.activeSubjectId || state.teacher?.subject_id || 82),
        title: `${state.wizard.type}-${activeBookName() || "当前课本"}`,
        task_type: state.wizard.type,
        scope: state.wizard.scope,
        practice_mode: wizardPracticeMode(),
        question_mode: state.wizard.questionMode,
        kp_uids: state.wizard.kpUids,
        book_ids: wizardSelectedBookIds(),
        limit: Number(state.wizard.limit || 19),
        review_older_than_days: Number(state.wizard.reviewOlderThanDays || 30),
        review_knowledge_limit: Number(state.wizard.reviewKnowledgeLimit || 8),
        student_ids: students.map((student) => Number(getStudentId(student))),
        // 个性化试卷已在写事务开始前全部选完，这里只提交最终题目清单。
        questions: state.data.recommendations.map(compactPublishQuestion),
        student_questions: studentQuestions,
      }),
    }).then(unwrap);
    state.publish.taskId = String(payload?.task_id || "");
    state.publish.message = `已推送给 ${Number(payload?.student_count || students.length)} 名学生，可下载 PDF 压缩包。`;
    await loadAiTasks(false);
  } catch (err) {
    state.error = err.message || String(err);
    state.publish.message = "推送失败，请检查题目是否已完整生成后重试。";
  } finally {
    state.publish.busy = false;
    state.publish.action = "";
    render();
  }
}

async function downloadAiTaskZip(taskId) {
  const id = String(taskId || state.publish.taskId || "");
  if (!id) return;
  state.publish.busy = true;
  state.publish.action = "download";
  state.publish.downloadingTaskId = id;
  state.publish.message = "正在生成学生 PDF 压缩包...";
  state.error = "";
  render();
  try {
    const response = await fetch(apiUrl(`/ai-learning/teacher/tasks/${encodeURIComponent(id)}/pdf-zip`), {
      headers: { Accept: "application/zip", ...(state.token ? { Authorization: `Bearer ${state.token}` } : {}) },
    });
    if (!response.ok) {
      const payload = await response.json().catch(() => ({}));
      throw new Error(payload?.detail || payload?.error || `PDF 压缩包 HTTP ${response.status}`);
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `AI任务-${id}-学生试卷.zip`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1500);
    state.publish.message = "PDF 压缩包已生成并开始下载。";
  } catch (err) {
    state.error = err.message || String(err);
    state.publish.message = "PDF 压缩包生成失败。";
  } finally {
    state.publish.busy = false;
    state.publish.action = "";
    state.publish.downloadingTaskId = "";
    render();
  }
}

async function deleteAiTask(taskId) {
  const id = String(taskId || "");
  if (!id || !window.confirm("删除后将同时撤回学生端对应练习，确定删除这个任务吗？")) return;
  state.publish.busy = true;
  state.publish.action = "delete";
  render();
  try {
    await request(`/ai-learning/teacher/tasks/${encodeURIComponent(id)}`, { method: "DELETE", timeoutMs: 30000 });
    if (String(state.publish.taskId) === id) state.publish.taskId = "";
    state.publish.message = "任务已删除，学生端对应练习已撤回。";
    await loadAiTasks(false);
  } catch (err) {
    state.error = err.message || String(err);
  } finally {
    state.publish.busy = false;
    state.publish.action = "";
    render();
  }
}

function render() {
  if (!state.token || !state.teacher) {
    app.innerHTML = loginView();
    bindLogin();
    return;
  }
  app.innerHTML = shellView();
  bindShell();
  window.MathJax?.typesetPromise?.([app]).catch(() => {});
}

function openBindSchoolFromTop() {
  const openModal = () => {
    state.setup.isSchoolModalOpen = true;
    render();
    window.setTimeout(() => document.querySelector("#setupSchoolName")?.focus(), 50);
  };
  if (state.route !== "manage") {
    location.hash = "manage";
    window.setTimeout(openModal, 100);
    return;
  }
  openModal();
}

function closeSchoolModal() {
  state.setup.isSchoolModalOpen = false;
  state.setup.schoolCandidates = [];
  state.setup.schoolCandidateName = "";
  render();
}

function loginView() {
  const isRegister = state.authMode === "register";
  const rememberedUsername = localStorage.getItem(LAST_LOGIN_ACCOUNT_KEY) || "";
  return `
    <main class="login-shell">
      <section class="auth-hero" aria-label="AI新苗教师端介绍">
        <div class="auth-brand-lockup">
          <h1><span>AI新苗</span><span>教师端</span></h1>
          <div class="auth-brand-logo">
            <img src="/teacher/ai-xinmiao-logo.png" alt="AI新苗教师端">
          </div>
        </div>
        <p>用独立教师账号进入系统；关联学校和班级后，可同步学生与学情数据。</p>
        <div class="auth-hero-points" aria-label="教师端功能">
          <span>学生画像</span>
          <span>知识图谱</span>
          <span>学业规划</span>
          <span>班级管理</span>
          <span>自建题库</span>
        </div>
      </section>
      <section class="login-panel">
        <div class="auth-panel-head">
          <h2>${isRegister ? "注册账号" : "账号登录"}</h2>
          <p>${isRegister ? "创建教师账号后即可进入系统。" : "登录后可关联学校、班级与学生数据。"}</p>
        </div>
        <div class="auth-mode-switch" role="tablist" aria-label="教师账号登录与注册">
          <button type="button" role="tab" aria-selected="${!isRegister}" class="${!isRegister ? "is-active" : ""}" data-auth-mode="login">登录</button>
          <button type="button" role="tab" aria-selected="${isRegister}" class="${isRegister ? "is-active" : ""}" data-auth-mode="register">注册</button>
        </div>
        ${state.error ? `<div class="alert danger">${esc(state.error)}</div>` : ""}
        <form class="login-form" id="${isRegister ? "registerForm" : "loginForm"}">
          ${isRegister ? `<label>显示名称<input name="name" autocomplete="name" placeholder="可填真实姓名或昵称"></label>` : ""}
          <label class="required-field">${isRegister ? "账号" : "教师账号"}<input name="username" autocomplete="username" value="${isRegister ? "" : esc(rememberedUsername)}" placeholder="${isRegister ? "请输入手机号或自定义账号" : "教师编号、手机号或自定义账号"}" required></label>
          <label class="required-field">密码<input name="password" type="password" autocomplete="${isRegister ? "new-password" : "current-password"}" placeholder="${isRegister ? "至少 6 位" : "请输入密码"}" required></label>
          ${isRegister ? `<p class="auth-note">注册后系统会先创建一个默认学校；后续可在学校设置中关联真实学校。</p>` : ""}
          ${isRegister ? "" : `<label class="auth-remember"><input name="remember" type="checkbox" checked>记住账号</label>`}
          <button class="btn primary wide" type="submit" ${state.loading ? "disabled" : ""}>${state.loading ? "处理中..." : isRegister ? "注册并进入" : "登录"}</button>
        </form>
        <div class="auth-linkline">
          ${isRegister ? `已有账号？<button type="button" data-auth-mode="login">返回登录</button>` : `还没有账号？<button type="button" data-auth-mode="register">立即注册</button>`}
        </div>
      </section>
    </main>
  `;
}

function shellView() {
  const module = activeModule();
  const linkedSchoolName = String(state.teacher?.school_name || "").trim();
  const topSchoolName = linkedSchoolName || "未关联学校";
  return `
    <div class="app-shell">
      <aside class="sidebar">
        <div class="sidebar-brand">
          <div class="brand-mark small">校</div>
          <div>
            <strong>学校端</strong>
            <span>${esc(state.teacher?.name || "教师")} · ${esc(state.teacher?.teacher_code || "教师账号")}</span>
          </div>
        </div>
        <nav>${MODULES.map((item) => `<button data-route="${item.id}" class="${state.route === item.id ? "is-active" : ""}"><span>${item.label}</span></button>`).join("")}</nav>
      </aside>
      <main class="main">
        <header class="topbar">
          <div class="topbar-copy">
            <h1>${esc(module.label)}</h1>
            <p>${esc(module.subtitle)}</p>
          </div>
          <div class="top-actions">
            <span class="top-school-name">${esc(topSchoolName)}</span>
            <div class="top-filters">
              ${classSelect()}
              ${subjectSelect()}
            </div>
            <div class="top-system-actions">
              <button class="btn" id="logoutBtn">退出</button>
            </div>
          </div>
        </header>
        ${state.error ? `<div class="page-alert danger">${esc(state.error)}</div>` : ""}
        ${state.loading ? `<div class="page-alert">正在加载后端数据...</div>` : ""}
        ${pageView()}
        ${state.route === "manage" ? schoolBindModal() : ""}
        ${state.route === "questionbank" ? questionBankOperationModal() : ""}
      </main>
    </div>
  `;
}

function pageView() {
  if (state.route === 'feedback') return feedbackView();
  if (state.route === "student") return studentView();
  if (state.route === "homework") return homeworkView();
  if (state.route === "questionbank") return questionBankView();
  if (state.route === "manage") return manageView();
  if (state.knowledgeTrainingOpen) return `<div class="panel-actions"><button class="btn" id="closeKnowledgeTrainingBtn">返回知识图谱</button><strong>班级专项训练</strong></div>${aiView()}`;
  return knowledgeView();
}

function dashboardView() {
  const students = classStudents();
  const weakStudents = students.filter((s) => layerOf(s).startsWith("C"));
  const classAvg = nullableNumber(state.data.classMasterySummary?.class_avg);
  return `
    <section class="content-grid cols-4">
      ${statCard("任教班级", state.data.classes.length, "已接入班级列表")}
      ${statCard("当前班级学生", students.length, "可进入学生画像")}
      ${statCard("班级平均掌握", pctOrEmpty(classAvg), "后端掌握度引擎口径")}
      ${statCard("重点关注", weakStudents.length, "成绩下滑 / 薄弱 / 未完成")}
    </section>
    <section class="content-grid cols-2">
      <article class="panel">
        <div class="panel-head"><h2>今日待办</h2><button class="btn primary small" data-route="ai">新建 AI 任务</button></div>
        <div class="todo-list">
          ${todo("查看班级诊断报告", "函数与导数模块掌握度低于 65%", "报告", "warn")}
          ${todo("发布补差练习", `${weakStudents.length || 3} 名学生建议进入基础回补`, "可下发", "danger")}
          ${todo("跟进未完成作业", `${state.data.practiceBooks.length ? "已有练习本数据" : "等待后端任务表接入"}`, "跟进", "gray")}
          ${todo("课堂讲评建议", "优先讲解导数几何意义与圆锥曲线离心率", "课堂", "ok")}
        </div>
      </article>
      <article class="panel">
        <div class="panel-head"><h2>班级概况</h2><button class="btn small" data-route="class">进入班级学情</button></div>
        <div class="overview-stack">
          ${overviewRow("练习完成率", "64%", 64)}
          ${overviewRow("平均正确率", pct(classAvg || 0.71), Number(classAvg || 0.71) * 100)}
          ${overviewRow("薄弱知识点覆盖", "5 个模块", 58)}
          ${overviewRow("重点学生干预", `${weakStudents.length || 3} 人`, 42)}
        </div>
      </article>
      <article class="panel">
        <div class="panel-head"><h2>薄弱知识点提醒</h2><button class="btn small" data-route="knowledge">看图谱</button></div>
        ${knowledgeCards(flattenKps(state.data.classKnowledge.length ? state.data.classKnowledge : state.data.knowledgeRoots).slice(0, 5))}
      </article>
      <article class="panel">
        <div class="panel-head"><h2>重点学生提醒</h2><button class="btn small" data-route="student">看学生</button></div>
        ${studentList(weakStudents.length ? weakStudents : students.slice(0, 5), true)}
      </article>
    </section>
  `;
}

function classView() {
  const students = classStudents();
  const groups = {
    "A 层 · 拔高突破": students.filter((s) => layerOf(s).startsWith("A")),
    "B 层 · 稳定提升": students.filter((s) => layerOf(s).startsWith("B")),
    "C 层 · 基础补弱": students.filter((s) => layerOf(s).startsWith("C")),
  };
  return `
    <section class="content-grid cols-3">
      ${layerCard("A 层 · 拔高突破", groups["A 层 · 拔高突破"])}
      ${layerCard("B 层 · 稳定提升", groups["B 层 · 稳定提升"])}
      ${layerCard("C 层 · 基础补弱", groups["C 层 · 基础补弱"])}
    </section>
    <section class="content-grid cols-2">
      <article class="panel">
        <div class="panel-head"><h2>知识点掌握分析</h2>${kpSelect()}</div>
        ${knowledgeTable(flattenKps(state.data.classKnowledge.length ? state.data.classKnowledge : state.data.knowledgeRoots).slice(0, 12))}
      </article>
      <article class="panel">
        <div class="panel-head"><h2>班级教学建议</h2><button class="btn primary small" data-route="ai">生成练习</button></div>
        <div class="advice-list">
          ${advice("课堂重讲", "先处理掌握度低于 60% 的知识点，建议安排 15 分钟概念复盘。")}
          ${advice("分层作业", "A 层增加综合迁移题，B 层做稳定性训练，C 层回补基础概念。")}
          ${advice("学生干预", "对连续下滑或未完成作业学生加教师关注标签，进入学生画像记录。")}
        </div>
      </article>
    </section>
  `;
}

function knowledgeView() {
  const kps = flattenKps(state.data.classKnowledge.length ? state.data.classKnowledge : state.data.knowledgeRoots);
  const selected = kps.find((kp) => kp.id === state.activeKpUid) || kps[0];
  const classRows = classStudents();
  const rankingRows = knowledgeStudentRanking();
  const summary = state.data.classMasterySummary;
  const measuredCount = Number(summary?.measured_count ?? rankingRows.filter((row) => row.mastery !== null).length);
  const mastery = measuredCount ? nullableNumber(summary?.class_avg) : null;
  return `
    <section class="content-grid knowledge-page">
      ${knowledgeScopePanel(kps.length)}
      <div class="knowledge-layout">
      <article class="panel knowledge-card">
        <div class="panel-head knowledge-card-head">
          <div>
            <h2>知识结构</h2>
            <p>章 → 节 → 小节，点击节点查看学生掌握排名</p>
          </div>
          <span class="book-pill">${esc(activeBookName() || "未选择课本")}</span>
        </div>
        <div class="tree-shell">
          <div class="knowledge-tree-clone">
            ${visibleKnowledgeRows(state.data.classKnowledge.length ? state.data.classKnowledge : state.data.knowledgeRoots).map((kp) => classKnowledgeTreeRow(kp)).join("")}
          </div>
        </div>
      </article>
      <article class="panel knowledge-card">
        <div class="panel-head knowledge-card-head">
          <div>
            <h2>学生掌握度排名</h2>
            <p class="muted">当前节点：${esc(selected?.name || "知识点")}，点击学生进入学生画像</p>
          </div>
          <button class="btn primary small" id="openKnowledgeTrainingBtn">专项练习</button>
        </div>
        <div class="content-grid cols-3 compact knowledge-rank-summary">
          ${statCard("班级正确率", pctOrEmpty(mastery), `${measuredCount} 人有练习数据 / ${classRows.length} 人`)}
          ${statCard("A/B/C 对比", layerSummaryText(selected, rankingRows), "三类学生掌握度")}
          ${statCard("推荐题量", state.wizard.limit, "按当前薄弱生成")}
        </div>
        ${studentMasteryRankingTable(rankingRows)}
      </article>
      </div>
    </section>
  `;
}

function knowledgeScopePanel(nodeCount) {
  const books = state.data.books;
  const selectedBook = activeBookName() || "未选择课本";
  return `
    <article class="scope-panel school-scope-panel">
      <div class="scope-controls">
        <div class="scope-row">
          <div class="scope-label">
            <span>课本</span>
            <small>切换教材结构</small>
          </div>
          <div class="scope-options scope-options--books">
            ${
              books.length
                ? books.map((item) => `<button type="button" class="scope-chip scope-chip--book ${String(item.id) === String(state.activeBookId) ? "is-active" : ""}" data-book-id="${esc(item.id)}">${esc(item.name)}</button>`).join("")
                : `<span class="muted">暂无课本数据</span>`
            }
          </div>
        </div>
      </div>
      <div class="scope-current">
        <span>当前范围</span>
        <strong>${esc(activeSubjectName())} · ${esc(selectedBook)}</strong>
        <small>${nodeCount} 个知识节点</small>
      </div>
    </article>
  `;
}

function visibleKnowledgeRows(nodes, depth = 0, out = []) {
  for (const node of safeArray(nodes)) {
    const id = String(node.id || node.uid || node.kp_uid || node.kpUid || "");
    const name = String(node.name || node.title || node.kp_name || node.kpName || "");
    if (id || name) out.push({ id, name, depth, raw: node });
    if (id && state.collapsedKpIds.has(id)) continue;
    visibleKnowledgeRows(node.children || [], depth + 1, out);
  }
  return out;
}

function classKnowledgeTreeRow(kp) {
  const hasChildren = safeArray(kp.raw?.children).length > 0;
  const collapsed = state.collapsedKpIds.has(kp.id);
  return `
    <div class="knowledge-tree-node ${hasChildren ? "knowledge-tree-node--branch" : "knowledge-tree-node--leaf"}">
      <span class="ant-tree-indent">${Array.from({ length: kp.depth }, () => `<span class="ant-tree-indent-unit"></span>`).join("")}</span>
      <button type="button" class="ant-tree-switcher" data-toggle-kp="${esc(kp.id)}" ${hasChildren ? `aria-label="${collapsed ? "展开" : "收起"}${esc(kp.name)}"` : "disabled aria-hidden=\"true\""}>
        ${treeLineIcon(hasChildren ? (collapsed ? "plus" : "minus") : "file")}
      </button>
      <button class="ant-tree-node-content-wrapper ${kp.id === state.activeKpUid ? "ant-tree-node-selected" : ""}" data-kp="${esc(kp.id)}">
        <span class="ant-tree-title">
          <span class="tree-title ${kp.id === state.activeKpUid ? "tree-title--selected" : ""} ${hasChildren ? "" : "tree-title--leaf"}">
            <span class="tree-name" title="${esc(kp.name)}">${esc(kp.name)}</span>
            ${layerMasteryBadges(kp)}
          </span>
        </span>
      </button>
    </div>
  `;
}

function treeLineIcon(kind) {
  const paths = {
    minus: `<path d="M328 544h368c4.4 0 8-3.6 8-8v-48c0-4.4-3.6-8-8-8H328c-4.4 0-8 3.6-8 8v48c0 4.4 3.6 8 8 8z"></path><path d="M880 112H144c-17.7 0-32 14.3-32 32v736c0 17.7 14.3 32 32 32h736c17.7 0 32-14.3 32-32V144c0-17.7-14.3-32-32-32zm-40 728H184V184h656v656z"></path>`,
    plus: `<path d="M328 544h152v152c0 4.4 3.6 8 8 8h48c4.4 0 8-3.6 8-8V544h152c4.4 0 8-3.6 8-8v-48c0-4.4-3.6-8-8-8H544V328c0-4.4-3.6-8-8-8h-48c-4.4 0-8 3.6-8 8v152H328c-4.4 0-8 3.6-8 8v48c0 4.4 3.6 8 8 8z"></path><path d="M880 112H144c-17.7 0-32 14.3-32 32v736c0 17.7 14.3 32 32 32h736c17.7 0 32-14.3 32-32V144c0-17.7-14.3-32-32-32zm-40 728H184V184h656v656z"></path>`,
    file: `<path d="M854.6 288.6L639.4 73.4c-6-6-14.1-9.4-22.6-9.4H192c-17.7 0-32 14.3-32 32v832c0 17.7 14.3 32 32 32h640c17.7 0 32-14.3 32-32V311.3c0-8.5-3.4-16.7-9.4-22.7zM790.2 326H602V137.8L790.2 326zm1.8 562H232V136h302v216a42 42 0 0042 42h216v494z"></path>`,
  };
  return `<span role="img" aria-hidden="true" class="anticon ant-tree-switcher-line-icon tree-line-icon tree-line-icon--${kind}"><svg viewBox="64 64 896 896" focusable="false" data-icon="${kind === "file" ? "file" : `${kind}-square`}" width="1em" height="1em" fill="currentColor" aria-hidden="true">${paths[kind]}</svg></span>`;
}

function layerMasteryValues(kp) {
  const values = state.data.classMasterySummary?.layer_avg || kp?.raw?.layer_avg || {};
  const counts = state.data.classMasterySummary?.layer_count || kp?.raw?.layer_count;
  const measured = state.data.classMasterySummary?.measured_count;
  return Object.fromEntries(["A", "B", "C"].map((key) => [key,
    measured === 0 || counts?.[key] === 0 ? null : nullableNumber(values[key])
  ]));
}

function layerMasteryBadges(kp) {
  const values = layerMasteryValues(kp);
  return `<span class="tree-meta"><span class="score-chip score-chip--strong">A ${pctOrEmpty(values.A)}</span><span class="score-chip score-chip--risk">B ${pctOrEmpty(values.B)}</span><span class="score-chip score-chip--weak">C ${pctOrEmpty(values.C)}</span></span>`;
}

function layerSummaryText(kp, rows = []) {
  const values = layerMasteryValues(kp);
  return `A ${pctOrEmpty(values.A)} / B ${pctOrEmpty(values.B)} / C ${pctOrEmpty(values.C)}`;
}

function knowledgeStudentRanking() {
  const byId = new Map(state.data.classMastery.map((row) => [String(row.student_id || row.studentId), row]));
  const rows = classStudents().map((student) => {
    const id = getStudentId(student);
    const masteryRow = byId.get(id);
    const mastery = masteryRow?.mastery === null || masteryRow?.mastery === undefined || masteryRow?.mastery === "" ? null : Number(masteryRow.mastery);
    return {
      ...student,
      mastery,
      wrongRatio: mastery === null || !Number.isFinite(mastery) ? null : Math.max(0, Math.min(1, 1 - mastery)),
      name: masteryRow?.student_name || getName(student),
    };
  });
  return rows.sort((a, b) => Number(b.mastery ?? -1) - Number(a.mastery ?? -1)).slice(0, 20);
}

function studentMasteryRankingTable(rows) {
  if (!rows.length) return empty("暂无学生掌握度数据");
  return `<table class="data-table student-ranking-table"><thead><tr><th>排名</th><th>学生</th><th>掌握度</th><th>层级</th><th>操作</th></tr></thead><tbody>${rows.map((row, index) => `
    <tr>
      <td>${index + 1}</td>
      <td><b>${esc(getName(row))}</b><span>${esc(row.class_name || row.className || "")}</span></td>
      <td><strong>${pctOrEmpty(row.mastery)}</strong><div class="progress"><i style="width:${row.mastery === null || !Number.isFinite(Number(row.mastery)) ? 0 : Math.max(4, Number(row.mastery) * 100)}%"></i></div></td>
      <td><span class="tag ${layerTone(layerOf(row))}">${layerOf(row)}</span></td>
      <td><button class="btn small" data-student-route="${esc(getStudentId(row))}">查看画像</button></td>
    </tr>
  `).join("")}</tbody></table>`;
}

function studentKnowledgeGraphView(student, showOverview = true) {
  const knowledge = state.studentKnowledge;
  const studentTree = knowledge.treeNodes;
  const studentKps = flattenKps(studentTree);
  const visibleStudentKps = visibleStudentKnowledgeRows(studentTree);
  const books = knowledge.books;
  const selected = studentKps.find((kp) => kp.id === knowledge.kpUid) || studentKps[0];
  const mineRaw = selected?.raw?.mastery ?? selected?.raw?.mastery_score ?? null;
  const classAvgRaw = selected?.raw?.avg ?? selected?.raw?.class_avg ?? selected?.raw?.classAvg ?? null;
  const mine = mineRaw === null || mineRaw === undefined || mineRaw === "" ? null : Number(mineRaw);
  const classAvg = classAvgRaw === null || classAvgRaw === undefined || classAvgRaw === "" ? null : Number(classAvgRaw);
  const selectedPracticeCount = Number(selected?.raw?.practice_count || 0);
  const rootMine = nullableNumber(knowledge.treeRoot?.mastery ?? knowledge.treeRoot?.mastery_score ?? knowledge.treeRoot?.rate);
  const rootClassAvg = nullableNumber(knowledge.treeRoot?.avg ?? knowledge.treeRoot?.class_avg ?? knowledge.treeRoot?.classAvg);
  const weakCount = studentKps.filter((kp) => kp.raw.is_weak === true).length;
  const visiblePracticeRecords = filteredStudentKnowledgePracticeRecords();
  const scopeTitle = [studentKnowledgeSubjectName(), studentKnowledgeBookName()].filter(Boolean).join(" · ") || "请选择范围";
  return `
    <div class="student-knowledge-graph">
      <article class="scope-panel student-knowledge-scope">
        <div class="scope-controls">
          <div class="scope-row">
            <div class="scope-label"><span>学科</span><small>选择学习方向</small></div>
            <div class="scope-options">
              ${STUDENT_KNOWLEDGE_SUBJECTS.map((item) => `<button type="button" class="scope-chip ${item.id === String(knowledge.subjectId) ? "is-active" : ""}" data-student-knowledge-subject="${item.id}">${item.name}</button>`).join("")}
            </div>
          </div>
          <div class="scope-row">
            <div class="scope-label"><span>课本</span><small>切换教材结构</small></div>
            <div class="scope-options scope-options--books">
              ${books.length
                ? books.map((book) => `<button type="button" class="scope-chip scope-chip--book ${String(book.id) === String(knowledge.bookId) ? "is-active" : ""}" data-student-knowledge-book="${esc(book.id)}">${esc(book.name)}</button>`).join("")
                : `<span class="muted">该学科暂无课本</span>`}
            </div>
          </div>
        </div>
        <div class="scope-current"><span>当前范围</span><strong>${esc(scopeTitle)}</strong><small>${studentKps.length} 个知识节点</small></div>
      </article>
      <div class="student-knowledge-metrics">
        ${studentKnowledgeMetric("我的掌握", Number(knowledge.treeRoot?.practice_count || knowledge.bookPracticeTotal) > 0 && rootMine !== null ? pct(rootMine) : "未练习", "当前课本加权")}
        ${studentKnowledgeMetric("班级均值", pctOrEmpty(rootClassAvg), "同课本对照")}
        ${studentKnowledgeMetric("薄弱节点", `${weakCount}/${studentKps.length}`, "薄弱节点数 / 总节点数")}
        ${studentKnowledgeMetric("练习总览", `${knowledge.bookPracticeCorrect}/${knowledge.bookPracticeTotal}`, "答对题数 / 总做题量")}
      </div>
      <div class="student-archive-knowledge-layout">
        <section class="student-archive-panel student-archive-panel--tree">
          <header class="student-archive-panel-head">
            <div><h3>知识结构</h3><p>书 → 章 → 节，点击节点查看练习记录</p></div>
            <span class="book-pill">${esc(studentKnowledgeBookName() || "未选择课本")}</span>
          </header>
          <div class="student-archive-tree-shell"><div class="student-kp-tree">${visibleStudentKps.length ? visibleStudentKps.slice(0, 120).map((kp) => studentKnowledgeNode(kp)).join("") : empty("暂无知识点数据")}</div></div>
        </section>
        <section class="student-archive-panel student-archive-panel--detail">
          <header class="student-archive-panel-head">
            <div><h3>${esc(selected?.name || "选择一个知识点")}</h3><p>${selected ? "节点掌握情况与练习记录" : "从左侧知识结构中选择节点后查看明细"}</p></div>
            ${selected ? `<button class="btn primary small" data-student-special-training>专项训练</button>` : ""}
          </header>
          <div class="student-archive-detail-shell">
            <div class="student-archive-node-summary">
              <div class="student-archive-node-score"><span>我的掌握</span><strong>${selectedPracticeCount > 0 ? pctOrEmpty(mine) : "未练习"}</strong><i><b style="width:${selectedPracticeCount > 0 ? percentNumber(mine) || 0 : 0}%"></b></i></div>
              <div class="student-archive-node-score"><span>班级均值</span><strong>${pctOrEmpty(classAvg)}</strong><i class="is-class"><b style="width:${percentNumber(classAvg) || 0}%"></b></i></div>
              <div class="student-archive-node-score"><span>练习记录</span><strong>${visiblePracticeRecords.length}</strong><small>已完成题目</small></div>
            </div>
            <div class="student-archive-practice-title">
              <span>练习记录：${esc(selected?.name || "知识节点")}</span>
              <div class="student-practice-filter" role="group" aria-label="练习记录筛选">
                <button type="button" class="${state.practiceRecordFilter === "all" ? "is-active" : ""}" data-practice-filter="all">全部</button>
                <button type="button" class="${state.practiceRecordFilter === "wrong" ? "is-active" : ""}" data-practice-filter="wrong">错题</button>
                <b>${visiblePracticeRecords.length}</b>
              </div>
            </div>
            <div class="student-archive-practice-scroll">${studentPracticeRecordTable(selected, mine, visiblePracticeRecords)}</div>
          </div>
        </section>
      </div>
      ${studentSpecialTrainingModal(selected)}
      ${knowledge.notice ? `<div class="student-knowledge-toast" role="status">${esc(knowledge.notice)}</div>` : ""}
    </div>
  `;
}

function studentSpecialTrainingModal(selected) {
  const knowledge = state.studentKnowledge;
  if (!knowledge.specialTrainingOpen || !selected) return "";
  return `<div class="modal-backdrop" data-close-student-special-training>
    <section class="modal-panel student-special-training-modal" role="dialog" aria-modal="true" aria-label="专项训练">
      <div class="modal-head"><div><h2>专项训练</h2></div><button class="icon-btn" type="button" data-close-student-special-training aria-label="关闭">×</button></div>
      <div class="modal-body student-special-training-dialog">
        <div><span>知识点</span><strong>${esc(selected.name || selected.title || selected.id)}</strong></div>
        <label><span>题目数量</span><span class="student-special-training-number"><input id="studentSpecialTrainingCount" type="number" min="1" max="50" value="${knowledge.specialTrainingCount}"><em>题</em></span></label>
        <label><span>过滤已做题目</span><input id="studentSpecialTrainingExcludeDone" type="checkbox" ${knowledge.specialTrainingExcludeDone ? "checked" : ""}></label>
        <div class="student-special-training-actions"><button class="btn" type="button" data-close-student-special-training>取消</button><button class="btn primary" type="button" id="generateStudentSpecialTrainingBtn" ${knowledge.specialTrainingLoading ? "disabled" : ""}>${knowledge.specialTrainingLoading ? "生成中..." : "生成训练"}</button></div>
      </div>
    </section>
  </div>`;
}

function studentKnowledgeMetric(label, value, note) {
  return `<article class="student-knowledge-metric"><div><span>${esc(label)}</span><small>${esc(note)}</small></div><strong>${esc(value)}</strong></article>`;
}

function studentKnowledgeNode(kp) {
  const mine = nullableNumber(kp.raw.mastery ?? kp.raw.mastery_score);
  const classAvg = nullableNumber(kp.raw.avg ?? kp.raw.class_avg ?? kp.raw.classAvg);
  const minePercent = percentNumber(mine);
  const classAvgPercent = percentNumber(classAvg);
  const hasPractice = Number(kp.raw.practice_count || 0) > 0;
  const mineTone = ({ strong: "ok", risk: "warn", weak: "danger" })[kp.raw.mastery_tone] || "";
  const classTone = ({ strong: "ok", risk: "warn", weak: "danger" })[kp.raw.class_mastery_tone] || "";
  const hasChildren = safeArray(kp.raw?.children).length > 0;
  const collapsed = state.studentKnowledge.collapsedKpIds.has(kp.id);
  return `<div class="student-kp-row ${kp.id === state.studentKnowledge.kpUid ? "is-active" : ""}">
    <span class="student-kp-indent" style="width:${kp.depth * 20}px"></span>
    <button class="student-kp-toggle" data-toggle-student-kp="${esc(kp.id)}" ${hasChildren ? `aria-label="${collapsed ? "展开" : "收起"}${esc(kp.name)}"` : "disabled aria-hidden=\"true\""}>${treeLineIcon(hasChildren ? (collapsed ? "plus" : "minus") : "file")}</button>
    <button class="student-kp-main" data-student-kp="${esc(kp.id)}">
      <span>${esc(kp.name)}</span>
      <em class="${minePercent === null || !hasPractice ? "" : mineTone}">&#25105;&#30340; ${!hasPractice ? "未练习" : pct(mine)}</em>
      <em class="${classAvgPercent === null ? "" : classTone}">&#29677;&#22343; ${classAvg === null ? "暂无数据" : pct(classAvg)}</em>
    </button>
  </div>`;
}

function studentPracticeRecordTable(selected, mine, rows = filteredNodePracticeRecords()) {
  if (!rows.length) return empty(state.practiceRecordFilter === "wrong" ? "暂无错题记录" : "暂无练习记录");
  return `<table class="data-table practice-record-table"><thead><tr><th>qid</th><th>&#23545;&#38169;</th><th>&#26102;&#38388;</th></tr></thead><tbody>${rows.map((row) => {
    const qid = String(row.qid || "");
    const expanded = state.expandedPracticeQid === qid;
    return `
      <tr class="practice-record-row ${expanded ? "is-expanded" : ""}" data-practice-qid="${esc(qid)}">
        <td><button class="practice-qid-toggle" type="button">${expanded ? "&minus;" : "+"}</button><span>${esc(qid)}</span></td>
        <td><span class="tag ${row.ok ? "ok" : "danger"}">${row.ok ? "&#23545;" : "&#38169;"}</span></td>
        <td>${esc(row.time)}</td>
      </tr>
      ${expanded ? `<tr class="practice-question-row"><td colspan="3">${practiceQuestionPreview(qid)}</td></tr>` : ""}
    `;
  }).join("")}</tbody></table>`;
}

function filteredNodePracticeRecords() {
  const rows = safeArray(state.data.nodePracticeRecords);
  return state.practiceRecordFilter === "wrong" ? rows.filter((row) => row.ok === false) : rows;
}

function filteredStudentKnowledgePracticeRecords() {
  const rows = safeArray(state.studentKnowledge.practiceRecords);
  return state.practiceRecordFilter === "wrong" ? rows.filter((row) => row.ok === false) : rows;
}

function practiceQuestionPreview(qid) {
  const stateItem = state.data.questionCache[qid];
  if (!stateItem || stateItem.loading) return `<div class="question-preview-inline is-loading">&#27491;&#22312;&#21152;&#36733;&#39064;&#30446;...</div>`;
  if (stateItem.error) return `<div class="question-preview-inline is-error">${esc(stateItem.error)}</div>`;
  const question = stateItem.data || {};
  const stem = question.stem_html_tex || question.stem_html || question.stem || question.content || question.question_content || "";
  const options = safeArray(question.options || question.option_list || question.choices);
  const htmlOptions = options.map((option) => normalizeQuestionHtml(optionHtml(option), question));
  const longOptions = htmlOptions.some((html) => html.replace(/<[^>]+>/g, "").replace(/\s+/g, "").length > 24);
  const imageOptions = htmlOptions.some((html) => /<img\b/i.test(html));
  return `
    <div class="question-preview question-preview-inline">
      <div class="question-stem mathjax">${normalizeQuestionHtml(stem, question) || "&#26242;&#26080;&#39064;&#38754;&#25968;&#25454;"}</div>
      ${htmlOptions.length ? `<div class="question-options ${longOptions ? "question-options--long" : ""} ${imageOptions ? "question-options--image" : ""}">${htmlOptions.map((html) => `<div class="question-option mathjax">${html}</div>`).join("")}</div>` : ""}
    </div>
  `;
}

function optionHtml(option) {
  return sharedQuestionBlockRenderer.optionHtml(option);
}

function stripTdOnly(html) {
  return String(html ?? "").trim().replace(/^<td[^>]*>/i, "").replace(/<\/td>$/i, "");
}

function normalizeQuestionHtml(html, question = {}) {
  return sharedQuestionBlockRenderer.normalizeQuestionHtml(html, question);
}

function htmlUnescapeOnce(value) {
  const doc = document.implementation.createHTMLDocument("");
  const ta = doc.createElement("textarea");
  ta.innerHTML = String(value ?? "");
  return ta.value;
}

function replaceQuestionPlaceholders(html, question = {}) {
  const map = question.images_map || question.imagesMap || {};
  if (!map || !Object.keys(map).length) return html;
  return html.replace(/\[\[[^\]]+\]\]/g, (placeholder) => {
    const rel = map[placeholder];
    if (!rel) return placeholder;
    const src = normalizeAssetUrl(rel, question.assets_base || question.assetsBase || "");
    const typeAttr = questionAssetImageType(rel, src);
    const recordedSize = questionRecordedImageSize(question, placeholder, rel, typeAttr);
    return `<img${typeAttr ? ` data-image-type="${typeAttr}"` : ""}${recordedSize} src="${esc(src)}" alt="">`;
  });
}

function questionRecordedImageSize(question, placeholder, rel, imageType) {
  if (imageType === "formula") return "";
  const normalizedRel = String(rel || "").replace(/\\/g, "/");
  const entry = safeArray(question.images_index || question.imagesIndex).find((item) => {
    const itemPlaceholder = String(item?.placeholder || "");
    const itemPath = String(item?.path || item?.local_path || "").replace(/\\/g, "/");
    return itemPlaceholder === placeholder || (itemPath && itemPath === normalizedRel);
  });
  const cssSize = entry?.pixel?.css || {};
  const width = Math.round(Number(cssSize.w || cssSize.width || 0));
  const height = Math.round(Number(cssSize.h || cssSize.height || 0));
  if (!(width > 0 && height > 0)) return "";
  return ` width="${width}" height="${height}" data-recorded-width="${width}" data-recorded-height="${height}" style="width:${width}px !important;height:${height}px !important;max-width:none !important;max-height:none !important;"`;
}

function questionAssetImageType(...values) {
  const joined = values.map((value) => String(value || "").replace(/\\/g, "/")).join(" ");
  if (/(?:^|\/)formula(?:\/|_)|formula_/i.test(joined)) return "formula";
  if (/(?:^|\/)answer_images(?:\/|$)|(?:^|\/)answer_inline_images(?:\/|$)|_ans_/i.test(joined)) return "answer";
  if (/(?:^|\/)(?:question_images|options_images)(?:\/|$)|(?:^|\/)page_images\/image(?:\/|$)/i.test(joined)) return "question";
  return "";
}

function normalizeQuestionImgSrcs(html, assetsBase = "") {
  if (!html || !/<img\b/i.test(html)) return html;
  return html.replace(/<img\b[^>]*>/gi, (tag) => {
    const readAttr = (source, name) => {
      const match = source.match(new RegExp(`\\s${name}\\s*=\\s*(["'])(.*?)\\1`, "i"));
      return match ? htmlUnescapeOnce(match[2]) : "";
    };
    const rawSrc = readAttr(tag, "src")
      || readAttr(tag, "data-src")
      || readAttr(tag, "data-original")
      || readAttr(tag, "data-lazy-src")
      || readAttr(tag, "data-actualsrc")
      || readAttr(tag, "data-original-src")
      || readAttr(tag, "data-origin-src")
      || readAttr(tag, "data-ks-lazyload")
      || readAttr(tag, "data-lazy");
    let nextSrcValue = rawSrc ? normalizeAssetUrl(rawSrc, assetsBase) : "";
    const imageType = readAttr(tag, "data-image-type") || questionAssetImageType(rawSrc, nextSrcValue);
    let nextTag = tag
      .replace(/\ssrcset\s*=\s*(["'])(.*?)\1/gi, "")
      .replace(/\s(?:loading|decoding|fetchpriority)\s*=\s*(["'])(.*?)\1/gi, "");
    if (nextSrcValue) {
      if (/\ssrc\s*=/i.test(nextTag)) {
        nextTag = nextTag.replace(/(\s)src\s*=\s*(["'])(.*?)\2/i, (match, prefix, quote) => `${prefix}src=${quote}${esc(nextSrcValue)}${quote}`);
      } else {
        nextTag = nextTag.replace(/<img\b/i, `<img src="${esc(nextSrcValue)}"`);
      }
    }
    const loadingAttrs = imageType === "formula"
      ? 'loading="eager" decoding="async" fetchpriority="high"'
      : 'loading="lazy" decoding="async" fetchpriority="low"';
    nextTag = nextTag.replace(/<img\b/i, `<img ${loadingAttrs}`);
    if (!/\sdata-image-type\s*=/i.test(nextTag)) {
      if (imageType) nextTag = nextTag.replace(/<img\b/i, `<img data-image-type="${imageType}"`);
    }
    return nextTag;
  });
}

function apiAssetUrl(path) {
  const p = String(path || "");
  const apiBase = String(state.apiBase || DEFAULT_API_BASE || "/api").replace(/\/+$/, "");
  const withToken = (url) => {
    if (!state.token) return url;
    try {
      const parsed = new URL(url);
      parsed.searchParams.set("local_demo_teacher_token", state.token);
      return parsed.toString();
    } catch {
      const sep = url.includes("?") ? "&" : "?";
      return `${url}${sep}teacher_token=${encodeURIComponent(state.token)}`;
    }
  };
  if (/^https?:\/\//i.test(apiBase)) {
    try {
      const parsed = new URL(apiBase);
      return withToken(`${parsed.origin}${p}`);
    } catch {
      return p;
    }
  }
  try {
    return withToken(new URL(p, location.origin).toString());
  } catch {
    return p;
  }
}

function normalizeAssetBase(base) {
  const value = String(base || "").replace(/\\/g, "/").trim();
  if (!value) return value;
  if (/^(?:https?:|data:)/i.test(value) || value.startsWith("file:///")) return value;
  if (value.startsWith("/api/")) return apiAssetUrl(value);
  if (value.startsWith("/")) {
    try {
      return new URL(value, location.origin).toString();
    } catch {
      return value;
    }
  }
  return value;
}

function normalizeAssetUrl(rel, assetsBase = "") {
  let r = String(rel || "").replace(/\\/g, "/").trim();
  if (!r) return r;
  if (/^data:/i.test(r)) return r;
  if (/^\/api\/school\/question-bank\/nodes\//i.test(r)) return apiAssetUrl(r);
  if (/^https?:\/\/[^/]+\/api\/school\/question-bank\/nodes\//i.test(r)) return r;
  if (/^https?:/i.test(r)) {
    const assetRel = extractQuestionBankAssetPath(r);
    if (assetRel && assetsBase) r = assetRel;
    else return r;
  }
  if (/^file:/i.test(r)) {
    const assetRel = extractQuestionBankAssetPath(r);
    if (!assetRel || !assetsBase) return "";
    r = assetRel;
  }
  if (r.startsWith("/api/")) return apiAssetUrl(r);
  if (r.startsWith("/")) {
    try {
      return new URL(r, location.origin).toString();
    } catch {
      return r;
    }
  }
  let base = normalizeAssetBase(assetsBase);
  if (!base) return r;
  if (!base.endsWith("/")) base += "/";
  while (r.startsWith("../")) {
    base = base.replace(/\/[^/]+\/$/, "/");
    r = r.slice(3);
  }
  if (r.startsWith("./")) r = r.slice(2);
  if (/\/out\/$/i.test(base) && r.startsWith("assets/")) base = base.replace(/\/out\/$/i, "/");
  try {
    const next = new URL(r, base);
    if (state.token && next.pathname.startsWith("/api/")) {
      next.searchParams.set("local_demo_teacher_token", state.token);
    }
    return next.toString();
  } catch {
    return base + r;
  }
}

function extractQuestionBankAssetPath(value) {
  const raw = htmlUnescapeOnce(String(value || ""))
    .replace(/^file:\/+\/?/i, "")
    .replace(/\\/g, "/")
    .split("?", 1)[0]
    .split("#", 1)[0];
  const match = raw.match(/(?:^|\/)((?:question_images|options_images|answer_images|answer_inline_images|explanation_images)\/[^"'<>\s?#]+|page_images\/(?:image|formula)\/[^"'<>\s?#]+)/i);
  return match ? match[1] : "";
}

async function togglePracticeQuestion(qid) {
  const id = String(qid || "");
  if (!id) return;
  if (state.expandedPracticeQid === id) {
    state.expandedPracticeQid = "";
    render();
    return;
  }
  state.expandedPracticeQid = id;
  if (!state.data.questionCache[id]) {
    state.data.questionCache[id] = { loading: true };
    render();
    try {
      const params = new URLSearchParams({ qid: id });
      if (state.activeStudentId) params.set("student_id", state.activeStudentId);
      const payload = await request(`/questions/by_qid?${params.toString()}`).then(unwrap);
      state.data.questionCache[id] = { loading: false, data: payload };
    } catch (err) {
      state.data.questionCache[id] = { loading: false, error: err.message || String(err) };
    }
  }
  render();
}

function studentView() {
  const student = activeStudent();
  if (!student) {
    return `
      <section class="content-grid student-layout">
        <article class="panel student-list-panel">
          <div class="panel-head"><h2>学生列表</h2><span class="muted">0 人</span></div>
          ${empty("暂无真实学生数据")}
        </article>
        <article class="panel student-detail-panel">
          ${empty("请选择一个真实学生后查看画像")}
        </article>
      </section>
    `;
  }
  const portrait = studentPortraitData(student);
  return `
    <section class="content-grid student-layout">
      <article class="panel student-list-panel">
        <div class="panel-head"><h2>学生列表</h2><span class="muted">${classStudents().length} 人</span></div>
        ${studentPortraitList(classStudents(), portrait)}
      </article>
      <article class="panel student-detail-panel">
        <div class="profile-head">
          <div class="avatar">${esc(getName(student).slice(0, 1))}</div>
          <div>
            <h2>${esc(getName(student))}</h2>
            <p>${esc(student.class_name || student.className || "")} · 学号 ${esc(getStudentId(student))}</p>
          </div>
          <button class="btn primary" data-photo-feedback="${esc(getStudentId(student))}">上传批改 / 查看反馈</button>
          <span class="tag ${layerTone(portrait.layer)}">${portrait.layer}</span>
        </div>
        <div class="student-portrait-knowledge">
          <div class="sub-panel"><h3>学生知识图谱</h3>${studentKnowledgeGraphView(student, false)}</div>
        </div>
      </article>
    </section>
  `;
}

function examView() {
  const analysis = state.data.examAnalysis;
  const exam = analysis?.exam;
  return `
    <section class="panel page-panel">
      <div class="panel-head split">
        <h2>历次考试列表</h2>
        <div class="inline-tools">
          <input id="examKeyword" value="${esc(state.examKeyword)}" placeholder="考试名称 / 班级 / 学科">
          <button class="btn" id="examSearchBtn">查询</button>
        </div>
      </div>
      <div class="exam-workbench">
        <aside class="exam-list">${teacherExamList()}</aside>
        <section class="exam-detail">
          ${exam ? examAnalysisView(analysis) : empty("暂无考试成绩数据。可先导入 exams、student_exam_records 或 student_rank_snapshots。")}
        </section>
      </div>
    </section>
  `;
}

function examAnalysisView(analysis) {
  const exam = analysis.exam;
  return `
    <div class="exam-title">
      <div><h2>${esc(exam.exam_name)}</h2><p>${esc(exam.class_name)} · ${esc(exam.subject_name)} · ${esc(exam.exam_date || "")}</p></div>
      <span class="tag ok">${esc(exam.student_count)} 人</span>
    </div>
    <div class="content-grid cols-6 compact">
      ${statCard("均分", score(exam.average_score), "")}
      ${statCard("最高分", score(exam.max_score), "")}
      ${statCard("最低分", score(exam.min_score), "")}
      ${statCard("中位数", score(exam.median_score), "")}
      ${statCard("及格率", pct(exam.pass_rate), "")}
      ${statCard("优秀率", pct(exam.excellent_rate), "")}
    </div>
    <div class="content-grid cols-2 compact">
      <div class="sub-panel"><h3>班级成绩趋势</h3>${trendBars(analysis.trend)}</div>
      <div class="sub-panel"><h3>分数段分布</h3>${scoreBands(exam.score_bands)}</div>
      <div class="sub-panel wide"><h3>学生成绩分析</h3>${studentTagFilter()}${examStudentTable(analysis.students)}</div>
      <div class="sub-panel"><h3>题目得分明细</h3>${questionTable(analysis.questions)}</div>
      <div class="sub-panel"><h3>知识点得分明细</h3>${knowledgeScoreTable(analysis.knowledge_points)}</div>
      <div class="sub-panel diagnosis"><h3>考试诊断报告</h3><p>${esc(analysis.diagnosis?.summary || "")}</p><ul>${safeArray(analysis.diagnosis?.suggestions).map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>
    </div>
  `;
}

function aiView() {
  const steps = ["任务类型", "学生范围", "知识点", "组卷设置", "预览", "发布"];
  return `
    <section class="panel page-panel">
      <div class="stepper">${steps.map((label, i) => state.knowledgeTrainingOpen && i === 0 ? "" : `<button class="${state.wizardStep === i + 1 ? "is-active" : ""}" data-step="${i + 1}"><b>${state.knowledgeTrainingOpen ? i : i + 1}</b><span>${label}</span></button>`).join("")}</div>
      <div class="wizard-body">${wizardStepView()}</div>
      <div class="panel-actions">
        <button class="btn" id="wizardPrev" ${state.wizardStep <= (state.knowledgeTrainingOpen ? 2 : 1) ? "disabled" : ""}>上一步</button>
        ${state.wizardStep < 6 ? `<button class="btn primary" id="wizardNext">${state.wizardStep === 5 ? "进入发布" : "下一步"}</button>` : ""}
      </div>
    </section>
  `;
}

function wizardStepView() {
  if (state.wizardStep === 1) {
    return `<h2>选择任务类型</h2><div class="choice-grid">${["学情测评", "补差巩固", "培优拓展", "分层作业", "专项训练", "星火回望"].map((x) => choice("type", x)).join("")}</div>`;
  }
  if (state.wizardStep === 2) {
    const scopes = ["全班", "A 层学生", "B 层学生", "C 层学生"];
    if (!scopes.includes(state.wizard.scope)) state.wizard.scope = "全班";
    return `<h2>选择学生范围</h2><div class="choice-grid choice-grid--two">${scopes.map((x) => choice("scope", x)).join("")}</div><div class="form-grid wizard-class-only"><label>班级${classSelect("wizardClass")}</label></div>`;
  }
  if (state.wizardStep === 3) {
    const allKps = flattenKps(state.data.knowledgeRoots);
    const chapterColumns = [[], []];
    const columnNodeCounts = [0, 0];
    safeArray(state.data.knowledgeRoots).forEach((chapter) => {
      const targetColumn = columnNodeCounts[0] <= columnNodeCounts[1] ? 0 : 1;
      chapterColumns[targetColumn].push(chapter);
      columnNodeCounts[targetColumn] += flattenKps([chapter]).length;
    });
    const visibleColumns = chapterColumns.map((chapters) => visibleKnowledgeRows(chapters));
    const currentKpIds = new Set(allKps.map((kp) => kp.id));
    const currentSelectedCount = state.wizard.kpUids.filter((uid) => currentKpIds.has(uid)).length;
    return `
      <div class="wizard-kp-heading">
        <div>
          <h2>${isRetentionWizard() ? "限定复习范围（可选）" : "选择知识点"}</h2>
          <p>${isRetentionWizard() ? "不选择时自动从当前学科全部到期知识点中轮换；选择后仅在指定范围内抽取" : "切换课本不会清空其他课本已选择的知识点"}</p>
        </div>
        <div class="wizard-kp-counts">
          <span>当前课本已选 <b id="wizardCurrentKpCount">${currentSelectedCount}</b></span>
          <span>全部课本已选 <b id="wizardKpSelectedCount">${state.wizard.kpUids.length}</b></span>
        </div>
      </div>
      <div class="wizard-book-switcher" aria-label="课本切换">
        ${state.data.books.length
          ? state.data.books.map((book) => `<button type="button" class="scope-chip scope-chip--book ${String(book.id) === String(state.activeBookId) ? "is-active" : ""}" data-book-id="${esc(book.id)}">${esc(book.name)}</button>`).join("")
          : `<span class="muted">课本尚未加载</span><button type="button" class="btn" id="wizardReloadKnowledge">重新加载</button>`}
      </div>
      <div class="wizard-kp-tree">
        ${allKps.length
          ? visibleColumns.map((columnKps) => `<div class="wizard-kp-column">${columnKps.map((kp) => wizardKnowledgeTreeRow(kp)).join("")}</div>`).join("")
          : `<div class="empty-state">当前课本暂无知识点</div>`}
      </div>`;
  }
  if (state.wizardStep === 4) {
    const questionModes = ["混合题型", "选择题"];
    if (!questionModes.includes(state.wizard.questionMode)) state.wizard.questionMode = "混合题型";
    const strategyText = isPersonalizedWizard()
      ? "系统将结合每名学生的学情和任务目标分别生成试卷"
      : "系统将生成统一试卷，用于班级掌握度测试和横向比较";
    return `<h2>设置题型和题量</h2><div class="form-grid wizard-settings-grid">
      <label>生成模式<select id="questionMode">${questionModes.map((x) => option(x, state.wizard.questionMode)).join("")}</select></label>
      <label>题量<input id="limit" type="number" min="5" max="80" value="${esc(state.wizard.limit)}"></label>
      ${isRetentionWizard() ? `<label>多久未练习<input id="reviewOlderThanDays" type="number" min="7" max="3650" value="${esc(state.wizard.reviewOlderThanDays)}"><small class="field-help">天，默认回望 30 天前的知识</small></label><label>本轮知识点上限<input id="reviewKnowledgeLimit" type="number" min="1" max="30" value="${esc(state.wizard.reviewKnowledgeLimit)}"><small class="field-help">本轮已复习的知识点进入冷却期，下轮自动换一批</small></label>` : ""}
    </div><div class="preview-box"><p><strong>当前出题策略：</strong>${strategyText}</p><button class="btn primary" id="previewBtn">调用学生端出题接口预览</button></div>`;
  }
  if (state.wizardStep === 5) {
    const meta = state.data.recommendationMeta || {};
    const personalized = meta.mode === "个性化练习" || isPersonalizedWizard();
    const activePaper = personalized && state.wizard.previewStudentId
      ? safeArray(meta.studentPapers).find((paper) => String(paper.studentId) === String(state.wizard.previewStudentId))
      : null;
    return `
      <div class="wizard-preview-heading">
        <div>
          ${activePaper ? `<button type="button" class="btn small wizard-preview-back" id="wizardPreviewBack">返回学生试卷</button>` : ""}
          <h2>${activePaper ? `${esc(activePaper.studentName)}的试卷` : personalized ? "学生试卷预览" : "试卷题目预览"}</h2>
          <p>${activePaper
            ? `${esc(activePaper.className || "当前班级")} · ${esc(activePaper.layer || "暂未分层")} · ${Number(activePaper.questionCount || 0)} 题`
            : personalized
              ? `已为 ${Number(meta.studentCount || 0)} 名学生分别建立个性化试卷入口，点击进入查看完整题目`
              : `选中范围内学生使用同一套试卷，共 ${state.data.recommendations.length} 题`}</p>
        </div>
      </div>
      ${recommendationTable()}`;
  }
  const tasks = safeArray(state.data.aiTasks);
  const activeTaskId = String(state.publish.taskId || "");
  return `<div class="publish-heading"><div><h2>发布任务</h2><p>推送后学生端会收到练习本，同时可以生成每位学生一份 PDF 的压缩包。</p></div></div>
    <div class="publish-panel publish-task-card">
      <div>
        <h3>${esc(state.wizard.type)} · ${esc(state.wizard.scope)}</h3>
        <p>覆盖 ${wizardTargetStudents().length} 名学生、${state.wizard.kpUids.length || 1} 个知识点，每份 ${esc(state.wizard.limit)} 题，${isPersonalizedWizard() ? "按学生分别生成" : "使用统一试卷"}。</p>
      </div>
      <div class="publish-task-actions">
        <button type="button" class="btn primary" id="publishPushBtn" ${state.publish.busy ? "disabled" : ""}>${state.publish.action === "push" ? "正在推送..." : "推送给学生"}</button>
        <button type="button" class="btn" id="publishDownloadBtn" ${!activeTaskId || state.publish.busy ? "disabled" : ""}>${state.publish.action === "download" && state.publish.downloadingTaskId === activeTaskId ? "正在生成..." : "生成 PDF 压缩包"}</button>
      </div>
      ${state.publish.message ? `<p class="publish-message">${esc(state.publish.message)}</p>` : ""}
    </div>
    <section class="publish-task-history">
      <div class="panel-head split"><div><h3>已发布任务</h3><span>${tasks.length} 个</span></div></div>
      ${tasks.length ? `<table class="data-table"><thead><tr><th>任务</th><th>模式</th><th>学生</th><th>每份题目</th><th>发布时间</th><th>操作</th></tr></thead><tbody>${tasks.map((task) => `<tr>
        <td><strong>${esc(task.title)}</strong></td>
        <td>${esc(task.practice_mode || "-")}</td>
        <td>${Number(task.student_count || 0)} 人</td>
        <td>${Number(task.question_count || 0)} 题</td>
        <td>${esc(task.created_at || "-")}</td>
        <td><button type="button" class="btn small" data-download-ai-task="${esc(task.id)}" ${state.publish.busy ? "disabled" : ""}>${state.publish.action === "download" && state.publish.downloadingTaskId === String(task.id) ? "生成中..." : "下载 ZIP"}</button> <button type="button" class="btn small danger" data-delete-ai-task="${esc(task.id)}" ${state.publish.busy ? "disabled" : ""}>删除任务</button></td>
      </tr>`).join("")}</tbody></table>` : empty("暂无已发布任务")}
    </section>`;
}

function wizardKnowledgeTreeRow(kp) {
  const children = safeArray(kp.raw?.children);
  const hasChildren = children.length > 0;
  const collapsed = state.collapsedKpIds.has(kp.id);
  const selected = new Set(state.wizard.kpUids);
  const subtreeIds = kpSubtreeIds(kp.raw);
  const checked = selected.has(kp.id);
  const indeterminate = !checked && subtreeIds.some((id) => selected.has(id));
  const layerAvg = kp.raw?.layer_avg || kp.raw?.layerAvg || {};
  const layerMastery = ["A", "B", "C"].map((layer) => {
    const value = layerAvg[layer];
    const text = value === null || value === undefined || !Number.isFinite(Number(value))
      ? "--"
      : `${Math.round(Number(value) * 100)}%`;
    return `<em class="wizard-layer-mastery wizard-layer-mastery--${layer.toLowerCase()}">${layer} ${text}</em>`;
  }).join("");
  return `
    <div class="student-kp-row wizard-kp-row ${checked || indeterminate ? "is-selected" : ""}">
      <span class="student-kp-indent" style="width:${kp.depth * 20}px"></span>
      <button type="button" class="student-kp-toggle" data-toggle-kp="${esc(kp.id)}" ${hasChildren ? `aria-label="${collapsed ? "展开" : "收起"}${esc(kp.name)}"` : "disabled aria-hidden=\"true\""}>${hasChildren ? (collapsed ? "+" : "&minus;") : ""}</button>
      <label class="wizard-kp-main">
        <input class="task-kp" type="checkbox" value="${esc(kp.id)}" ${checked ? "checked" : ""} data-indeterminate="${indeterminate ? "true" : "false"}">
        <span>${esc(kp.name)}</span>
        <span class="wizard-layer-masteries" aria-label="A、B、C层学生掌握度">${layerMastery}</span>
      </label>
    </div>`;
}

function planningResourcesView(selectedSubjectIds, subjectRows) {
  const planning = state.studyPlanning;
  const sourceLabel = planningResourceScope() === "personal" ? "个人资料库" : "班级统一下发";
  const selectedSubjects = subjectRows.filter((subject) => selectedSubjectIds.has(String(subject.id || subject.subject_id)));
  if (!selectedSubjects.length) return "";
  return `<div class="planning-resource-section">
    <div class="planning-resource-title">
      <div><h3>选择资料</h3><span>${sourceLabel} · 仅展示资料名称</span></div>
      <button type="button" class="btn small" id="refreshPlanningResourcesBtn" ${planning.resourcesLoading ? "disabled" : ""}>${planning.resourcesLoading ? "读取中…" : "刷新资料"}</button>
    </div>
    <div class="planning-resource-subjects">${selectedSubjects.map((subject) => {
      const subjectId = String(subject.id || subject.subject_id);
      const subjectName = subject.name || subject.title || subjectId;
      const rows = planningSubjectResources(subjectId);
      const mode = planningResourceSelectionMode(subjectId);
      const selected = planningSelectedResourceUids(subjectId);
      const selectedPaperIds = new Set();
      rows.forEach((resource) => {
        const rootSelected = selected.has(String(resource.node_uid || ""));
        planningResourceFiles(resource, subjectId).forEach((file) => {
          if (rootSelected || selected.has(String(file.node_uid || ""))) {
            selectedPaperIds.add(String(file.paper_id || ""));
          }
        });
      });
      const progressMatrix = safeArray(planning.resourceProgressMatrices)
        .find((matrix) => String(matrix.subject_id) === subjectId);
      const matrixPapers = safeArray(progressMatrix?.papers)
        .filter((paper) => selectedPaperIds.has(String(paper.paper_id || "")));
      const matrixStudentRows = safeArray(progressMatrix?.students);
      const studentNames = new Map(classStudents().map((student) => [String(getStudentId(student)), getName(student)]));
      const matrixCellLabel = (cell) => ({
        not_started: "未做",
        completed: "已做",
      })[cell?.state] || "无资料";
      const matrixHtml = matrixPapers.length ? `<div class="planning-progress-matrix">
        <div class="planning-progress-matrix-head">
          <b>学生 × 专题提交矩阵</b>
          <span>${mode === "auto" ? "只依据资料是否提交：优先安排“未做”，全部做完后安排已做专题复练" : "清晰标记所选专题是否提交"}</span>
        </div>
        <div class="planning-progress-matrix-scroll"><table>
          <thead><tr><th>学生</th>${matrixPapers.map((paper) => `<th title="${esc(paper.title)}"><span>${esc(paper.title)}</span><small>未做 ${Number(paper.not_started_count || 0)} 人</small></th>`).join("")}</tr></thead>
          <tbody>${matrixStudentRows.map((studentRow) => {
            const cellMap = new Map(safeArray(studentRow.cells).map((cell) => [String(cell.paper_id), cell]));
            return `<tr><th>${esc(studentNames.get(String(studentRow.student_id)) || `学生${studentRow.student_id}`)}</th>${matrixPapers.map((paper) => {
              const cell = cellMap.get(String(paper.paper_id));
              const state = cell?.state || "missing";
              const detail = cell ? (cell.submitted ? "已提交" : "未提交") : "未下发";
              return `<td><span class="planning-progress-state is-${esc(state)}">${matrixCellLabel(cell)}</span><small>${esc(detail)}</small></td>`;
            }).join("")}</tr>`;
          }).join("")}</tbody>
        </table></div>
      </div>` : "";
      return `<section class="planning-resource-card">
        <header>
          <div><b>${esc(subjectName)}</b><span>${sourceLabel}</span></div>
          <div class="planning-resource-modes" role="group" aria-label="${esc(subjectName)}资料选择方式">
            <button type="button" class="${mode === "auto" ? "is-active" : ""}" data-planning-resource-mode="auto" data-subject-id="${esc(subjectId)}">自动推荐</button>
            <button type="button" class="${mode === "manual" ? "is-active" : ""}" data-planning-resource-mode="manual" data-subject-id="${esc(subjectId)}">自主选择</button>
          </div>
        </header>
        <div class="planning-resource-list">${planning.resourcesLoading
          ? `<span class="planning-resource-empty">正在读取${sourceLabel}…</span>`
          : rows.length
            ? rows.map((resource) => {
              const resourceUid = String(resource.node_uid || "");
              const files = planningResourceFiles(resource, subjectId);
              const isFile = resource.node_kind === "file";
              const expandKey = planningResourceExpandKey(subjectId, resourceUid);
              const expanded = state.studyPlanning.expandedResourceUids?.has(expandKey);
              const loadingFiles = state.studyPlanning.resourceFilesLoading?.has(expandKey);
              const directFile = files[0];
              const resourceSelected = selected.has(resourceUid);
              const selectedFileCount = files.filter((file) => resourceSelected || selected.has(String(file.node_uid))).length;
              const allFilesSelected = Boolean(files.length) && selectedFileCount === files.length;
              const rootChecked = isFile ? resourceSelected : resourceSelected || allFilesSelected;
              const rootIndeterminate = !isFile && !rootChecked && selectedFileCount > 0;
              return `<div class="planning-resource-entry">
                <div class="planning-resource-row ${rootChecked || rootIndeterminate ? "is-selected" : ""}">
                  <label>
                    <input type="checkbox" data-planning-resource="${esc(resourceUid)}" data-resource-kind="${isFile ? "file" : "folder"}" data-subject-id="${esc(subjectId)}" data-indeterminate="${rootIndeterminate ? "true" : "false"}" ${rootChecked ? "checked" : ""} ${mode === "auto" ? "disabled" : ""} />
                    <span title="${esc(resource.title)}">${esc(resource.title)}</span>
                    ${mode === "auto" && resource.recommended ? `<em>推荐</em>` : ""}
                  </label>
                  ${isFile
                    ? `<button type="button" class="btn small" data-planning-resource-view="${esc(directFile?.node_uid || resourceUid)}" data-subject-id="${esc(subjectId)}">查看</button>`
                    : `<button type="button" class="btn small" data-planning-resource-expand="${esc(expandKey)}" data-resource-node-uid="${esc(resourceUid)}" data-subject-id="${esc(subjectId)}" aria-expanded="${expanded ? "true" : "false"}" ${loadingFiles ? "disabled" : ""}>${loadingFiles ? "读取中…" : expanded ? "收起" : "展开"}</button>`}
                </div>
                ${!isFile && expanded ? `<div class="planning-resource-files">${loadingFiles
                  ? `<span class="planning-resource-empty">正在读取文件…</span>`
                  : files.length
                  ? files.map((file) => `<div class="planning-resource-file-row">
                      <label>
                        <input type="checkbox" data-planning-resource-file="${esc(file.node_uid)}" data-parent-resource="${esc(resourceUid)}" data-subject-id="${esc(subjectId)}" ${resourceSelected || selected.has(String(file.node_uid)) ? "checked" : ""} ${mode === "auto" ? "disabled" : ""} />
                        <span title="${esc(file.title)}">${esc(file.title)}</span>
                      </label>
                      <button type="button" class="btn small" data-planning-resource-view="${esc(file.node_uid)}" data-subject-id="${esc(subjectId)}">查看</button>
                    </div>`).join("")
                  : `<span class="planning-resource-empty">文件夹中暂无可查看文件</span>`}</div>` : ""}
              </div>`;
            }).join("")
            : `<span class="planning-resource-empty">暂无可用资料，请先到自建题库下发</span>`}
        </div>
        ${matrixHtml}
      </section>`;
    }).join("")}</div>
  </div>`;
}

function homeworkView() {
  const planning = state.studyPlanning;
  const planningGoals = ["综合规划", "课程同步", "专项提升", "阶段复习"];
  const planningDurationPresets = [30, 60, 90, 120, 180];
  if (!planningGoals.includes(planning.goal)) planning.goal = "综合规划";
  if (!["remedial", "advanced"].includes(planning.comprehensiveTrack)) planning.comprehensiveTrack = "remedial";
  const durationHours = Math.round((Number(planning.dailyMinutes || 30) / 60) * 100) / 100;
  const students = classStudents();
  const selected = planning.selectedStudentIds || new Set();
  const selectedSubjects = planning.selectedSubjectIds || new Set();
  const subjectRows = state.data.subjects;
  const selectedSubjectNames = subjectRows
    .filter((subject) => selectedSubjects.has(String(subject.id || subject.subject_id)))
    .map((subject) => subject.name || subject.title || subject.id);
  const plans = safeArray(planning.plans);
  const rangeDays = planningRangeDays();
  const periodLabel = rangeDays === 1 ? "当天" : `连续 ${rangeDays} 天`;
  const planCards = plans.length ? plans.map((plan) => {
    const planId = String(plan.id || "");
    const expanded = planning.expandedPlanIds?.has(planId);
    const loadingDetail = planning.planDetailsLoading?.has(planId);
    const detail = planning.planDetailsById?.[planId];
    const tasks = safeArray(detail?.task_details);
    const daily = safeArray(plan.daily_breakdown);
    const dates = daily.map((day) => String(day.scheduled_date || "").slice(0, 10));
    const studentsInDetail = safeArray(detail?.students);
    const studentsByTask = [...new Map(tasks.map((task) => [String(task.student_id), {
      student_id: task.student_id,
      student_name: task.student_name || `学生${task.student_id}`,
    }])).values()];
    const planStudents = studentsInDetail.length ? studentsInDetail : studentsByTask;
    const tasksByCell = new Map();
    tasks.forEach((task) => {
      const key = `${String(task.student_id)}:${String(task.scheduled_date || "").slice(0, 10)}`;
      if (!tasksByCell.has(key)) tasksByCell.set(key, []);
      tasksByCell.get(key).push(task);
    });
    const rate = Math.round(Number(plan.completion_rate || 0) * 100);
    const totalTasks = Number(plan.task_count || tasks.length || 0);
    const completedTasks = Number(plan.completed_tasks || 0);
    const inProgressTasks = tasks.filter((task) => String(task.status) === "in_progress").length;
    const pendingTasks = Math.max(0, totalTasks - completedTasks - inProgressTasks);
    const capacityWarnings = safeArray(plan.config?.capacity_warnings);
    const shortageGroups = new Map();
    capacityWarnings.forEach((warning) => {
      const studentId = String(warning.student_id || "");
      const subjectId = String(warning.subject_id || "");
      const key = `${studentId}:${subjectId}`;
      const current = shortageGroups.get(key) || {
        studentId,
        studentName: warning.student_name || `学生${studentId}`,
        subjectName: warning.subject_name || "未命名学科",
        requested: 0,
        assigned: 0,
        days: 0,
        zeroDays: 0,
      };
      const assigned = Number(warning.assigned_question_count || 0);
      current.requested += Number(warning.requested_question_count || 0);
      current.assigned += assigned;
      current.days += 1;
      if (assigned === 0) current.zeroDays += 1;
      shortageGroups.set(key, current);
    });
    const shortageRows = [...shortageGroups.values()];
    const shortageStudentCount = new Set(shortageRows.map((row) => row.studentId || row.studentName)).size;
    const subjectNames = safeArray(plan.subjects).map((subject) => subject.name).filter(Boolean).join("、") || "单学科";
    const matrixHtml = loadingDetail
      ? `<div class="planning-detail-loading">正在读取学生任务明细…</div>`
      : detail
        ? `<section class="planning-task-detail">
          <div class="planning-detail-metrics">
            <div><span>总任务</span><b>${totalTasks}</b></div>
            <div><span>已完成</span><b class="is-success">${completedTasks}</b></div>
            <div><span>${inProgressTasks ? "进行中" : "待完成"}</span><b class="is-waiting">${inProgressTasks || pendingTasks}</b></div>
            <div><span>计划总时长</span><b>${esc(planningDurationText(plan.total_minutes))}</b></div>
          </div>
          <div class="planning-matrix-head">
            <div><h4>任务明细（学生 × 日期）</h4><p>每个单元展示该学生当天各学科的任务安排，不展开具体题目。</p></div>
            <div class="planning-status-legend"><span class="is-completed">已完成</span><span class="is-in-progress">进行中</span><span class="is-pending">待完成</span></div>
          </div>
          <div class="planning-task-matrix-scroll">
            <table class="planning-task-matrix" style="min-width:${Math.max(820, 150 + dates.length * 210)}px">
              <thead><tr><th>学生</th>${dates.map((value) => {
                const heading = planningDateHeading(value);
                return `<th><b>${esc(heading.date)}</b><small>${esc(heading.weekday)}</small></th>`;
              }).join("")}</tr></thead>
              <tbody>${planStudents.map((student) => `<tr>
                <th><b>${esc(student.student_name || `学生${student.student_id}`)}</b></th>
                ${dates.map((scheduledDate) => {
                  const cellTasks = tasksByCell.get(`${String(student.student_id)}:${scheduledDate}`) || [];
                  return `<td>${cellTasks.length ? cellTasks.map((task) => {
                    const status = planningTaskStatusMeta(task.status);
                    const completedQuestions = Number(task.completed_questions || 0);
                    const targetQuestions = Number(task.target_questions || 0);
                    return `<div class="planning-task-item ${status.className}" title="${esc(task.recommendation_reason || "")}">
                      <div><b>${esc(task.subject_name || "学习")}</b><em>${status.label}</em></div>
                      <span>${esc(planningTaskStrategyLabel(task))}</span>
                      <small>${targetQuestions} 题 · ${esc(task.estimated_minutes || 0)} 分钟${completedQuestions ? ` · 已完成 ${completedQuestions} 题` : ""}</small>
                    </div>`;
                  }).join("") : `<span class="planning-task-empty">无任务</span>`}</td>`;
                }).join("")}
              </tr>`).join("") || `<tr><td colspan="${dates.length + 1}"><span class="planning-task-empty">暂无学生任务明细</span></td></tr>`}</tbody>
            </table>
          </div>
          <div class="planning-daily-summary"><b>每日完成进度</b><div class="planning-days">${daily.map((day) => {
            const total = Number(day.task_count || 0);
            const done = Number(day.completed_tasks || 0);
            const heading = planningDateHeading(day.scheduled_date);
            return `<span class="${total && done === total ? "is-done" : ""}"><b>${esc(heading.date)}</b><small>${done}/${total}</small></span>`;
          }).join("")}</div></div>
          ${shortageRows.length ? `<div class="planning-capacity-warning">
            <b>题量不足提醒 · ${shortageStudentCount} 名学生</b>
            ${shortageRows.map((row) => `<span>${esc(row.studentName)} · ${esc(row.subjectName)}：计划 ${row.requested} 题，实际 ${row.assigned} 题（涉及 ${row.days} 天${row.zeroDays ? `，其中 ${row.zeroDays} 天无可用题` : ""}）</span>`).join("")}
          </div>` : ""}
        </section>`
        : `<div class="planning-detail-loading is-error">任务明细暂未载入，请收起后重新展开</div>`;
    return `<article class="planning-history-card ${expanded ? "is-expanded" : ""}">
      <div class="planning-history-head">
        <div class="planning-history-title"><span class="planning-source">教师发布</span><h3>${esc(plan.title || "学业规划")}</h3><p>${esc(plan.start_date)} 至 ${esc(plan.end_date)} · ${esc(plan.student_count || 0)} 名学生 · ${esc(subjectNames)} · 每科每日 ${esc(plan.daily_minutes || 30)} 分钟</p></div>
        <div class="planning-history-actions">
          <div class="planning-history-rate"><strong>${rate}%</strong><span>已完成 ${completedTasks}/${totalTasks}</span><div class="planning-progress"><i style="width:${Math.max(0, Math.min(100, rate))}%"></i></div></div>
          <button type="button" class="btn small" data-toggle-study-plan="${esc(planId)}" aria-expanded="${expanded ? "true" : "false"}">${expanded ? "收起详情" : "查看详情"}</button>
          <button type="button" class="btn small danger" data-delete-study-plan="${esc(planId)}" data-plan-title="${esc(plan.title || "学业规划")}" ${planning.busy ? "disabled" : ""}>删除</button>
        </div>
      </div>
      ${expanded ? matrixHtml : ""}
    </article>`;
  }).join("") : empty("尚未发布学业规划，请先到“创建规划”中发布一份计划");

  const createPage = `<article class="panel planning-builder">
      <div class="panel-head planning-title">
        <div><h2>创建班级学业规划</h2><p>系统按每位学生的掌握情况生成不同练习，并直接进入学生端学业规划。</p></div>
        <div class="planning-title-tools">
          ${planning.goal === "综合规划" ? `<div class="planning-goal-shortcuts" aria-label="综合规划主线选择">
            <button type="button" class="is-remedial ${planning.comprehensiveTrack === "remedial" ? "is-active" : ""}" data-planning-comprehensive-track="remedial" aria-pressed="${planning.comprehensiveTrack === "remedial"}">补差</button>
            <button type="button" class="is-advanced ${planning.comprehensiveTrack === "advanced" ? "is-active" : ""}" data-planning-comprehensive-track="advanced" aria-pressed="${planning.comprehensiveTrack === "advanced"}">培优</button>
          </div>` : ""}
          <div class="planning-period-wrap">
            <span>快捷日期</span>
            <div class="planning-period" role="group" aria-label="日期快捷建议">
              <button class="${planning.datePreset === "day" ? "is-active" : ""}" data-planning-preset="day">一天</button>
              <button class="${planning.datePreset === "week" ? "is-active" : ""}" data-planning-preset="week">一周</button>
              <button class="${planning.datePreset === "weekdays" ? "is-active" : ""}" data-planning-preset="weekdays">周内</button>
              <button class="${planning.datePreset === "weekend" ? "is-active" : ""}" data-planning-preset="weekend">周末</button>
            </div>
          </div>
        </div>
      </div>
      <div class="planning-form-grid">
        <label><span>开始日期</span><input id="planningStartDate" type="date" value="${esc(planning.startDate)}" /></label>
        <label><span>结束日期</span><input id="planningEndDate" type="date" min="${esc(planning.startDate)}" value="${esc(planning.endDate)}" /></label>
        <label><span>规划目标</span><select id="planningGoal">
          ${planningGoals.map((goal) => `<option ${planning.goal === goal ? "selected" : ""}>${goal}</option>`).join("")}
        </select></label>
        <div class="planning-duration-field">
          <span>每科每日时长</span>
          <div class="planning-duration-presets" role="group" aria-label="每科每日时长快捷选择">
            ${planningDurationPresets.map((minutes) => `<button type="button" class="${Number(planning.dailyMinutes) === minutes && !planning.customDurationOpen ? "is-active" : ""}" data-planning-minutes="${minutes}">${minutes / 60}h</button>`).join("")}
            <button type="button" class="${planning.customDurationOpen || !planningDurationPresets.includes(Number(planning.dailyMinutes)) ? "is-active" : ""}" id="planningCustomDurationBtn">自定义</button>
          </div>
          ${planning.customDurationOpen ? `<label class="planning-duration-custom"><input id="planningCustomHours" type="number" min="0.25" max="8" step="0.25" value="${durationHours}" aria-label="自定义每科每日小时数" /><span>小时/科/天</span></label>` : ""}
        </div>
      </div>
      <div class="planning-subject-section">
        <div class="planning-section-label"><h3>选择学科</h3><span>已选 ${selectedSubjects.size} 科</span></div>
        <div class="planning-subject-grid">${subjectRows.map((subject) => {
          const id = String(subject.id || subject.subject_id);
          const name = subject.name || subject.title || id;
          return `<label class="${selectedSubjects.has(id) ? "is-selected" : ""}">
            <input type="checkbox" data-planning-subject="${esc(id)}" ${selectedSubjects.has(id) ? "checked" : ""} />
            <span>${esc(name)}</span>
          </label>`;
        }).join("")}</div>
      </div>
      ${planningResourcesView(selectedSubjects, subjectRows)}
      <div class="planning-explain">
        <b>${periodLabel} · ${esc(selectedSubjectNames.join("、") || "请选择学科")} · ${durationHours}h/科/天${planning.goal === "综合规划" ? ` · ${planning.comprehensiveTrack === "advanced" ? "培优主线" : "补差主线"}` : ""}</b>
        <span>按“学生 × 专题”矩阵统一排课：资料提交过即为已做，未提交即为未做；每位学生优先安排未做专题，全部做完后再从已做专题中安排复练。</span>
      </div>
      <div class="planning-student-scope">
        <div class="planning-student-head">
          <div><h3>学生范围</h3><span>已选 ${selected.size}/${students.length} 人</span></div>
          <button class="btn small planning-expand-btn ${planning.studentsOpen ? "is-open" : ""}" id="planningToggleStudents" type="button">${planning.studentsOpen ? "收起名单" : "展开选择"}<svg aria-hidden="true" viewBox="0 0 16 16"><path d="M3.5 6 8 10.5 12.5 6" /></svg></button>
        </div>
        <div class="planning-student-modes" role="group" aria-label="学生选择方式">
          ${[["all", "全班"], ["layer", "按分层"], ["custom", "自主选择"]].map(([value, label]) => `<button type="button" class="${planning.studentSelectionMode === value ? "is-active" : ""}" data-planning-student-mode="${value}">${label}</button>`).join("")}
        </div>
        ${!planning.studentsOpen ? `<div class="planning-student-summary"><b>${planning.studentSelectionMode === "all" ? "默认全班学生" : planning.studentSelectionMode === "layer" ? `已按 ${[...(planning.selectedLayers || [])].join("/") || "未选"} 层筛选` : "已自主选择学生"}</b><span>需要调整时展开学生栏</span></div>` : ""}
      </div>
      ${planning.studentsOpen && planning.studentSelectionMode === "layer" ? `<div class="planning-layer-picker">
        <span>勾选层级</span>${["A", "B", "C", "未分层"].map((layer) => `<label class="${planning.selectedLayers.has(layer) ? "is-selected" : ""}"><input type="checkbox" data-planning-layer="${layer}" ${planning.selectedLayers.has(layer) ? "checked" : ""} /><b>${layer}</b><small>${students.filter((student) => planningStudentLayer(student) === layer).length} 人</small></label>`).join("")}
      </div>` : ""}
      ${planning.studentsOpen && students.length ? `<div class="planning-student-grid ${planning.studentSelectionMode !== "custom" ? "is-readonly" : ""}">${students.map((student) => {
        const id = String(getStudentId(student));
        const layer = resolvedStudentLayer(student);
        return `<label class="${selected.has(id) ? "is-selected" : ""}">
          ${planning.studentSelectionMode === "custom" ? `<input type="checkbox" data-planning-student="${esc(id)}" ${selected.has(id) ? "checked" : ""} />` : `<span class="planning-student-dot">${selected.has(id) ? "✓" : ""}</span>`}
          <span><b>${esc(getName(student))}</b><small>${esc(layer || "待分析")}</small></span>
        </label>`;
      }).join("")}</div>` : planning.studentsOpen && !students.length ? empty("当前班级暂无学生，请先在班级管理中完善名册") : ""}
      <div class="planning-publish-bar">
        <div>${planning.message ? `<span class="planning-message">${esc(planning.message)}</span>` : `<span>发布后，学生可在“学业规划”中逐日完成任务。</span>`}</div>
        <button class="btn primary" id="publishPlanningBtn" type="button" ${planning.busy || !selected.size || !selectedSubjects.size ? "disabled" : ""}>${planning.busy ? "正在生成…" : "生成并发布计划"}</button>
      </div>
    </article>`;
  const historyPage = `<article class="panel planning-history">
      <div class="panel-head"><div><h2>已发布计划</h2><p>任务完成后自动更新进度</p>${planning.message ? `<span class="planning-message">${esc(planning.message)}</span>` : ""}</div><button class="btn small" id="refreshPlanningBtn" type="button">刷新</button></div>
      <div class="planning-history-list">${planCards}</div>
    </article>`;
  return `<section class="planning-page">
    <nav class="planning-subnav" aria-label="学业规划子页面">
      <button type="button" class="${planning.page === "create" ? "is-active" : ""}" data-planning-page="create"><span>创建规划</span><small>设置范围并发布学习任务</small></button>
      <button type="button" class="${planning.page === "history" ? "is-active" : ""}" data-planning-page="history"><span>已发布计划</span><small>查看执行情况与完成进度${plans.length ? ` · ${plans.length} 份` : ""}</small></button>
    </nav>
    ${planning.page === "history" ? historyPage : createPage}
  </section>`;
}

function reportsView() {
  return moduleScaffold("学习报告管理", [
    ["学生 AI 掌握度诊断报告", "基于掌握度测试生成知识结构、薄弱题型和补救建议。"],
    ["学生 AI 学情洞察报告", "基于历史练习数据生成正确率趋势、分层变化和学习建议。"],
    ["班级 AI 报告", "汇总全班薄弱模块、趋势和教学建议。"],
    ["知识点专项报告", "围绕某一知识点生成班级和学生两级报告。"],
    ["报告导出", "后续接入 PDF / Word 导出。"],
  ], reportLinks(["学生报告", "班级报告", "知识点专项报告", "作业结果报告"]));
}

function mistakesView() {
  return moduleScaffold("错题与薄弱项分析", [
    ["班级高频错题", "展示重复错、多人数错和错误率高的题目。"],
    ["学生高频错题", "定位单个学生重复错误或未掌握题目。"],
    ["错因分类", "概念不清、公式错用、读图错误、计算失误、方法遗漏等。"],
    ["相似错误聚合", "合并同类题型、同知识点和同解法路径的错误。"],
    ["课堂讲评推荐", "自动筛选适合课堂讲评的高频错题。"],
  ], mistakeTable());
}

function teacherView() {
  return moduleScaffold("教师指标", [
    ["教学行为指标", "统计作业发布、AI 组卷、报告查看、学生关注等行为。"],
    ["作业使用指标", "展示掌握度测试、补差、培优和分层作业使用情况。"],
    ["学习效果指标", "展示正确率、掌握度和薄弱学生数量变化。"],
    ["干预效果指标", "衡量重讲、培优、补差后的提升效果。"],
    ["系统教学建议", "基于指标和班级表现生成教学优化建议。"],
  ], teacherMetricTable());
}

function setupOptionList(rows, activeValue) {
  return safeArray(rows).map((item) => `<option value="${esc(item.code)}" ${String(item.code) === String(activeValue) ? "selected" : ""}>${esc(item.name)}</option>`).join("");
}

function setupSchoolClasses() {
  const schoolId = String(state.teacher?.school_id || state.teacher?.schoolId || "");
  return visibleClasses().filter((cls) => {
    const clsSchoolId = String(cls.school_id || cls.schoolId || "");
    const schoolMatches = !schoolId || clsSchoolId === schoolId;
    return schoolMatches && canManageClass(cls);
  });
}

function setupKeyHint(label, key, extraClass = "") {
  if (!key) return "";
  const copied = state.copiedClassKey === key;
  return `<div class="setup-key-hint ${extraClass}">
    <span>${esc(label)}</span>
    <b>${esc(key)}</b>
    <button class="btn small" type="button" data-copy-class-key="${esc(key)}">${copied ? "已复制" : "复制"}</button>
  </div>`;
}

function setupActiveClass() {
  const rows = setupSchoolClasses();
  return rows.find((c) => getClassId(c) === String(state.activeClassId)) || rows[0] || {};
}

function setupClassTree() {
  const rows = setupSchoolClasses();
  if (!state.teacher?.school_name) {
    return `<div class="setup-empty">先关联学校后，再在学校下面创建班级。</div>`;
  }
  if (!rows.length) {
    return `<div class="setup-empty">当前学校下暂无该老师创建或管理的班级。</div>`;
  }
  const currentClassId = String(state.activeClassId || getClassId(setupActiveClass()));
  return `<div class="setup-tree-list setup-class-list">${rows.map((cls) => {
    const id = getClassId(cls);
    const active = id && id === currentClassId;
    const count = Number(cls.student_count || cls.studentCount || 0);
    const persistentClassKey = cls.teacher_class_bind_key || cls.teacherClassBindKey || "";
    const latestClassKey = state.setup.latestTeacherClassKey && String(state.setup.latestTeacherClassId) === String(id)
      ? state.setup.latestTeacherClassKey
      : "";
    const classKey = persistentClassKey || latestClassKey;
    const classKeyHtml = setupKeyHint("班级管理密钥", classKey, "setup-class-key");
    return `<div class="setup-tree-group">
      <button class="setup-tree-row ${active ? "is-active" : ""}" type="button" data-setup-class="${esc(id)}">
        <span>${esc(getName(cls))}</span>
        <em>${count} 人</em>
      </button>
      ${classKeyHtml}
    </div>`;
  }).join("")}</div>`;
}

function setupStudentTree() {
  const cls = setupActiveClass();
  if (!getClassId(cls)) {
    return `<div class="setup-empty">先选择或创建班级后，再在班级下面添加学生。</div>`;
  }
  const rows = state.data.students.filter((s) => String(s.class_id || s.classId || "") === getClassId(cls));
  if (!rows.length) {
    return `<div class="setup-empty">当前班级暂无学生。</div>`;
  }
  return `<div class="setup-tree-list setup-student-list">${rows.map((student) => {
    const id = getStudentId(student);
    const active = id && String(id) === String(state.activeStudentId || getStudentId(rows[0]));
    return `<button class="setup-tree-row ${active ? "is-active" : ""}" type="button" data-setup-student="${esc(id)}">
      <span>${esc(getName(student))}</span>
      <em>${esc(student.student_no || student.studentNo || id || "")}</em>
    </button>`;
  }).join("")}</div>`;
}

function manageSetupCardNested() {
  const hasSchool = Boolean(state.teacher?.school_name);
  const activeSetupClass = setupActiveClass();
  const hasClass = Boolean(getClassId(activeSetupClass));
  const canAddStudents = canAddStudentsToClass(activeSetupClass);
  return `
    <article class="panel manage-setup-panel">
      <div class="panel-head split">
        <div>
          <h2>学校建档</h2>
          <span>学校下管理班级，班级下添加学生</span>
        </div>
      </div>
      <div class="setup-flow">
        <section class="setup-step">
          <b>1</b>
          <div class="setup-step-main">
            <h3>当前关联学校</h3>
            <button class="btn primary wide" id="openSchoolModalBtn">关联学校</button>
            ${currentSchoolStatus()}
            ${setupKeyHint("学校关联密钥", state.teacher?.school_bind_key || state.setup.latestSchoolBindKey, "setup-school-key")}
          </div>
        </section>
        <section class="setup-step setup-step-nested">
          <b>2</b>
          <div class="setup-step-main">
            <h3>该学校下的班级</h3>
            ${setupClassTree()}
            <div class="setup-form">
              <input id="setupTeacherClassKey" value="${esc(state.setup.teacherClassKey)}" placeholder="班级管理密钥，例如：TC-ABCD-EFGH-IJKL-MNPQ" />
              <button class="btn" id="setupBindTeacherClassBtn" ${hasSchool ? "" : "disabled"}>绑定已有班级</button>
            </div>
            <div class="setup-form">
              <input id="setupClassName" value="${esc(state.setup.className)}" placeholder="班级名称，例如：高一 3 班" />
              <button class="btn primary" id="setupCreateClassBtn" ${hasSchool ? "" : "disabled"}>创建班级</button>
            </div>
          </div>
        </section>
        <section class="setup-step setup-step-nested">
          <b>3</b>
          <div class="setup-step-main">
            <h3>当前班级下的学生</h3>
            ${setupStudentTree()}
            <div class="setup-form">
              <input id="setupStudentName" value="${esc(state.setup.studentName)}" placeholder="学生姓名，例如：沈宁" />
              <button class="btn primary" id="setupAddStudentBtn" ${hasClass && canAddStudents ? "" : "disabled"}>添加学生</button>
            </div>
          </div>
        </section>
      </div>
    </article>
  `;
}

function manageView() {
  const students = classStudents();
  const cls = activeClass();
  const total = students.length;
  const withAccount = students.filter((s) => accountStatusOf(s) !== "未开通").length;
  const boundCount = students.filter((s) => bindStatusOf(s) === "已绑定").length;
  const activeCount = students.filter((s) => studentStatusOf(s) === "在读").length;
  return `
    <section class="manage-workbench">
      <div class="manage-left-stack">
        ${manageSetupCardNested()}
        ${manageLinkedCard(students, cls)}
        <article class="panel manage-overview-panel">
          <div class="panel-head">
            <h2>班级信息</h2>
          </div>
          <div class="manage-kpis">
            ${manageKpi("班级名称", getName(cls), "班级档案")}
            ${manageKpi("学生人数", total, "名册人数")}
            ${manageKpi("账号开通", withAccount, `未开通 ${Math.max(0, total - withAccount)}`)}
            ${manageKpi("家长绑定", boundCount, `未绑定 ${Math.max(0, total - boundCount)}`)}
          </div>
          <div class="manage-info-grid">
            ${manageInfo("班级 ID", getClassId(cls) || "暂无")}
            ${manageInfo("所属年级", cls?.grade_name || cls?.gradeName || cls?.grade || "暂无")}
            ${manageInfo("学管老师", state.teacher?.name || state.teacher?.teacher_name || "暂无")}
            ${manageInfo("在读学生", `${activeCount} 人`)}
          </div>
          <div class="manage-actions">
            ${canDeleteClass(cls) ? `<button class="btn small danger" id="deleteClassBtn">删除班级</button>` : ""}
            <button class="btn small" disabled>编辑班级信息</button>
            <button class="btn small" disabled>导入学生名单</button>
            <button class="btn small" disabled>批量开通账号</button>
            <button class="btn small" disabled>导出名册</button>
          </div>
        </article>
      </div>

      <article class="panel manage-table-panel">
        <div class="panel-head split">
          <div>
            <h2>学生名册</h2>
            <span>${total} 人</span>
          </div>
        </div>
        ${manageRosterTableWithActions(students)}
      </article>
    </section>
  `;
}

function activeClass() {
  const classes = visibleClasses();
  return classes.find((c) => getClassId(c) === String(state.activeClassId)) || classes[0] || {};
}

function manageKpi(label, value, sub) {
  return `<div class="manage-kpi"><b>${esc(value)}</b><span>${esc(label)}</span><em>${esc(sub)}</em></div>`;
}

function classKeyList() {
  const keys = safeArray(state.activeClassBindKeys);
  if (!keys.length) return `<b>暂无，请先生成</b>`;
  return `<div class="class-key-list">${keys.map((item, index) => {
    const key = String(item.bind_key || item || "");
    return `<div class="class-key-item">
      <b><span>${index + 1}</span>${esc(key)}</b>
      <button class="btn small" data-copy-class-key="${esc(key)}">${state.copiedClassKey === key ? "已复制" : "复制"}</button>
    </div>`;
  }).join("")}</div>`;
}

function manageInfo(label, value) {
  return `<div class="manage-info"><span>${esc(label)}</span><b>${esc(value)}</b></div>`;
}

function canDeleteClass(cls) {
  return Boolean(cls?.can_delete || (cls?.is_virtual && cls?.source_type === "teacher_created"));
}

function canDeleteStudent(student) {
  return Boolean(student?.can_delete || (student?.is_virtual && student?.source_type === "teacher_created"));
}

function canDeleteSchool() {
  if (state.teacher?.can_delete_school !== undefined) return Boolean(state.teacher.can_delete_school);
  const isVirtual = state.teacher?.school_kind === "virtual" || state.teacher?.is_virtual || state.teacher?.source_type === "teacher_created";
  const createdBy = state.teacher?.school_created_by_teacher_id;
  const teacherId = state.teacher?.id || state.teacher?.uid;
  return Boolean(isVirtual && (!createdBy || (teacherId && String(createdBy) === String(teacherId))));
}

function accountStatusOf(student) {
  const raw = student?.account_status ?? student?.accountStatus ?? student?.login_status ?? student?.user_status;
  if (raw === undefined || raw === null || raw === "") return "未开通";
  if (Number(raw) === 1 || raw === true || String(raw).includes("开通") || String(raw).includes("启用")) return "已开通";
  return String(raw);
}

function bindStatusOf(student) {
  const raw = student?.bind_status ?? student?.bindStatus ?? student?.parent_bound ?? student?.is_bound;
  if (raw === undefined || raw === null || raw === "") return "未绑定";
  if (Number(raw) === 1 || raw === true || String(raw).includes("已")) return "已绑定";
  return String(raw);
}

function studentStatusOf(student) {
  const raw = student?.status ?? student?.student_status ?? student?.study_status;
  if (raw === undefined || raw === null || raw === "") return "在读";
  return String(raw);
}

function manageRosterTableWithActionsLegacy(rows) {
  if (!rows.length) return empty("暂无学生名册");
  return `<table class="data-table manage-table">
    <thead><tr><th>学生</th><th>学号</th><th>班级</th><th>绑定密钥</th><th>账号状态</th><th>绑定状态</th><th>学生状态</th></tr></thead>
    <tbody>${rows.map((s) => {
      const account = accountStatusOf(s);
      const binding = bindStatusOf(s);
      const status = studentStatusOf(s);
      const bindKey = String(s.student_bind_key || s.bind_key || "");
      return `<tr>
        <td><b>${esc(getName(s))}</b></td>
        <td>${esc(s.student_no || s.student_number || s.studentId || getStudentId(s))}</td>
        <td>${esc(s.class_name || s.className || getName(activeClass()))}</td>
        <td>${bindKey ? `<div class="student-key-cell"><b>${esc(bindKey)}</b><button class="btn small" data-copy-class-key="${esc(bindKey)}">${state.copiedClassKey === bindKey ? "已复制" : "复制"}</button></div>` : `<span class="muted">暂无</span>`}</td>
        <td><span class="tag ${account === "已开通" ? "ok" : "gray"}">${esc(account)}</span></td>
        <td><span class="tag ${binding === "已绑定" ? "ok" : "gray"}">${esc(binding)}</span></td>
        <td><span class="tag ${status === "在读" ? "ok" : "gray"}">${esc(status)}</span></td>
      </tr>`;
    }).join("")}</tbody>
  </table>`;
}

function manageRosterTable(rows) {
  if (!rows.length) return empty("暂无学生名册");
  return `<table class="data-table manage-table">
    <thead><tr><th>学生</th><th>学号</th><th>班级</th><th>绑定密钥</th><th>账号状态</th><th>绑定状态</th><th>学生状态</th><th>操作</th></tr></thead>
    <tbody>${rows.map((s) => {
      const account = accountStatusOf(s);
      const binding = bindStatusOf(s);
      const status = studentStatusOf(s);
      const bindKey = String(s.student_bind_key || s.bind_key || "");
      const studentId = getStudentId(s);
      return `<tr>
        <td><b>${esc(getName(s))}</b></td>
        <td>${esc(s.student_no || s.student_number || s.studentId || studentId)}</td>
        <td>${esc(s.class_name || s.className || getName(activeClass()))}</td>
        <td>${bindKey ? `<div class="student-key-cell"><b>${esc(bindKey)}</b><button class="btn small" data-copy-class-key="${esc(bindKey)}">${state.copiedClassKey === bindKey ? "已复制" : "复制"}</button></div>` : `<span class="muted">暂无</span>`}</td>
        <td><span class="tag ${account.includes("已") ? "ok" : "gray"}">${esc(account)}</span></td>
        <td><span class="tag ${binding.includes("已") ? "ok" : "gray"}">${esc(binding)}</span></td>
        <td><span class="tag ${status === "在读" ? "ok" : "gray"}">${esc(status)}</span></td>
        <td><button class="btn small danger" data-delete-student="${esc(studentId)}">删除</button></td>
      </tr>`;
    }).join("")}</tbody>
  </table>`;
}

function manageRosterTableWithActions(rows) {
  if (!rows.length) return empty("暂无学生名册");
  return `<table class="data-table manage-table">
    <thead><tr><th>学生</th><th>学号</th><th>班级</th><th>绑定密钥</th><th>账号状态</th><th>绑定状态</th><th>学生状态</th><th>操作</th></tr></thead>
    <tbody>${rows.map((s) => {
      const account = accountStatusOf(s);
      const binding = bindStatusOf(s);
      const status = studentStatusOf(s);
      const bindKey = String(s.student_bind_key || s.bind_key || "");
      const studentId = getStudentId(s);
      return `<tr>
        <td><b>${esc(getName(s))}</b></td>
        <td>${esc(s.student_no || s.student_number || s.studentId || studentId)}</td>
        <td>${esc(s.class_name || s.className || getName(activeClass()))}</td>
        <td>${bindKey ? `<div class="student-key-cell"><b>${esc(bindKey)}</b><button class="btn small" data-copy-class-key="${esc(bindKey)}">${state.copiedClassKey === bindKey ? "已复制" : "复制"}</button></div>` : `<span class="muted">暂无</span>`}</td>
        <td><span class="tag ${account.includes("已") ? "ok" : "gray"}">${esc(account)}</span></td>
        <td><span class="tag ${binding.includes("已") ? "ok" : "gray"}">${esc(binding)}</span></td>
        <td><span class="tag ${status === "在读" || status.includes("读") ? "ok" : "gray"}">${esc(status)}</span></td>
        <td>${canDeleteStudent(s) ? `<button class="btn small danger" data-delete-student="${esc(studentId)}">删除</button>` : `<span class="muted">真实数据</span>`}</td>
      </tr>`;
    }).join("")}</tbody>
  </table>`;
}

function questionBankView() {
  if (state.questionBank.previewNodeUid) return questionBankPreviewView();
  return `
    <section class="content-grid question-bank-layout">
      <article class="panel">
        <div class="panel-head split">
          <div>
            <h2>资料库</h2>
            <p class="muted">仅展示本校资料，教师上传后统一进入学校题库</p>
          </div>
          <div class="qb-head-actions">
            <button class="btn primary small" id="qbOpenUploadModalBtn">上传资料</button>
            <button class="btn primary small" id="qbOpenCopyModalBtn">复制资料</button>
          </div>
        </div>
        ${questionBankToolbar()}
        ${questionBankNodeTable()}
      </article>
    </section>
  `;
}

function questionBankSourceLabel(row, fallback = "资料") {
  if (row?.source_category === "video_explanation") return "专属讲义";
  return row?.source_category_label || row?.source_label || fallback;
}

function questionBankNodeTitle(row) {
  if (row?.source_category === "video_explanation" && row?.content_type === "source_category_folder") {
    return "专属讲义";
  }
  return row?.title || "-";
}

function teacherVisibleQuestionBankRows(rows) {
  return safeArray(rows).filter((row) => (
    row?.bank_scope === "school"
    || row?.content_type === "source_category_folder"
  ));
}

function questionBankToolbar() {
  const sourceTypes = state.data.questionBankTypes?.source_categories || {
    chapter_practice: "章节练习",
    school_paper: "学校试卷",
    gaokao_real: "高考真题",
    user_upload: "用户上传",
    ai_generated: "AI 生成",
    premium_album: "精品专辑",
    video_explanation: "专属讲义",
  };
  const nodeTypes = state.data.questionBankTypes?.node_kinds || { folder: "文件夹", file: "文件" };
  return `<div class="qb-toolbar">
    <select id="qbSourceCategory">
      <option value="all" ${state.questionBank.sourceCategory === "all" ? "selected" : ""}>全部来源</option>
      ${Object.entries(sourceTypes).map(([value, label]) => `<option value="${esc(value)}" ${state.questionBank.sourceCategory === value ? "selected" : ""}>${esc(label)}</option>`).join("")}
    </select>
    <select id="qbNodeKind">
      <option value="all" ${state.questionBank.nodeKind === "all" ? "selected" : ""}>全部层级</option>
      ${Object.entries(nodeTypes).map(([value, label]) => `<option value="${esc(value)}" ${state.questionBank.nodeKind === value ? "selected" : ""}>${esc(label)}</option>`).join("")}
    </select>
    <input id="qbKeyword" value="${esc(state.questionBank.keyword)}" placeholder="按资料名称搜索" />
    <button class="btn" id="qbSearchBtn">查询</button>
  </div>`;
}

function questionBankBreadcrumbs() {
  const path = safeArray(state.questionBank.nodePath);
  return `<nav class="qb-breadcrumbs" aria-label="资料层级">
    <button type="button" data-qb-level="-1" class="${path.length ? "" : "is-current"}">资料根目录</button>
    ${path.map((node, index) => `<span>›</span><button type="button" data-qb-level="${index}" class="${index === path.length - 1 ? "is-current" : ""}">${esc(node.title || "未命名目录")}</button>`).join("")}
    <small>${path.length ? `第 ${path.length + 1} 层` : "第 1 层"}</small>
  </nav>`;
}

function questionBankKindLabel(kind, row = null) {
  if (row?.content_type === "source_category_folder") {
    return "来源分类";
  }
  if (row?.source_category === "video_explanation") {
    return kind === "folder" ? "讲义目录" : "讲义";
  }
  const map = { folder: "文件夹", file: "文件", question: "题目" };
  return map[kind] || kind || "-";
}

function questionBankNodeTable() {
  const rows = safeArray(state.data.questionBankNodes);
  if (!rows.length) return empty("当前层级暂无学校资料。可返回上一级，或调整来源筛选。");
  return `<table class="data-table qb-table">
    <thead><tr><th>资料</th><th>层级</th><th>子项</th><th>操作</th></tr></thead>
    <tbody>${questionBankTreeRows(rows).join("")}</tbody>
  </table>`;
}

function questionBankTreeRows(rows, depth = 0) {
  return teacherVisibleQuestionBankRows(rows).flatMap((row) => {
    const uid = String(row.node_uid || "");
    const active = uid === state.questionBank.selectedNodeUid;
    const hasChildren = Number(row.child_count || 0) > 0;
    const isVideo = row.source_category === "video_explanation";
    const canPreview = row.node_kind === "file" && !hasChildren && !isVideo;
    const canDistribute = row.node_kind !== "question"
      && row.bank_scope !== "student"
      && row.content_type !== "source_category_folder";
    const expanded = state.questionBank.expandedNodeUids?.has(uid);
    const loading = state.questionBank.loadingNodeUids?.has(uid);
    const children = safeArray(state.data.questionBankChildrenByNodeUid?.[uid]);
    const titlePrefix = row.node_kind === "question" ? questionBankQuestionPreview(row) : "";
    const rowHtml = `<tr class="${active ? "is-selected" : ""}" data-qb-node="${esc(uid)}">
      <td>
        <div class="qb-node-title qb-tree-depth-${Math.min(depth, 6)}" style="--qb-depth:${depth}">
          ${hasChildren ? `<button type="button" class="qb-tree-toggle ${expanded ? "is-expanded" : ""}" data-qb-open="${esc(uid)}" aria-label="${expanded ? "收起" : "展开"}">${loading ? "…" : expanded ? "−" : "+"}</button>` : `<span class="qb-tree-leaf"></span>`}
          <span class="qb-node-icon ${esc(row.node_kind || "folder")}">${isVideo ? "播" : row.node_kind === "question" ? "题" : row.node_kind === "file" ? "卷" : "夹"}</span>
          <div>
            <b>${esc(questionBankNodeTitle(row))}</b>
            ${titlePrefix ? `<p>${esc(titlePrefix)}</p>` : ""}
          </div>
        </div>
      </td>
      <td><span class="tag gray">${esc(questionBankKindLabel(row.node_kind, row))}</span></td>
      <td>${esc(row.child_count ?? 0)}</td>
      <td>
        ${canPreview ? `<button type="button" class="btn primary small" data-qb-preview="${esc(uid)}">进入</button>` : ""}
        ${canDistribute ? `<button type="button" class="btn small" data-qb-distribute="${esc(uid)}">分发</button>` : ""}
      </td>
    </tr>`;
    return expanded ? [rowHtml, ...questionBankTreeRows(children, depth + 1)] : [rowHtml];
  });
}

function questionBankPreviewView() {
  const data = state.questionBank.previewData || {};
  const node = data.node || {};
  const paper = data.paper || {};
  const questions = safeArray(data.questions);
  const questionCount = Number(data.page_record_count ?? questions.length) || questions.length;
  return `
    <section class="content-grid question-bank-layout">
      <article class="panel qb-preview-panel">
        <div class="panel-head split">
          <div>
            <button class="btn small" id="qbPreviewBackBtn">返回资料库</button>
            <h2>${esc(data.page_title || paper.paper_title || node.title || "资料预览")}</h2>
            <p class="muted">${esc(paper.subject_name || "")}${paper.subject_name ? " · " : ""}${questionCount ? `${questionCount} 题` : "未解析题目"}</p>
          </div>
          <div class="qb-preview-actions">
            <button class="btn primary small" id="qbToggleAllAnswersBtn">${state.questionBank.previewAnswersExpanded ? "全部收起" : "全部展开"}</button>
            <span class="tag gray">${esc(questionBankSourceLabel(node))}</span>
          </div>
        </div>
        ${safeArray(data.original_files).length ? `<div class="panel-actions">${data.original_files.map((file, index) => `<button class="btn small" data-original-download="${index}">下载 ${esc(file.name)}</button>`).join("")}</div>` : ""}
        ${state.questionBank.previewLoading ? empty("正在加载资料内容...") : questionBankPreviewPaper(data)}
      </article>
    </section>
  `;
}

function questionBankPreviewPaper(data) {
  const questions = safeArray(data?.questions);
  if (questions.length) {
    return sharedQuestionBlockRenderer.renderQuestionBlockPreview(questions, {
      showAllAnswers: state.questionBank.previewAnswersExpanded,
    });
  }
  const pageHtml = String(data?.page_html || "").trim();
  if (pageHtml) {
    return `<div class="qb-paper-preview qb-page-html question-preview ${state.questionBank.previewAnswersExpanded ? "is-all-expanded" : ""}">
      ${questionBankPreparePageHtml(pageHtml, data)}
    </div>`;
  }
  return empty("暂无题目内容。");
}

function questionBankPreparePageHtml(rawHtml, data = {}) {
  const nodeUid = data.assets_node_uid || data.node_uid || data.node?.node_uid || data.paper?.node_uid || state.questionBank.previewNodeUid || "";
  const assetsBase = data.assets_base || (nodeUid ? `/api/school/question-bank/nodes/${nodeUid}/assets/` : "");
  const html = sanitizeQuestionBankPageHtml(normalizeQuestionHtml(rawHtml, { assets_base: assetsBase }));
  return html.replace(/(<div\b[^>]*class=["'][^"']*\btk-quest-item\b[^"']*["'][^>]*>)/gi, (match) => {
    return `${match}<button type="button" class="qb-answer-toggle btn small" data-qb-answer-toggle>${state.questionBank.previewAnswersExpanded ? "收起答案" : "展开答案"}</button>`;
  });
}

function sanitizeQuestionBankPageHtml(html) {
  const template = document.createElement("template");
  template.innerHTML = String(html || "");
  template.content.querySelectorAll("script, style, iframe, object, embed, link, meta").forEach((el) => el.remove());
  const noisySelector = [
    ".ques-additional",
    ".look-more-src",
    ".quest-source",
    ".ques-source",
    ".source-info",
    ".source",
    ".operate",
    ".operation",
    ".actions",
    ".similar",
    ".collect",
    ".basket",
    ".wrong",
    ".recommend",
    ".item.knowlegde",
    ".item.knowledge",
    ".exam-item__info",
  ].join(",");
  template.content.querySelectorAll(noisySelector).forEach((el) => el.remove());
  template.content.querySelectorAll("*").forEach((el) => {
    if (el.closest(".item.answer, .item.analysis, .exam-answer, .exam-analysis")) return;
    if (el.matches(".tk-quest-item") || el.querySelector(".tk-quest-item")) return;
    const text = (el.textContent || "").replace(/\s+/g, "");
    if (
      /访问过于频繁|触发挑战|加入试题篮|相似题|收藏|纠错|详情|卷引用|组卷/.test(text)
      && text.length <= 140
    ) {
      el.remove();
    }
  });
  template.content.querySelectorAll("a").forEach((el) => {
    const span = document.createElement("span");
    span.innerHTML = el.innerHTML;
    span.className = "qb-page-text-link";
    el.replaceWith(span);
  });
  return template.innerHTML;
}

function questionBankPreviewQuestion(question, index) {
  const no = question.question_no || question.no || index + 1;
  const stem = question.stem_html_tex || question.stem_resolved || question.stem_html || question.stem || question.content || question.question_content || "";
  const options = safeArray(question.options_resolved || question.options || question.option_list || question.choices);
  const htmlOptions = options.map((option) => normalizeQuestionHtml(optionHtml(option), question));
  const longOptions = htmlOptions.some((html) => html.replace(/<[^>]+>/g, "").replace(/\s+/g, "").length > 24);
  const imageOptions = htmlOptions.some((html) => /<img\b/i.test(html));
  const answer = question.answer_html || question.answer || question.answer_text || "";
  const analysis = question.analysis_html || question.analysis || question.explanation || "";
  return `
    <article class="qb-preview-question ${state.questionBank.previewAnswersExpanded ? "is-answer-open" : ""}" data-qb-question-card>
      <div class="qb-preview-question-head">
        <b>第${esc(no)}题</b>
        ${(answer || analysis) ? `<button type="button" class="btn small" data-qb-answer-toggle>${state.questionBank.previewAnswersExpanded ? "收起答案" : "展开答案"}</button>` : ""}
        ${question.qid ? `<code>${esc(question.qid)}</code>` : ""}
      </div>
      <div class="question-preview">
        <div class="question-stem mathjax">${normalizeQuestionHtml(stem, question) || "暂无题面数据"}</div>
        ${htmlOptions.length ? `<div class="question-options ${longOptions ? "question-options--long" : ""} ${imageOptions ? "question-options--image" : ""}">${htmlOptions.map((html) => `<div class="question-option mathjax">${html}</div>`).join("")}</div>` : ""}
        ${(answer || analysis) ? `<div class="qb-preview-answer">
          ${answer ? `<section><h4>答案</h4><div class="mathjax">${normalizeQuestionHtml(answer, question)}</div></section>` : ""}
          ${analysis ? `<section><h4>解析</h4><div class="mathjax">${normalizeQuestionHtml(analysis, question)}</div></section>` : ""}
        </div>` : ""}
      </div>
    </article>
  `;
}

function questionBankQuestionPreview(row) {
  return String(row.stem || row.question_stem || row.content || row.preview || "").replace(/\s+/g, " ").slice(0, 90);
}

function questionBankActionBox(selected) {
  return `<div class="qb-section qb-action-box">
    <div class="qb-selected ${selected ? "" : "is-empty"}">
      <span>${selected ? "当前选中" : "当前未选择"}</span>
      <b>${esc(selected?.title || "可直接输入 Key / Value 复制资料")}</b>
      <code>${selected ? `${esc(selected.resource_uid ? "resource_uid" : "node_uid")} = ${esc(selected.resource_uid || selected.node_uid)}` : "选择左侧资料后可查看下级内容"}</code>
    </div>
    <div class="qb-action-buttons">
      <button class="btn primary" id="qbOpenUploadModalBtn">上传资料</button>
      <button class="btn primary" id="qbOpenCopyModalBtn">复制资料</button>
    </div>
  </div>`;
}

function questionBankCopyBox(selected) {
  const candidate = questionBankCopyCandidate(selected);
  const copyKey = state.questionBank.copyKey || candidate?.key || "resource_uid";
  const copyValue = state.questionBank.copyValue || "";
  const selectedSummary = candidate
    ? `<div class="qb-selected">
        <span>可复制当前选中资料</span>
        <b>${esc(candidate.title)}</b>
        <code>${esc(candidate.key)} = ${esc(candidate.value)}</code>
      </div>`
    : `<div class="qb-copy-guide">
        <b>粘贴资料标识</b>
        <span>从题库管理端复制完整的资料 UID；来源分类文件夹不能作为复制对象。</span>
      </div>`;
  return `<div class="qb-section">
    ${selectedSummary}
    <div class="qb-form qb-copy-form">
      <label class="qb-copy-field">
        <span>复制方式</span>
        <select id="qbCopyKey">
          <option value="resource_uid" ${copyKey === "resource_uid" ? "selected" : ""}>资料 UID（推荐）</option>
          <option value="node_uid" ${copyKey === "node_uid" ? "selected" : ""}>节点 UID（含下级）</option>
        </select>
      </label>
      <label class="qb-copy-field qb-copy-value-field">
        <span>${copyKey === "resource_uid" ? "资料 UID" : "节点 UID"}</span>
        <input id="qbCopyValue" value="${esc(copyValue)}" title="${esc(copyValue)}" spellcheck="false" autocomplete="off" placeholder="${copyKey === "resource_uid" ? "例如：QB-P-K4PA-CZF2-365L" : "例如：QB-FD-XXXX-XXXX-XXXX"}" />
      </label>
      <button class="btn primary" id="qbCopyBtn" ${copyValue ? "" : "disabled"}>复制资料</button>
    </div>
  </div>`;
}

function questionBankCopyCandidate(selected) {
  if (!selected || selected.node_kind === "question" || selected.content_type === "source_category_folder") return null;
  const resourceUid = String(selected.resource_uid || "").trim();
  const nodeUid = String(selected.node_uid || "").trim();
  if (resourceUid) return { key: "resource_uid", value: resourceUid, title: selected.title || "未命名资料" };
  if (nodeUid) return { key: "node_uid", value: nodeUid, title: selected.title || "未命名节点" };
  return null;
}

function questionBankUploadBox() {
  return `<div class="qb-section">
    <h3>上传资料</h3>
    <div class="qb-upload-form">
      <select id="qbUploadType">
        <option value="album" ${state.questionBank.uploadKind === "album" ? "selected" : ""}>标准专辑</option>
        <option value="practice" ${state.questionBank.uploadKind === "practice" ? "selected" : ""}>练习题</option>
        <option value="practice_paper" ${state.questionBank.uploadKind === "practice_paper" ? "selected" : ""}>练习卷</option>
        <option value="exam_paper" ${state.questionBank.uploadKind === "exam_paper" ? "selected" : ""}>学校考试卷</option>
      </select>
      <input id="qbUploadTitle" value="${esc(state.questionBank.uploadTitle)}" placeholder="资料名称，可不填，默认使用文件夹名称" />
      <div class="qb-upload-pickers">
        <label class="qb-file-picker qb-file-picker-primary">
          <span>选择本地文件夹</span>
          <small>自动保留 page.json、题图和答案图的目录结构</small>
          <input id="qbUploadFiles" class="qb-hidden-file-input" type="file" multiple webkitdirectory directory />
        </label>
        <label class="qb-file-picker">
          <span>选择本地文件</span>
          <small>支持 Word、PDF、JSON 和图片</small>
          <input id="qbUploadDocuments" class="qb-hidden-file-input" type="file" multiple accept=".pdf,.doc,.docx,.json,image/*" />
        </label>
      </div>
      <div class="qb-upload-selection">${esc(state.questionBank.uploadSelectionLabel || "尚未选择文件夹")}</div>
      <div class="qb-upload-note">选择包含 page.json 的题库资料文件夹；题目图片、答案图片等子目录会按原结构一并上传并缓存。</div>
      <details>
        <summary>兼容本机目录导入</summary>
        <input id="qbStandardFolderPath" value="${esc(state.questionBank.standardFolderPath)}" placeholder="仅供后端与资料位于同一台电脑时使用" />
      </details>
      <button class="btn primary" id="qbImportStandardFolderBtn">上传并入库</button>
    </div>
  </div>`;
}

function questionBankChildrenBox(selected) {
  const rows = safeArray(state.data.questionBankChildren);
  return `<div class="qb-section">
    <h3>下级内容</h3>
    ${!selected ? empty("先选择一个资料节点") : !rows.length ? empty("当前节点暂无下级内容") : `<div class="qb-child-list">${rows.slice(0, 80).map((row) => `
      <button class="${row.node_uid === state.questionBank.selectedNodeUid ? "is-active" : ""}" data-qb-node="${esc(row.node_uid)}">
        <span>${esc(questionBankKindLabel(row.node_kind))}</span>
        <b>${esc(row.title || "-")}</b>
        <code>${esc(row.node_uid)}</code>
      </button>
    `).join("")}</div>`}
  </div>`;
}

function questionBankOperationModal() {
  if (state.route !== "questionbank" || !state.questionBank.modal) return "";
  const selected = state.questionBank.currentNode || state.data.questionBankNodes.find((item) => item.node_uid === state.questionBank.selectedNodeUid) || null;
  const isCopy = state.questionBank.modal === "copy";
  const isDistribute = state.questionBank.modal === "distribute";
  const title = isDistribute ? "下发资料" : isCopy ? "复制资料" : "上传资料";
  return `
    <div class="modal-backdrop" data-close-qb-modal>
      <section class="modal-panel qb-modal" role="dialog" aria-modal="true" aria-label="${title}">
        <div class="modal-head">
          <div>
            <h2>${title}</h2>
            <span>${isDistribute ? "按班级下发供全班与分层规划使用；按个人下发进入学生个人资料库。" : isCopy ? "资料将复制到学校题库，并保留来源 UID。" : "上传资料将统一进入学校题库审核流程。"}</span>
          </div>
          <button class="icon-btn" type="button" id="closeQuestionBankModalBtn" aria-label="关闭">×</button>
        </div>
        <div class="modal-body">
          ${isDistribute ? questionBankDistributeBox(selected) : isCopy ? questionBankCopyBox(selected) : `${questionBankUploadBox()}${questionBankFolderBox()}`}
        </div>
      </section>
    </div>
  `;
}

function questionBankDistributeBox(selected) {
  const classes = visibleClasses();
  const selectedClassIds = state.questionBank.distributionClassIds || new Set();
  const students = safeArray(state.data.students).filter((student) => selectedClassIds.has(String(student.class_id || student.classId || "")));
  const selectedIds = state.questionBank.distributionStudentIds || new Set();
  const studentIds = students.map((student) => String(getStudentId(student))).filter(Boolean);
  const selectedCount = studentIds.filter((id) => selectedIds.has(id)).length;
  const allSelected = studentIds.length > 0 && selectedCount === studentIds.length;
  const selectedClassCount = classes.filter((cls) => selectedClassIds.has(getClassId(cls))).length;
  const allClassesSelected = classes.length > 0 && selectedClassCount === classes.length;
  const targetType = state.questionBank.distributionTargetType === "student" ? "student" : "class";
  const classBlock = classes.length ? `<div class="qb-student-distribution-toolbar">
      <span>选择班级 <b>${selectedClassCount}/${classes.length}</b></span>
      <button class="btn small" type="button" id="qbSelectAllClassesBtn">${allClassesSelected ? "取消全选" : "全选"}</button>
    </div>
    <div class="qb-student-distribution-list qb-class-distribution-list">
      ${classes.map((cls) => `<label><input type="checkbox" data-qb-class-id="${esc(getClassId(cls))}" ${selectedClassIds.has(getClassId(cls)) ? "checked" : ""} /><span><b>${esc(getName(cls))}</b><small>班级</small></span></label>`).join("")}
    </div>` : empty("当前没有可分发的班级");
  const studentBlock = students.length ? `<div class="qb-student-distribution-toolbar">
      <span>选择学生 <b>${selectedCount}/${studentIds.length}</b></span>
      <button class="btn small" type="button" id="qbSelectAllStudentsBtn">${allSelected ? "取消全选" : "全选"}</button>
    </div>
    <div class="qb-student-distribution-list">
      ${students.map((student) => {
        const id = String(getStudentId(student));
        return `<label><input type="checkbox" data-qb-student-id="${esc(id)}" ${selectedIds.has(id) ? "checked" : ""} /><span><b>${esc(getName(student))}</b><small>${esc(student.class_name || "所带班级")}</small></span></label>`;
      }).join("")}
    </div>` : empty(selectedClassCount ? "所选班级暂无学生" : "请先选择班级");
  return `<div class="qb-section">
    <div class="qb-selected ${selected ? "" : "is-empty"}">
      <span>待分发资料</span>
      <b>${esc(selected?.title || "未选择资料")}</b>
      <code>${esc(selected?.node_uid || "-")}</code>
    </div>
    <div class="qb-distribution-targets" role="group" aria-label="资料下发方式">
      <button type="button" class="${targetType === "class" ? "is-active" : ""}" data-qb-distribution-target="class"><b>按班级下发</b><span>用于全班、ABC 分层规划</span></button>
      <button type="button" class="${targetType === "student" ? "is-active" : ""}" data-qb-distribution-target="student"><b>按个人下发</b><span>进入所选学生个人资料库</span></button>
    </div>
    ${classBlock}
    ${targetType === "student" ? studentBlock : ""}
    <button class="btn primary" id="qbDistributeBtn" ${selected && (targetType === "class" ? selectedClassCount : selectedCount) ? "" : "disabled"}>${targetType === "class" ? "下发给已选班级" : "下发给已选学生"}</button>
  </div>`;
}

function questionBankFolderBox() {
  return `<div class="qb-section">
    <h3>新建文件夹</h3>
    <div class="qb-form qb-folder-form">
      <input id="qbNewFolderTitle" value="${esc(state.questionBank.newFolderTitle)}" placeholder="文件夹名称，例如：高三一轮复习" />
      <button class="btn" id="qbCreateFolderBtn">创建文件夹</button>
    </div>
  </div>`;
}

function moduleScaffold(title, items, detailHtml) {
  return `
    <section class="content-grid cols-2">
      <article class="panel">
        <div class="panel-head"><h2>${esc(title)}</h2><button class="btn primary small" data-route="ai">生成练习</button></div>
        <div class="feature-list">
          ${items.map(([name, desc]) => `<div><h3>${esc(name)}</h3><p>${esc(desc)}</p></div>`).join("")}
        </div>
      </article>
      <article class="panel">
        <div class="panel-head"><h2>当前数据入口</h2><span class="muted">继续接后端时从这里细化</span></div>
        ${detailHtml}
      </article>
    </section>
  `;
}

function statCard(label, value, sub) {
  return `<article class="stat-card"><b>${esc(value)}</b><span>${esc(label)}</span>${sub ? `<em>${esc(sub)}</em>` : ""}</article>`;
}

function todo(title, desc, label, tone) {
  return `<div class="todo-item"><div><b>${esc(title)}</b><span>${esc(desc)}</span></div><span class="tag ${tone}">${esc(label)}</span></div>`;
}

function overviewRow(label, value, progress) {
  return `<div class="overview-row"><div><b>${esc(label)}</b><span>${esc(value)}</span></div><div class="progress"><i style="width:${Math.max(4, Math.min(100, progress))}%"></i></div></div>`;
}

function knowledgeCards(rows) {
  const list = rows;
  if (!list.length) return empty("暂无真实知识点数据");
  return `<div class="knowledge-cards">${list.map((kp) => `<button data-kp="${esc(kp.id)}"><b>${esc(kp.name)}</b><span>${pctOrEmpty(kp.raw.mastery ?? kp.raw.mastery_score)}</span><em>建议重讲 / 专项练习</em></button>`).join("")}</div>`;
}

function studentList(rows, selectable = false) {
  if (!rows.length) return empty("暂无学生数据");
  return `<div class="student-list">${rows.map((s) => {
    const id = getStudentId(s);
    const layer = layerOf(s);
    return `<button class="${id === state.activeStudentId ? "is-active" : ""}" ${selectable ? `data-student="${esc(id)}"` : ""}><b>${esc(getName(s))}</b><em class="tag ${layerTone(layer)}">${layer}</em></button>`;
  }).join("")}</div>`;
}

function studentPortraitList(rows, activePortrait = null) {
  if (!rows.length) return empty("暂无学生数据");
  return `<div class="student-list student-list--portrait">${rows.map((student) => {
    const id = getStudentId(student);
    const layer = id === state.activeStudentId && activePortrait ? activePortrait.layer : resolvedStudentLayer(student);
    const shortLayer = layer.startsWith("A") ? "A" : layer.startsWith("B") ? "B" : layer.startsWith("C") ? "C" : "—";
    return `<button class="${id === state.activeStudentId ? "is-active" : ""}" data-student="${esc(id)}" title="${esc(`${getName(student)} · ${layer}`)}"><b>${esc(getName(student))}</b><em class="tag ${layerTone(layer)}">${shortLayer}</em></button>`;
  }).join("")}</div>`;
}

function layerCard(title, rows) {
  return `<article class="panel layer-card"><div class="panel-head"><h2>${esc(title)}</h2><span class="tag ${layerTone(title)}">${rows.length} 人</span></div>${studentList(rows.slice(0, 8))}<div class="panel-actions"><button class="btn small" data-route="ai">分层下发作业</button></div></article>`;
}

function knowledgeTable(rows) {
  const list = rows;
  if (!list.length) return empty("暂无真实知识点数据");
  return `<table class="data-table"><thead><tr><th>知识点</th><th>掌握度</th><th>教学建议</th></tr></thead><tbody>${list.map((kp) => {
    const mastery = Number(kp.raw.mastery || kp.raw.mastery_score || 0);
    return `<tr><td style="padding-left:${12 + kp.depth * 16}px">${esc(kp.name)}</td><td>${pct(mastery)}</td><td>${esc(kp.raw.mastery_status || kp.raw.status || "查看统一诊断")}</td></tr>`;
  }).join("")}</tbody></table>`;
}

function masteryStudentTable() {
  const rows = state.data.classMastery;
  if (!rows.length) return empty("暂无真实学生掌握度数据");
  return `<table class="data-table"><thead><tr><th>学生</th><th>掌握度</th><th>建议</th></tr></thead><tbody>${rows.map((row) => `<tr><td>${esc(row.student_name || row.name)}</td><td>${pct(row.mastery)}</td><td>${row.layer_code === "C" ? "加入补差" : row.layer_code === "A" ? "培优拓展" : "保持跟踪"}</td></tr>`).join("")}</tbody></table>`;
}

function advice(title, body) {
  return `<div><b>${esc(title)}</b><p>${esc(body)}</p></div>`;
}

function reportLinks(labels) {
  return `<div class="report-links">${labels.map((label) => `<button><b>${esc(label)}</b><span>查看 / 导出 / 生成练习</span></button>`).join("")}</div>`;
}

function teacherExamList() {
  const rows = state.data.teacherExams;
  if (!rows.length) return empty("暂无考试数据");
  return rows.map((e) => `<button class="${String(e.exam_id) === String(state.activeExamId) ? "is-active" : ""}" data-exam-id="${esc(e.exam_id)}"><b>${esc(e.exam_name)}</b><span>${esc(e.subject_name)} · ${esc(e.class_name)}</span><em>均分 ${score(e.average_score)} / ${esc(e.student_count)} 人</em></button>`).join("");
}

function trendBars(rows) {
  const list = safeArray(rows);
  if (!list.length) return empty("暂无趋势数据");
  const max = Math.max(...list.map((r) => Number(r.average_score || 0)), 1);
  return `<div class="bar-list">${list.map((r) => `<div><span>${esc(r.exam_name)}</span><i><b style="width:${Math.max(4, (Number(r.average_score || 0) / max) * 100)}%"></b></i><em>${score(r.average_score)}</em></div>`).join("")}</div>`;
}

function scoreBands(rows) {
  const list = safeArray(rows);
  if (!list.length) return empty("暂无分数段数据");
  return `<div class="bar-list">${list.map((b) => `<div><span>${esc(b.label)}</span><i><b style="width:${Number(b.ratio || 0) * 100}%"></b></i><em>${esc(b.count)} 人</em></div>`).join("")}</div>`;
}

function studentTagFilter() {
  const tags = ["全部", "重点关注", "进步明显", "波动下降", "优势学生", "班级前列"];
  return `<div class="tag-filter">${tags.map((tag) => `<button class="tag ${state.studentTag === tag ? "ok" : "gray"}" data-student-tag="${esc(tag)}">${esc(tag)}</button>`).join("")}</div>`;
}

function examStudentTable(rows) {
  let list = safeArray(rows);
  if (state.studentTag !== "全部") list = list.filter((row) => safeArray(row.tags).includes(state.studentTag));
  if (!list.length) return empty("暂无学生成绩数据");
  return `<table class="data-table"><thead><tr><th>学生</th><th>分数</th><th>排名</th><th>分数变化</th><th>标签</th></tr></thead><tbody>${list.map((s) => `<tr><td>${esc(s.student_name)}</td><td><b>${score(s.score)}</b></td><td>${esc(s.class_rank || "-")}</td><td>${changeTag(s.score_change, "分")}</td><td>${safeArray(s.tags).map((tag) => `<span class="tag gray">${esc(tag)}</span>`).join("")}</td></tr>`).join("")}</tbody></table>`;
}

function questionTable(rows) {
  if (!safeArray(rows).length) return empty("暂无题目得分明细，导入题目结果后显示");
  return `<table class="data-table"><thead><tr><th>题号</th><th>均分</th><th>得分率</th><th>正确率</th><th>作答人数</th></tr></thead><tbody>${rows.map((q) => `<tr><td>${esc(q.question_no)}</td><td>${score(q.average_score)} / ${score(q.full_score)}</td><td>${pct(q.score_rate)}</td><td>${pct(q.correct_rate)}</td><td>${esc(q.answer_count)}</td></tr>`).join("")}</tbody></table>`;
}

function knowledgeScoreTable(rows) {
  if (!safeArray(rows).length) return empty("暂无知识点得分明细，导入知识点映射后显示");
  return `<table class="data-table"><thead><tr><th>知识点</th><th>关联题数</th><th>得分率</th></tr></thead><tbody>${rows.map((k) => `<tr><td>${esc(k.knowledge_name)}</td><td>${esc(k.question_count)}</td><td>${pct(k.score_rate)}</td></tr>`).join("")}</tbody></table>`;
}

function changeTag(value, unit) {
  if (value === null || value === undefined || value === "") return "-";
  const n = Number(value);
  const tone = n > 0 ? "ok" : n < 0 ? "danger" : "gray";
  return `<span class="tag ${tone}">${n > 0 ? "+" : ""}${score(n, 0)}${esc(unit)}</span>`;
}

function choice(key, value) {
  return `<button class="${state.wizard[key] === value ? "is-active" : ""}" data-choice="${esc(key)}" data-value="${esc(value)}"><b>${esc(value)}</b><span>${choiceDesc(value)}</span></button>`;
}

function isRetentionWizard() {
  return state.wizard.type === "星火回望";
}

function isPersonalizedWizard() {
  return state.wizard.type !== "学情测评";
}

function wizardPracticeMode() {
  return isPersonalizedWizard() ? "个性化练习" : "规范化练习";
}

function choiceDesc(value) {
  const map = {
    学情测评: "覆盖教材范围，统一用于掌握度测试和阶段摸底",
    补差巩固: "围绕薄弱知识点和错题回补",
    培优拓展: "面向高掌握学生增加挑战题",
    分层作业: "A/B/C 层使用不同难度目标",
    专项训练: "围绕章节、小节或单个知识点生成",
    星火回望: "按遗忘间隔轮换复习久未练习的知识点",
  };
  return map[value] || "按当前班级数据生成";
}

function option(value, current) {
  return `<option ${value === current ? "selected" : ""}>${esc(value)}</option>`;
}

function recommendationTable() {
  const rows = state.data.recommendations;
  const meta = state.data.recommendationMeta || {};
  const personalized = meta.mode === "个性化练习" || isPersonalizedWizard();
  if (!personalized && !rows.length) return empty("学生端掌握测试接口暂未返回可用题目。");
  if (!personalized) return wizardPaperQuestionPreview(rows, "规范化练习卷");

  if (state.wizard.previewStudentId) {
    const studentRows = rows.filter((question) => String(question.student_id) === String(state.wizard.previewStudentId));
    return wizardPaperQuestionPreview(studentRows, "个性化练习卷");
  }

  const papers = safeArray(meta.studentPapers);
  if (!papers.length) return empty("暂无学生试卷。");
  return `<div class="wizard-student-paper-list" role="list">${papers.map((paper, index) => {
    const counts = paper.sourceCounts || {};
    return `<article class="wizard-student-paper-row" role="listitem">
      <span class="wizard-student-paper-index">${index + 1}</span>
      <div class="wizard-student-paper-name">
        <strong>${esc(paper.studentName || `学生${index + 1}`)}</strong>
        <span>${esc(paper.className || "当前班级")}</span>
      </div>
      <span class="tag ${layerTone(paper.layer)}">${esc(paper.layer || "暂未分层")}</span>
      <div class="wizard-student-paper-stats">
        <strong>${Number(paper.questionCount || 0)} 题</strong>
        <span>${paper.loaded ? `错题 ${Number(counts.mistake || 0)} · 相似题 ${Number(counts.similar || 0)} · 掌握度 ${Number(counts.mastery || 0)}` : paper.error ? esc(paper.error) : "点击后生成并查看该学生的完整试卷"}</span>
      </div>
      <button type="button" class="btn primary" data-preview-student-paper="${esc(paper.studentId)}">进入预览</button>
    </article>`;
  }).join("")}</div>`;
}

function wizardPaperQuestionPreview(rows, fallbackTitle) {
  const paperGroups = [];
  safeArray(rows).forEach((question) => {
    const title = question.paper_title || fallbackTitle;
    let group = paperGroups.find((item) => item.title === title);
    if (!group) {
      group = { title, questions: [] };
      paperGroups.push(group);
    }
    group.questions.push(question);
  });
  if (!paperGroups.length) return empty("这份试卷暂未返回可用题目。");
  return `<div class="wizard-paper-preview">${paperGroups.map((paper) => `
    <section class="wizard-paper-section">
      <header><div><h3>${esc(paper.title)}</h3><p>${paper.questions.length} 题</p></div></header>
      ${sharedQuestionBlockRenderer.renderQuestionBlockPreview(
        paper.questions.map((question, index) => ({ ...question, qno: index + 1 })),
        { showAllAnswers: false },
      )}
    </section>`).join("")}</div>`;
}

function practiceTable() {
  if (!state.data.practiceBooks.length) return empty("暂无练习本或任务数据，后续接 task 表后展示发布记录");
  return `<table class="data-table"><thead><tr><th>名称</th><th>学科</th><th>状态</th><th>学生</th></tr></thead><tbody>${state.data.practiceBooks.map((b) => `<tr><td>${esc(b.name || b.title)}</td><td>${esc(b.subject_text || b.subject || "-")}</td><td>${esc(b.status || "-")}</td><td>${esc(b.student_id || "-")}</td></tr>`).join("")}</tbody></table>`;
}

function mistakeTable() {
  const rows = [
    ["导数几何意义", "18 人", "概念不清", "课堂讲评"],
    ["圆锥曲线离心率", "14 人", "模型迁移不足", "专项训练"],
    ["空间向量夹角", "11 人", "计算失误", "错题再练"],
  ];
  return `<table class="data-table"><thead><tr><th>薄弱项</th><th>涉及学生</th><th>主要错因</th><th>建议</th></tr></thead><tbody>${rows.map((r) => `<tr><td>${r[0]}</td><td>${r[1]}</td><td>${r[2]}</td><td>${r[3]}</td></tr>`).join("")}</tbody></table>`;
}

function teacherMetricTable() {
  const rows = [
    ["作业发布", "本周 4 次", "分层覆盖率 82%"],
    ["报告查看", "本周 9 次", "重点学生覆盖 6 人"],
    ["教学干预", "3 个知识点", "平均掌握 +8%"],
  ];
  return `<table class="data-table"><thead><tr><th>指标</th><th>当前值</th><th>效果</th></tr></thead><tbody>${rows.map((r) => `<tr><td>${r[0]}</td><td>${r[1]}</td><td>${r[2]}</td></tr>`).join("")}</tbody></table>`;
}

function studentTable(rows, selectable = false) {
  if (!rows.length) return empty("暂无学生数据");
  return `<table class="data-table"><thead><tr><th>学生</th><th>班级</th><th>层级</th><th>掌握度</th><th>操作</th></tr></thead><tbody>${rows.map((s) => `<tr ${selectable ? `data-student="${esc(getStudentId(s))}"` : ""}><td>${esc(getName(s))}</td><td>${esc(s.class_name || s.className || "")}</td><td><span class="tag ${layerTone(layerOf(s))}">${layerOf(s)}</span></td><td>${pct(s.mastery || 0)}</td><td><button class="btn small" data-route="student">画像</button></td></tr>`).join("")}</tbody></table>`;
}

function classSelect(id = "classSelect") {
  const classes = visibleClasses();
  return `<select id="${id}" aria-label="选择班级">${classes.map((c) => `<option value="${esc(getClassId(c))}" ${String(getClassId(c)) === String(state.activeClassId) ? "selected" : ""}>${esc(getName(c))}</option>`).join("")}</select>`;
}

function subjectSelect(id = "subjectSelect") {
  const subjects = state.data.subjects;
  return `<select id="${id}" aria-label="选择学科"><option value="">全部学科</option>${subjects.map((s) => `<option value="${esc(s.id)}" ${String(s.id) === String(state.activeSubjectId) ? "selected" : ""}>${esc(s.name || s.title)}</option>`).join("")}</select>`;
}

function kpSelect() {
  const kps = flattenKps(state.data.knowledgeRoots).slice(0, 120);
  return `<select id="kpSelect" aria-label="选择知识点">${kps.map((kp) => `<option value="${esc(kp.id)}" ${String(kp.id) === String(state.activeKpUid) ? "selected" : ""}>${"　".repeat(kp.depth)}${esc(kp.name)}</option>`).join("")}</select>`;
}

function empty(text) {
  return `<div class="empty">${esc(text)}</div>`;
}

function bindLogin() {
  document.querySelector("#loginForm")?.addEventListener("submit", login);
  document.querySelector("#registerForm")?.addEventListener("submit", registerTeacher);
  document.querySelectorAll("[data-auth-mode]").forEach((el) => el.addEventListener("click", () => {
    state.authMode = el.dataset.authMode;
    state.error = "";
    render();
  }));
}

async function selectQuestionBankNode(nodeUid) {
  state.questionBank.selectedNodeUid = String(nodeUid || "");
  const selected = findQuestionBankNode(state.questionBank.selectedNodeUid);
  state.questionBank.currentNode = selected || null;
  state.questionBank.copyKey = selected?.resource_uid ? "resource_uid" : "node_uid";
  state.questionBank.copyValue = selected?.resource_uid || state.questionBank.selectedNodeUid;
  render();
}

async function openQuestionBankNode(nodeUid) {
  const uid = String(nodeUid || "");
  const selected = findQuestionBankNode(uid);
  if (!selected || Number(selected.child_count || 0) <= 0) {
    await selectQuestionBankNode(nodeUid);
    return;
  }
  state.questionBank.selectedNodeUid = selected.node_uid;
  state.questionBank.currentNode = selected;
  state.questionBank.copyKey = selected.resource_uid ? "resource_uid" : "node_uid";
  state.questionBank.copyValue = selected.resource_uid || selected.node_uid;
  if (state.questionBank.expandedNodeUids.has(uid)) {
    state.questionBank.expandedNodeUids.delete(uid);
    render();
    return;
  }
  state.questionBank.expandedNodeUids.add(uid);
  await loadQuestionBankNodeChildren(uid);
  render();
}

function findQuestionBankNode(nodeUid) {
  const uid = String(nodeUid || "");
  const stack = [...safeArray(state.data.questionBankNodes)];
  while (stack.length) {
    const item = stack.shift();
    if (String(item?.node_uid || "") === uid) return item;
    stack.push(...safeArray(state.data.questionBankChildrenByNodeUid?.[item.node_uid]));
  }
  return null;
}

async function navigateQuestionBankLevel(level) {
  const path = safeArray(state.questionBank.nodePath);
  const index = Number(level);
  const nextPath = index < 0 ? [] : path.slice(0, index + 1);
  state.questionBank.nodePath = nextPath;
  state.questionBank.parentNodeUid = nextPath.at(-1)?.node_uid || "";
  state.questionBank.currentNode = nextPath.at(-1) || null;
  state.questionBank.selectedNodeUid = state.questionBank.currentNode?.node_uid || "";
  await loadQuestionBank(true);
}

async function searchQuestionBank() {
  rememberTeacherViewPreferences();
  state.questionBank.parentNodeUid = "";
  state.questionBank.nodePath = [];
  state.questionBank.currentNode = null;
  state.questionBank.selectedNodeUid = "";
  state.questionBank.previewNodeUid = "";
  state.questionBank.previewData = null;
  state.questionBank.previewLoading = false;
  await loadQuestionBank(true);
}

async function openQuestionBankPreview(nodeUid) {
  const uid = String(nodeUid || "").trim();
  if (!uid) return;
  state.questionBank.selectedNodeUid = uid;
  state.questionBank.previewNodeUid = uid;
  state.questionBank.previewData = null;
  state.questionBank.previewLoading = true;
  state.questionBank.previewAnswersExpanded = false;
  state.error = "";
  render();
  try {
    const payload = await request(`/school/question-bank/nodes/${encodeURIComponent(uid)}/preview`).then(unwrap);
    state.questionBank.previewData = payload;
  } catch (err) {
    state.error = err.message || String(err);
    state.questionBank.previewData = null;
  } finally {
    state.questionBank.previewLoading = false;
    render();
  }
}

function closeQuestionBankPreview() {
  state.questionBank.previewNodeUid = "";
  state.questionBank.previewData = null;
  state.questionBank.previewLoading = false;
  state.questionBank.previewAnswersExpanded = false;
  render();
}

async function copyQuestionBankNode() {
  const identifierKey = String(state.questionBank.copyKey || "node_uid").trim();
  const identifierValue = String(state.questionBank.copyValue || "").trim();
  if (!identifierValue) {
    state.error = "请先选择标识 Key 并填写 Value";
    render();
    return;
  }
  state.loading = true;
  state.error = "";
  render();
  try {
    const payload = await request("/school/question-bank/copy", {
      method: "POST",
      body: JSON.stringify({
        identifier_key: identifierKey,
        identifier_value: identifierValue,
        target_scope: "school",
        target_parent_node_uid: state.questionBank.targetParentNodeUid || "",
      }),
    }).then(unwrap);
    state.questionBank.selectedNodeUid = payload?.target_node_uid || state.questionBank.selectedNodeUid;
    state.questionBank.copyValue = "";
    state.questionBank.modal = "";
    await loadQuestionBank(false);
    window.alert(payload?.already_exists ? "该资料已在学校题库中" : "资料复制成功");
  } catch (err) {
    const copyErrors = {
      invalid_identifier_key: "请选择正确的标识类型",
      identifier_value_required: "请输入完整的资料 UID 或节点 UID",
      source_resource_not_found: "找不到该资料，请粘贴完整的 resource_uid 后重试",
      source_resource_ambiguous: "该 UID 前缀对应多个资料，请粘贴完整的 resource_uid",
      source_resource_node_not_found: "资料存在，但资源节点尚未建立，请刷新正式题库后重试",
      source_copy_forbidden: "该资料不允许复制",
      source_not_allowed: "当前学校无权复制该资料",
      source_category_folder_copy_forbidden: "来源分类文件夹不能复制，请展开后选择具体资料",
    };
    state.error = copyErrors[err.message] || err.message || String(err);
  } finally {
    state.loading = false;
    render();
  }
}

async function distributeQuestionBankNode() {
  const nodeUid = String(state.questionBank.selectedNodeUid || "").trim();
  const targetType = state.questionBank.distributionTargetType === "student" ? "student" : "class";
  const classIds = [...(state.questionBank.distributionClassIds || new Set())]
    .map((value) => Number(value))
    .filter(Number.isFinite);
  const studentIds = [...(state.questionBank.distributionStudentIds || new Set())]
    .map((value) => Number(value))
    .filter(Number.isFinite);
  if (!nodeUid || (targetType === "class" ? !classIds.length : !studentIds.length)) {
    state.error = targetType === "class" ? "请选择资料和需要接收的班级" : "请选择资料和需要接收的学生";
    render();
    return;
  }
  state.loading = true;
  state.error = "";
  render();
  try {
    const payload = await request("/school/question-bank/distribute", {
      method: "POST",
      body: JSON.stringify({
        node_uid: nodeUid,
        target_type: targetType,
        class_ids: targetType === "class" ? classIds : undefined,
        student_ids: targetType === "student" ? studentIds : undefined,
      }),
    }).then(unwrap);
    state.questionBank.modal = "";
    state.questionBank.distributionStudentIds = new Set();
    const count = Number(payload?.distributed_count || 0);
    const skipped = safeArray(targetType === "class" ? payload?.skipped_class_ids : payload?.skipped_student_ids).length;
    window.alert(`已下发给 ${count} 个${targetType === "class" ? "班级" : "学生"}${skipped ? `，另有 ${skipped} 个目标已存在该资料` : ""}`);
    await loadQuestionBank(false);
  } catch (err) {
    state.error = err.message || String(err);
  } finally {
    state.loading = false;
    render();
  }
}

async function createQuestionBankFolder() {
  const title = String(state.questionBank.newFolderTitle || "").trim();
  if (!title) {
    state.error = "请先填写文件夹名称";
    render();
    return;
  }
  state.loading = true;
  state.error = "";
  render();
  try {
    const payload = await request("/school/question-bank/folders", {
      method: "POST",
      body: JSON.stringify({
        title,
        bank_scope: "school",
        parent_node_uid: state.questionBank.targetParentNodeUid || "",
      }),
    }).then(unwrap);
    state.questionBank.newFolderTitle = "";
    state.questionBank.selectedNodeUid = payload?.node_uid || state.questionBank.selectedNodeUid;
    await loadQuestionBank(false);
  } catch (err) {
    state.error = err.message || String(err);
  } finally {
    state.loading = false;
    render();
  }
}

async function importStandardQuestionBankFolder() {
  const sourcePath = String(state.questionBank.standardFolderPath || "").trim();
  const files = Array.from(state.questionBank.uploadFiles || []);
  if (!sourcePath && !files.length) {
    state.error = "请先选择题库资料文件夹";
    render();
    return;
  }
  state.loading = true;
  state.error = "";
  render();
  try {
    let body;
    if (files.length) {
      body = new FormData();
      body.append("title", String(state.questionBank.uploadTitle || "").trim());
      body.append("target_scope", "school");
      body.append("parent_node_uid", state.questionBank.targetParentNodeUid || "");
      body.append("subject_id", state.activeSubjectId || state.teacher?.subject_id || 82);
      files.forEach((file) => {
        body.append("files", file, file.name);
        body.append("relative_paths", file.webkitRelativePath || file.name);
      });
    } else {
      body = JSON.stringify({
        source_path: sourcePath,
        title: String(state.questionBank.uploadTitle || "").trim(),
        target_scope: "school",
        parent_node_uid: state.questionBank.targetParentNodeUid || "",
        subject_id: state.activeSubjectId || state.teacher?.subject_id || 82,
      });
    }
    const payload = await request("/school/question-bank/import-standard-folder", { method: "POST", body }).then(unwrap);
    state.questionBank.uploadTitle = "";
    state.questionBank.standardFolderPath = "";
    state.questionBank.uploadFiles = [];
    state.questionBank.uploadSelectionLabel = "尚未选择文件夹";
    state.questionBank.modal = "";
    const questionCount = Number(payload?.question_count || 0);
    window.alert(questionCount ? `资料已直接入库（${questionCount} 题），可预览、分发和用于规划` : "资料已直接入库，可下载和分发；尚未解析题目，暂不用于自动组题");
    await loadQuestionBank(false);
  } catch (err) {
    state.error = err.message || String(err);
  } finally {
    state.loading = false;
    render();
  }
}

function bindShell() {
  document.querySelector("#openKnowledgeTrainingBtn")?.addEventListener("click", () => {
    state.knowledgeTrainingOpen = true;
    state.wizardStep = 2;
    state.wizard.type = "专项训练";
    state.wizard.scope = "全班";
    state.wizard.kpUids = [state.activeKpUid].filter(Boolean);
    state.wizard.kpBookIds = state.activeKpUid ? { [state.activeKpUid]: state.activeBookId } : {};
    state.data.recommendations = [];
    state.data.recommendationMeta = null;
    state.publish.taskId = "";
    state.publish.message = "";
    render();
  });
  document.querySelector("#closeKnowledgeTrainingBtn")?.addEventListener("click", () => {
    state.knowledgeTrainingOpen = false;
    state.error = "";
    render();
  });
  document.querySelectorAll("[data-original-download]").forEach((button) => button.addEventListener("click", async () => {
    const file = state.questionBank.previewData?.original_files?.[Number(button.dataset.originalDownload)];
    if (!file) return;
    button.disabled = true;
    try {
      const response = await fetch(file.url, { headers: { Authorization: `Bearer ${state.token}` } });
      if (!response.ok) throw new Error(`文件下载失败（${response.status}）`);
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a"); link.href = url; link.download = file.name; link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) { state.error = error.message; render(); }
    finally { button.disabled = false; }
  }));
  document.querySelector("#logoutBtn")?.addEventListener("click", logout);
  document.querySelector("#setupProvince")?.addEventListener("change", (event) => {
    state.setup.provinceCode = event.target.value;
    state.setup.cityCode = "";
    state.setup.countyCode = "";
    ensureSetupRegionDefaults();
    render();
  });
  document.querySelector("#setupCity")?.addEventListener("change", (event) => {
    state.setup.cityCode = event.target.value;
    state.setup.countyCode = "";
    ensureSetupRegionDefaults();
    render();
  });
  document.querySelector("#setupCounty")?.addEventListener("change", (event) => {
    state.setup.countyCode = event.target.value;
  });
  document.querySelector("#setupSchoolName")?.addEventListener("input", (event) => {
    state.setup.schoolName = event.target.value;
    state.setup.schoolCandidates = [];
    state.setup.schoolCandidateName = "";
  });
  document.querySelector("#setupSchoolBindKey")?.addEventListener("input", (event) => {
    state.setup.schoolBindKey = event.target.value;
  });
  document.querySelector("#setupClassName")?.addEventListener("input", (event) => {
    state.setup.className = event.target.value;
  });
  document.querySelector("#setupStudentName")?.addEventListener("input", (event) => {
    state.setup.studentName = event.target.value;
  });
  document.querySelector("#setupTeacherClassKey")?.addEventListener("input", (event) => {
    state.setup.teacherClassKey = event.target.value;
  });
  document.querySelector("#setupBindSchoolBtn")?.addEventListener("click", bindSchoolFromSetup);
  document.querySelector("#openSchoolModalBtn")?.addEventListener("click", openBindSchoolFromTop);
  document.querySelector("#closeSchoolModalBtn")?.addEventListener("click", closeSchoolModal);
  document.querySelector("[data-close-school-modal]")?.addEventListener("click", (event) => {
    if (event.target === event.currentTarget) closeSchoolModal();
  });
  document.querySelector("#setupCreateVirtualSchoolBtn")?.addEventListener("click", createVirtualSchoolFromSetup);
  document.querySelectorAll("[data-bind-existing-school]").forEach((el) => {
    el.addEventListener("click", () => bindExistingSchoolFromSetup(el.dataset.bindExistingSchool));
  });
  document.querySelector("#setupCreateClassBtn")?.addEventListener("click", createClassFromSetup);
  document.querySelector("#setupBindTeacherClassBtn")?.addEventListener("click", bindTeacherClassFromSetup);
  document.querySelector("#setupAddStudentBtn")?.addEventListener("click", addStudentFromSetup);
  document.querySelectorAll("[data-setup-class]").forEach((el) => el.addEventListener("click", () => selectClass(el.dataset.setupClass)));
  document.querySelectorAll("[data-setup-student]").forEach((el) => el.addEventListener("click", () => selectStudent(el.dataset.setupStudent)));
  document.querySelector("#deleteClassBtn")?.addEventListener("click", deleteActiveClass);
  document.querySelector("#deleteSchoolBtn")?.addEventListener("click", deleteCurrentSchool);
  document.querySelector("#generateClassKeyBtn")?.addEventListener("click", generateClassBindKey);
  document.querySelectorAll("[data-delete-student]").forEach((el) => el.addEventListener("click", (event) => {
    event.preventDefault();
    event.stopPropagation();
    deleteStudentFromClass(el.dataset.deleteStudent);
  }));
  document.querySelectorAll("[data-copy-class-key]").forEach((el) => el.addEventListener("click", () => copyClassKey(el.dataset.copyClassKey)));
  document.querySelectorAll("[data-route]").forEach((el) => {
    el.addEventListener("click", (event) => {
      event.preventDefault();
      location.hash = el.dataset.route;
    });
  });
  document.querySelector("#classSelect")?.addEventListener("change", (event) => selectClass(event.target.value));
  document.querySelector("#wizardClass")?.addEventListener("change", (event) => selectClass(event.target.value));
  document.querySelectorAll("[data-planning-page]").forEach((el) => el.addEventListener("click", async () => {
    state.studyPlanning.page = el.dataset.planningPage === "history" ? "history" : "create";
    render();
    if (state.studyPlanning.page === "history") await loadClassStudyPlans(true);
  }));
  document.querySelectorAll("[data-planning-preset]").forEach((el) => el.addEventListener("click", () => {
    const preset = ["day", "week", "weekdays", "weekend"].includes(el.dataset.planningPreset) ? el.dataset.planningPreset : "day";
    const anchorDate = new Date().toLocaleDateString("en-CA");
    const range = planningSuggestedRange(preset, anchorDate);
    state.studyPlanning.datePreset = preset;
    state.studyPlanning.startDate = range.startDate;
    state.studyPlanning.endDate = range.endDate;
    render();
  }));
  document.querySelectorAll("[data-planning-comprehensive-track]").forEach((el) => el.addEventListener("click", () => {
    const track = el.dataset.planningComprehensiveTrack;
    if (!["remedial", "advanced"].includes(track)) return;
    state.studyPlanning.comprehensiveTrack = track;
    render();
  }));
  document.querySelector("#planningStartDate")?.addEventListener("change", (event) => {
    state.studyPlanning.startDate = event.target.value;
    if (state.studyPlanning.endDate < state.studyPlanning.startDate) {
      state.studyPlanning.endDate = state.studyPlanning.startDate;
    }
    state.studyPlanning.datePreset = "";
    render();
  });
  document.querySelector("#planningEndDate")?.addEventListener("change", (event) => {
    state.studyPlanning.endDate = event.target.value;
    state.studyPlanning.datePreset = "";
    render();
  });
  document.querySelector("#planningGoal")?.addEventListener("change", (event) => {
    state.studyPlanning.goal = event.target.value;
    render();
  });
  document.querySelectorAll("[data-planning-minutes]").forEach((el) => el.addEventListener("click", () => {
    state.studyPlanning.dailyMinutes = Number(el.dataset.planningMinutes || 30);
    state.studyPlanning.customDurationOpen = false;
    render();
  }));
  document.querySelector("#planningCustomDurationBtn")?.addEventListener("click", () => {
    state.studyPlanning.customDurationOpen = true;
    render();
    document.querySelector("#planningCustomHours")?.focus();
  });
  document.querySelector("#planningCustomHours")?.addEventListener("input", (event) => {
    const hours = Number(event.target.value);
    if (Number.isFinite(hours) && hours > 0) {
      state.studyPlanning.dailyMinutes = Math.round(hours * 60);
    }
  });
  document.querySelector("#planningCustomHours")?.addEventListener("change", (event) => {
    const hours = Math.max(0.25, Math.min(Number(event.target.value) || 0.5, 8));
    state.studyPlanning.dailyMinutes = Math.round(hours * 60);
    render();
  });
  document.querySelectorAll("[data-planning-subject]").forEach((el) => el.addEventListener("change", () => {
    const ids = new Set(state.studyPlanning.selectedSubjectIds || []);
    if (el.checked) ids.add(String(el.dataset.planningSubject));
    else ids.delete(String(el.dataset.planningSubject));
    state.studyPlanning.selectedSubjectIds = ids;
    state.studyPlanning.message = ids.size ? "" : "请至少选择一个学科";
    render();
  }));
  document.querySelectorAll("[data-planning-resource-mode]").forEach((el) => el.addEventListener("click", () => {
    const subjectId = String(el.dataset.subjectId || "");
    const mode = el.dataset.planningResourceMode === "manual" ? "manual" : "auto";
    const suggested = [...planningSelectedResourceUids(subjectId)];
    state.studyPlanning.resourceSelectionModeBySubject = {
      ...(state.studyPlanning.resourceSelectionModeBySubject || {}),
      [subjectId]: mode,
    };
    if (mode === "manual" && !safeArray(state.studyPlanning.selectedResourceUidsBySubject?.[subjectId]).length) {
      state.studyPlanning.selectedResourceUidsBySubject = {
        ...(state.studyPlanning.selectedResourceUidsBySubject || {}),
        [subjectId]: suggested,
      };
    }
    render();
  }));
  document.querySelectorAll("[data-planning-resource]").forEach((el) => el.addEventListener("change", () => {
    const subjectId = String(el.dataset.subjectId || "");
    const selected = new Set(safeArray(state.studyPlanning.selectedResourceUidsBySubject?.[subjectId]).map(String));
    const uid = String(el.dataset.planningResource || "");
    const resource = planningSubjectResources(subjectId).find((item) => String(item.node_uid) === uid);
    const fileUids = planningResourceFiles(resource, subjectId).map((file) => String(file.node_uid));
    if (el.checked) {
      selected.add(uid);
      fileUids.forEach((fileUid) => selected.delete(fileUid));
    } else {
      selected.delete(uid);
      fileUids.forEach((fileUid) => selected.delete(fileUid));
    }
    state.studyPlanning.selectedResourceUidsBySubject = {
      ...(state.studyPlanning.selectedResourceUidsBySubject || {}),
      [subjectId]: [...selected],
    };
    render();
  }));
  document.querySelectorAll('[data-planning-resource][data-indeterminate="true"]').forEach((input) => {
    input.indeterminate = true;
  });
  document.querySelectorAll("[data-planning-resource-file]").forEach((el) => el.addEventListener("change", () => {
    const subjectId = String(el.dataset.subjectId || "");
    const parentUid = String(el.dataset.parentResource || "");
    const fileUid = String(el.dataset.planningResourceFile || "");
    const selected = new Set(safeArray(state.studyPlanning.selectedResourceUidsBySubject?.[subjectId]).map(String));
    const resource = planningSubjectResources(subjectId).find((item) => String(item.node_uid) === parentUid);
    const fileUids = planningResourceFiles(resource, subjectId).map((file) => String(file.node_uid));
    if (selected.has(parentUid)) {
      selected.delete(parentUid);
      fileUids.forEach((uid) => selected.add(uid));
    }
    if (el.checked) selected.add(fileUid);
    else selected.delete(fileUid);
    state.studyPlanning.selectedResourceUidsBySubject = {
      ...(state.studyPlanning.selectedResourceUidsBySubject || {}),
      [subjectId]: [...selected],
    };
    render();
  }));
  document.querySelectorAll("[data-planning-resource-view]").forEach((el) => el.addEventListener("click", () => {
    openPlanningResourceInQuestionBank(el.dataset.planningResourceView, el.dataset.subjectId);
  }));
  document.querySelectorAll("[data-planning-resource-expand]").forEach((el) => el.addEventListener("click", async () => {
    const key = String(el.dataset.planningResourceExpand || "");
    const expanded = new Set(state.studyPlanning.expandedResourceUids || []);
    if (expanded.has(key)) expanded.delete(key);
    else expanded.add(key);
    state.studyPlanning.expandedResourceUids = expanded;
    render();
    if (expanded.has(key)) await loadPlanningResourceFiles(el.dataset.resourceNodeUid, el.dataset.subjectId);
  }));
  document.querySelector("#refreshPlanningResourcesBtn")?.addEventListener("click", () => loadPlanningResources(true));
  document.querySelectorAll("[data-planning-student-mode]").forEach((el) => el.addEventListener("click", async () => {
    const mode = ["all", "layer", "custom"].includes(el.dataset.planningStudentMode) ? el.dataset.planningStudentMode : "all";
    state.studyPlanning.studentSelectionMode = mode;
    state.studyPlanning.studentsOpen = mode !== "all";
    applyPlanningStudentMode();
    render();
    await loadPlanningResources(false);
  }));
  document.querySelector("#planningToggleStudents")?.addEventListener("click", () => {
    state.studyPlanning.studentsOpen = !state.studyPlanning.studentsOpen;
    render();
  });
  document.querySelectorAll("[data-planning-layer]").forEach((el) => el.addEventListener("change", async () => {
    const layers = new Set(state.studyPlanning.selectedLayers || []);
    if (el.checked) layers.add(String(el.dataset.planningLayer));
    else layers.delete(String(el.dataset.planningLayer));
    state.studyPlanning.selectedLayers = layers;
    applyPlanningStudentMode();
    render();
    await loadPlanningResources(false);
  }));
  document.querySelectorAll("[data-planning-student]").forEach((el) => el.addEventListener("change", async () => {
    const ids = new Set(state.studyPlanning.selectedStudentIds || []);
    if (el.checked) ids.add(String(el.dataset.planningStudent));
    else ids.delete(String(el.dataset.planningStudent));
    state.studyPlanning.selectedStudentIds = ids;
    render();
    await loadPlanningResources(false);
  }));
  document.querySelector("#publishPlanningBtn")?.addEventListener("click", publishClassStudyPlan);
  document.querySelectorAll("[data-toggle-study-plan]").forEach((el) => el.addEventListener("click", async () => {
    const planId = String(el.dataset.toggleStudyPlan || "");
    if (!planId) return;
    const expanded = new Set(state.studyPlanning.expandedPlanIds || []);
    if (expanded.has(planId)) expanded.delete(planId);
    else expanded.add(planId);
    state.studyPlanning.expandedPlanIds = expanded;
    render();
    if (expanded.has(planId)) await loadClassStudyPlanDetail(planId);
  }));
  document.querySelectorAll("[data-delete-study-plan]").forEach((el) => el.addEventListener("click", () => {
    deleteClassStudyPlan(el.dataset.deleteStudyPlan, el.dataset.planTitle);
  }));
  document.querySelector("#refreshPlanningBtn")?.addEventListener("click", () => loadClassStudyPlans(true));
  document.querySelector("#subjectSelect")?.addEventListener("change", async (event) => {
    await selectSubject(event.target.value);
  });
  document.querySelectorAll("[data-book-id]").forEach((el) => el.addEventListener("click", () => selectBook(el.dataset.bookId)));
  document.querySelectorAll("[data-student-knowledge-subject]").forEach((el) => el.addEventListener("click", () => selectStudentKnowledgeSubject(el.dataset.studentKnowledgeSubject)));
  document.querySelectorAll("[data-student-knowledge-book]").forEach((el) => el.addEventListener("click", () => selectStudentKnowledgeBook(el.dataset.studentKnowledgeBook)));
  document.querySelector("#kpSelect")?.addEventListener("change", (event) => selectKp(event.target.value));
  document.querySelectorAll("[data-student]").forEach((el) => el.addEventListener("click", () => selectStudent(el.dataset.student)));
  document.querySelectorAll('[data-photo-feedback]').forEach(el => el.addEventListener('click', () => openPhotoFeedback(el.dataset.photoFeedback)));
  document.querySelector('#photoFeedbackBack')?.addEventListener('click', () => { state.feedback.url = ''; render(); });
  document.querySelectorAll("[data-student-route]").forEach((el) => el.addEventListener("click", async (event) => {
    event.preventDefault();
    event.stopPropagation();
    await selectStudent(el.dataset.studentRoute);
    location.hash = "student";
  }));
  document.querySelectorAll("[data-toggle-kp]").forEach((el) => el.addEventListener("click", (event) => {
    event.preventDefault();
    event.stopPropagation();
    const id = el.dataset.toggleKp;
    if (!id) return;
    if (state.collapsedKpIds.has(id)) state.collapsedKpIds.delete(id);
    else state.collapsedKpIds.add(id);
    render();
  }));
  document.querySelectorAll("[data-toggle-student-kp]").forEach((el) => el.addEventListener("click", (event) => {
    event.preventDefault();
    event.stopPropagation();
    const id = el.dataset.toggleStudentKp;
    if (!id) return;
    const collapsed = state.studentKnowledge.collapsedKpIds;
    if (collapsed.has(id)) collapsed.delete(id);
    else collapsed.add(id);
    render();
  }));
  document.querySelectorAll("[data-kp]").forEach((el) => el.addEventListener("click", () => selectKp(el.dataset.kp)));
  document.querySelectorAll("[data-student-kp]").forEach((el) => el.addEventListener("click", () => selectStudentKnowledgeKp(el.dataset.studentKp)));
  document.querySelector("[data-student-special-training]")?.addEventListener("click", openStudentSpecialTraining);
  document.querySelectorAll("[data-close-student-special-training]").forEach((el) => el.addEventListener("click", (event) => {
    if (event.currentTarget === event.target || event.currentTarget.matches("button")) closeStudentSpecialTraining();
  }));
  document.querySelector("#generateStudentSpecialTrainingBtn")?.addEventListener("click", generateStudentSpecialTraining);
  document.querySelectorAll("[data-practice-filter]").forEach((el) => el.addEventListener("click", () => {
    state.practiceRecordFilter = el.dataset.practiceFilter === "wrong" ? "wrong" : "all";
    state.expandedPracticeQid = "";
    render();
  }));
  document.querySelectorAll("[data-practice-qid]").forEach((el) => el.addEventListener("click", () => togglePracticeQuestion(el.dataset.practiceQid)));
  document.querySelectorAll("[data-exam-id]").forEach((el) => el.addEventListener("click", () => loadExamAnalysis(el.dataset.examId, true)));
  document.querySelectorAll("[data-student-tag]").forEach((el) => el.addEventListener("click", () => {
    state.studentTag = el.dataset.studentTag;
    render();
  }));
  document.querySelectorAll("[data-manage-layer]").forEach((el) => el.addEventListener("click", () => {
    state.manageLayer = el.dataset.manageLayer;
    render();
  }));
  document.querySelectorAll("[data-manage-status]").forEach((el) => el.addEventListener("click", () => {
    state.manageStatus = el.dataset.manageStatus;
    render();
  }));
  document.querySelector("#examKeyword")?.addEventListener("input", (event) => {
    state.examKeyword = event.target.value;
  });
  document.querySelector("#examKeyword")?.addEventListener("keydown", (event) => {
    if (event.key === "Enter") loadTeacherExams(true);
  });
  document.querySelector("#examSearchBtn")?.addEventListener("click", () => loadTeacherExams(true));
  document.querySelectorAll("[data-step]").forEach((el) => el.addEventListener("click", () => {
    goToWizardStep(el.dataset.step);
  }));
  document.querySelectorAll("[data-choice]").forEach((el) => el.addEventListener("click", () => {
    state.wizard[el.dataset.choice] = el.dataset.value;
    if (el.dataset.choice === "type") {
      state.data.recommendations = [];
      state.data.recommendationMeta = null;
      state.wizard.previewStudentId = "";
    }
    render();
  }));
  document.querySelector("#wizardPrev")?.addEventListener("click", () => {
    state.wizardStep = Math.max(state.knowledgeTrainingOpen ? 2 : 1, state.wizardStep - 1);
    render();
  });
  document.querySelector("#wizardNext")?.addEventListener("click", () => {
    if (state.wizardStep === 4) previewRecommend();
    else if (state.wizardStep >= 5) {
      goToWizardStep(6);
    } else {
      goToWizardStep(state.wizardStep + 1);
    }
  });
  document.querySelector("#previewBtn")?.addEventListener("click", previewRecommend);
  document.querySelector("#wizardReloadKnowledge")?.addEventListener("click", ensureWizardKnowledgeData);
  document.querySelector("#publishPushBtn")?.addEventListener("click", publishWizardTask);
  document.querySelector("#publishDownloadBtn")?.addEventListener("click", () => downloadAiTaskZip(state.publish.taskId));
  document.querySelectorAll("[data-download-ai-task]").forEach((el) => el.addEventListener("click", () => downloadAiTaskZip(el.dataset.downloadAiTask)));
  document.querySelectorAll("[data-delete-ai-task]").forEach((el) => el.addEventListener("click", () => deleteAiTask(el.dataset.deleteAiTask)));
  document.querySelectorAll("[data-preview-student-paper]").forEach((el) => el.addEventListener("click", () => {
    openWizardStudentPaper(el.dataset.previewStudentPaper);
  }));
  document.querySelector("#wizardPreviewBack")?.addEventListener("click", () => {
    state.wizard.previewStudentId = "";
    render();
  });
  ["questionMode", "paperSize", "difficulty"].forEach((id) => {
    document.querySelector(`#${id}`)?.addEventListener("change", (event) => {
      state.wizard[id] = event.target.value;
    });
  });
  document.querySelector("#limit")?.addEventListener("input", (event) => {
    state.wizard.limit = Number(event.target.value || 19);
  });
  document.querySelector("#reviewOlderThanDays")?.addEventListener("input", (event) => {
    state.wizard.reviewOlderThanDays = Number(event.target.value || 30);
  });
  document.querySelector("#reviewKnowledgeLimit")?.addEventListener("input", (event) => {
    state.wizard.reviewKnowledgeLimit = Number(event.target.value || 8);
  });
  document.querySelectorAll(".task-kp").forEach((input) => input.addEventListener("change", () => {
    const selected = new Set(state.wizard.kpUids);
    const node = findNodeById(state.data.knowledgeRoots, input.value);
    const affectedIds = kpSubtreeIds(node);
    affectedIds.forEach((id) => {
      if (input.checked) {
        selected.add(id);
        state.wizard.kpBookIds[id] = String(state.activeBookId || "");
      } else {
        selected.delete(id);
        delete state.wizard.kpBookIds[id];
      }
    });
    normalizeWizardKpAncestors(state.data.knowledgeRoots, selected);
    flattenKps(state.data.knowledgeRoots).forEach((kp) => {
      if (selected.has(kp.id)) state.wizard.kpBookIds[kp.id] = String(state.activeBookId || "");
    });
    state.wizard.kpUids = [...selected];
    render();
  }));
  document.querySelectorAll('.task-kp[data-indeterminate="true"]').forEach((input) => {
    input.indeterminate = true;
  });
  document.querySelector("#teacherNote")?.addEventListener("input", (event) => {
    state.draftNote = event.target.value;
  });
  document.querySelector("#saveNoteBtn")?.addEventListener("click", () => {
    state.error = "";
    render();
  });
  document.querySelector("#qbSourceCategory")?.addEventListener("change", (event) => {
    state.questionBank.sourceCategory = event.target.value;
    state.questionBank.parentNodeUid = "";
    state.questionBank.nodePath = [];
    state.questionBank.currentNode = null;
    searchQuestionBank();
  });
  document.querySelector("#qbNodeKind")?.addEventListener("change", (event) => {
    state.questionBank.nodeKind = event.target.value;
    searchQuestionBank();
  });
  document.querySelector("#qbKeyword")?.addEventListener("input", (event) => {
    state.questionBank.keyword = event.target.value;
  });
  document.querySelector("#qbKeyword")?.addEventListener("keydown", (event) => {
    if (event.key === "Enter") searchQuestionBank();
  });
  document.querySelector("#qbSearchBtn")?.addEventListener("click", searchQuestionBank);
  document.querySelectorAll("[data-qb-node]").forEach((el) => el.addEventListener("click", () => selectQuestionBankNode(el.dataset.qbNode)));
  document.querySelectorAll("[data-qb-open]").forEach((el) => el.addEventListener("click", (event) => {
    event.stopPropagation();
    openQuestionBankNode(el.dataset.qbOpen);
  }));
  document.querySelectorAll("[data-qb-preview]").forEach((el) => el.addEventListener("click", (event) => {
    event.stopPropagation();
    openQuestionBankPreview(el.dataset.qbPreview);
  }));
  document.querySelectorAll("[data-qb-distribute]").forEach((el) => el.addEventListener("click", (event) => {
    event.stopPropagation();
    selectQuestionBankNode(el.dataset.qbDistribute);
    state.questionBank.distributionClassIds = new Set(state.activeClassId ? [String(state.activeClassId)] : []);
    state.questionBank.distributionTargetType = "class";
    const initialClassIds = state.questionBank.distributionClassIds;
    state.questionBank.distributionStudentIds = new Set(safeArray(state.data.students)
      .filter((student) => initialClassIds.has(String(student.class_id || student.classId || "")))
      .map((student) => String(getStudentId(student)))
      .filter(Boolean));
    state.questionBank.modal = "distribute";
    render();
  }));
  document.querySelector("#qbPreviewBackBtn")?.addEventListener("click", closeQuestionBankPreview);
  document.querySelector("#qbToggleAllAnswersBtn")?.addEventListener("click", () => {
    state.questionBank.previewAnswersExpanded = !state.questionBank.previewAnswersExpanded;
    render();
  });
  const sharedPreviewRoots = document.querySelectorAll("[data-question-block-preview]");
  if (sharedPreviewRoots.length) {
    sharedPreviewRoots.forEach((root) => sharedQuestionBlockRenderer.bindQuestionBlockInteractions(root, {
      showAllAnswers: root.classList.contains("is-all-expanded"),
    }));
  } else {
    document.querySelectorAll("[data-qb-answer-toggle]").forEach((el) => el.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      const block = el.closest(".tk-quest-item");
      block?.classList.toggle("is-answer-open");
    }));
    document.querySelectorAll(".qb-page-html .tk-quest-item").forEach((el) => el.addEventListener("click", (event) => {
      if (event.target.closest("button, a, input, select, textarea")) return;
      el.classList.toggle("is-answer-open");
    }));
  }
  document.querySelectorAll("[data-qb-level]").forEach((el) => el.addEventListener("click", () => navigateQuestionBankLevel(el.dataset.qbLevel)));
  document.querySelector("#qbOpenUploadModalBtn")?.addEventListener("click", () => {
    state.questionBank.modal = "upload";
    render();
  });
  document.querySelector("#qbOpenCopyModalBtn")?.addEventListener("click", () => {
    const selected = state.questionBank.currentNode || findQuestionBankNode(state.questionBank.selectedNodeUid);
    const candidate = questionBankCopyCandidate(selected);
    state.questionBank.copyKey = candidate?.key || "resource_uid";
    state.questionBank.copyValue = candidate?.value || "";
    state.error = "";
    state.questionBank.modal = "copy";
    render();
  });
  document.querySelector("#closeQuestionBankModalBtn")?.addEventListener("click", () => {
    state.questionBank.modal = "";
    render();
  });
  document.querySelector("[data-close-qb-modal]")?.addEventListener("click", (event) => {
    if (event.target === event.currentTarget) {
      state.questionBank.modal = "";
      render();
    }
  });
  document.querySelector("#qbCopyKey")?.addEventListener("change", (event) => {
    state.questionBank.copyKey = event.target.value;
    state.questionBank.copyValue = "";
    render();
  });
  document.querySelector("#qbCopyValue")?.addEventListener("input", (event) => {
    state.questionBank.copyValue = event.target.value;
    const copyButton = document.querySelector("#qbCopyBtn");
    if (copyButton) copyButton.disabled = !String(event.target.value || "").trim();
  });
  document.querySelector("#qbCopyValue")?.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && String(event.currentTarget.value || "").trim()) copyQuestionBankNode();
  });
  document.querySelector("#qbUploadType")?.addEventListener("change", (event) => {
    state.questionBank.uploadKind = event.target.value;
  });
  document.querySelector("#qbUploadTitle")?.addEventListener("input", (event) => {
    state.questionBank.uploadTitle = event.target.value;
  });
  document.querySelector("#qbStandardFolderPath")?.addEventListener("input", (event) => {
    state.questionBank.standardFolderPath = event.target.value;
  });
  document.querySelector("#qbUploadFiles")?.addEventListener("change", (event) => {
    state.questionBank.uploadFiles = Array.from(event.target.files || []);
    const first = state.questionBank.uploadFiles[0];
    const root = String(first?.webkitRelativePath || "").split("/")[0];
    state.questionBank.uploadSelectionLabel = root
      ? `已选择文件夹：${root}（${state.questionBank.uploadFiles.length} 个文件）`
      : "尚未选择文件夹";
    render();
  });
  document.querySelector("#qbUploadDocuments")?.addEventListener("change", (event) => {
    state.questionBank.uploadFiles = Array.from(event.target.files || []);
    state.questionBank.uploadSelectionLabel = state.questionBank.uploadFiles.length
      ? `已选择 ${state.questionBank.uploadFiles.length} 个文件`
      : "尚未选择文件";
    render();
  });
  document.querySelector("#qbNewFolderTitle")?.addEventListener("input", (event) => {
    state.questionBank.newFolderTitle = event.target.value;
  });
  document.querySelectorAll("[data-qb-student-id]").forEach((input) => input.addEventListener("change", () => {
    const next = new Set(state.questionBank.distributionStudentIds || []);
    if (input.checked) next.add(String(input.dataset.qbStudentId || ""));
    else next.delete(String(input.dataset.qbStudentId || ""));
    state.questionBank.distributionStudentIds = next;
    render();
  }));
  document.querySelectorAll("[data-qb-distribution-target]").forEach((el) => el.addEventListener("click", () => {
    state.questionBank.distributionTargetType = el.dataset.qbDistributionTarget === "student" ? "student" : "class";
    render();
  }));
  document.querySelectorAll("[data-qb-class-id]").forEach((input) => input.addEventListener("change", () => {
    const next = new Set(state.questionBank.distributionClassIds || []);
    const classId = String(input.dataset.qbClassId || "");
    if (input.checked) next.add(classId);
    else next.delete(classId);
    state.questionBank.distributionClassIds = next;
    const visibleStudentIds = new Set(safeArray(state.data.students)
      .filter((student) => next.has(String(student.class_id || student.classId || "")))
      .map((student) => String(getStudentId(student))));
    // 选择班级后默认选中这些班级下的全部学生；取消班级后同步移除对应学生。
    state.questionBank.distributionStudentIds = visibleStudentIds;
    render();
  }));
  document.querySelector("#qbSelectAllClassesBtn")?.addEventListener("click", () => {
    const classIds = visibleClasses().map((cls) => getClassId(cls)).filter(Boolean);
    const current = state.questionBank.distributionClassIds || new Set();
    const allSelected = classIds.length > 0 && classIds.every((id) => current.has(id));
    state.questionBank.distributionClassIds = allSelected ? new Set() : new Set(classIds);
    state.questionBank.distributionStudentIds = allSelected
      ? new Set()
      : new Set(safeArray(state.data.students)
        .filter((student) => state.questionBank.distributionClassIds.has(String(student.class_id || student.classId || "")))
        .map((student) => String(getStudentId(student)))
        .filter(Boolean));
    render();
  });
  document.querySelector("#qbSelectAllStudentsBtn")?.addEventListener("click", () => {
    const selectedClassIds = state.questionBank.distributionClassIds || new Set();
    const studentIds = safeArray(state.data.students)
      .filter((student) => selectedClassIds.has(String(student.class_id || student.classId || "")))
      .map((student) => String(getStudentId(student))).filter(Boolean);
    const current = state.questionBank.distributionStudentIds || new Set();
    const allSelected = studentIds.length > 0 && studentIds.every((id) => current.has(id));
    state.questionBank.distributionStudentIds = allSelected ? new Set() : new Set(studentIds);
    render();
  });
  document.querySelector("#qbCopyBtn")?.addEventListener("click", copyQuestionBankNode);
  document.querySelector("#qbDistributeBtn")?.addEventListener("click", distributeQuestionBankNode);
  document.querySelector("#qbImportStandardFolderBtn")?.addEventListener("click", importStandardQuestionBankFolder);
  document.querySelector("#qbCreateFolderBtn")?.addEventListener("click", createQuestionBankFolder);
}

if (state.token && state.teacher) {
  loadInitialData();
} else {
  render();
}


async function openPhotoFeedback(studentId) {
  const student = classStudents().find(s => getStudentId(s) === String(studentId));
  if (!student) return;
  state.activeStudentId = String(studentId);
  state.feedback = { url: '', name: getName(student), loading: true, error: '' };
  location.hash = 'feedback'; render();
  try {
    const result = await request('/photo-feedback/session', { method: 'POST', body: JSON.stringify({ role: 'teacher', student_id: studentId }) });
    state.feedback.url = result.url;
  } catch (error) { state.feedback.error = error.message || '无法打开批改档案，请重试。'; }
  finally { state.feedback.loading = false; render(); }
}
function feedbackView() {
  const f = state.feedback;
  if (f.loading) return '<section class="panel page-panel"><p role="status">正在打开学生的批改材料……</p></section>';
  if (f.url) return `<section class="panel page-panel"><div class="panel-head split"><h2>${esc(f.name)} · 上传批改与反馈</h2><button class="btn" id="photoFeedbackBack">返回学生选择</button></div><iframe src="${esc(f.url)}" title="学生照片上传与批改反馈" style="width:100%;height:calc(100vh - 230px);min-height:650px;border:0"></iframe></section>`;
  return `<section class="panel page-panel"><div class="panel-head"><h2>进入学生档案后上传批改</h2><p class="muted">选择当前班级的授权学生，在学生页面点击“上传批改 / 查看反馈”。材料和 PDF 保存在该学生的档案中。</p></div>${f.error ? `<p role="alert" class="notice error">${esc(f.error)}</p>` : ''}<div style="padding:24px;display:flex;gap:16px;flex-wrap:wrap">${classStudents().map(s => `<button class="btn" data-student-route="${esc(getStudentId(s))}">${esc(getName(s))} · 进入学生档案</button>`).join('') || empty('当前班级暂无授权学生')}</div></section>`;
}
