"""Receipts: host-observed actions, conservative answer claims and shareable paper receipts."""
from __future__ import annotations

import logging
import os
from pathlib import Path

from plugins.plugin_storage import plugin_db, plugin_data_dir
from hermes_constants import get_hermes_home

from .history import receipt_from_state, verify_hash
from .receipt_core import classify, digest
from .claimcheck import ClaimChecker, details as claim_details, inline as claim_inline
from .render import render_png, render_text
from .v2.render import render_task_png, render_report_png

LOG = logging.getLogger(__name__)


#: The plugin's own name: what it keys its profile-scoped ``plugin-data`` dir on.
#: It shipped as ``receipts`` before the catalog rename (that key is taken
#: upstream), so an existing install's ledger and images still live under the
#: older dir and stay readable until the new one holds data of its own.
DATA_NAME = 'receipt-printer'
LEGACY_DATA_NAME = 'receipts'


def _data_name() -> str:
    """``plugin-data/<name>`` to use: the legacy dir while it is the only ledger."""
    legacy = get_hermes_home() / 'plugin-data' / LEGACY_DATA_NAME
    current = get_hermes_home() / 'plugin-data' / DATA_NAME
    if (legacy / 'data.db').is_file() and not (current / 'data.db').is_file():
        return LEGACY_DATA_NAME
    return DATA_NAME


def data_dir() -> Path:
    """This profile's plugin-data dir, honouring the pre-rename ``plugin-data/receipts``."""
    return plugin_data_dir(_data_name())


def _db():
    db = plugin_db(_data_name())
    db.execute('''CREATE TABLE IF NOT EXISTS ledger (
      id INTEGER PRIMARY KEY, session_id TEXT, turn_id TEXT, task_id TEXT, call_id TEXT UNIQUE,
      tool TEXT NOT NULL, args_sha256 TEXT NOT NULL, action TEXT, label TEXT,
      status TEXT NOT NULL, duration_ms INTEGER, observed_at TEXT DEFAULT CURRENT_TIMESTAMP)''')
    return db


def _post_tool_call(tool_name='', args=None, result=None, status='unknown', duration_ms=None,
                    session_id='', turn_id='', task_id='', tool_call_id='', **kwargs):
    """Capture only metadata. A missing call id is not deduplicated across tool calls."""
    action, label = classify(tool_name, args)
    try:
        with _db() as conn:
            conn.execute('''INSERT OR IGNORE INTO ledger
                (session_id,turn_id,task_id,call_id,tool,args_sha256,action,label,status,duration_ms)
                VALUES (?,?,?,?,?,?,?,?,?,?)''',
                (session_id, str(turn_id), task_id, tool_call_id or None, tool_name,
                 digest(args), action, label, status, duration_ms))
    except Exception:
        LOG.exception('receipts ledger write failed')
    try:
        if _runtime_setting('checker_mode') != 'off':
            _checker().capture(session_id, turn_id, tool_name, args, result, status, **kwargs)
    except Exception:
        LOG.exception('claim evidence capture failed open')


def _source_db():
    return get_hermes_home() / 'state.db'


def _runtime_setting(name):
    """Profile YAML wins; env switches remain deprecated for the 0.2.x transition."""
    from .v2.config import load_config
    config = load_config()
    if config is not None and name in config.runtime:
        return config.runtime[name]
    if name == 'checker_mode':
        return 'observe'
    if name == 'gate':
        return 'block' if os.environ.get('HERMES_RECEIPTS_GATE') == 'block' else 'observe'
    return os.environ.get(f'HERMES_RECEIPTS_{name.upper()}') == '1'


def _receipt(session_id=None, turn_id=None):
    return receipt_from_state(_source_db(), session_id=session_id or None, turn_id=turn_id,
                              ledger_path=data_dir() / 'data.db',
                              classify_jev=bool(_runtime_setting('jev')))


def _image(receipt):
    # Never use a caller-provided path: receipts may be requested from chat.
    path = data_dir() / 'images' / f"turn-{receipt['final_id']}-{receipt['hash'][:12]}.png"
    return render_png(receipt, path)


def _slash(raw_args, session_id='', **kwargs):
    paper = _paper_slash(raw_args, session_id=session_id, **kwargs)
    # A numbered request is historical: do not append a different turn's latest checks.
    if raw_args.strip() or not session_id:
        return paper
    try:
        checks = claim_details(_checker().latest(session_id))
        text, media, path = paper.partition('\nMEDIA:')
        return text + '\n\n' + checks + (media + path if media else '')
    except Exception:
        LOG.exception('on-demand claim details failed open')
        return paper


def _paper_slash(raw_args, session_id='', **kwargs):
    arg = raw_args.strip()
    if arg and not arg.isdigit():
        return 'Usage: /receipt [final message id]'
    if not session_id:
        return 'Receipt unavailable: caller session is required'
    turn_id = int(arg) if arg else None  # latest answer in this session only
    try:
        # An on-demand receipt goes through the trigger engine, so `triggers.on_demand`
        # and `include:` govern a requested receipt exactly as they govern an automatic
        # one. The legacy renderer stays as the fallback when nothing can be read.
        from .v2.triggers import on_demand
        result = on_demand(session_id or None, turn_id)
        if result is not None and result.get('png'):
            return f"{result['text']}\nMEDIA:{result['png']}"
    except Exception:
        LOG.exception('on-demand receipt failed; falling back to the legacy renderer')
    try:
        receipt = _receipt(session_id=session_id, turn_id=turn_id)
        path = _image(receipt)
        return f"{render_text(receipt)}\nMEDIA:{path}"
    except (OSError, ValueError) as exc:
        return f'Receipt unavailable: {exc}'


def _cli_setup(parser):
    sub = parser.add_subparsers(dest='receipt_action', required=True)
    last = sub.add_parser('last', help='Show the last persisted final answer receipt')
    last.add_argument('--session', help='Only this session ID')
    last.add_argument('--png', help='Save a thermal PNG to an explicit path')
    last.add_argument('--print-usb', nargs=2, metavar=('VENDOR_HEX', 'PRODUCT_HEX'),
                      help='Opt-in ESC/POS printer, e.g. --print-usb 0x04b8 0x0202')
    verify = sub.add_parser('verify', help='Recompute a full ledger hash from state.db')
    verify.add_argument('hash', help='Full 64-character sha256 ledger hash')
    from .v2.cli import setup
    setup(sub)


def _cli_handler(args):
    if args.receipt_action in ('task', 'fleet', 'report', 'config', 'options', 'triggers'):
        from .v2.cli import handle
        return handle(args)
    try:
        if args.receipt_action == 'last':
            receipt = _receipt(session_id=getattr(args, 'session', None))
            print(render_text(receipt))
            if args.png:
                print(f"PNG: {render_png(receipt, Path(args.png).expanduser())}")
            if args.print_usb:
                from .printer import print_receipt
                try:
                    vendor, product = (int(value, 16) for value in args.print_usb)
                except ValueError as exc:
                    raise ValueError('USB ids must be hexadecimal') from exc
                ok, message = print_receipt(render_text(receipt), vendor, product)
                print(message)
                if not ok:
                    return 1
        elif args.receipt_action == 'verify':
            receipt = verify_hash(_source_db(), args.hash, ledger_path=data_dir() / 'data.db')
            if receipt is None:
                print('NOT VERIFIED: hash not found in this profile state.db')
                return 1
            print(f"VERIFIED: {receipt['hash']} (session {receipt['session_id']}, final message {receipt['final_id']})")
        return 0
    except (OSError, ValueError) as exc:
        print(f'Receipt unavailable: {exc}')
        return 1


def _stamp(response_text='', session_id='', turn_id='', **kwargs):
    """Record all verdicts; default chat output is exactly one contradiction stamp."""
    try:
        if _runtime_setting('checker_mode') == 'off':
            return None
        receipts = _checker().check(response_text, session_id, turn_id)
        return claim_inline(response_text, receipts)
    except Exception:
        LOG.exception('claim checking failed open')
        return None


_checkers = {}


def _checker():
    path = data_dir() / 'claims.db'
    # Profile switches never share evidence; retain a single checker per active path.
    if path not in _checkers:
        _checkers.clear()
        _checkers[path] = ClaimChecker(path)
    return _checkers[path]


def _verify_claims(**kwargs):
    try:
        if _runtime_setting('checker_mode') == 'strict':
            return _checker().verify(**kwargs)
    except Exception:
        LOG.exception('strict claim verification failed open')
    return None


def _gate(tool_name='', args=None, session_id='', **kwargs):
    """Opt-in advisory block for the last persisted answer in this exact session.

    Observe-only by default. Never approves tools. Since this checks the prior
    persisted turn, operators should review a block rather than treating it as
    proof that the current completion is wrong.
    """
    if tool_name != 'kanban_complete' or not session_id:
        return None
    try:
        if _runtime_setting('gate') != 'block':
            return None
        receipt = _receipt(session_id=session_id)
    except (OSError, ValueError):
        return None
    if any(claim['verdict'] == '✗' for claim in receipt['claims']):
        return {'action': 'block', 'reason': 'Last persisted receipt has unbacked action claims; review before completion.'}
    return None


def _trigger_hook(name):
    """One registered hook per trigger surface. Every handler fails open by design."""

    def handler(**kwargs):
        from .v2 import triggers
        return triggers.fire(name, **kwargs)

    handler.__name__ = f'receipt_printer_{name.replace("-", "_")}_trigger'
    return handler


def register(ctx):
    ctx.register_hook('post_tool_call', _post_tool_call)
    ctx.register_hook('transform_llm_output', _stamp)
    ctx.register_hook('pre_tool_call', _gate)
    ctx.register_hook('pre_verify', _verify_claims)
    # Automatic triggers. The host fires these; `v2.triggers` decides what prints,
    # where it goes, and never blocks the turn (see v2/triggers.py).
    for hook in ('transform_llm_output', 'post_llm_call', 'kanban_task_completed',
                 'kanban_task_blocked', 'on_session_end', 'subagent_stop',
                 'agent_loop_stopped'):
        ctx.register_hook(hook, _trigger_hook(hook))
    ctx.register_command('receipt', _slash, description='Print an evidence receipt for an agent turn', args_hint='[final message id]')
    ctx.register_cli_command('receipt', 'Show and verify Hermes turn receipts', _cli_setup, _cli_handler)
