"""SC-DEP: diagnostic failure must block the gate; never fabricate receipt."""
import json
import urllib.error
from scripts.monitor_gate import probe
from scripts.bench_course import diagnostic

def test_connection_failure_is_classified_without_secrets(monkeypatch):
    def fail(*a,**k):raise urllib.error.URLError('synthetic secret must not be logged')
    monkeypatch.setattr('urllib.request.urlopen',fail)
    result=probe('http://127.0.0.1:1',timeout=.1)
    assert not result['passed']
    assert all(c['error_type']=='URLError' for c in result['checks'])
    assert 'synthetic secret' not in json.dumps(result)

def test_refused_and_timeout_have_distinct_diagnostic_stages():
    refused=diagnostic(ConnectionRefusedError(10061,'private URL'),'connect_send')
    timeout=diagnostic(TimeoutError('private URL'),'response_headers')
    decode=diagnostic(ValueError('private payload'),'json_decode','request-1')
    assert refused['os_code']==10061 and refused['phase']=='connect_send'
    assert timeout['error_type']=='TimeoutError' and timeout['phase']=='response_headers'
    assert decode['request_id']=='request-1'
    assert 'private' not in json.dumps([refused,timeout,decode])

def test_unhealthy_payload_does_not_pass_gate(monkeypatch):
    import io
    class Response(io.BytesIO):status=200
    monkeypatch.setattr('urllib.request.urlopen',lambda *a,**k:Response(b'{"ok":false}'))
    assert not probe('http://127.0.0.1')['passed']

def test_healthy_payload_passes_gate(monkeypatch):
    import io
    class Response(io.BytesIO):status=200
    monkeypatch.setattr('urllib.request.urlopen',lambda *a,**k:Response(b'{"ok":true}'))
    assert probe('http://127.0.0.1')['passed']
