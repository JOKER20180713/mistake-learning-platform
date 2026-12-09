import os
import re
import secrets
import sqlite3
import threading
from datetime import date, datetime
from pathlib import Path

from flask import current_app, g, has_request_context, request

from app.postgres_db import connect_postgres, postgres_enabled


REVIEW_DB_SCHEMA = "review"
_VIRTUAL_DB_SYNC_LOCK = threading.Lock()
_QUESTION_UPLOAD_SCHEMA_SYNC_LOCK = threading.Lock()
_QUESTION_UPLOAD_SCHEMA_READY: set[str] = set()


def _ensure_truncate_journal_mode(conn: sqlite3.Connection, schema: str = "main") -> None:
    """Avoid taking an exclusive SQLite lock when the mode is already correct."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", schema):
        raise ValueError(f"invalid sqlite schema: {schema}")
    current = str(conn.execute(f"PRAGMA {schema}.journal_mode").fetchone()[0] or "").lower()
    if current != "truncate":
        conn.execute(f"PRAGMA {schema}.journal_mode = TRUNCATE;")


def _default_review_sqlite_path(db_path: Path | str | None = None) -> Path:
    configured = os.getenv("QUESTION_BANK_REVIEW_DB_PATH") or os.getenv("REVIEW_DB_PATH")
    if configured:
        return Path(configured).resolve()
    if db_path:
        return Path(db_path).resolve().parent / "data" / "question_bank_review.db"
    return Path(__file__).resolve().parents[1] / "data" / "question_bank_review.db"


def configure_sqlite_connection(
    conn: sqlite3.Connection,
    *,
    review_db_path: Path | str | None = None,
    review_read_only: bool = False,
) -> sqlite3.Connection:
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    # Synced/restricted Windows directories can reject deleting rollback journal
    # files. TRUNCATE avoids that delete step and fixes sqlite disk I/O errors.
    _ensure_truncate_journal_mode(conn)
    if review_db_path:
        review_path = Path(review_db_path).resolve()
        if not review_path.is_file():
            raise FileNotFoundError(f"question bank review database not found: {review_path}")
        attached = {str(row[1]) for row in conn.execute("PRAGMA database_list").fetchall()}
        if REVIEW_DB_SCHEMA not in attached:
            review_target = review_path.as_uri() + "?mode=ro" if review_read_only else str(review_path)
            conn.execute(f"ATTACH DATABASE ? AS {REVIEW_DB_SCHEMA}", (review_target,))
            if not review_read_only:
                _ensure_truncate_journal_mode(conn, REVIEW_DB_SCHEMA)
    return conn


def _connect_db():
    path = current_app.config["SQLITE_PATH"]
    conn = sqlite3.connect(path, detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    return configure_sqlite_connection(conn)


def get_db():
    if "db" not in g:
        g.db = _connect_db()
    return g.db


def get_connection():
    """学情端（xuexiao）蓝图使用的短连接，与 education.db 一致。"""
    path = current_app.config["SQLITE_PATH"]
    conn = sqlite3.connect(path)
    return configure_sqlite_connection(conn)


def close_db(e=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def _as_int(value):
    try:
        text = str(value).strip()
        if not text:
            return None
        return int(text)
    except Exception:
        return None


def get_real_sqlite_path() -> Path:
    return Path(current_app.config["SQLITE_PATH"]).resolve()


def get_demo_student_id() -> int:
    raw = (
        current_app.config.get("DEMO_STUDENT_ID")
        or os.getenv("DEMO_STUDENT_ID")
        or "900000000"
    )
    try:
        return int(raw)
    except Exception:
        return 900_000_000


def get_demo_template_student_id() -> int:
    raw = (
        current_app.config.get("DEMO_TEMPLATE_STUDENT_ID")
        or os.getenv("DEMO_TEMPLATE_STUDENT_ID")
        or "10003"
    )
    try:
        return int(raw)
    except Exception:
        return 10003


def get_virtual_student_id_min() -> int:
    raw = (
        current_app.config.get("VIRTUAL_STUDENT_ID_MIN")
        or os.getenv("VIRTUAL_STUDENT_ID_MIN")
        or "900000000"
    )
    try:
        return int(raw)
    except Exception:
        return 900_000_000


def is_virtual_student_id(student_id) -> bool:
    sid = _as_int(student_id)
    return sid is not None and sid == get_demo_student_id()


def _extract_request_student_id():
    if not has_request_context():
        return None
    for source in (request.args, request.form):
        for key in ("student_id", "studentId", "user_id", "userId"):
            value = source.get(key)
            if value not in (None, ""):
                return value
    data = request.get_json(silent=True) if request.is_json else None
    if isinstance(data, dict):
        for key in ("student_id", "studentId", "user_id", "userId"):
            value = data.get(key)
            if value not in (None, ""):
                return value
    return None


def get_virtual_sqlite_path() -> Path:
    cfg = (
        current_app.config.get("VIRTUAL_SQLITE_PATH")
        or current_app.config.get("VIRTUAL_DB_PATH")
        or os.getenv("VIRTUAL_SQLITE_PATH")
        or os.getenv("VIRTUAL_DB_PATH")
    )
    target = Path(cfg).resolve() if cfg else get_real_sqlite_path().with_name("education_virtual.db")
    formal = get_real_sqlite_path()
    if target == formal:
        raise ValueError("virtual database path must not equal formal database path")
    if target.name.casefold() != "education_virtual.db":
        raise ValueError(f"virtual database must be named education_virtual.db: {target}")
    return target


def _virtual_template_path() -> Path:
    cfg = current_app.config.get("VIRTUAL_DB_TEMPLATE_PATH") or os.getenv("VIRTUAL_DB_TEMPLATE_PATH")
    if cfg:
        return Path(cfg).resolve()
    return get_real_sqlite_path().parent / "data" / "education_virtual_template.db"


def _virtual_reset_stamp_path() -> Path:
    cfg = current_app.config.get("VIRTUAL_DB_RESET_STAMP_PATH") or os.getenv("VIRTUAL_DB_RESET_STAMP_PATH")
    if cfg:
        return Path(cfg).resolve()
    db_path = get_virtual_sqlite_path()
    return db_path.with_suffix(db_path.suffix + ".reset-date")


def _virtual_reset_daily_enabled() -> bool:
    raw = current_app.config.get("VIRTUAL_DB_RESET_DAILY", os.getenv("VIRTUAL_DB_RESET_DAILY", "1"))
    return str(raw).strip().lower() not in {"0", "false", "no", "off"}


def _copy_sqlite_db(source: Path, target: Path) -> None:
    tmp = target.with_suffix(target.suffix + ".tmp")
    if tmp.exists():
        tmp.unlink()
    src = sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
    dst = sqlite3.connect(str(tmp))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    tmp.replace(target)


def ensure_virtual_db_initialized(force: bool = False) -> Path:
    target = get_virtual_sqlite_path()
    stamp = _virtual_reset_stamp_path()
    today = date.today().isoformat()

    if not force and target.exists():
        if not _virtual_reset_daily_enabled():
            return target
        try:
            if stamp.exists() and stamp.read_text(encoding="utf-8").strip() == today:
                return target
        except Exception:
            pass

    source = get_real_sqlite_path()
    if not source.exists():
        raise FileNotFoundError(f"formal DB source not found: {source}")

    with _VIRTUAL_DB_SYNC_LOCK:
        if not force and target.exists() and stamp.exists():
            try:
                if stamp.read_text(encoding="utf-8").strip() == today:
                    return target
            except Exception:
                pass
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_file():
            # A daily demo reset is intentionally destructive. Keep the
            # previous snapshot so an unexpected routing regression can be
            # recovered without touching the formal database.
            backup_dir = target.parent / "backups"
            backup_dir.mkdir(parents=True, exist_ok=True)
            backup_name = (
                f"education_virtual.before-daily-reset-"
                f"{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}.db"
            )
            _copy_sqlite_db(target, backup_dir / backup_name)
        from app.virtual_student_store import build_virtual_student_database

        build_virtual_student_database(source, target, student_id=get_demo_template_student_id())
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.write_text(today, encoding="utf-8")
    return target


def request_uses_virtual_db() -> bool:
    # Database scope is explicit and the two identities are distinct:
    # 10003 is the formal template; 900000000 is the resettable copy.
    # Legacy/real requests always default to the formal database.
    if not has_request_context():
        return False
    scope = str(request.headers.get("X-Student-Data-Scope") or "").strip().lower()
    if scope != "virtual":
        return False
    student_id = _extract_request_student_id()
    return is_virtual_student_id(student_id)


def _is_teacher_created_student_in_real_db(student_id) -> bool:
    sid = _as_int(student_id)
    if sid is None:
        return False
    if postgres_enabled():
        conn = connect_postgres()
        try:
            row = conn.execute(
                "SELECT source_type, created_by_teacher_id FROM student_profiles WHERE id=?",
                (sid,),
            ).fetchone()
            return bool(row and (str(row["source_type"] or "").strip() == "teacher_created" or row["created_by_teacher_id"] is not None))
        finally:
            conn.close()
    db_path = get_real_sqlite_path()
    if not db_path.exists():
        return False
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            """
            SELECT source_type, created_by_teacher_id
            FROM student_profiles
            WHERE id=?
            """,
            (sid,),
        ).fetchone()
        if not row:
            return False
        return bool(
            str(row["source_type"] or "").strip() == "teacher_created"
            or row["created_by_teacher_id"] is not None
        )
    except sqlite3.Error:
        return False
    finally:
        conn.close()


def get_request_sqlite_path() -> Path:
    if request_uses_virtual_db():
        return ensure_virtual_db_initialized()
    return get_real_sqlite_path()


def _connect_db(path: Path | str | None = None, *, row_factory: bool = True, detect_types=sqlite3.PARSE_DECLTYPES):
    db_path = Path(path).resolve() if path else get_request_sqlite_path()
    virtual_path = get_virtual_sqlite_path()
    is_virtual = db_path == virtual_path
    conn = sqlite3.connect(str(db_path), detect_types=detect_types, uri=True)
    if row_factory:
        conn.row_factory = sqlite3.Row
    review_path = current_app.config.get("REVIEW_SQLITE_PATH") or _default_review_sqlite_path(db_path)
    conn = configure_sqlite_connection(
        conn,
        review_db_path=review_path,
        review_read_only=is_virtual,
    )
    if is_virtual:
        formal_path = get_real_sqlite_path()
        if formal_path == virtual_path or not formal_path.is_file():
            conn.close()
            raise FileNotFoundError(f"formal question database not found: {formal_path}")
        attached = {str(row[1]) for row in conn.execute("PRAGMA database_list").fetchall()}
        if "formal" not in attached:
            conn.execute("ATTACH DATABASE ? AS formal", (formal_path.as_uri() + "?mode=ro",))
        # Student-owned tables stay local. Their old foreign keys reference
        # catalog tables that now live in the attached formal database, and
        # SQLite foreign keys cannot cross attached-database boundaries.
        conn.execute("PRAGMA foreign_keys=OFF")
    return conn


def get_db():
    if postgres_enabled():
        db_path = "postgresql:virtual" if request_uses_virtual_db() else "postgresql:public"
    else:
        db_path = str(get_request_sqlite_path())
    conns = getattr(g, "_db_connections", None)
    if conns is None:
        conns = {}
        g._db_connections = conns
    if db_path not in conns:
        conns[db_path] = connect_postgres(virtual=request_uses_virtual_db(), close_on_exit=False) if postgres_enabled() else _connect_db(db_path, row_factory=True)
    return conns[db_path]


def get_request_db_connection(row_factory: bool = True) -> sqlite3.Connection:
    if postgres_enabled():
        return connect_postgres(virtual=request_uses_virtual_db(), close_on_exit=True)
    return _connect_db(get_request_sqlite_path(), row_factory=row_factory)


def connect_virtual_db(row_factory: bool = True) -> sqlite3.Connection:
    if postgres_enabled():
        return connect_postgres(virtual=True, close_on_exit=True)
    return _connect_db(ensure_virtual_db_initialized(), row_factory=row_factory)


def get_connection():
    """Short-lived database connection routed by current student context."""
    if postgres_enabled():
        return connect_postgres(virtual=request_uses_virtual_db(), close_on_exit=True)
    return _connect_db(get_request_sqlite_path(), row_factory=False, detect_types=0)


def close_db(e=None):
    conns = getattr(g, "_db_connections", None)
    if conns:
        for db in list(conns.values()):
            try:
                db.close()
            except Exception:
                pass
        g.pop("_db_connections", None)
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db_hooks(app):
    @app.teardown_appcontext
    def teardown_db(exception):
        close_db()


def _database_schemas(conn: sqlite3.Connection) -> list[str]:
    if getattr(conn, "backend", None) == "postgresql":
        return conn.schema_names()
    return [str(row[1]) for row in conn.execute("PRAGMA database_list").fetchall()]


def _table_schema(conn: sqlite3.Connection, table_name: str) -> str | None:
    for schema in _database_schemas(conn):
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", schema):
            continue
        row = conn.execute(
            f"SELECT 1 FROM {schema}.sqlite_master WHERE type='table' AND name=? LIMIT 1",
            (table_name,),
        ).fetchone()
        if row:
            return schema
    return None


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    return _table_schema(conn, table_name) is not None


def _review_schema(conn: sqlite3.Connection) -> str:
    return REVIEW_DB_SCHEMA if REVIEW_DB_SCHEMA in _database_schemas(conn) else "main"


def _execute_review_ddl(conn: sqlite3.Connection, sql: str):
    """Execute CREATE DDL in the review DB, falling back to main in isolated tests."""
    schema = _review_schema(conn)
    qualified = re.sub(
        r"(?i)(CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+)([A-Za-z_][A-Za-z0-9_]*)",
        rf"\1{schema}.\2",
        sql,
        count=1,
    )
    qualified = re.sub(
        r"(?i)(CREATE\s+(?:UNIQUE\s+)?INDEX\s+IF\s+NOT\s+EXISTS\s+)([A-Za-z_][A-Za-z0-9_]*)",
        rf"\1{schema}.\2",
        qualified,
        count=1,
    )
    return conn.execute(qualified)



BIND_KEY_PREFIX = "XM"
BIND_KEY_GROUPS = 4
BIND_KEY_GROUP_LEN = 4
BIND_KEY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # 去掉 0/O、1/I，便于人工录入
BIND_KEY_FORMAT = "XM-XXXX-XXXX-XXXX-XXXX"
BIND_KEY_GENERATION_NOTE = (
    "学生绑定密钥由后端使用 Python secrets 模块随机生成；字符集为 "
    "ABCDEFGHJKLMNPQRSTUVWXYZ23456789；格式为 XM-XXXX-XXXX-XXXX-XXXX；"
    "写入 student_bind_keys 前先查重，bind_key 字段有 UNIQUE 约束兜底；"
    "密钥不使用 student_id、手机号或姓名，不能从密钥反推学生身份。"
)


def generate_student_bind_key() -> str:
    """生成学生绑定密钥。

    格式：XM-XXXX-XXXX-XXXX-XXXX
    字符集：ABCDEFGHJKLMNPQRSTUVWXYZ23456789
    说明：不用 student_id，避免把学生真实编号直接暴露给网页登录账号。
    """
    groups = []
    for _ in range(BIND_KEY_GROUPS):
        groups.append("".join(secrets.choice(BIND_KEY_ALPHABET) for _ in range(BIND_KEY_GROUP_LEN)))
    return f"{BIND_KEY_PREFIX}-" + "-".join(groups)


def _column_exists(conn: sqlite3.Connection, table_name: str, column_name: str, *, schema: str | None = None) -> bool:
    try:
        target_schema = schema or _table_schema(conn, table_name) or "main"
        rows = conn.execute(f"PRAGMA {target_schema}.table_info({table_name})").fetchall()
        return any(str(row[1]) == column_name for row in rows)
    except Exception:
        return False


def _ensure_column(
    conn: sqlite3.Connection,
    table_name: str,
    column_name: str,
    ddl: str,
    *,
    schema: str | None = None,
) -> None:
    target_schema = schema or _table_schema(conn, table_name)
    if not target_schema:
        return
    if not _column_exists(conn, table_name, column_name, schema=target_schema):
        conn.execute(f"ALTER TABLE {target_schema}.{table_name} ADD COLUMN {column_name} {ddl}")


def _format_question_qid(value: object) -> str:
    try:
        number = int(str(value).strip())
    except Exception:
        number = 0
    if number < 0:
        number = abs(number)
    return f"{number:010d}"


TMP_QID_PREFIX = "tmp"
TMP_QID_WIDTH = 8
TMP_QID_MAX_VALUE = 10**TMP_QID_WIDTH - 1


def _format_tmp_qid(value: object) -> str:
    try:
        number = int(str(value).strip())
    except Exception:
        number = 0
    if number < 0 or number > TMP_QID_MAX_VALUE:
        raise ValueError("tmp qid sequence exhausted")
    return f"{TMP_QID_PREFIX}{number:0{TMP_QID_WIDTH}d}"


def _is_tmp_qid(value: object) -> bool:
    text = str(value or "").strip()
    return (
        len(text) == len(TMP_QID_PREFIX) + TMP_QID_WIDTH
        and text[: len(TMP_QID_PREFIX)].lower() == TMP_QID_PREFIX
        and text[len(TMP_QID_PREFIX):].isdigit()
    )


def _normalize_tmp_qid(value: object) -> str | None:
    text = str(value or "").strip()
    if not _is_tmp_qid(text):
        return None
    return f"{TMP_QID_PREFIX}{text[len(TMP_QID_PREFIX):]}"


def _ensure_tmp_qid_tables(conn: sqlite3.Connection) -> None:
    _execute_review_ddl(conn,
        """
        CREATE TABLE IF NOT EXISTS question_bank_tmp_qid_sequences (
            name TEXT PRIMARY KEY,
            next_value INTEGER NOT NULL
        )
        """
    )
    _execute_review_ddl(conn,
        """
        CREATE TABLE IF NOT EXISTS question_bank_tmp_qid_recycle_bin (
            tmp_qid TEXT PRIMARY KEY,
            recycled_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )


def _initialize_question_upload_staging_tables(conn: sqlite3.Connection) -> None:
    """Create upload staging tables for temporary question parsing/review."""
    _ensure_tmp_qid_tables(conn)
    _execute_review_ddl(conn,
        """
        CREATE TABLE IF NOT EXISTS question_bank_upload_batches (
            upload_id TEXT PRIMARY KEY,
            owner_type TEXT NOT NULL,
            owner_id TEXT,
            bank_scope TEXT,
            source_filename TEXT,
            source_mime TEXT,
            source_path TEXT,
            status TEXT NOT NULL DEFAULT 'processing',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    _execute_review_ddl(conn,
        """
        CREATE TABLE IF NOT EXISTS question_bank_upload_staging_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            upload_id TEXT NOT NULL,
            tmp_qid TEXT NOT NULL UNIQUE,
            item_order INTEGER,
            content_hash TEXT,
            normalized_text TEXT,
            payload_json TEXT,
            status TEXT NOT NULL DEFAULT 'parsed',
            matched_qid TEXT,
            formal_qid TEXT,
            review_note TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(upload_id) REFERENCES question_bank_upload_batches(upload_id)
        )
        """
    )
    for column_name, ddl in (
        ("source_qid", "TEXT"),
        ("review_action", "TEXT"),
        ("reviewed_by_id", "INTEGER"),
        ("reviewed_by_name", "TEXT"),
        ("reviewed_at", "TEXT"),
        ("similarity_query_hash", "TEXT"),
        ("similarity_candidates_json", "TEXT"),
        ("similarity_checked_at", "TEXT"),
        ("similarity_decision", "TEXT"),
    ):
        _ensure_column(conn, "question_bank_upload_staging_items", column_name, ddl, schema=_review_schema(conn))
    for column_name, ddl in (
        ("reviewed_by_id", "INTEGER"),
        ("reviewed_by_name", "TEXT"),
        ("reviewed_at", "TEXT"),
        ("content_type", "TEXT"),
        ("source_category", "TEXT"),
        ("paper_kind", "TEXT"),
        ("paper_id", "TEXT"),
        ("paper_title", "TEXT"),
        ("subject_id", "INTEGER"),
        ("subject_name", "TEXT"),
        ("source_url", "TEXT"),
        ("expected_item_count", "INTEGER"),
        ("cache_path", "TEXT"),
        ("formal_path", "TEXT"),
        ("cache_deleted_at", "TEXT"),
        ("cache_cleanup_error", "TEXT"),
        ("processing_status", "TEXT"),
        ("processing_output_path", "TEXT"),
        ("processing_job_id", "TEXT"),
    ):
        _ensure_column(conn, "question_bank_upload_batches", column_name, ddl, schema=_review_schema(conn))
    _execute_review_ddl(conn,
        """
        CREATE TABLE IF NOT EXISTS question_bank_processing_jobs (
            job_id TEXT PRIMARY KEY,
            upload_id TEXT NOT NULL,
            processor TEXT NOT NULL DEFAULT 'codex_cli',
            status TEXT NOT NULL DEFAULT 'queued',
            workspace_path TEXT NOT NULL,
            input_path TEXT NOT NULL,
            output_path TEXT NOT NULL,
            prompt_path TEXT,
            log_path TEXT,
            result_path TEXT,
            requested_by_id INTEGER,
            requested_by_name TEXT,
            requested_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            started_at TEXT,
            finished_at TEXT,
            pid INTEGER,
            exit_code INTEGER,
            error TEXT,
            output_manifest_json TEXT,
            selected_files_json TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(upload_id) REFERENCES question_bank_upload_batches(upload_id)
        )
        """
    )
    _execute_review_ddl(conn,
        "CREATE INDEX IF NOT EXISTS idx_qb_processing_jobs_upload ON question_bank_processing_jobs(upload_id, created_at DESC)"
    )
    _ensure_column(conn, "question_bank_processing_jobs", "selected_files_json", "TEXT", schema=_review_schema(conn))
    _execute_review_ddl(conn,
        """
        CREATE TABLE IF NOT EXISTS question_bank_question_sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            qid TEXT NOT NULL,
            upload_id TEXT NOT NULL,
            tmp_qid TEXT NOT NULL,
            source_filename TEXT,
            source_mime TEXT,
            source_path TEXT,
            source_page INTEGER,
            source_block_id TEXT,
            owner_type TEXT,
            owner_id TEXT,
            bank_scope TEXT,
            created_by_id INTEGER,
            created_by_name TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(upload_id, tmp_qid),
            FOREIGN KEY(upload_id) REFERENCES question_bank_upload_batches(upload_id)
        )
        """
    )
    _ensure_column(conn, "question_bank_question_sources", "source_qid", "TEXT", schema=_review_schema(conn))
    _execute_review_ddl(conn,
        """
        CREATE TABLE IF NOT EXISTS question_bank_source_qid_mappings (
            source_qid TEXT PRIMARY KEY,
            qid TEXT NOT NULL,
            first_upload_id TEXT,
            first_tmp_qid TEXT,
            created_by_id INTEGER,
            created_by_name TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    _execute_review_ddl(conn,
        """
        CREATE TABLE IF NOT EXISTS question_bank_hash_review_cases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_qid TEXT NOT NULL UNIQUE,
            candidate_qid TEXT NOT NULL,
            content_hash TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            case_origin TEXT NOT NULL DEFAULT 'fast_import',
            first_upload_id TEXT,
            first_tmp_qid TEXT,
            result_qid TEXT,
            review_note TEXT,
            reviewed_by_id INTEGER,
            reviewed_by_name TEXT,
            reviewed_at TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    _execute_review_ddl(conn,
        """
        CREATE TABLE IF NOT EXISTS question_bank_formal_revision_flags (
            qid TEXT PRIMARY KEY,
            marked_by_id INTEGER,
            marked_by_name TEXT,
            marked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    _execute_review_ddl(conn,
        "CREATE INDEX IF NOT EXISTS idx_qb_upload_staging_upload "
        "ON question_bank_upload_staging_items(upload_id, item_order)"
    )
    _execute_review_ddl(conn,
        "CREATE INDEX IF NOT EXISTS idx_qb_upload_staging_hash "
        "ON question_bank_upload_staging_items(content_hash)"
    )
    _execute_review_ddl(conn,
        "CREATE INDEX IF NOT EXISTS idx_qb_upload_staging_status "
        "ON question_bank_upload_staging_items(status)"
    )
    _execute_review_ddl(conn,
        "CREATE INDEX IF NOT EXISTS idx_qb_upload_staging_formal_reviewed "
        "ON question_bank_upload_staging_items(formal_qid, reviewed_at DESC, id DESC)"
    )
    _execute_review_ddl(conn,
        "CREATE INDEX IF NOT EXISTS idx_qb_upload_staging_source_qid "
        "ON question_bank_upload_staging_items(source_qid, id)"
    )
    _execute_review_ddl(conn,
        "CREATE INDEX IF NOT EXISTS idx_qb_question_sources_qid "
        "ON question_bank_question_sources(qid)"
    )
    _execute_review_ddl(conn,
        "CREATE INDEX IF NOT EXISTS idx_qb_source_qid_mappings_qid "
        "ON question_bank_source_qid_mappings(qid)"
    )
    _execute_review_ddl(conn,
        "CREATE INDEX IF NOT EXISTS idx_qb_hash_review_status "
        "ON question_bank_hash_review_cases(status, id)"
    )
    _execute_review_ddl(conn,
        "CREATE INDEX IF NOT EXISTS idx_qb_formal_revision_marked_at "
        "ON question_bank_formal_revision_flags(marked_at DESC, qid)"
    )


def _question_upload_schema_key(conn: sqlite3.Connection) -> str:
    schema = _review_schema(conn)
    for row in conn.execute("PRAGMA database_list").fetchall():
        if str(row[1]) != schema:
            continue
        path = str(row[2] or "").strip()
        return str(Path(path).resolve()).casefold() if path and path != ":memory:" else ""
    return ""


def ensure_question_upload_staging_tables(conn: sqlite3.Connection) -> None:
    """Initialize the persistent review schema once per process and database."""
    key = _question_upload_schema_key(conn)
    if key and key in _QUESTION_UPLOAD_SCHEMA_READY:
        return
    with _QUESTION_UPLOAD_SCHEMA_SYNC_LOCK:
        if key and key in _QUESTION_UPLOAD_SCHEMA_READY:
            return
        try:
            _initialize_question_upload_staging_tables(conn)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        if key:
            _QUESTION_UPLOAD_SCHEMA_READY.add(key)


def allocate_tmp_qids(conn: sqlite3.Connection, count: int) -> list[str]:
    """Allocate recyclable tmp+8-digit qids for upload staging items."""
    try:
        n = int(count)
    except Exception as exc:
        raise ValueError("count must be an integer") from exc
    if n < 0:
        raise ValueError("count must be non-negative")
    if n == 0:
        return []

    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")

    _ensure_tmp_qid_tables(conn)
    recycled_rows = conn.execute(
        """
        SELECT tmp_qid
        FROM question_bank_tmp_qid_recycle_bin
        ORDER BY recycled_at, tmp_qid
        LIMIT ?
        """,
        (n,),
    ).fetchall()
    qids = [str(row[0]) for row in recycled_rows]
    if qids:
        conn.executemany(
            "DELETE FROM question_bank_tmp_qid_recycle_bin WHERE tmp_qid=?",
            [(qid,) for qid in qids],
        )

    remaining = n - len(qids)
    if remaining <= 0:
        return qids

    row = conn.execute(
        "SELECT next_value FROM question_bank_tmp_qid_sequences WHERE name=?",
        ("question_upload_tmp",),
    ).fetchone()
    sequence_start = int(row[0] or 0) if row else 0
    # A database rollback can restore staging rows from a newer snapshot while
    # leaving the allocator sequence at an older value. Always reconcile with
    # the actual durable maximum before allocating, under the same IMMEDIATE
    # transaction used by the allocator.
    # SQLite uses GLOB for this shape check; PostgreSQL (the migrated
    # production database) uses its regular-expression operator instead.
    qid_shape_predicate = (
        "tmp_qid ~ '^tmp[0-9]{8}$'"
        if postgres_enabled()
        else "tmp_qid GLOB 'tmp[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]'"
    )
    max_existing = conn.execute(
        f"""
        SELECT MAX(CAST(SUBSTR(tmp_qid, 4) AS INTEGER))
          FROM question_bank_upload_staging_items
         WHERE {qid_shape_predicate}
        """
    ).fetchone()
    durable_start = int(max_existing[0]) + 1 if max_existing and max_existing[0] is not None else 0
    start = max(sequence_start, durable_start)
    end = start + remaining - 1
    if end > TMP_QID_MAX_VALUE:
        raise ValueError("tmp qid sequence exhausted")

    qids.extend(_format_tmp_qid(start + offset) for offset in range(remaining))
    conn.execute(
        """
        INSERT INTO question_bank_tmp_qid_sequences (name, next_value)
        VALUES (?, ?)
        ON CONFLICT(name) DO UPDATE SET next_value=excluded.next_value
        """,
        ("question_upload_tmp", start + remaining),
    )
    return qids


def release_tmp_qids(conn: sqlite3.Connection, tmp_qids: list[str] | tuple[str, ...]) -> int:
    """Recycle tmp qids that are no longer referenced by active staging rows."""
    normalized = []
    for qid in tmp_qids or []:
        value = _normalize_tmp_qid(qid)
        if value and value not in normalized:
            normalized.append(value)
    if not normalized:
        return 0

    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")

    _ensure_tmp_qid_tables(conn)
    if _table_exists(conn, "question_bank_upload_staging_items"):
        active_rows = conn.execute(
            f"""
            SELECT DISTINCT tmp_qid
            FROM question_bank_upload_staging_items
            WHERE tmp_qid IN ({",".join("?" for _ in normalized)})
              AND status NOT IN ('discarded', 'confirmed', 'failed')
            """,
            normalized,
        ).fetchall()
        active = {str(row[0]) for row in active_rows}
        normalized = [qid for qid in normalized if qid not in active]
    if not normalized:
        return 0

    conn.executemany(
        """
        INSERT OR IGNORE INTO question_bank_tmp_qid_recycle_bin (tmp_qid)
        VALUES (?)
        """,
        [(qid,) for qid in normalized],
    )
    return len(normalized)


def _question_qid_style_needs_rebuild(conn: sqlite3.Connection) -> bool:
    for table in (
        "question_bank_questions",
        "question_bank_paper_questions",
        "question_bank_question_knowledge_points",
    ):
        if not _table_exists(conn, table) or not _column_exists(conn, table, "qid"):
            continue
        row = conn.execute(
            f"""
            SELECT 1
            FROM {table}
            WHERE qid IS NOT NULL
              AND TRIM(qid) <> ''
              AND CAST(qid AS INTEGER) >= 1000000000
            LIMIT 1
            """
        ).fetchone()
        if row:
            return True
    return False


def _collect_question_ids(conn: sqlite3.Connection, *, only_missing: bool = False) -> list[int]:
    ids: set[int] = set()
    sources = (
        ("question_bank_paper_questions", "question_id"),
        ("question_bank_question_knowledge_points", "question_id"),
    )
    for table, column in sources:
        if not _table_exists(conn, table):
            continue
        where = f"{column} IS NOT NULL AND TRIM(CAST({column} AS TEXT)) <> ''"
        if only_missing and _column_exists(conn, table, "qid"):
            where += " AND (qid IS NULL OR TRIM(qid) = '')"
        elif only_missing:
            continue
        rows = conn.execute(
            f"""
            SELECT DISTINCT {column}
            FROM {table}
            WHERE {where}
            """
        ).fetchall()
        for row in rows:
            try:
                ids.add(int(row[0]))
            except Exception:
                continue
    return sorted(ids)


def _existing_question_qid_map(conn: sqlite3.Connection) -> dict[int, str]:
    mapping: dict[int, str] = {}
    sources = (
        ("question_bank_paper_questions", "question_id"),
        ("question_bank_question_knowledge_points", "question_id"),
    )
    for table, column in sources:
        if not _table_exists(conn, table) or not _column_exists(conn, table, "qid"):
            continue
        rows = conn.execute(
            f"""
            SELECT {column}, qid
            FROM (
                SELECT DISTINCT {column}, qid
                FROM {table}
                WHERE {column} IS NOT NULL
                  AND qid IS NOT NULL
                  AND TRIM(qid) <> ''
            ) AS distinct_question_qids
            ORDER BY CAST(qid AS INTEGER), {column}
            """
        ).fetchall()
        for question_id, qid in rows:
            try:
                qid_text = str(qid).strip()
                if qid_text and int(question_id) not in mapping:
                    mapping[int(question_id)] = qid_text
            except Exception:
                continue
    return mapping


def _next_question_qid_value(conn: sqlite3.Connection, mapping: dict[int, str]) -> int:
    _ensure_question_qid_sequence_table(conn)
    max_seen = -1
    for qid in mapping.values():
        try:
            max_seen = max(max_seen, int(str(qid).strip()))
        except Exception:
            continue
    row = conn.execute(
        "SELECT next_value FROM question_bank_qid_sequences WHERE name=?",
        ("question",),
    ).fetchone()
    stored = int(row[0]) if row else 0
    return max(stored, max_seen + 1, 0)


def _save_next_question_qid_value(conn: sqlite3.Connection, next_value: int) -> None:
    _ensure_question_qid_sequence_table(conn)
    conn.execute(
        """
        INSERT INTO question_bank_qid_sequences (name, next_value)
        VALUES (?, ?)
        ON CONFLICT(name) DO UPDATE SET next_value=excluded.next_value
        """,
        ("question", int(next_value)),
    )


def _ensure_question_qid_sequence_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS question_bank_qid_sequences (
            name TEXT PRIMARY KEY,
            next_value INTEGER NOT NULL
        )
        """
    )


def ensure_question_qid_recycle_tables(conn: sqlite3.Connection) -> None:
    """Create the durable recycle pool used by the formal qid allocator."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS question_bank_recycled_qids (
            qid TEXT PRIMARY KEY,
            status TEXT NOT NULL DEFAULT 'available',
            recycled_from_question_id INTEGER,
            source_case_id INTEGER,
            reason TEXT,
            recycled_by_id INTEGER,
            recycled_by_name TEXT,
            recycled_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            allocated_at TEXT,
            CHECK(length(qid)=10),
            CHECK(status IN ('available', 'allocated'))
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_qb_recycled_qids_status "
        "ON question_bank_recycled_qids(status, qid)"
    )
    _execute_review_ddl(conn,
        """
        CREATE TABLE IF NOT EXISTS question_bank_hash_review_reopen_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            recycled_qid TEXT NOT NULL,
            target_qid TEXT NOT NULL,
            creator_case_id INTEGER NOT NULL,
            reopened_case_ids_json TEXT NOT NULL,
            source_qids_json TEXT NOT NULL,
            reason TEXT,
            reopened_by_id INTEGER,
            reopened_by_name TEXT,
            reopened_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )


def allocate_question_qids(conn: sqlite3.Connection, count: int) -> list[str]:
    """Allocate consecutive 10-digit qids for newly inserted questions.

    The caller should insert the questions in the same transaction after this
    call. If no transaction is active, this function opens an IMMEDIATE write
    transaction so concurrent uploads wait instead of reading the same counter.
    """
    try:
        n = int(count)
    except Exception as exc:
        raise ValueError("count must be an integer") from exc
    if n < 0:
        raise ValueError("count must be non-negative")
    if n == 0:
        return []

    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")

    _ensure_question_qid_sequence_table(conn)
    ensure_question_qid_recycle_tables(conn)
    recycled_rows = conn.execute(
        """
        SELECT r.qid
        FROM question_bank_recycled_qids r
        WHERE r.status='available'
          AND NOT EXISTS (
              SELECT 1 FROM question_bank_questions q WHERE q.qid=r.qid
          )
        ORDER BY r.qid
        LIMIT ?
        """,
        (n,),
    ).fetchall()
    recycled = [str(row[0]) for row in recycled_rows]
    if recycled:
        conn.executemany(
            """
            UPDATE question_bank_recycled_qids
               SET status='allocated', allocated_at=datetime('now')
             WHERE qid=? AND status='available'
            """,
            [(qid,) for qid in recycled],
        )
    remaining = n - len(recycled)
    if remaining == 0:
        return recycled

    row = conn.execute(
        "SELECT next_value FROM question_bank_qid_sequences WHERE name=?",
        ("question",),
    ).fetchone()
    if row:
        start = int(row[0] or 0)
    else:
        start = _next_question_qid_value(conn, _existing_question_qid_map(conn))

    qids = [_format_question_qid(start + offset) for offset in range(remaining)]
    _save_next_question_qid_value(conn, start + remaining)
    return [*recycled, *qids]


def ensure_question_bank_question_core_schema(conn: sqlite3.Connection) -> None:
    """Keep the formal question table thin and anchor every qid to one source record."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS question_bank_questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            qid TEXT NOT NULL UNIQUE,
            content_hash TEXT,
            vector_uri TEXT,
            vector_ref TEXT,
            payload_uri TEXT,
            canonical_paper_id TEXT,
            canonical_source_qid TEXT,
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    cols = {row[1] for row in conn.execute("PRAGMA table_info(question_bank_questions)").fetchall()}
    base_wanted = {"id", "qid", "content_hash", "vector_uri", "vector_ref", "payload_uri", "status", "created_at", "updated_at"}
    canonical_columns = {
        "canonical_paper_id": "TEXT",
        "canonical_source_qid": "TEXT",
    }
    if base_wanted.issubset(cols):
        for column, column_type in canonical_columns.items():
            if column not in cols:
                conn.execute(
                    f"ALTER TABLE question_bank_questions ADD COLUMN {column} {column_type}"
                )
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_question_bank_questions_qid "
            "ON question_bank_questions(qid)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_question_bank_questions_hash "
            "ON question_bank_questions(content_hash)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_question_bank_questions_status "
            "ON question_bank_questions(status)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_question_bank_questions_canonical_paper "
            "ON question_bank_questions(canonical_paper_id)"
        )
        return

    rows = conn.execute(
        """
        SELECT id,
               COALESCE(NULLIF(TRIM(qid), ''), printf('%010d', id)) AS qid,
               NULL AS content_hash,
               NULL AS vector_uri,
               NULL AS vector_ref,
               NULL AS payload_uri,
               NULL AS canonical_paper_id,
               NULL AS canonical_source_qid,
               'active' AS status,
               COALESCE(created_at, CURRENT_TIMESTAMP) AS created_at,
               COALESCE(updated_at, CURRENT_TIMESTAMP) AS updated_at
        FROM question_bank_questions
        """
    ).fetchall()
    conn.execute("ALTER TABLE question_bank_questions RENAME TO question_bank_questions_legacy")
    conn.execute(
        """
        CREATE TABLE question_bank_questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            qid TEXT NOT NULL UNIQUE,
            content_hash TEXT,
            vector_uri TEXT,
            vector_ref TEXT,
            payload_uri TEXT,
            canonical_paper_id TEXT,
            canonical_source_qid TEXT,
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.executemany(
        """
        INSERT OR IGNORE INTO question_bank_questions (
            id, qid, content_hash, vector_uri, vector_ref, payload_uri,
            canonical_paper_id, canonical_source_qid,
            status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [tuple(row) for row in rows],
    )
    conn.execute("DROP TABLE question_bank_questions_legacy")
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_question_bank_questions_qid "
        "ON question_bank_questions(qid)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_question_bank_questions_hash "
        "ON question_bank_questions(content_hash)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_question_bank_questions_status "
        "ON question_bank_questions(status)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_question_bank_questions_canonical_paper "
        "ON question_bank_questions(canonical_paper_id)"
    )


def repair_question_bank_legacy_foreign_keys(conn: sqlite3.Connection) -> list[str]:
    """Retarget foreign keys left behind by the formal-question table rebuild.

    SQLite rewrites dependent foreign-key clauses when a referenced table is
    renamed.  The historical thin-table migration renamed
    ``question_bank_questions`` to ``question_bank_questions_legacy`` and then
    dropped it, which left several dependent tables pointing at a table that
    no longer exists.  Rebuild only affected dependent tables, preserving
    their rows, indexes, and triggers.
    """
    if getattr(conn, 'backend', None) == 'postgresql':
        # This repair reads SQLite DDL/PRAGMAs; restored PostgreSQL constraints
        # already belong to the current tables and must not be rebuilt this way.
        return []
    if conn.in_transaction:
        raise sqlite3.OperationalError(
            "legacy foreign-key repair requires a connection outside a transaction"
        )

    affected: list[str] = []
    table_rows = conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='table' AND sql IS NOT NULL ORDER BY name"
    ).fetchall()
    for table_name, create_sql in table_rows:
        foreign_keys = conn.execute(
            f'PRAGMA foreign_key_list("{str(table_name).replace(chr(34), chr(34) * 2)}")'
        ).fetchall()
        if any(str(row[2]) == "question_bank_questions_legacy" for row in foreign_keys):
            affected.append(str(table_name))
    if not affected:
        return []

    foreign_keys_enabled = int(conn.execute("PRAGMA foreign_keys").fetchone()[0])
    legacy_alter_table_enabled = int(conn.execute("PRAGMA legacy_alter_table").fetchone()[0])
    conn.execute("PRAGMA foreign_keys=OFF")
    # Dependent views are temporarily invalid between DROP and RENAME. Legacy
    # ALTER mode permits that short-lived state without rewriting those views.
    conn.execute("PRAGMA legacy_alter_table=ON")
    try:
        conn.execute("BEGIN IMMEDIATE")
        for table_name in affected:
            row = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
                (table_name,),
            ).fetchone()
            if not row or not row[0]:
                continue
            original_sql = str(row[0])
            temp_name = f"__qb_fk_repair_{table_name}"
            quoted_table = '"' + table_name.replace('"', '""') + '"'
            quoted_temp = '"' + temp_name.replace('"', '""') + '"'

            rebuilt_sql = re.sub(
                r"(?i)(REFERENCES\s+)(?:[\"`\[]?)question_bank_questions_legacy(?:[\"`\]]?)",
                r'\1"question_bank_questions"',
                original_sql,
            )
            rebuilt_sql = re.sub(
                r"(?is)^(\s*CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?)"
                r"(?:\"[^\"]+\"|`[^`]+`|\[[^\]]+\]|[^\s(]+)",
                lambda match: f"{match.group(1)}{quoted_temp}",
                rebuilt_sql,
                count=1,
            )
            schema_objects = conn.execute(
                """
                SELECT type, name, sql
                  FROM sqlite_master
                 WHERE tbl_name=? AND type IN ('index', 'trigger') AND sql IS NOT NULL
                 ORDER BY type, name
                """,
                (table_name,),
            ).fetchall()
            columns = [str(column[1]) for column in conn.execute(f"PRAGMA table_info({quoted_table})")]
            quoted_columns = ", ".join('"' + column.replace('"', '""') + '"' for column in columns)

            conn.execute(f"DROP TABLE IF EXISTS {quoted_temp}")
            conn.execute(rebuilt_sql)
            if columns:
                conn.execute(
                    f"INSERT INTO {quoted_temp} ({quoted_columns}) "
                    f"SELECT {quoted_columns} FROM {quoted_table}"
                )
            conn.execute(f"DROP TABLE {quoted_table}")
            conn.execute(f"ALTER TABLE {quoted_temp} RENAME TO {quoted_table}")
            for _object_type, _object_name, object_sql in schema_objects:
                conn.execute(str(object_sql))
        violations: list[tuple] = []
        for table_name in affected:
            quoted_table = '"' + table_name.replace('"', '""') + '"'
            violations.extend(conn.execute(f"PRAGMA foreign_key_check({quoted_table})").fetchall())
        if violations:
            raise sqlite3.IntegrityError(
                f"foreign-key violations after legacy repair: {violations[:5]}"
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.execute(f"PRAGMA foreign_keys={1 if foreign_keys_enabled else 0}")
        conn.execute(f"PRAGMA legacy_alter_table={1 if legacy_alter_table_enabled else 0}")

    return affected


QUESTION_QID_MIGRATION_KEY = "question_qids_initialized_v1"


def _ensure_question_bank_schema_migrations(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS question_bank_schema_migrations (
            migration_key TEXT PRIMARY KEY,
            status TEXT NOT NULL DEFAULT 'completed',
            detail TEXT,
            completed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )


def _question_bank_migration_completed(conn: sqlite3.Connection, migration_key: str) -> bool:
    _ensure_question_bank_schema_migrations(conn)
    return conn.execute(
        "SELECT 1 FROM question_bank_schema_migrations WHERE migration_key=? AND status='completed'",
        (migration_key,),
    ).fetchone() is not None


def _mark_question_bank_migration_completed(
    conn: sqlite3.Connection,
    migration_key: str,
    detail: str = "",
) -> None:
    _ensure_question_bank_schema_migrations(conn)
    conn.execute(
        """
        INSERT INTO question_bank_schema_migrations (migration_key, status, detail, completed_at)
        VALUES (?, 'completed', ?, datetime('now'))
        ON CONFLICT(migration_key) DO UPDATE SET
            status='completed', detail=excluded.detail, completed_at=excluded.completed_at
        """,
        (migration_key, detail),
    )


def ensure_question_qids(conn: sqlite3.Connection) -> None:
    """Add stable 10-digit qid values while keeping existing relational ids."""
    ensure_question_qid_recycle_tables(conn)
    if _question_bank_migration_completed(conn, QUESTION_QID_MIGRATION_KEY):
        return
    if _table_exists(conn, "question_bank_questions"):
        ensure_question_bank_question_core_schema(conn)
    for table in (
        "question_bank_paper_questions",
        "question_bank_question_knowledge_points",
    ):
        if _table_exists(conn, table):
            _ensure_column(conn, table, "qid", "TEXT")

    rebuild_all = _question_qid_style_needs_rebuild(conn)
    if rebuild_all:
        question_ids = _collect_question_ids(conn, only_missing=False)
        qid_by_question_id = {
            question_id: _format_question_qid(index)
            for index, question_id in enumerate(question_ids)
        }
        next_value = len(question_ids)
    else:
        qid_by_question_id = _existing_question_qid_map(conn)
        next_value = _next_question_qid_value(conn, qid_by_question_id)
        for question_id in _collect_question_ids(conn, only_missing=True):
            if question_id in qid_by_question_id:
                continue
            qid_by_question_id[question_id] = _format_question_qid(next_value)
            next_value += 1

    if _table_exists(conn, "question_bank_paper_questions"):
        conn.executemany(
            "UPDATE question_bank_paper_questions SET qid=? WHERE question_id=?",
            [(qid, question_id) for question_id, qid in qid_by_question_id.items()],
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_question_bank_paper_questions_qid "
            "ON question_bank_paper_questions(qid)"
        )

    if _table_exists(conn, "question_bank_question_knowledge_points"):
        conn.executemany(
            "UPDATE question_bank_question_knowledge_points SET qid=? WHERE question_id=?",
            [(qid, question_id) for question_id, qid in qid_by_question_id.items()],
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_question_bank_qkp_qid "
            "ON question_bank_question_knowledge_points(qid)"
        )

    _save_next_question_qid_value(conn, next_value)
    conn.commit()
    repair_question_bank_legacy_foreign_keys(conn)
    _mark_question_bank_migration_completed(
        conn,
        QUESTION_QID_MIGRATION_KEY,
        f"initialized {len(qid_by_question_id)} question qids",
    )
    conn.commit()


def _make_unique_student_bind_key(conn: sqlite3.Connection, max_retry: int = 50) -> str:
    """生成并校验全库唯一的学生绑定密钥。"""
    for _ in range(max_retry):
        key = generate_student_bind_key()
        row = conn.execute(
            "SELECT 1 FROM student_bind_keys WHERE bind_key=? LIMIT 1",
            (key,),
        ).fetchone()
        if not row:
            return key
    raise RuntimeError("failed_to_generate_unique_student_bind_key")


def _bind_key_should_rotate(bind_key: object, student_id: object | None = None) -> bool:
    """判断旧密钥是否需要替换。

    旧方案曾直接用 students.id 作为 bind_key。现在统一改成随机密钥，
    因此纯数字、等于 student_id、或不符合 XM- 分组格式的 key 都会被旋转。
    """
    key = str(bind_key or "").strip().upper()
    if not key:
        return True
    if student_id is not None and key == str(student_id).strip().upper():
        return True
    if key.isdigit():
        return True
    parts = key.split("-")
    if len(parts) != 5 or parts[0] != BIND_KEY_PREFIX:
        return True
    return any(len(part) != BIND_KEY_GROUP_LEN for part in parts[1:])


def _insert_auth_naming_conventions(conn: sqlite3.Connection) -> None:
    """把账号表和密钥生成规则写入数据库解释表。"""
    if not _table_exists(conn, "identity_naming_conventions"):
        return

    rows = [
        (
            "AUTH-001",
            "账号体系",
            "user_accounts",
            "统一账号表",
            "网页登录、注册、教师账号、学生账号统一记录在 user_accounts；学生业务数据不直接写入账号表，而是通过 student_id/teacher_id 关联业务实体。",
            "user_accounts.account_key; user_accounts.phone; user_accounts.student_id",
            "在浏览器 localStorage 单独保存注册账号密码",
            "账号体系需要服务端落库，避免注册后只存在前端缓存，便于后续做手机验证码、权限、禁用账号和审计。",
            101,
        ),
        (
            "AUTH-002",
            "学生绑定密钥",
            "student_bind_keys.bind_key",
            BIND_KEY_FORMAT,
            BIND_KEY_GENERATION_NOTE,
            "XM-K7QD-3F9A-MN2P-8X6T",
            "10001; 学生姓名; 手机号; 班级+姓名",
            "网页账号通过输入学校发放的唯一密钥绑定具体学生；密钥不暴露 student_id，降低误绑定和信息泄露风险。",
            102,
        ),
        (
            "AUTH-003",
            "学生绑定密钥",
            "student_bind_keys",
            "一名学生一条可用密钥，bind_key 全库唯一",
            "student_bind_keys.student_id 指向 students.id；bind_key 使用 UNIQUE 约束；used_by_account_id 记录已绑定账号；解绑后可释放该密钥。",
            "student_bind_keys(student_id=10001, bind_key=XM-....)",
            "多个学生共用同一密钥；密钥等于 student_id",
            "保证账号输入一个密钥后只能定位到一个确定学生，同时便于后续重置或轮换密钥。",
            103,
        ),
    ]

    conn.executemany(
        """
        INSERT OR IGNORE INTO identity_naming_conventions (
            rule_code,
            rule_category,
            target_type,
            naming_pattern,
            convention,
            examples,
            anti_examples,
            rationale,
            status,
            sort_order,
            created_at,
            updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
        """,
        rows,
    )


def _insert_module_naming_conventions(conn: sqlite3.Connection) -> None:
    """Record the eight top-level data modules used for future DB/table naming."""
    if not _table_exists(conn, "identity_naming_conventions"):
        return

    rows = [
        (
            "DBM-001",
            "数据模块命名",
            "identity",
            "identity_* / auth_* / account_*",
            "账号、登录态、角色身份、密钥校验与权限边界归入 identity 模块；学生身份和教师身份可以共用账号字符串，但业务身份独立关联。",
            "identity_accounts; auth_sessions; account_role_bindings",
            "把教师密码写入 teachers，同时把学生登录状态写入 students",
            "账号体系要和教师、学生、学校业务实体解耦，避免一个账号字符串只能扮演一种身份。",
            201,
        ),
        (
            "DBM-002",
            "数据模块命名",
            "school_org",
            "school_* / region_* / class_*",
            "行政区划、学校、年级、班级、学校/班级密钥和学校真实/虚拟标记归入 school_org 模块。",
            "school_profiles; school_bind_keys; class_profiles; class_bind_keys; region_counties",
            "teacher_school_table; tmp_class_list",
            "学校和班级是组织结构主干，需要和教师个人操作、学生学习数据分离。",
            202,
        ),
        (
            "DBM-003",
            "数据模块命名",
            "teacher",
            "teacher_*",
            "教师、学管老师资料、教师与学校/班级的管理关系、教师创建来源归入 teacher 模块。",
            "teacher_profiles; teacher_school_roles; teacher_class_roles",
            "manager_info; user_teacher_extra",
            "教师是学校端操作主体，独立成模块后便于支持同一账号同时拥有学生和教师身份。",
            203,
        ),
        (
            "DBM-004",
            "数据模块命名",
            "student",
            "student_*",
            "真实学生档案、学生绑定密钥、学生与多个班级的绑定关系、学生画像基础信息归入 student 模块。",
            "student_profiles; student_bind_keys; student_class_bindings",
            "class_student_key; real_user_student",
            "一个学生可以绑定多个班级，学生档案需要成为独立主数据而不是班级附属字段。",
            204,
        ),
        (
            "DBM-005",
            "数据模块命名",
            "curriculum_knowledge",
            "curriculum_* / textbook_* / knowledge_*",
            "学科、教材、章节、小节、知识点树和教材-知识点映射归入 curriculum_knowledge 模块。",
            "curriculum_subjects; textbook_chapters; knowledge_points; textbook_section_knowledge_points",
            "kp_tree_tmp; book_node_table",
            "知识结构是题目、练习、报告共同引用的基础层，需要独立稳定。",
            205,
        ),
        (
            "DBM-006",
            "数据模块命名",
            "question_bank",
            "question_* / paper_* / album_*",
            "系统题库、学校题库、教师题库、章节练习、学校试卷、高考真题、教师上传、AI 生成、精品专辑等题目内容归入 question_bank 模块。",
            "question_items; question_sources; paper_questions; album_questions",
            "exercise_questions_in_student_table; ai_generated_tmp",
            "题目内容会膨胀最快，应和学生行为、学校组织分离，便于未来独立库和索引服务。",
            206,
        ),
        (
            "DBM-007",
            "数据模块命名",
            "learning_record",
            "learning_* / practice_* / mistake_* / attempt_*",
            "学生作答、练习本、错题本、考试/试卷练习记录等过程数据归入 learning_record 模块。",
            "learning_attempts; practice_books; mistake_books; student_question_attempts",
            "student_all_records_big_table",
            "学习行为是高频写入数据，应和题目静态内容、学生档案、分析结果分开。",
            207,
        ),
        (
            "DBM-008",
            "数据模块命名",
            "analytics_ai",
            "analytics_* / mastery_* / report_* / ai_*",
            "掌握度聚合、班级统计、考试分析、学习报告、分层教学、AI 推荐与虚拟体验派生数据归入 analytics_ai 模块；固定虚拟学生的演示数据写入 education_virtual.db。",
            "mastery_student_knowledge; analytics_class_rankings; report_learning_stages; ai_recommendations",
            "把演示虚拟学生写入 education.db；把统计字段塞回 students",
            "分析结果是派生数据，可重算、可清理；虚拟体验数据必须和真实主库严格隔离。",
            208,
        ),
    ]

    conn.executemany(
        """
        INSERT INTO identity_naming_conventions (
            rule_code,
            rule_category,
            target_type,
            naming_pattern,
            convention,
            examples,
            anti_examples,
            rationale,
            status,
            sort_order,
            created_at,
            updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
        ON CONFLICT(rule_code) DO UPDATE SET
            rule_category=excluded.rule_category,
            target_type=excluded.target_type,
            naming_pattern=excluded.naming_pattern,
            convention=excluded.convention,
            examples=excluded.examples,
            anti_examples=excluded.anti_examples,
            rationale=excluded.rationale,
            status='active',
            sort_order=excluded.sort_order,
            updated_at=CURRENT_TIMESTAMP
        """,
        rows,
    )


def _ensure_student_bind_keys(conn: sqlite3.Connection) -> None:
    """为每个学生生成或维护一条唯一随机绑定密钥。"""
    if not _table_exists(conn, "student_profiles"):
        return

    student_rows = conn.execute("SELECT id FROM student_profiles WHERE id IS NOT NULL ORDER BY id").fetchall()
    for row in student_rows:
        sid = row[0]
        existing = conn.execute(
            """
            SELECT id, bind_key
              FROM student_bind_keys
             WHERE student_id=?
               AND is_active=1
             ORDER BY id
             LIMIT 1
            """,
            (sid,),
        ).fetchone()

        if not existing:
            new_key = _make_unique_student_bind_key(conn)
            conn.execute(
                """
                INSERT INTO student_bind_keys (
                    bind_key,
                    student_id,
                    is_active,
                    key_format,
                    generated_by,
                    generation_note,
                    created_at,
                    updated_at
                ) VALUES (?, ?, 1, ?, 'backend.secrets', ?, datetime('now'), datetime('now'))
                """,
                (new_key, sid, BIND_KEY_FORMAT, BIND_KEY_GENERATION_NOTE),
            )
            continue

        key_id = existing[0]
        old_key = existing[1]
        if _bind_key_should_rotate(old_key, sid):
            new_key = _make_unique_student_bind_key(conn)
            conn.execute(
                """
                UPDATE student_bind_keys
                   SET bind_key=?,
                       key_format=?,
                       generated_by='backend.secrets',
                       generation_note=?,
                       rotated_at=datetime('now'),
                       updated_at=datetime('now')
                 WHERE id=?
                """,
                (new_key, BIND_KEY_FORMAT, BIND_KEY_GENERATION_NOTE, key_id),
            )
            # 如果旧账号已经绑定该学生，同步为新密钥。账号仍保持已绑定，不需要用户重新绑定。
            if _table_exists(conn, "identity_accounts"):
                conn.execute(
                    """
                    UPDATE identity_accounts
                       SET student_bind_key=?,
                           updated_at=datetime('now')
                     WHERE student_id=?
                       AND (
                            student_bind_key IS NULL
                         OR student_bind_key=''
                         OR student_bind_key=?
                         OR student_bind_key=CAST(? AS TEXT)
                       )
                    """,
                    (new_key, sid, old_key, sid),
                )
        else:
            conn.execute(
                """
                UPDATE student_bind_keys
                   SET key_format=COALESCE(NULLIF(key_format, ''), ?),
                       generated_by=COALESCE(NULLIF(generated_by, ''), 'backend.secrets'),
                       generation_note=COALESCE(NULLIF(generation_note, ''), ?),
                       updated_at=datetime('now')
                 WHERE id=?
                """,
                (BIND_KEY_FORMAT, BIND_KEY_GENERATION_NOTE, key_id),
            )


def ensure_user_account_tables(conn: sqlite3.Connection) -> None:
    """创建并维护统一账号表。

    目标：
    1. 学生登录/注册走 user_accounts，不再把账号密码只放在前端 localStorage。
    2. 学生档案通过 student_bind_keys.bind_key 绑定到具体 students.id。
    3. 每个学生自动生成一个不等于 student_id 的唯一随机绑定密钥。
    4. 密钥生成规则写入 database_naming_conventions 解释表，便于后续维护。
    5. 兼容旧数据：已有 students.password_hash 会自动迁入统一账号表。
       教师账号独立保存在 teachers，允许同一个账号字符串同时拥有学生身份和教师身份。
    """
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS identity_accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            account_type TEXT NOT NULL DEFAULT 'student',
            account_key TEXT NOT NULL COLLATE NOCASE,
            phone TEXT,
            password_hash TEXT NOT NULL,
            student_bind_key TEXT,
            student_id INTEGER,
            teacher_id INTEGER,
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now')),
            last_login_at TEXT,
            UNIQUE(account_key),
            FOREIGN KEY(student_id) REFERENCES student_profiles(id) ON DELETE SET NULL,
            FOREIGN KEY(teacher_id) REFERENCES teacher_profiles(id) ON DELETE SET NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS student_bind_keys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bind_key TEXT NOT NULL COLLATE NOCASE UNIQUE,
            student_id INTEGER NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1,
            used_by_account_id INTEGER,
            used_at TEXT,
            expires_at TEXT,
            key_format TEXT DEFAULT 'XM-XXXX-XXXX-XXXX-XXXX',
            generated_by TEXT DEFAULT 'backend.secrets',
            generation_note TEXT,
            rotated_at TEXT,
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now')),
            FOREIGN KEY(student_id) REFERENCES student_profiles(id) ON DELETE CASCADE,
            FOREIGN KEY(used_by_account_id) REFERENCES identity_accounts(id) ON DELETE SET NULL
        )
        """
    )

    # 老数据库如果已经创建过 student_bind_keys，需要补齐新字段。
    _ensure_column(conn, "student_bind_keys", "key_format", "TEXT DEFAULT 'XM-XXXX-XXXX-XXXX-XXXX'")
    _ensure_column(conn, "student_bind_keys", "generated_by", "TEXT DEFAULT 'backend.secrets'")
    _ensure_column(conn, "student_bind_keys", "generation_note", "TEXT")
    _ensure_column(conn, "student_bind_keys", "rotated_at", "TEXT")

    conn.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_user_accounts_phone_unique
        ON identity_accounts(phone)
        WHERE phone IS NOT NULL AND phone <> ''
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_user_accounts_student_id ON identity_accounts(student_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_student_bind_keys_student_id ON student_bind_keys(student_id)"
    )
    conn.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_student_bind_keys_one_active_per_student
        ON student_bind_keys(student_id)
        WHERE is_active = 1
        """
    )

    _insert_auth_naming_conventions(conn)
    _insert_module_naming_conventions(conn)
    _ensure_student_bind_keys(conn)

    # 兼容旧登录：已有学生 id + password_hash 可继续作为账号登录。
    # 注意：学生绑定密钥不再等于 students.id，而是取 student_bind_keys 中的随机密钥。
    if _table_exists(conn, "student_profiles"):
        conn.execute(
            """
            INSERT OR IGNORE INTO identity_accounts (
                account_type,
                account_key,
                password_hash,
                student_bind_key,
                student_id,
                status
            )
            SELECT
                'student',
                CAST(s.id AS TEXT),
                s.password_hash,
                bk.bind_key,
                s.id,
                'active'
              FROM student_profiles s
              LEFT JOIN student_bind_keys bk
                ON bk.student_id = s.id AND bk.is_active = 1
             WHERE s.password_hash IS NOT NULL
               AND TRIM(s.password_hash) <> ''
            """
        )

        conn.execute(
            """
            UPDATE identity_accounts
               SET student_bind_key=(
                       SELECT bk.bind_key
                         FROM student_bind_keys bk
                        WHERE bk.student_id=identity_accounts.student_id
                          AND bk.is_active=1
                        ORDER BY bk.id
                        LIMIT 1
                   ),
                   updated_at=datetime('now')
             WHERE account_type='student'
               AND student_id IS NOT NULL
               AND EXISTS (
                       SELECT 1
                         FROM student_bind_keys bk
                        WHERE bk.student_id=identity_accounts.student_id
                          AND bk.is_active=1
                   )
            """
        )

    # 教师身份与学生身份独立：教师账号保存在 teachers，不写入 user_accounts。
    # 清理旧版本曾迁入 user_accounts 的 teacher 行，避免 UNIQUE(account_key)
    # 阻止同一个账号字符串注册学生身份。
    conn.execute("DELETE FROM identity_accounts WHERE account_type='teacher'")

    conn.commit()

def ensure_class_knowledge_mastery_table(
    conn: sqlite3.Connection,
    *,
    commit: bool = True,
) -> None:
    """Ensure the class-mastery cache table exists.

    Callers that already own a transaction must pass ``commit=False``.  An
    unconditional commit here used to destroy the submission route's
    savepoint on PostgreSQL, causing an otherwise successful mistake-book
    submission to return HTTP 500.
    """
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS analytics_class_knowledge_mastery (
            class_id INTEGER NOT NULL,
            knowledge_point_id INTEGER NOT NULL,
            avg_mastery REAL NOT NULL,
            PRIMARY KEY (class_id, knowledge_point_id),
            FOREIGN KEY (class_id) REFERENCES school_org_classes(id) ON DELETE CASCADE,
            FOREIGN KEY (knowledge_point_id) REFERENCES curriculum_knowledge_points(id) ON DELETE CASCADE
        )
        """
    )
    if commit:
        conn.commit()


def refresh_student_knowledge_mastery(conn: sqlite3.Connection) -> None:
    """Recompute student mastery from per-question KP records.

    Material occurrences are the preferred source: one sample per material,
    while the same formal qid may count again from a different material.
    score is interpreted as correctness in [0, 1]. For each student and
    knowledge point, mastery is the accuracy over all scored question_bank_questions in
    that knowledge point's subtree.
    """
    source_table = (
        "analytics_student_knowledge_question_occurrences"
        if _table_exists(conn, "analytics_student_knowledge_question_occurrences")
        else "analytics_student_knowledge_question_results"
    )
    if not _table_exists(conn, source_table):
        return

    cur = conn.cursor()
    cur.execute("DELETE FROM analytics_student_knowledge_mastery")
    cur.execute(
        """
        WITH RECURSIVE kp_closure(ancestor_id, descendant_id) AS (
            SELECT id, id
            FROM curriculum_knowledge_points
            UNION ALL
            SELECT kp.parent_id, kc.descendant_id
            FROM kp_closure kc
            JOIN curriculum_knowledge_points kp ON kp.id = kc.ancestor_id
            WHERE kp.parent_id IS NOT NULL
        ),
        answered AS (
            SELECT
                student_id,
                knowledge_point_id,
                CASE
                    WHEN score < 0 THEN 0.0
                    WHEN score > 1 THEN 1.0
                    ELSE score
                END AS correctness,
                COALESCE(last_updated, assigned_at, CAST(CURRENT_TIMESTAMP AS TEXT)) AS answered_at
            FROM {source_table}
            WHERE score IS NOT NULL
        )
        INSERT INTO analytics_student_knowledge_mastery (
            student_id,
            knowledge_point_id,
            mastery_score,
            last_practiced,
            practice_count
        )
        SELECT
            a.student_id,
            kc.ancestor_id,
            SUM(a.correctness) / COUNT(*),
            MAX(a.answered_at),
            COUNT(*)
        FROM answered a
        JOIN kp_closure kc ON kc.descendant_id = a.knowledge_point_id
        GROUP BY a.student_id, kc.ancestor_id
        """.format(source_table=source_table)
    )
    conn.commit()


def refresh_student_knowledge_mastery_for_student(
    conn: sqlite3.Connection,
    student_id: int,
    *,
    commit: bool = True,
) -> int:
    """只重算一个学生的知识点掌握度，不影响其他学生。

    计算方式与 ``refresh_student_knowledge_mastery`` 完全一致：
    叶子知识点题目得分按知识点树向上汇总，掌握度为已评分题目的平均正确率。
    """
    source_table = (
        "analytics_student_knowledge_question_occurrences"
        if _table_exists(conn, "analytics_student_knowledge_question_occurrences")
        else "analytics_student_knowledge_question_results"
    )
    if not _table_exists(conn, source_table):
        return 0

    cur = conn.cursor()
    cur.execute(
        "DELETE FROM analytics_student_knowledge_mastery WHERE student_id=?",
        (student_id,),
    )
    cur.execute(
        """
        WITH RECURSIVE kp_closure(ancestor_id, descendant_id) AS (
            SELECT id, id
            FROM curriculum_knowledge_points
            UNION ALL
            SELECT kp.parent_id, kc.descendant_id
            FROM kp_closure kc
            JOIN curriculum_knowledge_points kp ON kp.id = kc.ancestor_id
            WHERE kp.parent_id IS NOT NULL
        ),
        answered AS (
            SELECT
                student_id,
                knowledge_point_id,
                CASE
                    WHEN score < 0 THEN 0.0
                    WHEN score > 1 THEN 1.0
                    ELSE score
                END AS correctness,
                COALESCE(last_updated, assigned_at, CAST(CURRENT_TIMESTAMP AS TEXT)) AS answered_at
            FROM {source_table}
            WHERE student_id=?
              AND score IS NOT NULL
        )
        INSERT INTO analytics_student_knowledge_mastery (
            student_id,
            knowledge_point_id,
            mastery_score,
            last_practiced,
            practice_count
        )
        SELECT
            a.student_id,
            kc.ancestor_id,
            SUM(a.correctness) / COUNT(*),
            MAX(a.answered_at),
            COUNT(*)
        FROM answered a
        JOIN kp_closure kc ON kc.descendant_id = a.knowledge_point_id
        GROUP BY a.student_id, kc.ancestor_id
        """.format(source_table=source_table),
        (student_id,),
    )
    row_count = cur.execute(
        "SELECT COUNT(*) FROM analytics_student_knowledge_mastery WHERE student_id=?",
        (student_id,),
    ).fetchone()[0]
    if commit:
        conn.commit()
    return row_count


def refresh_class_knowledge_mastery(conn: sqlite3.Connection, *, commit: bool = True) -> None:
    """Rebuild class averages from students who actually practised each KP.

    A zero mastery score with ``practice_count > 0`` is valid evidence and is
    included.  A student without a row (or with a legacy zero practice count)
    is not part of that knowledge point's denominator.
    """
    cur = conn.cursor()
    cur.execute("DELETE FROM analytics_class_knowledge_mastery")
    cur.execute(
        """
        INSERT INTO analytics_class_knowledge_mastery (class_id, knowledge_point_id, avg_mastery)
        SELECT
            s.class_id,
            sks.knowledge_point_id,
            AVG(sks.mastery_score) AS avg_mastery
        FROM analytics_student_knowledge_mastery sks
        JOIN student_profiles s ON s.id = sks.student_id
        WHERE s.class_id IS NOT NULL
          AND sks.mastery_score IS NOT NULL
          AND COALESCE(sks.practice_count, 0) > 0
        GROUP BY s.class_id, sks.knowledge_point_id
        """
    )
    if commit:
        conn.commit()


def refresh_class_knowledge_mastery_for_class(
    conn: sqlite3.Connection,
    class_id: int,
    *,
    commit: bool = True,
) -> int:
    """只重算一个班级的知识点班均，分母仅包含实际练习过的学生。"""
    ensure_class_knowledge_mastery_table(conn, commit=False)
    cur = conn.cursor()
    cur.execute(
        "DELETE FROM analytics_class_knowledge_mastery WHERE class_id=?",
        (int(class_id),),
    )
    cur.execute(
        """
        INSERT INTO analytics_class_knowledge_mastery (class_id, knowledge_point_id, avg_mastery)
        SELECT
            ?, sks.knowledge_point_id, AVG(sks.mastery_score)
        FROM analytics_student_knowledge_mastery AS sks
        JOIN student_profiles AS student ON student.id=sks.student_id
        WHERE student.class_id=?
          AND sks.mastery_score IS NOT NULL
          AND COALESCE(sks.practice_count, 0) > 0
        GROUP BY sks.knowledge_point_id
        """,
        (int(class_id), int(class_id)),
    )
    row_count = int(
        cur.execute(
            "SELECT COUNT(*) FROM analytics_class_knowledge_mastery WHERE class_id=?",
            (int(class_id),),
        ).fetchone()[0]
    )
    if commit:
        conn.commit()
    return row_count


def refresh_knowledge_mastery(conn: sqlite3.Connection) -> None:
    refresh_student_knowledge_mastery(conn)
    ensure_class_knowledge_mastery_table(conn)
    refresh_class_knowledge_mastery(conn)


def ensure_class_knowledge_mastery_populated(conn: sqlite3.Connection) -> None:
    # 兼容新环境初始化：依赖表未就绪时不阻塞服务启动
    required_tables = (
        "school_org_classes",
        "curriculum_knowledge_points",
        "student_profiles",
        "analytics_student_knowledge_mastery",
    )
    missing = [t for t in required_tables if not _table_exists(conn, t)]
    if missing:
        return

    ensure_class_knowledge_mastery_table(conn)
    student_n = conn.execute("SELECT COUNT(*) FROM analytics_student_knowledge_mastery").fetchone()[0]
    if student_n == 0 and _table_exists(conn, "analytics_student_knowledge_question_results"):
        refresh_student_knowledge_mastery(conn)
    # Always rebuild on startup so persisted averages from the former
    # all-students-as-zero denominator are migrated to the evidence-only rule.
    refresh_class_knowledge_mastery(conn)
