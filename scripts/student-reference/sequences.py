"""Advance local PostgreSQL counters after importing rows with explicit IDs."""
from psycopg import sql


def align_sequences(conn):
    columns=conn.execute("""SELECT table_schema,table_name,column_name,
      pg_get_serial_sequence(format('%I.%I',table_schema,table_name),column_name)
      FROM information_schema.columns WHERE table_schema IN ('public','virtual','review')
      AND (column_default LIKE 'nextval(%%' OR is_identity='YES')""").fetchall()
    changed=0
    for schema,table,column,sequence in columns:
        if not sequence: continue
        maximum=conn.execute(sql.SQL('SELECT max({}) FROM {}.{}').format(
            sql.Identifier(column),sql.Identifier(schema),sql.Identifier(table))).fetchone()[0]
        if maximum is None: continue
        # Names come from PostgreSQL metadata, never request input.
        seq_schema,seq_name=conn.execute('SELECT n.nspname,c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE c.oid=%s::regclass',(sequence,)).fetchone()
        last,called=conn.execute(sql.SQL('SELECT last_value,is_called FROM {}.{}').format(sql.Identifier(seq_schema),sql.Identifier(seq_name))).fetchone()
        if maximum>last or (maximum==last and not called):
            conn.execute('SELECT setval(%s::regclass,%s,true)',(sequence,maximum));changed+=1
    return changed


if __name__=='__main__':
    from pathlib import Path
    from urllib.parse import urlsplit
    import json,psycopg
    root=Path(__file__).resolve().parents[2]
    url=json.loads((root/'data/student-reference/runtime.json').read_text(encoding='utf8'))['database_url']
    target=urlsplit(url)
    assert target.hostname=='127.0.0.1' and target.port==5434 and target.path=='/student_demo'
    with psycopg.connect(url) as conn:
        changed=align_sequences(conn)
        # Recover only grants for classes created by the local demo teacher.
        conn.execute("""INSERT INTO teacher_class_roles(teacher_id,class_id,role)
          SELECT 101,c.id,'owner' FROM school_org_classes c
          WHERE c.school_id=101 AND c.created_by_teacher_id=101
          AND NOT EXISTS(SELECT 1 FROM teacher_class_roles r WHERE r.teacher_id=101 AND r.class_id=c.id)""")
    print(f'Advanced {changed} local sequence counters and restored missing demo creator grants.')
