# Deterministic chat claim checker

## Policy and controls

- Default: `runtime.checker_mode: observe`; record every detected claim, emit one
  inline stamp per contradicted reply, otherwise return no output transformation.
- `strict`: `pre_verify` can request evidence/qualification on coding turns only,
  at attempts 0 and 1. This does not replace the separate existing `gate` feature.
- `off`: no checker capture, output check or strict retry. Existing receipts remain.
- Per-profile SQLite facts and redacted claim text, permissions 0600. No model calls,
  network traffic or No Cap UI/coach. Same-session history survives process restart.
- Limits: 200 captured calls/turn, 128 in-flight turns, 32 previous checked turns.
  Call-budget overflow yields UNKNOWN, not a contradiction or support; it also
  prevents older evidence crossing that incomplete-history boundary. In-flight
  eviction loses capture; concurrency beyond 128 turns is not a supported workload.
- History can support otherwise missing claims, not accuse from stale failures.
  New edits invalidate old test support. Current contradictory results win.
- Upstream `tamper.py` detects test weakening (skip/xfail/removal/filter/config and
  related patterns); this is heuristic detection, not proof that all edits are safe.
- Hook exceptions fail open and log, so checker silence is **never** a guarantee.
- `/receipt` appends latest checker text for the requested session; numbered
  historical receipts and all PNGs retain their existing receipt pipeline.

## Reproduce local verification

From the repository root with Hermes dependencies available:

```sh
PYTHONPATH=.:/path/to/hermes-agent python -m pytest -q
python -m claimcheck.replay /private/path/to/receipts.jsonl
```

The checker tests exercise contradiction-only/idempotent rendering, supported and
unknown silence, ignored quotes/hedges, earlier session evidence, persistence,
session isolation, stale edits, failed current tests, skip tampering, bounded strict
verification, budget overflow and actual plugin hooks/slash dispatch. The replay
also prints two clearly separate synthetic positive controls, both failed-test
summaries (not a skip-edit scenario). The constant-supported checker must miss both.

The live Hive ledger is under the installed plugin's hashed data directory, not
literally `plugin-data/no-cap/receipts.jsonl`. Input is read-only, SHA256-bound and
never committed. A snapshot taken during implementation contained **110 replies,
124 claims (98 NO_CAP, 26 NO_RECEIPT), zero CAP**. Both the checker and
constant-supported control caught 0 of 0 reference contradictions: **catch rates
are undefined (`null`), not 0% or 100%**. Replay produced 124 UNKNOWN verdicts;
old-label agreement was 26/124 for the checker and 98/124 for constant-supported.
This is not an accuracy result or a claim that all 98 old supported labels were
wrong: the ledger stores only selected cited facts, omits raw output/full replies
and has no independently labelled truth. More recent ledger bytes may differ.
Synthetic positives: checker 2/2, constant-supported 0/2; not fleet performance.
The aggregate artifact records the exact input hash and the denominators.

## SQLite storage contract and candidate cleanup

Before inserting a turn, the checker copies and recursively redacts **every string
in both JSON payloads** (`calls` and `receipts`), including dictionary keys, nested
claim fields, lists, URLs, paths, and reasons. It uses the pinned upstream secret
recognizer; this is not a promise to detect arbitrary private text or anonymize all
paths. Public values, numeric counts, booleans, null, citation indexes and history
order remain intact. Session/turn IDs are opaque host routing identifiers, not
redacted evidence: callers must not put secrets in them. Live facts are evaluated
before storage redaction; first and repeated checks return the same redacted
receipt representation. Restart history contains only sanitized facts; exact
matching of a secret-bearing identifier may abstain rather than retain its secret.
The vendored source remains unchanged. Reopened-DB tests cover query tokens,
URL userinfo, secret-bearing paths, nested evidence/claims/keys, public persistence,
idempotence and same-session support after restart.

This write-boundary fix does **not** sanitize previously stored rows. If any copy
of the pre-fix candidate was deployed, treat its checker `claims.db` as potentially
secret-bearing; deployment is blocked until the operator scopes affected profiles
and performs cleanup with the checker stopped. Do not publish/dump those rows or
copy the database into reports. The preferred scoped migration is a fresh empty
checker ledger: identify the exact candidate-created `claims.db` (not the other
receipt ledgers), quarantine that database and any `-wal`/`-shm`/`-journal` sidecars
privately with restricted permissions outside the active data path, then start the
fixed version and verify a synthetic capture/reopen. Losing checker history yields
UNKNOWN until new evidence, not approval. Retention/disposal of quarantined files,
backups and any credential rotation needs operator handling; SQL UPDATE/VACUUM
alone is not a guarantee that old secret bytes disappear from backups or storage.
No automatic migration, live-profile inspection or cleanup is performed by this PR.

## Release / retirement gate (not performed by implementation)

1. Independent review of the exact commit and clean archived tests. Preserve v2
   release boundaries: do not open frozen gold, rescore heldout data, repin the
   plugin catalog or claim v2 acceptance for this chat checker.
2. Merge the reviewed head only after required exact-head CI is green; read back
   the PR's merged state and merge SHA. Re-run the checker fixture hooks on that SHA.
3. Inventory live profiles (do not assume the original count of 42). Ensure the
   reviewed Receipts version is installed and enabled for each intended profile
   before retiring its No Cap replacement. Locate actual plugin IDs/settings, not
   guessed names. Preserve every original config and plugin install/lock metadata.
4. Under STRICT-LITE, make private timestamped backups and a rollback manifest;
   disable only No Cap, leave its historical ledgers intact. Read back every exact
   changed target, verify unrelated YAML semantics remain unchanged, count all
   success/failure/skipped cases and stop if any replacement is missing.
5. Gateway restart is needed to load settings/code. Coordinate it with the gateway
   owner rather than silently restart services used by other profiles. Verify a
   fresh process uses the intended plugins; until then report **restart pending**.
6. Rollback: restore each recorded config/installation from its own backup, verify
   old hashes/semantics, and coordinate another gateway restart. Do not replace
   unrelated profile changes made after the migration.
