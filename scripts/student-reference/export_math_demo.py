"""Export only one student's mathematics dependency closure; source is read-only."""
import json,re
from collections import Counter
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
from psycopg import sql
from inspect_math_source import ROOT,SOURCE,OUT,source_url

SID=int(__import__("os").environ["SOURCE_STUDENT_ID"])
def ident(t): return sql.Identifier(*t.split('.'))
def save(p,x):p.write_text(json.dumps(x,ensure_ascii=False,default=str,indent=2),encoding='utf8')
def main():
    data={}; reasons={}
    with psycopg.connect(source_url(),options='-c default_transaction_read_only=on',row_factory=dict_row) as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        def get(t,where='TRUE',args=()):return c.execute(sql.SQL('SELECT * FROM {} WHERE '+where).format(ident(t)),args).fetchall()
        def put(t,where,args=()):data[t]=get(t,where,args);return data[t]
        profile=get('student_profiles','id=%s',(SID,))[0]
        assert profile['name']==__import__('os').environ['SOURCE_STUDENT_NAME']
        profile.pop('password_hash',None)
        meta={'profile':profile,'class':get('school_org_classes','id=%s',(profile['class_id'],))[0]}
        for t,col in [('learning_mistake_books','subject_text'),('learning_practice_books','subject'),('learning_practice_sessions','subject'),('learning_student_paper_practice_records','subject'),('learning_student_paper_mistake_items','subject')]:
            put(t,f'student_id=%s AND {col}=%s',(SID,'数学'))
        mids=[r['id'] for r in data['learning_mistake_books']];bids=[r['id'] for r in data['learning_practice_books']]
        put('learning_mistake_book_items','mistake_id=ANY(%s)',(mids,))
        put('learning_practice_book_items','book_id=ANY(%s)',(bids,))
        full=set(r['paper_id'] for r in data['learning_student_paper_practice_records'])
        put('learning_student_question_attempts','student_id=%s AND (paper_id=ANY(%s) OR mistake_book_id=ANY(%s))',(SID,list(full),mids))
        put('learning_student_material_completion','student_id=%s AND paper_id=ANY(%s)',(SID,list(full)))
        for t in ['analytics_student_knowledge_mastery','analytics_student_knowledge_question_occurrences','analytics_student_knowledge_question_results','analytics_student_knowledge_question_summary']:
            put(t,'student_id=%s AND knowledge_point_id IN (SELECT id FROM curriculum_knowledge_points WHERE subject_id=82)',(SID,))
        for t,col,where in [
            ('analytics_student_textbook_mastery','book_id','SELECT id FROM curriculum_textbooks WHERE subject_id=82'),
            ('analytics_student_chapter_mastery','chapter_id','SELECT id FROM curriculum_textbook_chapters WHERE book_id IN (SELECT id FROM curriculum_textbooks WHERE subject_id=82)'),
            ('analytics_student_section_mastery','section_id','SELECT id FROM curriculum_textbook_sections WHERE chapter_id IN (SELECT id FROM curriculum_textbook_chapters WHERE book_id IN (SELECT id FROM curriculum_textbooks WHERE subject_id=82))')]:
            put(t,f'student_id=%s AND {col} IN ({where})',(SID,))
        # Paired explanatory handouts only, never descend through an entire album.
        initial=get('question_bank_papers','paper_id=ANY(%s)',(list(full),))
        lecture_titles={p['paper_title'].replace('（练）','（讲）').replace('(练)','(讲)') for p in initial if '（练）' in p['paper_title'] or '(练)' in p['paper_title']}
        lectures=get('question_bank_papers','subject_id=82 AND paper_title=ANY(%s)',(list(lecture_titles),))
        full.update(p['paper_id'] for p in lectures)
        placements=get('question_bank_paper_questions','paper_id=ANY(%s)',(list(full),))
        qids={r['qid'] for r in placements if r['qid']}
        refs=set()
        for t in ['learning_practice_book_items','learning_mistake_book_items','learning_student_paper_mistake_items','learning_student_question_attempts','analytics_student_knowledge_question_results','analytics_student_knowledge_question_occurrences']:
            for r in data[t]:
                for field in ['qid','parent_qid','question_qid','question_id']:
                    if isinstance(r.get(field),str) and r[field]:refs.add(re.split(r'#|-sub',r[field])[0])
        direct=get('question_bank_questions','qid=ANY(%s)',(list(refs),))
        mapped=get('review.question_bank_source_qid_mappings','source_qid=ANY(%s)',(list(refs-set(r['qid'] for r in direct)),))
        qids.update(r['qid'] for r in direct);qids.update(r['qid'] for r in mapped)
        questions=put('question_bank_questions','qid=ANY(%s)',(list(qids),))
        qnums=[q['id'] for q in questions]
        canonical={q['canonical_paper_id'] for q in questions if q['canonical_paper_id']}
        linked=set(full)|canonical
        for t in ['learning_practice_book_items','learning_mistake_book_items','learning_student_paper_mistake_items']:
            linked.update(str(r['paper_id']) for r in data[t] if r.get('paper_id'))
        papers=put('question_bank_papers','paper_id=ANY(%s)',(list(linked),))
        bad={p['paper_id'] for p in papers if p['subject_id']!=82}
        excluded=[q for q in questions if q['canonical_paper_id'] in bad]
        badrefs={str(q[k]) for q in excluded for k in ['qid','canonical_source_qid']}
        meta['excluded_cross_subject_questions']=[{'qid':q['qid'],'canonical_paper_id':q['canonical_paper_id']} for q in excluded]
        for t in list(data):
            if t.startswith('analytics_'):
                data[t]=[r for r in data[t] if str(r.get('question_id','')) not in badrefs]
            elif t.startswith('learning_'):
                assert not any(str(r.get('qid','')) in badrefs or str(r.get('question_id','')) in badrefs for r in data[t]),'Unexpected non-math learning record'
        refs-=badrefs
        questions=data['question_bank_questions']=[q for q in questions if q['canonical_paper_id'] not in bad]
        qnums=[q['id'] for q in questions];qids={q['qid'] for q in questions}
        papers=data['question_bank_papers']=[p for p in papers if p['subject_id']==82]
        known={p['paper_id'] for p in papers}
        put('question_bank_paper_questions','question_id=ANY(%s) AND paper_id=ANY(%s)',(qnums,list(known)))
        put('question_bank_question_knowledge_points','question_id=ANY(%s)',(qnums,))
        put('review.question_bank_source_qid_mappings','qid=ANY(%s)',(list(qids),))
        sources=put('review.question_bank_question_sources','qid=ANY(%s)',(list(qids),))
        # Exact canonical payload pointers only; do not import unrelated staging rows.
        pointers=[q['payload_uri'] for q in questions if q['payload_uri']]
        staging=put('review.question_bank_upload_staging_items',"('staging://' || upload_id || '/' || tmp_qid)=ANY(%s)",(pointers,))
        uploads={r['upload_id'] for r in sources+staging}|{p['upload_id'] for p in papers if p['upload_id']}
        put('review.question_bank_upload_batches','upload_id=ANY(%s)',(list(uploads),))
        nodes=get('question_bank_resource_nodes','node_uid=ANY(%s)',([p['node_uid'] for p in papers if p['node_uid']],))
        nmap={n['node_uid']:n for n in nodes}
        while True:
            pending={n['parent_node_uid'] for n in nmap.values() if n['parent_node_uid'] and n['parent_node_uid'] not in nmap}
            if not pending:break
            parents=get('question_bank_resource_nodes','node_uid=ANY(%s)',(list(pending),))
            if not parents:break
            nmap.update({n['node_uid']:n for n in parents})
        data['question_bank_resource_nodes']=list(nmap.values())
        ruids={p['resource_uid'] for p in papers if p['resource_uid']}|{n['resource_uid'] for n in nodes if n['resource_uid']}
        put('question_bank_resource_uids','resource_uid=ANY(%s)',(list(ruids),))
        # Preserve generated exercise history, never rerun generation/model jobs.
        jobs=put('learning_paper_generation_jobs','student_id=%s AND subject_id=82',(SID,))
        put('learning_paper_knowledge_selections','student_id=%s AND subject_id=82 AND job_id=ANY(%s)',(SID,[j['id'] for j in jobs]))
        meta.update(full_paper_ids=sorted(full),lecture_paper_ids=[p['paper_id'] for p in lectures],
            reference_aliases={r['source_qid']:r['qid'] for r in data['review.question_bank_source_qid_mappings']},
            source_math_question_total=c.execute('SELECT count(DISTINCT question_id) n FROM question_bank_paper_questions WHERE paper_id IN (SELECT paper_id FROM question_bank_papers WHERE subject_id=82)').fetchone()['n'],
            source_attempt_states=dict(Counter(r['judgement_state'] for r in data['learning_student_question_attempts'])),
            no_math_study_plans=True)
        unresolved=refs-qids-set(meta['reference_aliases'])
        # Some mistake-item question_id fields are numeric internal IDs, not public qids.
        unresolved-=set(str(q['id']) for q in questions)
        meta['unresolved_reference_keys']=sorted(unresolved)
        meta['counts']={t:len(rows) for t,rows in data.items()}
        save(OUT/'selected-source.json',{'meta':meta,'tables':data})
        print(json.dumps({k:meta[k] for k in ['counts','source_math_question_total','source_attempt_states','unresolved_reference_keys']},ensure_ascii=False))

if __name__=='__main__':main()
