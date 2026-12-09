# Extracted unchanged functions from user-owned source. See reuse-manifest.json.


def _teacher_owns_class(db, teacher_id: int, class_id: int) -> bool:
    row = db.execute(
        """
        SELECT 1
        FROM teacher_class_roles
        WHERE teacher_id=? AND class_id=?
        LIMIT 1
        """,
        (teacher_id, class_id),
    ).fetchone()
    return bool(row)

