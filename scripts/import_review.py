"""Read-only source extraction. Outputs only in this project; never copies credentials."""
from pathlib import Path
import ast, hashlib, json, shutil, re

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path('J:/BaiduNetdiskDownload/新建文件夹')
manifest = []

def copy(src, dest):
    out = ROOT / dest
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SOURCE / src, out)
    manifest.append({'source':src,'target':dest,'mode':'byte-copy','sha256':hashlib.sha256(out.read_bytes()).hexdigest()})

for src, dest in [
 ('题库管理端V1/src/styles.css','frontend/legacy/review.css'),
 ('题库管理端V1/src/components/Icons.jsx','frontend/legacy/Icons.jsx'),
 ('题库管理端V1/src/features/review/reference/QuestionPreview.jsx','frontend/legacy/reference/QuestionPreview.jsx'),
 ('题库管理端V1/src/features/review/reference/latexPairs.js','frontend/legacy/reference/latexPairs.js'),
 ('题库管理端V1/src/features/review/reference/mathjax.js','frontend/legacy/reference/mathjax.js'),
 ('question-block-shared/image-policy.js','frontend/shared/image-policy.js'),
 ('question-block-shared/question-preview-renderer.js','frontend/shared/question-preview-renderer.js'),
 ('question-block-shared/practice-book-pdf.mjs','frontend/shared/practice-book-pdf.mjs'),
]: copy(src,dest)

src='题库管理端V1/src/features/review/ReviewWorkspace.jsx'
content=(SOURCE/src).read_text(encoding='utf-8-sig')
names=['questionValue','optionValue','sourceDetails','SourcePreview','structuredMarkup','editableLineBreaks','renderedLineBreaks','editableQuestionContent','QuestionContentEditor']
parts=[]
for name in names:
    begin=content.index('function '+name+'(')
    # All chosen components/functions have a closing brace at column zero.
    end=content.index('\n}',begin)+2
    piece=content[begin:end]
    parts.append(piece)
    manifest.append({'source':src,'target':'frontend/legacy/ReviewParts.jsx','function':name,'sha256':hashlib.sha256(piece.encode()).hexdigest()})
(ROOT/'frontend/legacy/ReviewParts.jsx').write_text('import React, {useState,useEffect} from "react";\nimport Icon from "./Icons";\nimport QuestionPreview from "./reference/QuestionPreview";\n\n'+'\n\n'.join(parts)+'\nexport {SourcePreview,QuestionContentEditor,editableQuestionContent};\n',encoding='utf-8',newline='\n')

def extract(src,dest,names,header):
    content=(SOURCE/src).read_text(encoding='utf-8-sig'); lines=content.splitlines(keepends=True)
    nodes={n.name:n for n in ast.parse(content).body if isinstance(n,ast.FunctionDef)}
    pieces=[]
    for name in names:
        n=nodes[name];piece=''.join(lines[n.lineno-1:n.end_lineno]).rstrip('\r\n')
        pieces.append(piece)
        manifest.append({'source':src,'target':dest,'function':name,'sha256':hashlib.sha256(piece.encode()).hexdigest()})
    (ROOT/dest).write_text(header+'\n\n'+'\n\n'.join(pieces)+'\n',encoding='utf-8',newline='\n')

extract('school-platform/app/services/ocr/qwen_latex_from_image.py','server/legacy/vision.py',
 ['image_bytes_to_data_url','_robust_json_extract'], 'import io,base64,json\nfrom PIL import Image,ImageOps\nfrom typing import Dict,Any\nMAX_SIDE=1800\nBINARIZE_211=False')
extract('school-platform/app/algorithms/recommendation.py','server/legacy/selection.py',
 ['_question_id','_question_tags','_take_unique','_module_candidate_similarity'], 'from typing import Mapping,Any,List,Dict,Iterable')
(ROOT/'server/legacy/review-reuse-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
print('Reused files/functions:',len(manifest))
