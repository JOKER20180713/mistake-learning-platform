"""Prepare selected JSON records and only their referenced local assets."""
import hashlib,json,re,shutil,os
from concurrent.futures import ThreadPoolExecutor
import html
from collections import defaultdict
from pathlib import Path
from urllib.parse import unquote
from inspect_math_source import ROOT,SOURCE,OUT

BASE=SOURCE.parent
WORK=ROOT/'student-reference'
def resolve(raw,category=''):
    raw=str(raw or '').replace('\\','/')
    candidates=[Path(raw),BASE/raw,BASE/'学校试卷'/raw,BASE/'精品专辑'/raw,BASE/'章节练习'/raw,BASE/'用户上传'/raw]
    for old,new in [('高中试卷库','学校试卷'),('高考真题库','高考真题')]:
        candidates += [Path(raw.replace(old,new))]
    for p in candidates:
        if p.is_file() and p.resolve().is_relative_to(BASE.resolve()):return p.resolve()
    return None

def key(r):return str(r.get('qid') or r.get('question_id') or r.get('id') or '')
def asset_refs(value):
    if isinstance(value,dict):
        for v in value.values():yield from asset_refs(v)
    elif isinstance(value,list):
        for v in value:yield from asset_refs(v)
    elif isinstance(value,str):
        value=html.unescape(value).replace('\\','/')
        if '<' not in value and '\n' not in value:yield value.strip()
        for match in re.finditer(r'''(?:src|href)\s*=\s*["']([^"']+)["']''',value):yield match[1]
        for match in re.finditer(r'''(?:question_images|answer_images|page_images|images|assets|formula|image)/[^\s"'<>]+?\.(?:svg|png|jpe?g|webp|gif|pdf|docx?)''',value):yield match[0]
def main():
    packet=json.loads((OUT/'selected-source.json').read_text(encoding='utf8'))
    data=packet['tables'];meta=packet['meta'];full=set(meta['full_paper_ids'])
    questions={q['id']:q for q in data['question_bank_questions']}
    aliases=defaultdict(set)
    for m in data['review.question_bank_source_qid_mappings']:aliases[m['qid']].add(m['source_qid'])
    placements=defaultdict(list)
    for r in data['question_bank_paper_questions']:placements[r['paper_id']].append(r)
    sourcepaths=defaultdict(list)
    for r in data['review.question_bank_question_sources']:sourcepaths[r['qid']].append(r['source_path'])
    pathmap={};file_manifest=[];missing=[];canonical_misses=[]
    prepared=OUT/'prepared';prepared.mkdir(exist_ok=True)
    for num,p in enumerate(data['question_bank_papers'],1):
        fp=resolve(p['json_path'],p['source_category'])
        if not fp:
            candidates=[r['source_json_path'] for r in placements[p['paper_id']]]
            candidates += [s for r in placements[p['paper_id']] for s in sourcepaths[r['qid']]]
            fp=next((found for raw in candidates if (found:=resolve(raw))),None)
        if not fp:missing.append({'paper_id':p['paper_id'],'path':p['json_path']});continue
        payload=json.loads(fp.read_text(encoding='utf-8-sig'))
        records=payload if isinstance(payload,list) else payload.get('records',payload.get('questions',[]))
        wanted=set()
        for r in placements[p['paper_id']]:
            q=questions[r['question_id']]
            wanted.add(q['qid']);wanted.update(aliases[q['qid']])
            if q['canonical_paper_id']==p['paper_id']:wanted.add(q['canonical_source_qid'])
        selected=[r for r in records if key(r) in wanted]
        for q in questions.values():
            if q['canonical_paper_id']==p['paper_id'] and not any(key(r)==q['canonical_source_qid'] for r in selected):
                canonical_misses.append({'qid':q['qid'],'source_qid':q['canonical_source_qid'],'paper_id':p['paper_id']})
        if isinstance(payload,list):clean=selected
        elif p['paper_id'] in full:
            clean=payload
            # Keep the whole already-practiced/paired handout, not unrelated albums.
        else:
            clean={k:v for k,v in payload.items() if k in ['title','paper_title','paper_id','url','subject','captured_at','groups','source']}
            clean['records']=selected
            clean['groups']=[]
            clean['selection_note']='仅保留该演示学生练习或知识记录关联的题目'
        relative=fp.relative_to(BASE)
        dest=WORK/relative
        pathmap[p['paper_id']]=str(dest)
        target=prepared/relative
        target.parent.mkdir(parents=True,exist_ok=True)
        text=json.dumps(clean,ensure_ascii=False,indent=2)
        target.write_text(text,encoding='utf8')
        file_manifest.append({'source':str(fp),'prepared':str(target),'target':str(dest),'kind':'selected_json','sha256':hashlib.sha256(text.encode()).hexdigest()})
        # Match local paths present in retained records/HTML; no recursive copy.
        candidates=set()
        folder=fp.parent.resolve()
        for raw in set(asset_refs(clean)):
            if not raw or raw.startswith(('http:','https:','data:','//')):continue
            raw=unquote(raw.split('?')[0].split('#')[0])
            if len(raw)>400:continue
            asset=Path(os.path.abspath(folder/raw))
            if asset.is_relative_to(folder) and asset.suffix.lower() in {'.svg','.png','.jpg','.jpeg','.webp','.gif','.bmp','.pdf','.doc','.docx','.woff','.woff2'}:candidates.add(asset)
        if p['paper_id'] in full:
            candidates.update(a for a in fp.parent.iterdir() if a.suffix.lower() in {'.pdf','.doc','.docx'})
        def copy_asset(asset):
            ar=asset.relative_to(BASE);ad=WORK/ar;ap=prepared/ar
            if not ap.exists():
                if not asset.is_file() or not asset.resolve().is_relative_to(folder):return None
                ap.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(asset,ap)
            with ap.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
            return {'source':str(asset),'prepared':str(ap),'target':str(ad),'kind':'asset','sha256':digest}
        with ThreadPoolExecutor(max_workers=12) as pool:
            file_manifest.extend(r for r in pool.map(copy_asset,sorted(candidates)) if r)
        if num%100==0:print('Prepared',num,'of',len(data['question_bank_papers']),'selected documents',flush=True)
    # Dedupe shared files; record exact source and destination for rollback/provenance.
    files=list({f['target']:f for f in file_manifest}.values())
    save={'paper_paths':pathmap,'files':files,'missing_papers':missing,'canonical_misses':canonical_misses}
    (OUT/'asset-plan.json').write_text(json.dumps(save,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'papers':len(pathmap),'files':len(files),'mib':round(sum(Path(f['prepared']).stat().st_size for f in files)/2**20,2),'missing_papers':missing[:5],'canonical_miss_count':len(canonical_misses),'canonical_miss_sample':canonical_misses[:3]},ensure_ascii=False))
    if missing or canonical_misses:raise RuntimeError('Source assets incomplete; inspect before import')

if __name__=='__main__':main()
