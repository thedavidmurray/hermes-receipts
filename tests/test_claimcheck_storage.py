"""Storage oracles reopen SQLite, rather than inspecting sanitized UI output."""
import json
import sqlite3

import pytest

from claimcheck import ClaimChecker
from claimcheck.vendor.evidence import redact
from claimcheck.vendor.verdict import NO_CAP


CASES = [
    ('https://example.invalid/report?token=QA_SYNTHETIC_PRIVATE_VALUE_123',
     'QA_SYNTHETIC_PRIVATE_VALUE_123'),
    ('https://reader:QA_SYNTHETIC_PASSWORD_456@example.invalid/report',
     'QA_SYNTHETIC_PASSWORD_456'),
    ('/workspace/token=QA_SYNTHETIC_PATH_VALUE_789',
     'QA_SYNTHETIC_PATH_VALUE_789'),
]


def stored(path):
    with sqlite3.connect(path) as db:
        calls, receipts = db.execute('SELECT calls, receipts FROM claim_turns').fetchone()
    return calls + receipts, json.loads(calls), json.loads(receipts)


@pytest.mark.parametrize('value,secret', CASES)
def test_extracted_urls_and_paths_redacted_on_disk(tmp_path, value, secret):
    assert secret not in redact(value)  # independent recognition positive control
    checker = ClaimChecker(tmp_path / 'claims.db')
    checker.capture('session', '1', 'terminal', {'command': f'curl "{value}"'},
                    {'output': value + '\nHTTP/1.1 200 OK', 'exit_code': 0})
    checker.capture('session', '1', 'write_file', {'path': value, 'content': 'public'},
                    {'success': True})
    checker.check('Hello.', 'session', '1')
    raw, calls, receipts = stored(checker.path)
    assert secret not in raw
    assert len(calls) == 2 and receipts == []
    assert calls[0]['exit'] == 0


@pytest.mark.parametrize('value,secret', CASES)
def test_nested_evidence_and_receipts_redacted_at_boundary(tmp_path, monkeypatch, value, secret):
    import claimcheck
    checker = ClaimChecker(tmp_path / 'claims.db')
    # Inject future extractor/judge fields: storage must not rely on a field allowlist.
    evidence = {'index': 1, 'nested': [value, {'path': value}], value: 'public',
                'count': 7, 'ok': True, 'missing': None}
    receipt = {'text': value, 'why': value, 'claim': {'paths': [value]},
               'cite': 1, 'verdict': NO_CAP, 'kind': 'file', 'public': 'public'}
    monkeypatch.setattr(claimcheck, 'extract', lambda *a, **kw: evidence)
    monkeypatch.setattr(claimcheck, 'evaluate', lambda *a, **kw: [receipt])
    checker.capture('session', '1', 'terminal', {}, {})
    first = checker.check('Hello.', 'session', '1')
    raw, calls, receipts = stored(checker.path)
    assert secret not in raw
    assert calls[0]['nested'] == [redact(value), {'path': redact(value)}]
    assert calls[0][redact(value)] == 'public'
    assert (calls[0]['count'], calls[0]['ok'], calls[0]['missing']) == (7, True, None)
    assert receipts[0]['claim']['paths'] == [redact(value)]
    assert receipts[0]['public'] == 'public' and receipts[0]['cite'] == 1
    reopened = ClaimChecker(checker.path)
    assert reopened.latest('session') == first == receipts
    assert reopened.check('Hello.', 'session', '1') == first
    # Redaction must not mutate the extractor or judge's live data.
    assert evidence['nested'][0] == value and receipt['claim']['paths'] == [value]


def test_public_matching_and_history_survive_storage(tmp_path):
    checker = ClaimChecker(tmp_path / 'claims.db')
    checker.capture('session', '1', 'terminal', {'command': 'pytest -q'},
                    {'output': '4 passed', 'exit_code': 0})
    assert checker.check('All tests pass.', 'session', '1')[0]['verdict'] == NO_CAP
    _, calls, receipts = stored(checker.path)
    assert calls[0]['cmd'] == 'pytest -q'
    assert receipts[0]['verdict'] == NO_CAP
    assert ClaimChecker(checker.path).check('All tests pass.', 'session', '2')[0]['verdict'] == NO_CAP
