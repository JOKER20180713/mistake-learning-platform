"""Import a bounded, text-only subset of the user's existing bank into ignored local data."""
import os,sys,json,re,html,hashlib
from pathlib import Path
import bleach
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from server.application import create_app
from server.db import get_db
from server.learning_store import dumps

SOURCE=Path('J:/BaiduNetdiskDownload/新建文件夹/章节练习/数学')
def plain(raw):
    return html.unescape(bleach.clean(re.sub(r'<(?:br|/p|/div)[^>]*>','\n',str(raw or '')),tags=[],strip=True)).strip()

def collect(limit=36):
    result={};visited=0
    # Prefer probability and then visit other existing chapters. No new questions are authored.
    roots=[SOURCE/'必修二'/'第十章 概率',SOURCE]
    for base in roots:
        for folder,dirs,files in os.walk(base):
            dirs.sort()
            if 'questions.json' not in files:continue
            visited+=1
            if visited>1200:return list(result.values())
            path=Path(folder)/'questions.json'
            try:raw=json.loads(path.read_text(encoding='utf-8-sig'))
            except (ValueError,OSError):continue
            rows=raw if isinstance(raw,list) else raw.get('questions',[]) if isinstance(raw,dict) else []
            for q in rows:
                if not isinstance(q,dict):continue
                stem=q.get('question_content') or q.get('stem') or '';options=q.get('options') or []
                if not isinstance(options,list):continue
                serialized=json.dumps([stem,options],ensure_ascii=False)
                # Do not silently omit formula/diagram images in this local first import.
                if re.search(r'<(?:img|table|sup|sub)\b|\.(?:png|jpg|svg)|\[\[',serialized,re.I):continue
                stem=plain(stem)
                if not 10<len(stem)<1600:continue
                qid=str(q.get('question_id') or q.get('qid') or '')
                if not qid or qid in result:continue
                op=[plain(o.get('content') or o.get('text') or o) if isinstance(o,dict) else plain(o) for o in options]
                tags=q.get('knowledge_tags') or [path.parent.name]
                if not isinstance(tags,list):tags=[str(tags)]
                result[qid]={'id':qid,'qid':qid,'stem':stem,'options':op,'knowledge_tags':[str(t) for t in tags][:8],'source_label':str(q.get('source') or '本机章节练习题库'),'source_file':str(path.relative_to(SOURCE)),'source_sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
                if len(result)>=limit:return list(result.values())
    return list(result.values())

if __name__=='__main__':
    rows=collect();app=create_app()
    with app.app_context():
        db=get_db()
        # Remove only incomplete records produced by this local importer, not source files or practice snapshots.
        for r in db.execute('SELECT id,payload FROM learning_bank WHERE school_id=1').fetchall():
            prior=json.loads(r['payload'])
            if prior.get('source_sha256') and '[[' in dumps([prior.get('stem'),prior.get('options')]):db.execute('DELETE FROM learning_bank WHERE id=?',(r['id'],))
        for q in rows:db.execute('INSERT OR IGNORE INTO learning_bank VALUES(?,?,?)',(q['id'],1,dumps(q)))
        db.commit()
    print('Imported existing local text questions:',len(rows))
