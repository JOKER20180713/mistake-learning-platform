"""Prepare local MathJax assets from an explicit or existing installation."""
import argparse,shutil
from pathlib import Path
root=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser();p.add_argument('--source',type=Path)
a=p.parse_args()
candidates=[a.source,root/'node_modules/mathjax-full/es5',root/'.work/ci-assets/node_modules/mathjax-full/es5',Path('J:/BaiduNetdiskDownload/新建文件夹/AI新苗学生档案/node_modules/mathjax-full/es5')]
source=next((x for x in candidates if x and (x/'tex-chtml.js').is_file()),None)
if source is None:raise SystemExit('Install mathjax-full@3.2.2, then pass --source <package>/es5')
shutil.copytree(source,root/'web/mathjax',dirs_exist_ok=True)
print('Local MathJax assets ready.')
