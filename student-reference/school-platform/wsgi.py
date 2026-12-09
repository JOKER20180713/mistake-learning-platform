# wsgi.py  —— 生产入口
import os, sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))  # 确保可 import 到当前项目

from app import create_app
application = create_app()  # ← Gunicorn 按这个可变名加载