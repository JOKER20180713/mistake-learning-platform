"""Preview cleanup of a disposable local clone; apply requires explicit confirmation."""
import argparse

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--confirm-temp-clone',action='store_true')
    args=parser.parse_args()
    if not args.apply:
        print('Dry run only: no database or files changed. Review the named temporary clone before applying.')
        return
    if not args.confirm_temp_clone:
        parser.error('--apply requires --confirm-temp-clone')
    """User-approved removal of only this migration's temporary legacy-data copy."""
    import json
    from urllib.parse import urlsplit
    import psycopg
    from migrate import DATA,save
    
    cfg=json.loads((DATA/'runtime.json').read_text(encoding='utf8'))
    state=json.loads((DATA/'demo-created.json').read_text(encoding='utf8'))
    u=urlsplit(cfg['database_url'])
    assert u.hostname=='127.0.0.1' and u.port==5434 and u.path=='/student_demo'
    with psycopg.connect(cfg['database_url'],options='-c default_transaction_read_only=on') as c:
        assert c.execute('SELECT count(*) FROM student_profiles').fetchone()[0]==1
        assert c.execute('SELECT count(*) FROM question_bank_questions').fetchone()[0]==0
    admin=cfg['database_url'].rsplit('/',1)[0]+'/postgres'
    with psycopg.connect(admin,autocommit=True) as c:
        old=c.execute("SELECT datallowconn FROM pg_database WHERE datname='student_reference'").fetchone()
        if old:
            assert old[0] is False, 'Expected isolated temporary clone only'
            c.execute('DROP DATABASE student_reference')
    removed=[]
    for rel in ['baseline/school_platform.dump','baseline/dump-sha256.json',
                'baseline/database-before.json','verification/database-restored.json','database-restored.json']:
        p=(DATA/rel).resolve()
        assert p.is_relative_to(DATA.resolve())
        if p.is_file():p.unlink();removed.append(rel)
    state.update(temporary_full_clone='removed',deletion_approval='user_confirmed',removed_artifacts=removed)
    save(DATA/'demo-created.json',state)
    print('Removed only temporary full clone and its data backup. New demo and source untouched.')

if __name__=='__main__':
    main()
