import importlib.util
import json
import sys
from pathlib import Path

from claimcheck import STAMP
from claimcheck.replay import replay

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('claim_hook_package', ROOT / '__init__.py',
                                           submodule_search_locations=[str(ROOT)])
assert spec and spec.loader
plugin = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = plugin
spec.loader.exec_module(plugin)


def test_real_hooks_default_and_on_demand(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_RECEIPTS_CONFIG_DIR', str(tmp_path))
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    monkeypatch.setattr(plugin, 'data_dir', lambda: tmp_path)
    monkeypatch.delenv('HERMES_RECEIPTS_STAMP', raising=False)
    # Exercise actual post hook, not just checker methods.
    plugin._post_tool_call('terminal', {'command': 'pytest -q'}, {'output': '1 failed', 'exit_code': 1},
                 session_id='s', turn_id='bad', tool_call_id='call1', status='failed')
    stamped = plugin._stamp('All tests pass.', 's', 'bad')
    assert stamped is not None and stamped.count(STAMP) == 1
    plugin._post_tool_call('terminal', {'command': 'pytest -q'}, {'output': '2 passed', 'exit_code': 0},
                 session_id='s', turn_id='good', tool_call_id='call2', status='success')
    assert plugin._stamp('All tests pass.', 's', 'good') is None
    assert plugin._stamp('All tests pass.', 's', 'prior') is None
    monkeypatch.setattr(plugin, '_paper_slash', lambda *a, **k: 'paper\nMEDIA:receipt.png')
    receipt = plugin._slash('', session_id='s')
    assert 'SUPPORTED' in receipt and receipt.endswith('\nMEDIA:receipt.png')
    assert 'SUPPORTED' not in plugin._slash('', session_id='other')
    assert plugin._slash('123', session_id='s') == 'paper\nMEDIA:receipt.png'


def test_strict_requires_explicit_config(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_RECEIPTS_CONFIG_DIR', str(tmp_path))
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    monkeypatch.setattr(plugin, 'data_dir', lambda: tmp_path)
    plugin._post_tool_call('patch', {'path': 'app.py', 'old_string': 'a', 'new_string': 'b'},
                 {'success': True}, session_id='s', turn_id='t', tool_call_id='call')
    payload = {'final_response': 'All tests pass.', 'session_id': 's', 'coding': True, 'attempt': 0}
    assert plugin._verify_claims(**payload) is None
    (tmp_path / 'receipts.yaml').write_text('runtime:\n  checker_mode: strict\n')
    assert plugin._verify_claims(**payload)['action'] == 'continue'
    assert plugin._verify_claims(**dict(payload, attempt=2)) is None
    (tmp_path / 'receipts.yaml').write_text('runtime:\n  checker_mode: off\n')
    assert plugin._stamp('All tests pass.', 's', 't') is None


def test_replay_reports_absent_denominator_and_null_control(tmp_path):
    path = tmp_path / 'ledger.jsonl'
    row = {'type': 'reply', 'session_id': 's', 'calls': [], 'receipts': [
        {'kind': 'tests', 'text': 'All tests pass.', 'verdict': 'NO_RECEIPT',
         'claim': {'kind': 'tests', 'asserts_pass': True}}]}
    path.write_text(json.dumps(row) + '\n')
    before = path.read_bytes()
    report = replay(path)
    assert report['claims'] == 1
    assert report['checker_catch_rate'] is None
    assert report['constant_supported_catch_rate'] is None
    assert report['synthetic_positive_control'] == {
        'positives': 2, 'checker_caught': 2, 'constant_supported_caught': 0}
    assert path.read_bytes() == before
