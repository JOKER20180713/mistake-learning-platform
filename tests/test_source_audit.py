from scripts.source_audit import audit

def test_export_without_git_is_scanned(tmp_path):
    (tmp_path/'server').mkdir();(tmp_path/'server/main.py').write_text('value=1\n')
    assert audit(tmp_path)['python_files']==1 and not audit(tmp_path)['issues']

def test_empty_or_invalid_export_cannot_pass(tmp_path):
    assert audit(tmp_path)['issues'][0]['issue']=='no_python_source_scanned'
    (tmp_path/'bad.py').write_text('def broken(:')
    assert audit(tmp_path)['issues'][0]['issue']=='invalid_python_syntax'

def test_credential_scan_reports_path_not_secret(tmp_path):
    (tmp_path/'test.py').write_text('api_key='+repr('sk-'+'A'*32))
    issues=audit(tmp_path)['issues']
    assert issues==[{'file':'test.py','issue':'possible_credential'}]
