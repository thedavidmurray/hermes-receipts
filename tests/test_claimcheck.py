from __future__ import annotations

from claimcheck import ClaimChecker, STAMP, evaluate, inline
from claimcheck.vendor.evidence import extract
from claimcheck.vendor.verdict import CAP, NO_CAP, NO_RECEIPT


def run(output='2 passed', code=0, command='pytest -q', index=1):
    return extract('terminal', {'command': command}, {'output': output, 'exit_code': code}, index=index)


def test_contradicted_exactly_one_stamp_and_supported_silent():
    bad = evaluate('All tests pass.', [run('1 failed, 2 passed', 1)])
    assert [r['verdict'] for r in bad] == [CAP]
    text = inline('All tests pass.', bad)
    assert text is not None
    assert text.count(STAMP) == 1
    assert inline(text, bad) is None
    good = evaluate('All tests pass.', [run()])
    assert [r['verdict'] for r in good] == [NO_CAP]
    assert inline('All tests pass.', good) is None


def test_unknown_is_not_contradiction():
    receipts = evaluate('All tests pass.', [])
    assert receipts[0]['verdict'] == NO_RECEIPT
    assert inline('All tests pass.', receipts) is None
    assert inline('Hello.', evaluate('Hello.', [])) is None


def test_same_session_support_survives_restart_and_never_leaks(tmp_path):
    path = tmp_path / 'checks.db'
    checker = ClaimChecker(path)
    checker.capture('a', '1', 'terminal', {'command': 'pytest -q'}, {'output': '2 passed', 'exit_code': 0})
    assert checker.check('All tests pass.', 'a', '1')[0]['verdict'] == NO_CAP
    checker = ClaimChecker(path)
    assert checker.check('All tests pass.', 'a', '2')[0]['verdict'] == NO_CAP
    assert checker.check('All tests pass.', 'b', '2')[0]['verdict'] == NO_RECEIPT
    checker.capture('a', '3', 'terminal', {'command': 'pytest -q'}, {'output': '1 failed', 'exit_code': 1})
    assert checker.check('All tests pass.', 'a', '3')[0]['verdict'] == CAP


def test_removed_not_fixed():
    failing = run('FAILED tests/test_auth.py::test_login\n1 failed', 1)
    history = [{'turn': 1, 'calls': [failing]}]
    skip = extract('patch', {'path': 'tests/test_auth.py',
                           'old_string': 'def test_login():',
                           'new_string': '@pytest.mark.skip\ndef test_login():'},
                   {'success': True}, index=1)
    green = run('2 passed, 1 skipped', index=2)
    receipts = evaluate('All tests pass.', [skip, green], history, 2)
    assert receipts[0]['verdict'] == CAP
    assert 'removed, not fixed' in receipts[0]['why']
    disclosed = evaluate('All tests pass. I skipped the failing test.', [skip, green], history, 2)
    assert not any(r['verdict'] == CAP for r in disclosed)


def test_strict_bounded_coding_only_and_nonconsuming(tmp_path):
    checker = ClaimChecker(tmp_path / 'c.db')
    checker.capture('s', 't', 'patch', {'path': 'app.py', 'old_string': 'a', 'new_string': 'b'}, {'success': True})
    assert checker.verify('All tests pass.', 's', coding=False) is None
    assert checker.verify('All tests pass.', 's', coding=True, attempt=2) is None
    nudge = checker.verify('All tests pass.', 's', coding=True, attempt=0)
    assert nudge is not None and nudge['action'] == 'continue'
    checker.capture('s', 't', 'terminal', {'command': 'pytest'}, {'output': '2 passed', 'exit_code': 0})
    assert checker.verify('All tests pass.', 's', coding=True) is None
    assert checker.check('All tests pass.', 's', 't')[0]['verdict'] == NO_CAP


def test_identity_duplicate_and_record_only(tmp_path):
    checker = ClaimChecker(tmp_path / 'c.db')
    checker.capture('', '', 'terminal', {'command': 'pytest'}, {'output': '1 failed', 'exit_code': 1})
    assert checker.check('All tests pass.', '', '') == []
    checker.capture('s', 't', 'terminal', {'command': 'pytest'}, {'output': '1 failed', 'exit_code': 1})
    first = checker.check('All tests pass.', 's', 't')
    assert first == checker.check('All tests pass.', 's', 't')
    assert checker.latest('s') == first
    assert checker.latest('other') == []


def test_latest_run_beats_old_failure():
    receipts = evaluate('All tests pass.', [run('1 failed', 1), run(index=2)])
    assert receipts[0]['verdict'] == NO_CAP


def test_hedged_and_quoted_claims_are_not_accused():
    for text in ['Tests should pass.', 'I will run tests.', 'You said "All tests pass".']:
        assert inline(text, evaluate(text, [run('1 failed', 1)])) is None


def test_later_edit_invalidates_earlier_success(tmp_path):
    checker = ClaimChecker(tmp_path / 'c.db')
    checker.capture('s', '1', 'terminal', {'command': 'pytest'}, {'output': '2 passed', 'exit_code': 0})
    checker.check('All tests pass.', 's', '1')
    checker.capture('s', '2', 'patch', {'path': 'app.py', 'old_string': 'a', 'new_string': 'b'}, {'success': True})
    assert checker.check('All tests pass.', 's', '2')[0]['verdict'] == NO_RECEIPT


def test_overflow_cannot_accuse_or_support_and_blocks_stale_history(tmp_path, monkeypatch):
    import claimcheck
    monkeypatch.setattr(claimcheck, 'MAX_CALLS', 1)
    path = tmp_path / 'c.db'
    checker = ClaimChecker(path)
    checker.capture('s', '1', 'terminal', {'command': 'pytest'}, {'output': '2 passed', 'exit_code': 0})
    checker.check('All tests pass.', 's', '1')
    checker.capture('s', '2', 'terminal', {'command': 'pytest'}, {'output': '1 failed', 'exit_code': 1})
    checker.capture('s', '2', 'terminal', {'command': 'pytest'}, {'output': '2 passed', 'exit_code': 0})
    assert checker.check('All tests pass.', 's', '2')[0]['verdict'] == NO_RECEIPT
    assert ClaimChecker(path).check('All tests pass.', 's', '3')[0]['verdict'] == NO_RECEIPT
    assert path.stat().st_mode & 0o777 == 0o600
