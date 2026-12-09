# app/config.py
import os
from pathlib import Path

class Config:
    # 1) 首选环境变量 SQLITE_PATH
    # 2) 否则默认找项目根目录下的 education.db
    SQLITE_PATH = os.getenv("SQLITE_PATH") or str(
        Path(__file__).resolve().parents[1] / "education.db"
    )
    REVIEW_SQLITE_PATH = os.getenv("QUESTION_BANK_REVIEW_DB_PATH") or os.getenv("REVIEW_DB_PATH") or str(
        Path(__file__).resolve().parents[1] / "data" / "question_bank_review.db"
    )
    ENV = os.getenv("FLASK_ENV", "development")
    DEBUG = os.getenv("FLASK_DEBUG", "1") == "1"
