"""Add the imported student to the existing photo portal without cloning photos."""
import json,sqlite3,sys
from pathlib import Path
from inspect_math_source import ROOT,OUT
sys.path.insert(0,str(ROOT))
from server.legacy.auth import make_password_hash

def main():
    if (ROOT/'data/student-reference/math-merge/complete.json').exists():
        print('Mathematics now belongs to the existing student; no old profile recreated.');return
    assert (OUT/'import-complete.json').exists()
    access=json.loads((OUT/'local-access.json').read_text(encoding='utf8'))
    dbpath=ROOT/'data/student-platform/platform.sqlite3'
    sid='math-demo-source_demo';cid=102
    with sqlite3.connect(dbpath) as db:
        with sqlite3.connect(OUT/'workspace-before.sqlite3') as backup:db.backup(backup)
        db.execute('PRAGMA foreign_keys=ON')
        if not db.execute('SELECT 1 FROM student_profiles WHERE id=?',(sid,)).fetchone():
            assert not db.execute('SELECT 1 FROM school_org_classes WHERE id=?',(cid,)).fetchone()
            db.execute("INSERT INTO school_org_classes(id,school_id,grade_id,name,subject) VALUES(?,1,1,'数学展示班','数学')",(cid,))
            db.execute("INSERT INTO student_profiles(id,school_id,name,class_id) VALUES(?,1,'演示源学生',?)",(sid,cid))
            db.execute('INSERT INTO student_memberships(student_id,class_id) VALUES(?,?)',(sid,cid))
            db.execute("INSERT INTO workspace_accounts(username,name,role,student_id,school_id,password_hash) VALUES(?,'演示源学生','student',?,1,?)",(access['username'],sid,make_password_hash(access['password'])))
            db.execute('INSERT INTO teacher_class_roles(teacher_id,class_id) VALUES(1,?)',(cid,))
            db.execute("INSERT INTO workspace_audit(actor_id,action,resource_id,details) VALUES(1,'local_math_demo_profile',?,?)",(sid,json.dumps({'portal_student_id':10002,'source':'single_student_math_import','photos_imported':0})))
    mapping_path=ROOT/'data/student-reference/student-id-map.json'
    mapping=json.loads(mapping_path.read_text(encoding='utf8'))
    assert sid not in mapping or mapping[sid]==10002
    mapping[sid]=10002
    tmp=mapping_path.with_suffix('.tmp');tmp.write_text(json.dumps(mapping,ensure_ascii=False,indent=2),encoding='utf8');tmp.replace(mapping_path)
    (OUT/'本机演示账号.txt').write_text(f"数学历史展示学生：演示源学生\n学生入口：{access['url']}\n账号：{access['username']}\n密码：{access['password']}\n本地机构：新苗北京；班级：数学展示班。源档案与来源时间保存在迁移清单。\n教师入口：http://127.0.0.1:8097/teacher/\n教师使用原 teacher_demo 账号，切换数学展示班后查看。\n仅本机使用，不要上传本文件。\n",encoding='utf-8-sig')
    print('Linked the imported student to both photo portals; original photos and reports unchanged.')

if __name__=='__main__':main()
