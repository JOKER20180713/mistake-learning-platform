-- Local intake staging only. No accounts, grants, demo seeds or public routes.
CREATE TABLE student_drafts (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL CHECK(length(name) BETWEEN 1 AND 80),
    organization_id TEXT,
    official_student_number TEXT,
    account_id TEXT,
    status TEXT NOT NULL CHECK(status = 'pending_enrollment'),
    created_at TEXT NOT NULL,
    created_by TEXT NOT NULL CHECK(created_by = 'local_operator'),
    version INTEGER NOT NULL DEFAULT 1 CHECK(version > 0)
);
CREATE TABLE material_drafts (
    id TEXT PRIMARY KEY,
    student_id TEXT NOT NULL REFERENCES student_drafts(id),
    title TEXT NOT NULL,
    subject_label TEXT NOT NULL,
    class_id TEXT,
    work_date TEXT,
    material_kind TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status = 'pending_class_and_recognition'),
    reference_status TEXT NOT NULL CHECK(reference_status = 'not_separately_provided'),
    teacher_marks_status TEXT NOT NULL CHECK(teacher_marks_status = 'unconfirmed'),
    imported_by TEXT NOT NULL CHECK(imported_by = 'local_operator'),
    source_kind TEXT NOT NULL CHECK(source_kind = 'user_provided'),
    created_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK(version > 0),
    UNIQUE(id, student_id)
);
CREATE TABLE material_draft_files (
    id TEXT PRIMARY KEY,
    material_id TEXT NOT NULL,
    student_id TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role = 'work'),
    page_order INTEGER NOT NULL CHECK(page_order > 0),
    printed_page TEXT,
    observation TEXT NOT NULL,
    storage_key TEXT NOT NULL UNIQUE,
    mime TEXT NOT NULL CHECK(mime IN ('image/jpeg', 'image/png')),
    sha256 TEXT NOT NULL CHECK(length(sha256) = 64),
    byte_size INTEGER NOT NULL CHECK(byte_size > 0),
    width INTEGER NOT NULL CHECK(width > 0),
    height INTEGER NOT NULL CHECK(height > 0),
    created_at TEXT NOT NULL,
    FOREIGN KEY(material_id, student_id) REFERENCES material_drafts(id, student_id),
    UNIQUE(material_id, page_order)
);
CREATE TABLE draft_import_requests (
    import_key TEXT PRIMARY KEY,
    input_sha256 TEXT NOT NULL,
    student_id TEXT NOT NULL REFERENCES student_drafts(id),
    material_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(material_id, student_id) REFERENCES material_drafts(id, student_id)
);
CREATE TABLE draft_audit_events (
    id TEXT PRIMARY KEY,
    student_id TEXT NOT NULL REFERENCES student_drafts(id),
    material_id TEXT NOT NULL,
    actor TEXT NOT NULL CHECK(actor = 'local_operator'),
    action TEXT NOT NULL CHECK(action = 'user_requested_local_intake'),
    created_at TEXT NOT NULL,
    FOREIGN KEY(material_id, student_id) REFERENCES material_drafts(id, student_id)
);
CREATE INDEX material_drafts_student ON material_drafts(student_id);
CREATE INDEX material_draft_files_student ON material_draft_files(student_id);
