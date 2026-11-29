import csv
from io import StringIO
import pytest
from fastapi.testclient import TestClient
from pump_watch.webapi import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv('APP_STATE', str(tmp_path))
    return TestClient(app)


def test_runtime_routes(client):
    assert client.get('/healthz').json()['trained'] > 24
    assert client.get('/api/profile').json()['excluded']
    assert client.get('/api/model/audit').json()['audit'] > 8


def test_export_preserves_ticket_set(client):
    result = client.get('/api/plan').json()['plan']['rows']
    rows = csv.DictReader(StringIO(client.get('/api/export').text))
    assert {line['单号'] for line in rows} == {row['ticket'] for row in result}


def test_evidence_is_traceable(client):
    row = client.get('/api/plan').json()['plan']['rows'][0]
    detail = client.get('/api/tickets/'+row['ticket']).json()
    assert list(detail['measurements'].values()) == row['readings']
    assert client.get('/api/tickets/not-here').status_code == 404


def test_default_work_can_be_issued(client):
    preview = client.get('/api/plan').json()
    assert preview['plan']['allocated'] > 0
    response = client.post('/api/plan/issue', json={'fingerprint':preview['fingerprint'],'operator':'验收员'})
    assert response.status_code == 200, response.text
    assert response.json()['receipt']['evidence']['source_hash'] == preview['plan']['source_hash']
    assert client.get('/api/receipts').json()['items'][0]['fingerprint'] == preview['fingerprint']


def test_invalid_capacity_returns_business_error(client):
    assert client.get('/api/plan?capacity=-1').status_code == 422


def test_hold_does_not_become_receipt(client):
    zero = client.get('/api/plan?capacity=0').json()
    response = client.post('/api/plan/issue',json={'capacity':0,'fingerprint':zero['fingerprint'],'operator':'验收员'})
    assert response.status_code == 409
    assert not client.get('/api/receipts').json()['items']


def test_renew_preview_locks_group_and_returns_advice(client):
    payload = {'carried_work': [
        {'ticket': '2004-227', 'group': '组合-11', 'status': 'in_progress', 'units': 1},
        {'ticket': '2004-223', 'group': '组合-9', 'status': 'issued_not_started',
         'receipt': 'fp-prev-shift', 'units': 1}]}
    response = client.post('/api/plan/renew', json=payload)
    assert response.status_code == 200, response.text
    body = response.json()
    plan = body['plan']
    assert len(body['fingerprint']) == 64
    by_ticket = {row['ticket']: row for row in plan['rows']}
    assert by_ticket['2004-227']['status'] == '续做'
    assert by_ticket['2004-228']['units'] == 0 and '同回路' in by_ticket['2004-228']['reason']
    assert by_ticket['2004-223']['status'] == '续派'
    assert plan['renewal']['occupancy']['locked'] == 1
    assert {item['ticket'] for item in plan['renewal']['advice']['items']} == {'2004-227', '2004-223'}


def test_renew_rejects_unknown_ticket(client):
    response = client.post('/api/plan/renew', json={
        'carried_work': [{'ticket': 'nope', 'group': '组合-11', 'status': 'in_progress'}]})
    assert response.status_code == 422


def test_renew_issue_retry_keeps_original_receipt(client):
    carried = [{'ticket': '2004-227', 'group': '组合-11', 'status': 'in_progress', 'units': 1}]
    preview = client.post('/api/plan/renew', json={'carried_work': carried}).json()
    body = {'fingerprint': preview['fingerprint'], 'operator': '续签员', 'carried_work': carried}
    first = client.post('/api/plan/issue', json=body)
    assert first.status_code == 200, first.text
    assert first.json()['created'] is True
    # 原签发重试：不新增凭证，回读同一张凭证。
    retry = client.post('/api/plan/issue', json=body)
    assert retry.status_code == 200
    assert retry.json()['created'] is False
    assert retry.json()['receipt']['fingerprint'] == preview['fingerprint']
    items = client.get('/api/receipts').json()['items']
    assert len(items) == 1 and items[0]['fingerprint'] == preview['fingerprint']


def test_renew_issue_requires_matching_fingerprint(client):
    carried = [{'ticket': '2004-227', 'group': '组合-11', 'status': 'in_progress', 'units': 1}]
    response = client.post('/api/plan/issue', json={
        'fingerprint': 'deadbeef', 'operator': '续签员', 'carried_work': carried})
    assert response.status_code == 409
    assert not client.get('/api/receipts').json()['items']


def test_renew_preview_is_deterministic_and_partitions_all_pending(client):
    carried = [{'ticket': '2004-227', 'group': '组合-11', 'status': 'in_progress', 'units': 1}]
    first = client.post('/api/plan/renew', json={'carried_work': carried}).json()
    second = client.post('/api/plan/renew', json={'carried_work': carried}).json()
    assert first['fingerprint'] == second['fingerprint']
    baseline = client.get('/api/plan').json()['plan']['rows']
    renewed = first['plan']['rows']
    assert {row['ticket'] for row in renewed} == {row['ticket'] for row in baseline}
