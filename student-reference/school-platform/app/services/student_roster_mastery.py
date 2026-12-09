"""Subject-and-textbook scoped mastery used by the school roster."""


def load_scoped_mastery_map(cursor, student_ids, subject_id, book_id):
    if not student_ids or not subject_id or not book_id:
        return {}
    placeholders = ",".join("?" for _ in student_ids)
    rows = cursor.execute(
        f"""
        SELECT m.student_id,
               SUM(m.mastery_score * m.practice_count)
                 / NULLIF(SUM(m.practice_count), 0)
        FROM analytics_student_knowledge_mastery AS m
        JOIN curriculum_knowledge_points AS kp
          ON kp.id = m.knowledge_point_id
        WHERE m.student_id IN ({placeholders})
          AND kp.subject_id = ?
          AND COALESCE(m.practice_count, 0) > 0
          AND EXISTS (
              SELECT 1
              FROM curriculum_textbook_section_knowledge_points AS skp
              JOIN curriculum_textbook_sections AS sec
                ON sec.id = skp.section_id
              JOIN curriculum_textbook_chapters AS ch
                ON ch.id = sec.chapter_id
              WHERE skp.knowledge_point_id = m.knowledge_point_id
                AND ch.book_id = ?
          )
        GROUP BY m.student_id
        """,
        (*student_ids, subject_id, book_id),
    ).fetchall()
    return {int(row[0]): float(row[1]) for row in rows if row[1] is not None}
