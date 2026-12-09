"""Create explicitly synthetic local fixtures, without a model stub or real student data."""
import argparse
import hashlib
import json
from pathlib import Path
from PIL import Image, ImageDraw
from scripts.create_student_draft import create_draft
from server.student_workspace import create_app


def seed(directory):
    directory = Path(directory).resolve()
    if (directory / 'workspace-setup.json').exists():
        return directory
    directory.mkdir(parents=True, exist_ok=True)
    page = Image.new('RGB', (1000, 600), 'white')
    draw = ImageDraw.Draw(page)
    draw.text((70, 70), 'SYNTHETIC CLASSROOM EXERCISE', fill='#185b45', font_size=36)
    draw.text((70, 175), '1. Calculate 1 + 1.', fill='black', font_size=40)
    draw.text((70, 275), 'Student answer: 3', fill='#234779', font_size=40)
    draw.text((70, 450), 'Demo fixture only. Not a real student submission.', fill='#555555', font_size=24)
    source = directory / 'exercise.png'
    page.save(source)
    draft = create_draft(dict(import_key='classroom-demo', name='演示学生（合成）', title='加法练习（合成材料）',subject_label='数学', material_kind='exercise', pages=[dict(path=str(source),printed_page='1',observation='合成练习，用于人工核验')]),directory)
    setup = dict(organization_name='本地演示机构',grade_name='演示年级',class_name='数学演示班',subject='数学',student_id=draft['student_id'],teacher_username='teacher_demo',student_username='student_demo')
    (directory/'workspace-setup.json').write_text(json.dumps(setup,ensure_ascii=False),encoding='utf-8')
    leaf = dict(id='sec:1',title='整数加法',children=[])
    tree = dict(id='book:8201',title='合成数学教材',children=[dict(id='ch:1',title='基础运算',children=[leaf])])
    graph = dict(subject_id=82,subject_name='数学',granularity='display_leaf',trees=[tree],evaluation_nodes=[dict(node_id='sec:1',title='整数加法',path=[dict(id='book:8201',title='合成数学教材'),dict(id='ch:1',title='基础运算'),dict(id='sec:1',title='整数加法')])])
    graph['graph_version'] = hashlib.sha256(json.dumps(graph,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    (directory/'catalog').mkdir(exist_ok=True)
    (directory/'catalog/math-visible-graph.json').write_text(json.dumps(graph,ensure_ascii=False),encoding='utf-8')
    create_app(directory)
    return directory

if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('--data-dir',default='data/demo')
    result = seed(parser.parse_args().data_dir)
    print('Created synthetic local demo. Credentials:',result/'本机测试账号.txt')
