import json
import time
from dataclasses import replace
from unittest.mock import Mock

import httpx
import pytest

from ops import adviser, controller, telemetry
from ops.policy import Config, Policy


def evidence(**kwargs):
    return replace(telemetry.Evidence(generation=3, active=['shard-1', 'shard-2'], migration='committed',
                   p99_ms=600, samples=50, healthy=True, fresh=True, alerts=['HighLatency'], problem=''), **kwargs)


def test_sustained_up_and_short_spike():
    cfg = Config(cooldown=5, up_seconds=10)
    p = Policy(cfg, 0)
    assert p.evaluate(evidence(), 0, True)[1] == 'cooldown'
    assert p.evaluate(evidence(), 5, True)[0] == 'no_action'
    assert p.evaluate(evidence(p99_ms=300), 10, True)[0] == 'no_action'
    assert p.evaluate(evidence(), 15, True)[0] == 'no_action'
    assert p.evaluate(evidence(), 20, True)[0] == 'no_action'
    assert p.evaluate(evidence(), 25, True)[0] == 'scale_up'
    p.completed(25)
    assert p.evaluate(evidence(), 26, True)[1] == 'cooldown'


def test_down_and_bounds():
    p = Policy(Config(cooldown=1, down_seconds=10), 0)
    e = evidence(active=['shard-1', 'shard-2', 'shard-3'], p99_ms=10)
    assert p.evaluate(e, 1, False)[0] == 'no_action'
    assert p.evaluate(e, 6, False)[0] == 'no_action'
    assert p.evaluate(e, 11, False)[0] == 'scale_down'
    assert p.evaluate(evidence(p99_ms=10), 12, True)[0] == 'no_action'
    assert p.evaluate(replace(e, p99_ms=700), 13, True)[0] == 'no_action'


@pytest.mark.parametrize('changes', [{'fresh': False}, {'healthy': False}, {'samples': 19}, {'migration': 'prepared'}, {'migration': 'recovery_required'}])
def test_ineligible_resets_window(changes):
    p = Policy(Config(cooldown=1, up_seconds=10), 0)
    p.evaluate(evidence(), 1, True)
    p.evaluate(evidence(), 6, True)
    assert p.evaluate(evidence(**changes), 10, True)[0] == 'no_action'
    assert p.evaluate(evidence(), 11, True)[2] == 0
    assert p.evaluate(evidence(), 30, True)[2] == 0  # missed polls reset evidence


def test_capacity_and_generation_reset():
    p = Policy(Config(cooldown=1, up_seconds=10), 0)
    p.evaluate(evidence(), 1, True)
    assert p.evaluate(evidence(), 6, False)[0] == 'no_action'
    p.evaluate(evidence(), 7, True)
    assert p.evaluate(evidence(generation=4), 12, True)[2] == 0
    with pytest.raises(ValueError):
        Config(high=100, low=100)


def test_telemetry_queries_and_missing(monkeypatch):
    e = evidence()
    nodes = telemetry.expected_nodes(e.active)
    followers = nodes - {'coordinator'} - set(e.active)
    def rows(keys, value):
        return [{'metric': {'node': k}, 'value': [time.time(), str(value)]} for k in keys]
    def query(client, q):
        if q.startswith('timestamp(up'):
            return rows(nodes, time.time())
        if q.startswith('up') or q.startswith('capstone_node_ready'):
            return rows(nodes, 1)
        if 'telemetry_valid' in q:
            return rows(followers, 1)
        if 'lag_seconds' in q:
            return rows(followers, 0)
        if 'histogram_quantile' in q:
            return rows([''], .6)
        if 'increase(' in q:
            return rows([''], 50)
        if q.startswith('time()'):
            return rows([''], 1)
        return []
    def get(client, url, **kwargs):
        if url.endswith('/shards/topology'):
            return {'generation': 3, 'active_shards': e.active, 'migration': None}
        if url.endswith('/ready'):
            return {'status': 'ready'}
        return [{'labels': {'alertname': 'HighLatency', 'node': 'coordinator'}, 'annotations': {'summary': 'untrusted text'}}]
    monkeypatch.setattr(telemetry, 'query', query)
    monkeypatch.setattr(telemetry, 'get_json', get)
    got = telemetry.collect(None)
    assert got.fresh and got.healthy and got.p99_ms == 600 and got.samples == 50
    assert got.alerts == ['HighLatency'] and 'untrusted' not in json.dumps(got.facts())
    monkeypatch.setattr(telemetry, 'query', lambda *a: [])
    assert not telemetry.collect(None).healthy


def test_model_schema_and_sanitized_facts():
    def handler(request):
        assert request.url.path == '/api/chat'
        body = json.loads(request.content)
        assert body['format']['properties']['action']['enum']
        assert 'MIGRATION_TOKEN' not in request.content.decode()
        return httpx.Response(200, json={'message': {'content': json.dumps({'action': 'scale_up', 'evidence': ['p99_ms'], 'rationale': 'High p99', 'preconditions': ['Verify health']})}})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = adviser.advise(client, evidence(), Config(), True, model='local')
        assert result['source'] == 'ollama' and result['proposal']['action'] == 'scale_up'
        assert result['advisory_only'] and result['mandatory_preconditions']
        denied = adviser.advise(client, evidence(healthy=False), Config(), True, model='local')
        assert denied['source'] == 'model_rejected' and denied['proposal']['action'] == 'no_action'


def test_fallback_and_rebalance():
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503))) as client:
        result = adviser.advise(client, evidence(), Config(), True, model='unavailable')
        assert result['source'] == 'deterministic_fallback' and result['model_error']
        result = adviser.advise(client, evidence(p99_ms=300, distribution={'shard-1': 80, 'shard-2': 20}), Config(), True)
        assert result['proposal']['action'] == 'rebalance'
        result = adviser.advise(client, evidence(active=['shard-1', 'shard-2', 'shard-3'], p99_ms=50), Config(), sustained='scale_down')
        assert result['proposal']['action'] == 'scale_down'


def test_scale_in_stops_only_after_commit(monkeypatch):
    e = evidence(active=['shard-1', 'shard-2', 'shard-3'], p99_ms=50)
    order = []
    monkeypatch.setattr(controller, 'collect', lambda _: e)
    state = {'generation': 4, 'active_shards': ['shard-1', 'shard-2'], 'migration': {'status': 'committed'}}
    monkeypatch.setattr(controller, 'topology', lambda _: state)
    monkeypatch.setattr(controller, 'compose', lambda *args: order.append(args))
    x = controller.Executor(None, 'test', Config(), lambda: True)
    def post(path, **kwargs):
        order.append(path)
        return httpx.Response(202, json={'id': 'job'}, request=httpx.Request('POST', 'http://test'))
    x.post = post
    def wait(job, status, timeout):
        order.append(status)
        return state
    x.wait = wait
    x.execute('scale_down', e)
    assert order == ['/shards/migrations', 'prepared', '/shards/migrations/job/finalize', 'committed', ('stop', *controller.GROUP)]
    order.clear()
    x.wait = Mock(side_effect=RuntimeError('migration failed'))
    with pytest.raises(RuntimeError):
        x.execute('scale_down', e)
    assert not any(isinstance(v, tuple) for v in order)


def test_scale_up_provisions_before_migration_and_never_stops(monkeypatch):
    e = evidence()
    order = []
    monkeypatch.setattr(controller, 'collect', lambda _: e)
    monkeypatch.setattr(controller, 'compose', lambda *args: order.append(args))
    monkeypatch.setattr(controller, 'get_json', lambda *args: {'status': 'eligible'})
    state = {'generation': 4, 'active_shards': ['shard-1', 'shard-2', 'shard-3']}
    x = controller.Executor(None, 'test', Config(), lambda: True)
    def post(path, **kwargs):
        order.append(path)
        return httpx.Response(202, json={'id': 'job'}, request=httpx.Request('POST', 'http://test'))
    x.post = post
    def wait(job, status, timeout):
        order.append(status)
        return state
    x.wait = wait
    x.execute('scale_up', e)
    assert order == [('up', '-d', '--no-deps', '--no-build', '--no-recreate', *controller.GROUP), '/shards/migrations', 'prepared', '/shards/migrations/job/finalize', 'committed']
    order.clear()
    x.capacity = lambda: False
    with pytest.raises(RuntimeError):
        x.execute('scale_up', e)
    assert not order


def test_model_schema_restricts_actions_and_evidence():
    def handler(request):
        body = json.loads(request.content)
        payload = json.loads(body['messages'][1]['content'])
        props = body['format']['properties']
        assert props['action']['enum'] == ['no_action']
        assert props['evidence']['items']['enum'] == sorted(payload['facts'])
        assert payload['evidence_keys'] == sorted(payload['facts'])
        assert props['evidence']['minItems'] == 1
        return httpx.Response(200, json={'message': {'content': json.dumps({
            'action': 'no_action', 'evidence': ['p99_ms', 'samples'],
            'rationale': 'Latency is below the upper threshold.', 'preconditions': ['Keep monitoring']})}})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = adviser.advise(client, evidence(p99_ms=49, alerts=[]), Config(), True, model='local')
        assert result['source'] == 'ollama' and result['model_error_detail'] is None


@pytest.mark.parametrize('changes,detail', [
    ({'action': 'scale_down'}, 'action_not_allowed'),
    ({'evidence': ['cpu_percent']}, 'unsupported_evidence'),
    ({'evidence': []}, 'proposal_schema_invalid'),
])
def test_model_rejection_has_specific_diagnostic(changes, detail):
    proposal = {'action': 'no_action', 'evidence': ['p99_ms'], 'rationale': 'Test', 'preconditions': ['Check']}
    proposal.update(changes)
    def handler(request):
        return httpx.Response(200, json={'message': {'content': json.dumps(proposal)}})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = adviser.advise(client, evidence(p99_ms=49, alerts=[]), Config(), True, model='local')
        assert result['source'] == 'model_rejected'
        assert result['model_error_detail'] == detail
        assert result['proposal']['action'] == 'no_action'


def test_model_response_debug_opt_in(capsys):
    raw = '{"action":"not-an-action"}'
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={'message': {'content': raw}}))) as client:
        result = adviser.advise(client, evidence(), Config(), True, model='local')
        assert result['source'] == 'model_rejected'
        assert capsys.readouterr().err == ''
        result = adviser.advise(client, evidence(), Config(), True, model='local', debug_model=True)
        assert result['source'] == 'model_rejected'
        assert json.loads(capsys.readouterr().err)['model_response_preview'] == raw


@pytest.mark.parametrize('p99,sustained,expected,comparison', [
    (94.5, 'scale_up', 'scale_up', 'above_high'),
    (35.0, 'no_action', 'no_action', 'within_band'),
    (None, 'no_action', 'no_action', 'unavailable'),
])
def test_model_receives_grounded_policy_context(p99, sustained, expected, comparison):
    def handler(request):
        payload = json.loads(json.loads(request.content)['messages'][1]['content'])
        summary = payload['metric_summary']
        assert summary['p99_ms'] == p99
        assert summary['high_ms'] == 50 and summary['low_ms'] == 20
        assert summary['samples'] == 181 and summary['min_samples'] == 20
        assert summary['active_shards'] == 2
        assert summary['latency_comparison'] == comparison
        assert summary['policy_reference_action'] == expected
        assert summary['sustained'] == sustained
        assert expected in payload['allowed_actions']
        return httpx.Response(200, json={'message': {'content': json.dumps({
            'action': expected, 'evidence': ['p99_ms', 'samples', 'policy', 'sustained'],
            'rationale': 'Mock model response', 'preconditions': ['Check fresh metrics']})}})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = adviser.advise(client, evidence(p99_ms=p99, samples=181, alerts=[]),
                                Config(high=50, low=20), True, sustained, model='local')
        assert result['source'] == 'ollama' and result['proposal']['action'] == expected


def test_model_can_still_choose_conservative_no_action():
    response = {'action': 'no_action', 'evidence': ['p99_ms', 'samples'],
                'rationale': 'Conservative recommendation', 'preconditions': ['Check capacity']}
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(
            200, json={'message': {'content': json.dumps(response)}}))) as client:
        result = adviser.advise(client, evidence(), Config(), True, 'scale_up', model='local')
        assert result['source'] == 'ollama' and result['proposal']['action'] == 'no_action'
