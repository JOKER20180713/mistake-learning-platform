import json
from inspect_math_source import *

with psycopg.connect(source_url(),options='-c default_transaction_read_only=on',row_factory=dict_row) as c:
    out={}
    for name,q in {
      'review_columns':"SELECT table_schema,table_name,column_name FROM information_schema.columns WHERE table_schema='review' ORDER BY table_name,ordinal_position",
      'foreign_keys':"SELECT n.nspname schema,t.relname tbl,pg_get_constraintdef(k.oid) definition FROM pg_constraint k JOIN pg_class t ON t.oid=k.conrelid JOIN pg_namespace n ON n.oid=t.relnamespace WHERE k.contype='f' AND n.nspname IN ('public','review')",
      'views':"SELECT table_name,view_definition FROM information_schema.views WHERE table_schema='public'",
      'math_totals':"SELECT count(DISTINCT pq.question_id) n FROM question_bank_paper_questions pq JOIN question_bank_papers p USING(paper_id) WHERE p.subject_id=82",
      'class':"SELECT * FROM school_org_classes WHERE id=401",
      'math_books':"SELECT * FROM learning_practice_books WHERE student_id=10003 AND subject='数学' LIMIT 2",
      'math_items':"SELECT * FROM learning_practice_book_items WHERE book_id IN (SELECT id FROM learning_practice_books WHERE student_id=10003 AND subject='数学') LIMIT 3",
      'curriculum_cols':"SELECT table_name,column_name FROM information_schema.columns WHERE table_schema='public' AND table_name LIKE 'curriculum_%' ORDER BY 1,ordinal_position",
    }.items():out[name]=c.execute(q).fetchall()
    for t in ['question_bank_question_sources','question_bank_source_qid_mappings','question_bank_upload_batches','question_bank_upload_staging_items']:
        out[t+'_cols']=c.execute('SELECT column_name,data_type FROM information_schema.columns WHERE table_schema=%s AND table_name=%s',('review',t)).fetchall()
        out[t+'_sample']=c.execute(sql.SQL('SELECT * FROM {} LIMIT 1').format(sql.Identifier('review',t))).fetchall()
    (OUT/'links.json').write_text(json.dumps(out,ensure_ascii=False,default=str,indent=2),encoding='utf8')
    for k,v in out.items():
        if k=='foreign_keys':print(k,json.dumps(v,ensure_ascii=False))
        elif k=='views':print(k,[r['table_name'] for r in v])
        elif k=='review_columns':print(k,sorted(set(r['table_name'] for r in v)))
        elif k.endswith('_sample'):print(k,[{a:str(b)[:180] for a,b in r.items()} for r in v])
        else:print(k,json.dumps(v,ensure_ascii=False,default=str))

