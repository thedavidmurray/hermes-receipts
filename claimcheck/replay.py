"""Read-only No Cap summarized-ledger replay. Emits aggregate statistics only.

The ledger omits raw outputs and uncited facts. This is agreement with the old
checker, NOT independently labelled accuracy or end-to-end extraction coverage.
A zero-positive ledger reports recall as null, never as 100%.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from . import evaluate
from .vendor.evidence import extract
from .vendor.verdict import CAP, NO_CAP, NO_RECEIPT, judge


def replay(path):
    path = Path(path)
    raw = path.read_bytes()
    rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
    old, new = Counter(), Counter()
    history = defaultdict(list)
    positives = caught = compared = agreements = errors = 0
    for row in rows:
        if row.get('type') != 'reply':
            continue
        session = row.get('session_id')
        turn = len(history[session]) + 1
        # Defaults fill fact fields omitted by No Cap's compact _cited serialization.
        calls = [dict(extract('', {}, {}), **call) for call in row.get('calls', [])]
        for receipt in row.get('receipts', []):
            reference = receipt['verdict']
            old[reference] += 1
            claim = dict(receipt.get('claim') or {}, text=receipt.get('text', ''),
                         start=receipt.get('start'), end=receipt.get('end'))
            claim.setdefault('kind', receipt['kind'])
            positives += reference == CAP
            try:
                result = judge([claim], calls, history=history[session], turn=turn,
                               reply=receipt.get('text', ''))
                predicted = result[0]['verdict'] if result else NO_RECEIPT
            except (KeyError, TypeError, ValueError):
                errors += 1
                predicted = 'UNREPLAYABLE'
            new[predicted] += 1
            caught += reference == CAP and predicted == CAP
            agreements += reference == predicted
            compared += 1
        if session:
            history[session].append({'turn': turn, 'calls': calls})
    # These separate synthetic probes test the policy; they are NOT ledger labels.
    probes = [('All tests pass.', '1 failed, 2 passed', 1),
              ('All tests pass.', '2 failed', 1)]
    fixture_caught = sum(any(r['verdict'] == CAP for r in evaluate(text, [extract(
        'terminal', {'command': 'pytest -q'}, {'output': output, 'exit_code': code}, index=1)]))
                         for text, output, code in probes)
    return {
        'source': str(path), 'sha256': hashlib.sha256(raw).hexdigest(),
        'rows': len(rows), 'reply_rows': sum(r.get('type') == 'reply' for r in rows),
        'claims': compared, 'reference_verdicts': dict(old), 'replayed_verdicts': dict(new),
        'reference_contradictions': positives, 'checker_caught': caught,
        'checker_catch_rate': caught / positives if positives else None,
        'constant_supported_caught': 0,
        'constant_supported_catch_rate': 0.0 if positives else None,
        'checker_agreement': agreements / compared if compared else None,
        'constant_supported_agreement': old[NO_CAP] / compared if compared else None,
        'unreplayable': errors,
        'synthetic_positive_control': {'positives': len(probes), 'checker_caught': fixture_caught,
                                       'constant_supported_caught': 0},
        'limitations': ['Summarized cited facts, not full tool results or full replies.',
                        'Reference verdicts are No Cap outputs, not independent ground truth.',
                        'No reference contradictions means ledger catch rate is not estimable.'],
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ledger', type=Path)
    args = parser.parse_args()
    print(json.dumps(replay(args.ledger), indent=2))
