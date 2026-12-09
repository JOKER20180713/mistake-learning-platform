"""Local teacher intake: reuse canonical storage, without a review gate.

Staging rows are retained only as source payload/provenance for existing readers.
They are immediately terminal and have no human reviewer or pending approval.
"""
from pathlib import Path
import html,json

from app.db import allocate_question_qids,ensure_question_bank_question_core_schema


def import_teacher_material(db, *, teacher, root, package, page_jsons, upload_id,
                            owner_type, owner_id, subject_id, grade_id, title):
    from app.routes.school_teacher.question_bank import (
        _stage_standard_folder_import,ensure_paper_resource_identity,
    )
    from app.routes.school_teacher.question_bank_review import (
        _link_formal_question_to_paper,_store_question_source_metadata,_record_content,
    )
    ensure_question_bank_question_core_schema(db)
    if page_jsons:
        data=_stage_standard_folder_import(
            db,root=root,page_jsons=page_jsons,bank_scope='school',
            owner_type=owner_type,owner_id=owner_id,subject_id=subject_id,
            grade_id=grade_id,title=title,upload_id=upload_id,cache_path=package,commit=False)
        rows=db.execute('''SELECT i.*,b.owner_type,b.owner_id,b.bank_scope,b.source_filename,
          b.source_mime,b.source_path,b.paper_id,b.paper_title,b.subject_id,b.subject_name,
          b.source_url,b.source_category,b.paper_kind
          FROM question_bank_upload_staging_items i JOIN question_bank_upload_batches b
          ON b.upload_id=i.upload_id WHERE i.upload_id=? ORDER BY i.item_order''',(upload_id,)).fetchall()
        qids=allocate_question_qids(db,len(rows))
        for row,qid in zip(rows,qids):
            parsed=json.loads(row['payload_json'])
            raw=parsed.get('raw_record') or {}
            if not _record_content(raw).strip():raise ValueError('question_content_required')
            parsed={**raw,**parsed,'knowledge_tags':raw.get('knowledge_tags') or [],
                    'stem_html':raw.get('stem_html') or raw.get('stem_text') or raw.get('text') or ''}
            db.execute('UPDATE question_bank_upload_staging_items SET payload_json=? WHERE id=?',
                       (json.dumps(parsed,ensure_ascii=False),int(row['id'])))
            # Do not accept client qids/payload URIs as cross-school canonical links.
            cur=db.execute('''INSERT INTO question_bank_questions
              (qid,content_hash,payload_uri,canonical_paper_id,canonical_source_qid,status,created_at,updated_at)
              VALUES(?,?,?,?,?,'active',datetime('now'),datetime('now'))''',
              (qid,row['content_hash'],f"staging://{upload_id}/{row['tmp_qid']}",row['paper_id'],qid))
            question_id=int(cur.lastrowid)
            _store_question_source_metadata(db,row,parsed,qid,int(teacher['uid']),str(teacher.get('name') or '教师'))
            _link_formal_question_to_paper(db,row,parsed,question_id,qid)
            db.execute('''UPDATE question_bank_upload_staging_items SET status='confirmed',formal_qid=?,
              review_action='direct_import',review_note='教师上传直接入库，无人工审核',updated_at=datetime('now')
              WHERE id=?''',(qid,int(row['id'])))
        db.execute('''UPDATE question_bank_upload_batches SET status='completed',processing_status='direct_import',
          updated_at=datetime('now') WHERE upload_id=?''',(upload_id,))
        identity=ensure_paper_resource_identity(db,f'USER-{upload_id}')
        return {**data,**identity,'status':'completed','requires_review':False,'parsed':True}

    allowed={'.pdf','.doc','.docx','.png','.jpg','.jpeg','.webp','.gif','.bmp'}
    files=[root] if root.is_file() else [p for p in root.rglob('*') if p.is_file()]
    documents=[p for p in files if p.suffix.lower() in allowed]
    if not documents:raise ValueError('supported_material_not_found')
    folder=root.parent if root.is_file() else root
    title=str(title or '').strip() or documents[0].stem
    page=folder/'material-page.json'
    originals=[{'name':p.name,'path':p.relative_to(folder).as_posix()} for p in documents]
    body='<p>资料已入库，尚未解析为题目；可以查看原文件或分发，暂不用于自动组题。</p>'
    for p in documents:
        rel=html.escape(p.relative_to(folder).as_posix(),quote=True)
        body+='<p>'+html.escape(p.name)+'</p>'
        if p.suffix.lower() in {'.png','.jpg','.jpeg','.webp','.gif','.bmp'}:
            body+=f'<img src="{rel}" style="max-width:100%;height:auto" alt="资料图片">'
    page.write_text(json.dumps({'title':title,'records':[],'display_content_html':body,
                               'original_files':originals},ensure_ascii=False),encoding='utf8')
    paper_id=f'USER-{upload_id}'
    db.execute('''INSERT INTO question_bank_upload_batches
      (upload_id,owner_type,owner_id,bank_scope,source_filename,source_mime,source_path,status,
       content_type,source_category,paper_kind,paper_id,paper_title,subject_id,cache_path,
       expected_item_count,processing_status,created_at,updated_at)
      VALUES(?,?,?,'school',?,'document_collection',?,'completed','document','user_upload',
       'user_upload_document',?,?,?,?,0,'unparsed',datetime('now'),datetime('now'))''',
      (upload_id,owner_type,str(owner_id),title,str(folder.resolve()),paper_id,title,subject_id,str(package.resolve())))
    db.execute('''INSERT INTO question_bank_papers(paper_id,paper_title,subject_id,json_path,bank_scope,
      source_category,paper_kind,source_label,owner_school_id,upload_id)
      VALUES(?,?,?,?,'school','user_upload','user_upload_document',?,?,?)''',
      (paper_id,title,subject_id,str(page.resolve()),title,owner_id,upload_id))
    identity=ensure_paper_resource_identity(db,paper_id)
    return {'upload_id':upload_id,**identity,'question_count':0,'document_count':len(documents),
            'status':'completed','requires_review':False,'parsed':False}
