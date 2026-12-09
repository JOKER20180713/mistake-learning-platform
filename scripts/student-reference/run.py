"""Launch the unchanged reference Flask app and built Vue UI on loopback."""
from pathlib import Path
import json,os,sys

ROOT=Path(__file__).resolve().parents[2]
DATA=ROOT/'data/student-reference'
WORK=ROOT/'student-reference'
BACK=WORK/'school-platform'
config=json.loads((DATA/'runtime.json').read_text(encoding='utf-8'))
settings=json.loads((DATA/'baseline/source-env.json').read_text(encoding='utf-8'))
for key,value in settings.items():
    if value is not None:os.environ[key]=str(value).replace('reference-input',WORK.as_posix()).replace('reference-input',str(WORK))
os.environ.update(
    DATABASE_URL=config['database_url'],
    DB_PATH=str(BACK/'education.db'),SQLITE_PATH=str(BACK/'education.db'),
    VIRTUAL_DB_PATH=str(BACK/'education_virtual.db'),VIRTUAL_SQLITE_PATH=str(BACK/'education_virtual.db'),
    QUESTION_BANK_REVIEW_DB_PATH=str(BACK/'data/question_bank_review.db'),
    VIRTUAL_DB_TEMPLATE_PATH=str(BACK/'data/education_virtual_template.db'),
    VIRTUAL_DB_RESET_STAMP_PATH=str(BACK/'data/virtual-reset-date'),
    QUESTION_BANK_ROOT=str(BACK/'data/question_bank'),
    USER_UPLOAD_ROOT=str(WORK/'用户上传'),
    QUESTION_BANK_USER_UPLOAD_ROOT=str(BACK/'data/question_bank/user_upload'),
    REAL_PAPER_ROOT=str(WORK/'学校试卷'),MATH_ROOT=str(WORK/'章节练习/数学'),
    PDF_ASSET_ORIGIN=f"http://127.0.0.1:{config['backend_port']}",
    NODE_EXECUTABLE='D:/nodeis/node.exe',
    CHROME_PATH='C:/Program Files/Google/Chrome/Application/chrome.exe',
    SKIP_RETRIEVER='1',PYTHONDONTWRITEBYTECODE='1',FLASK_DEBUG='0',
    DEMO_TEMPLATE_STUDENT_ID=str(config['demo_student_id']),VIRTUAL_DB_RESET_DAILY='0',
)
# The six requested modules use the original SQL selectors. The separate vector
# retrieval service belongs to AI search, outside this migration's tested scope.
os.chdir(BACK);sys.path.insert(0,str(BACK))
sys.path.append(str(ROOT))
from app import create_app
from flask import send_from_directory,abort,redirect,request
app=create_app()
from feedback_bridge import install as install_photo_feedback
photo_bridge = install_photo_feedback(app, config)
from math_demo_access import install as install_math_demo_access
install_math_demo_access(app, photo_bridge)
front=WORK/'AI新苗学生档案/dist'
teacher_front=WORK/'学校端教师端V1/dist'

@app.get('/teacher/')
@app.get('/teacher/<path:path>')
def teacher_ui(path='index.html'):
    if not teacher_front.is_dir():abort(404)
    candidate=(teacher_front/path).resolve()
    if not candidate.is_relative_to(teacher_front.resolve()):abort(404)
    if candidate.is_file():return send_from_directory(teacher_front,path)
    abort(404)

@app.get('/')
@app.get('/student')
def ui_index():
    query=('?'+request.query_string.decode('utf8')) if request.query_string else ''
    return redirect('/student/'+query,code=302)

@app.get('/student/')
@app.get('/student/<path:path>')
def student_ui(path='index.html'):
    candidate=(front/path).resolve()
    if not candidate.is_relative_to(front.resolve()):abort(404)
    if candidate.is_file():return send_from_directory(front,path)
    if path.startswith(('assets/','mathjax/')):abort(404)
    return send_from_directory(front,'index.html')

@app.get('/<path:path>')
def ui_route(path):
    if path.startswith(('api/','static/')):abort(404)
    query=('?'+request.query_string.decode('utf8')) if request.query_string else ''
    return redirect('/student/'+path+query,code=302)

if __name__=='__main__':app.run(host='127.0.0.1',port=config['backend_port'],debug=False,use_reloader=False,threaded=True)
