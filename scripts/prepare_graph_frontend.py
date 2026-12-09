"""Adapt the original Vue graph page; source tree remains read-only."""
from pathlib import Path
import re
import hashlib
import json
ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path('J:/BaiduNetdiskDownload/新建文件夹/AI新苗学生档案/src')
DEST = ROOT / 'frontend/knowledge'
manifest=[]
for name in ['pages/Knowledge.vue','components/KnowledgeTree.vue','components/QuestionPreview.vue','utils/mathjax.ts']:
    target = DEST / name
    target.parent.mkdir(parents=True, exist_ok=True)
    value = (SOURCE / name).read_text(encoding='utf-8')
    if name == 'pages/Knowledge.vue':
        value = re.sub(r'\s*<SpecialTrainBtn\b[\s\S]*?/>', '', value)
        value = re.sub(r'\s*<a-modal\b[\s\S]*?</a-modal>', '', value)
        value = re.sub(r"import SpecialTrainBtn[^\n]*\n", '', value)
        value = re.sub(r"import \{ useRouter \}[^\n]*\n", '', value)
        value = re.sub(r"import \{ createKnowledgePointPracticeBook \}[^\n]*\n", '', value)
        value = value.replace('const router = useRouter()', '')
        value = re.sub(r'type SpecialTrainingTarget[\s\S]*?(?=/\*\* 百分号)', '', value)
        value = value.replace('我的掌握','已核验正确率').replace('当前课本加权','按有效题目去重统计')
        value = value.replace('薄弱节点','AI待复核').replace('{{ weakNodeCount }}/{{ flatNodeCount }}','{{ treeRoot?.ai_count || 0 }}').replace('AI待复核数 / 总节点数','条初审记录，尚未计入正确率')
        value = value.replace('答对题数 / 总做题量','已核验正确 / 已核验作答').replace('节点掌握情况与练习记录','相关作答与复核记录；单次正误不代表掌握').replace('已完成题目','当前筛选记录')
        value = value.replace("'未练习'", "'未评定'")
        value = value.replace("item.correct === false", "item.result === 'incorrect' || item.result === 'partial'")
        value = value.replace("{ title: 'qid',", "{ title: '题号',").replace("{ title: '时间',", "{ title: '审核来源',")
        value = value.replace('{{ record.qid }}','第 {{ record.number }} 题')
        value = value.replace("{{ record.correct === true ? '对' : record.correct === false ? '错' : '未知' }}", "{{ resultLabel(record.result) }}{{ record.source === 'model_suggestion' ? '（AI）' : '' }}")
        value = value.replace('<a-skeleton :loading="qState(record.qid).loading" active>', '<a :href="`/review/${record.upload_id}?item=${record.qid}`">查看原图、AI评价与人工复核历史 →</a><a-skeleton :loading="qState(record.qid).loading" active>')
        value = value.replace('const pageLoading = ref(false)', "const resultLabel = (r: string) => ({correct:'正确',incorrect:'错误',partial:'部分正确',unanswered:'未作答',pending_review:'待确认'}[r] || '待确认')\nconst pageLoading = ref(false)")
        value = value.replace('历史 →</a><a-skeleton', '历史 →</a><img v-for="fig in record.figures" :key="fig.id" :src="fig.url" :alt="fig.description" style="max-width:100%;max-height:320px"/><a-skeleton')
        value = value.replace('  } catch {\n    practiceItems.value = []', "  } catch {\n    message.error('记录加载失败，请刷新重试')\n    practiceItems.value = []")
        value = value.replace('const first = pickDefaultChapter(treeNodes.value)', "const first = pickDefaultChapter(treeNodes.value)\n    const linkedNode = new URLSearchParams(location.search).get('node')\n    if (linkedNode && flatNodes.value.some(n => n.id === linkedNode)) { await onNodeSelect(linkedNode); return }")
    elif name == 'components/KnowledgeTree.vue':
        value = value.replace('我的 ', '核验 ').replace('我的：','核验：').replace("'未练习'", "'未评定'")
    target.write_text(value, encoding='utf-8')
    manifest.append(dict(source='AI新苗学生档案/src/'+name,target=target.relative_to(ROOT).as_posix(),
                         source_sha256=hashlib.sha256((SOURCE/name).read_bytes()).hexdigest(),
                         adapted_sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
                         mode='local-api-and-review-label-adaptation' if name in ['pages/Knowledge.vue','components/KnowledgeTree.vue'] else 'text-copy'))
(DEST/'reuse-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
print('Reused original Vue graph page, tree, question renderer and math renderer.')
