"""PD probe: read-only diagnosis of a GPT call that is still running or ended without an answer.

It never sends a signal and never starts a call. CPU time is shown for information only: a model waiting for the
server uses almost none, so it cannot tell a slow answer from a hung one. What it reports: elapsed time against the
limit in force, the state of the call in the run, the process (alive, state, age, whether the pid is really ours), the open
network connections (count and remote hosts only), and the last event received when the CLI wrote any. Verdicts are
never "blocked, resend": an outcome that is not known stays not known.
"""
import json
from pathlib import Path
import re
import subprocess
import time

import core
import productdev as pd

RECENT_EVENT_SECONDS = 120
START_GRACE_SECONDS = 60
PID_SLACK_SECONDS = 120


def ps_line(pid):
    out = subprocess.run(['ps', '-o', 'stat=,etime=,time=', '-p', str(pid)], capture_output=True, text=True).stdout.strip()
    if not out:
        return None
    stat, etime, cpu = out.split(None, 2)
    return {'stat': stat, 'age_seconds': seconds(etime), 'cpu_seconds': seconds(cpu)}


def seconds(text):
    days, _, rest = text.partition('-') if '-' in text else ('0', '', text)
    parts = [float(p) for p in rest.split(':')]
    total = 0.0
    for part in parts:
        total = total * 60 + part
    return int(total + int(days) * 86400)


def connections(pid):
    """Open TCP connections of the process: how many are established, and to which hosts. None if lsof is unavailable."""
    try:
        out = subprocess.run(['lsof', '-nP', '-a', '-p', str(pid), '-iTCP', '-F', 'nT'], capture_output=True, text=True,
                             timeout=15).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    hosts, established, name = set(), 0, ''
    for line in out.splitlines():
        if line.startswith('n'):
            name = line[1:]
        elif line == 'TST=ESTABLISHED':
            established += 1
            hosts.add(name.split('->', 1)[-1].rsplit(':', 1)[0])
    return {'established': established, 'hosts': sorted(hosts)[:5]}


def last_event(folder, role):
    path = folder / f'{role}.events.jsonl'
    if not path.is_file() or path.stat().st_size == 0:
        return None
    lines = [line for line in path.read_text(errors='replace').splitlines() if line.strip()]
    kind = None
    if lines:
        try:
            kind = json.loads(lines[-1]).get('type')
        except ValueError:
            kind = 'non leggibile'
    return {'type': kind, 'events': len(lines), 'age_seconds': int(time.time() - path.stat().st_mtime)}


def verdict(call, process, link, event, elapsed, limit):
    if process is None:
        if call['receipt_status'] == 'completed':
            return 'conclusa', 'La chiamata ha restituito una risposta.'
        if call['receipt_status'] in ('checkpoint', 'rate_limited'):
            return 'interrotta', ('Timeout, quota, errore della CLI o risposta non valida (vedere reason nella ricevuta): stato '
                                  'salvato, nessun reinvio automatico. Una nuova consultazione è una decisione.')
        if not call.get('pid'):
            return 'mai_partita', 'Nessun processo è mai stato avviato: nessuna quota consumata.'
        return 'scomparsa_senza_esito', ('Il processo non esiste più e nessuna risposta è stata registrata: esito incerto. '
                                         'Nessun reinvio automatico; una nuova chiamata è una decisione esplicita.')
    if elapsed > limit + 30:
        return 'oltre_il_limite', 'Il processo vive oltre il limite previsto: anomalo, il bridge dovrebbe averlo fermato.'
    if event and event['age_seconds'] <= RECENT_EVENT_SECONDS:
        return 'attivo', 'Eventi recenti dalla CLI.'
    if link and link['established'] > 0:
        return 'in_attesa_della_risposta', ('Connessione aperta e nessun evento: normale per una risposta lunga, la CLI '
                                           'scrive gli eventi solo alla fine. La CPU ferma non indica un blocco.')
    if elapsed < START_GRACE_SECONDS:
        return 'in_avvio', 'Avviata da meno di un minuto.'
    return 'nessun_segnale', ('Nessun evento e nessuna connessione aperta da oltre un minuto: possibile blocco, non provato. '
                              'Aspettare il limite; non reinviare in automatico.')


def one_call(name, run, call, now, sample):
    folder = pd.run_dir(name, run['run_id']) / 'calls' / f'{call["n"]:02}'
    role = call['role']
    receipt_path = folder / f'{role}.receipt.json'
    receipt = pd.read(receipt_path) if receipt_path.is_file() else {}
    started = receipt.get('started_at')
    limit = receipt.get('timeout_seconds')
    elapsed = int(now - started) if started else None
    process = ps_line(receipt['pid']) if receipt.get('pid') else None
    if process and elapsed is not None and abs(process['age_seconds'] - elapsed) > PID_SLACK_SECONDS:
        process = None  # the pid now belongs to another process
    link = connections(receipt['pid']) if process else None
    cpu_delta = None
    if process and sample:
        time.sleep(sample)
        again = ps_line(receipt['pid'])
        cpu_delta = None if again is None else round(again['cpu_seconds'] - process['cpu_seconds'], 1)
    info = {'run': run['run_id'], 'call': call['n'], 'role': role, 'kind': run.get('mode') or role, 'call_status': call['status'],
            'receipt_status': receipt.get('status'), 'elapsed_seconds': elapsed, 'limit_seconds': limit,
            'remaining_seconds': None if elapsed is None or limit is None else max(0, limit - elapsed),
            'process': None if process is None else {'alive': True, **process, 'cpu_delta_info_only': cpu_delta},
            'connections': link, 'last_event': last_event(folder, role)}
    if elapsed is not None and limit is not None:
        info['verdict'], info['meaning'] = verdict({'receipt_status': receipt.get('status'), 'pid': receipt.get('pid')}, process, link, info['last_event'],
                                                   elapsed, limit)
    else:
        info['verdict'], info['meaning'] = 'nessuna_ricevuta', 'La chiamata non è mai partita: non ha consumato quota.'
    info['events_note'] = None if info['last_event'] else 'La CLI non scrive eventi su disco finché la chiamata non finisce.'
    return info


def probe(name, run_id=None, sample=3):
    """The open calls of a project (or the last call of a given run)."""
    pd.project_dir(name)
    if run_id is not None and not re.fullmatch(r'[cr]-\d{3}', run_id):
        raise core.GateError('Id run non valido')
    now = time.time()
    found = []
    folder = core.confined(pd.home(), 'ops/runtime/' + name)
    runs = [pd.read(folder / run_id / 'state.json')] if run_id else [
        pd.read(p) for p in sorted(folder.glob('[cr]-*/state.json'))]
    for run in runs:
        calls = run.get('calls', [])
        chosen = calls[-1:] if run_id else [c for c in calls if c['status'] in ('submitted', 'uncertain')]
        found += [one_call(name, run, call, now, sample) for call in chosen]
    return {'project': name, 'open_calls': found, 'note': 'sola lettura: nessun segnale inviato, nessuna chiamata avviata'}
