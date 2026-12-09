"""Read-only inventory for the explicitly requested single-student import."""
import json
from pathlib import Path
from dotenv import dotenv_values
import psycopg
from psycopg.rows import dict_row
from psycopg import sql

ROOT=Path(__file__).resolve().parents[2]
SOURCE=Path(__import__('os').environ['REFERENCE_SOURCE_DIR'])
OUT=ROOT/'data/student-reference/math-import'

def source_url():
    return dotenv_values(SOURCE/'.env')['DATABASE_URL']

def main():
    OUT.mkdir(parents=True,exist_ok=True)
    with psycopg.connect(source_url(),options='-c default_transaction_read_only=on',row_factory=dict_row) as c:
        students=c.execute("SELECT id,name,class_id FROM student_profiles WHERE name LIKE %s",(__import__('os').environ['SOURCE_STUDENT_NAME'],)).fetchall()
        columns=c.execute("SELECT table_schema,table_name,column_name,data_type FROM information_schema.columns WHERE table_schema='public' ORDER BY table_name,ordinal_position").fetchall()
        tables={}
        for r in columns:tables.setdefault(r['table_name'],[]).append(r['column_name'])
        result={'students':students,'tables':tables,'student_counts':{}}
        for student in students:
            counts={}
            for table,cols in tables.items():
                if 'student_id' in cols:
                    rows=c.execute(sql.SQL('SELECT count(*) n FROM {} WHERE student_id=%s').format(sql.Identifier(table)),(student['id'],)).fetchone()
                    if rows['n']:
                        counts[table]={'count':rows['n']}
                        if 'subject_id' in cols:
                            counts[table]['subjects']=c.execute(sql.SQL('SELECT subject_id,count(*) n FROM {} WHERE student_id=%s GROUP BY subject_id').format(sql.Identifier(table)),(student['id'],)).fetchall()
            result['student_counts'][str(student['id'])]=counts
        (OUT/'source-inventory.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,default=str),encoding='utf8')
        print(json.dumps({'students':students,'student_counts':result['student_counts']},ensure_ascii=False,default=str))
        sid=int(__import__("os").environ["SOURCE_STUDENT_ID"])
        detail={}
        for t in ['learning_mistake_books','learning_practice_books','learning_practice_sessions','learning_student_paper_practice_records','learning_student_question_attempts','learning_student_material_completion','learning_study_plans','learning_paper_generation_jobs','analytics_student_knowledge_question_occurrences']:
            detail[t]=c.execute(sql.SQL('SELECT * FROM {} WHERE student_id=%s LIMIT 3').format(sql.Identifier(t)),(sid,)).fetchall()
        for t in ['learning_mistake_books','learning_practice_books','learning_practice_sessions','learning_student_paper_practice_records','learning_study_plans']:
            col='subject_text' if t=='learning_mistake_books' else 'subject'
            detail[t+'_subjects']=c.execute(sql.SQL('SELECT {},count(*) n FROM {} WHERE student_id=%s GROUP BY {}').format(sql.Identifier(col),sql.Identifier(t),sql.Identifier(col)),(sid,)).fetchall()
        papers=c.execute("SELECT * FROM question_bank_papers WHERE paper_id IN (SELECT paper_id FROM learning_student_paper_practice_records WHERE student_id=%s AND subject='数学')",(sid,)).fetchall()
        detail['papers']=papers
        detail['question_samples']=c.execute('SELECT * FROM question_bank_questions WHERE id IN (SELECT question_id FROM question_bank_paper_questions WHERE paper_id=ANY(%s)) LIMIT 3',([p['paper_id'] for p in papers],)).fetchall()
        detail['nodes']=c.execute('SELECT * FROM question_bank_resource_nodes WHERE node_uid=ANY(%s) LIMIT 5',([p['node_uid'] for p in papers if p['node_uid']],)).fetchall()
        detail['assignments']=c.execute("SELECT * FROM question_bank_resource_assignments WHERE (target_type='student' AND target_id=%s) OR (target_type='class' AND target_id=401)",(sid,)).fetchall()
        (OUT/'source-detail.json').write_text(json.dumps(detail,ensure_ascii=False,indent=2,default=str),encoding='utf8')
        print(json.dumps({k:v for k,v in detail.items() if k.endswith('_subjects')},ensure_ascii=False))
        print('Mathematics papers:',len(papers))

if __name__=='__main__':main()
