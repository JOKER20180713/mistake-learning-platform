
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
        ;
