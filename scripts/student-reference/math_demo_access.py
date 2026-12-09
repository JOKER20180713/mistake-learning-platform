"""Guard the newly imported private subset on legacy read/download endpoints.

Legacy account_key/student_id hints are not authentication. Reuse the verified
portal cookie or teacher JWT and current grants; never trust query identity.
"""
import re
from urllib.parse import unquote
import psycopg
from flask import request,jsonify,g
from feedback_bridge import IDENTITY,GRANT

SID=10001
TEACHER_ASSETS=GRANT+'_math_teacher'
def install(app,bridge):
    def authorize_student(student_id, *, imported=False):
        auth = request.headers.get('Authorization', '').split()
        if auth:
            from app.routes.authteachers import decode_jwt
            claims = decode_jwt(auth[1]) if len(auth) == 2 and auth[0].lower() == 'bearer' else None
            if not claims or claims.get('typ') != 'access' or 'school' not in claims.get('roles', []):
                return jsonify(ok=False, error='authentication_required'), 401
            actor = int(claims['uid'])
            allowed = bridge.authorized('teacher', actor, student_id)
            if imported and allowed == student_id:
                g.math_teacher = (actor, int(claims['exp']))
        else:
            identity = bridge.read(request.cookies.get(IDENTITY, ''))
            allowed = None
            if identity and identity['role'] == 'identity':
                allowed = bridge.authorized('student', identity['actor'], student_id)
            teacher = None
            if imported and '/assets/' in unquote(request.path):
                teacher = bridge.read(request.cookies.get(TEACHER_ASSETS, ''))
            if allowed != student_id and teacher and teacher['role'] == 'math_teacher':
                allowed = bridge.authorized('teacher', teacher['actor'], student_id)
            if not identity and not teacher:
                return jsonify(ok=False, error='authentication_required'), 401
        if allowed != student_id:
            return jsonify(ok=False, error='student_scope_denied'), 403
        return None

    app.extensions['authorize_planning_student'] = authorize_student

    @app.before_request
    def protect_imported_student():
        if not request.path.startswith('/api/') or request.path.startswith(('/api/auth/','/api/authteachers/','/api/photo-feedback/')):return None
        body=request.get_json(silent=True) or {}
        if not isinstance(body,dict):body={}
        path=unquote(request.path)
        if str(request.args.get('student_id') or body.get('student_id') or '')=='10002' or re.search(r'/students?/10002(?:/|$)',path):
            return jsonify(ok=False,error='account_removed'),401
        target=str(request.args.get('student_id') or body.get('student_id') or '')==str(SID)
        target=target or bool(re.search(rf'/students?/{SID}(?:/|$)',path))
        qid=request.args.get('qid')
        book=re.search(r'/(mistake_books|practice_books|books|generated)/(\d+)(?:/|$)',path)
        node=re.search(r'/nodes/(MD-[^/]+)',path)
        paper=re.search(r'/real-papers/([^/]+)',path)
        if not (target or qid or book or node or paper):return None
        with psycopg.connect(bridge.database_url) as db:
            if qid:
                base=re.split(r'#|-sub',qid)[0]
                target=target or bool(db.execute('''SELECT 1 FROM question_bank_questions q
                    JOIN question_bank_papers p ON p.paper_id=q.canonical_paper_id
                    WHERE p.owner_student_id=%s AND (q.qid=%s OR EXISTS (
                    SELECT 1 FROM review.question_bank_source_qid_mappings m WHERE m.qid=q.qid AND m.source_qid=%s)) LIMIT 1''',(SID,base,base)).fetchone())
            if book:
                table='learning_mistake_books' if book[1]=='mistake_books' else 'learning_practice_books'
                target=target or bool(db.execute(f'SELECT 1 FROM {table} WHERE id=%s AND student_id=%s',(int(book[2]),SID)).fetchone())
            if node:
                target=target or bool(db.execute("SELECT 1 FROM question_bank_resource_nodes WHERE node_uid=%s AND owner_type='student' AND owner_id=%s",(node[1],SID)).fetchone())
            if paper:
                target=target or bool(db.execute('SELECT 1 FROM question_bank_papers WHERE paper_id=%s AND owner_student_id=%s',(paper[1],SID)).fetchone())
        if not target:return None
        return authorize_student(SID, imported=True)

    @app.after_request
    def teacher_asset_cookie(response):
        if request.path=='/api/photo-feedback/logout' and request.method=='POST' and response.status_code<400:
            body=request.get_json(silent=True) or {}
            if body.get('role')=='teacher':
                bridge.revoke(request.cookies.get(TEACHER_ASSETS,''))
                response.delete_cookie(TEACHER_ASSETS,path='/')
        grant=getattr(g,'math_teacher',None)
        if grant and response.status_code<400:
            current=bridge.read(request.cookies.get(TEACHER_ASSETS,''))
            if not current or current['role']!='math_teacher' or current['actor']!=grant[0]:
                bridge.issue(response,'math_teacher',grant[0],expires=grant[1])
        return response
