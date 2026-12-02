"""Worker adapter for ProductDev level L: run a worker as a headless CLI process, monitor, stop, collect.

Pure functions over plain dicts (the record is stored by the caller). No global state.
Verified against `--help` only, never live. Orca and native Claude subagents are not implemented.
"""
import fnmatch
import re
import json
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

import safety

ENV_KEEP = ('PATH', 'HOME', 'LANG', 'TERM', 'TMPDIR', 'USER', 'LOGNAME')  # USER: the Keychain lookup of the subscription login needs it (found live)
CLAUDE_EFFORTS = {'low', 'medium', 'high', 'xhigh', 'max'}
CODEX_EFFORTS = {'low', 'medium', 'high'}
# A worker reads and writes inside its worktree only and never runs git itself (the engine commits): `git diff --output=`,
# `git diff --no-index`, `git commit -F ../x` and similar escape a bare prefix rule. Path-scoped rules and explicit denials of
# the places that hold state and credentials are defence in depth; how the CLI enforces them is NOT verified live.
DEFAULT_TOOLS = ['Read(./**)', 'Edit(./**)', 'Write(./**)', 'Glob', 'Grep', 'Bash(git status)']
DENIED = ['Read(~/.productdev/**)', 'Read(~/.ssh/**)', 'Read(~/.aws/**)', 'Read(~/.config/**)', 'Read(~/.claude/**)', 'Read(~/.codex/**)',
          'Edit(~/.productdev/**)', 'Write(~/.productdev/**)', 'Edit(~/.ssh/**)', 'Write(~/.ssh/**)', 'Edit(~/.claude/**)',
          'Write(~/.claude/**)', 'Edit(~/.codex/**)', 'Write(~/.codex/**)']
# A blanket denial of the home folder is wrong: a deny beats an allow, and the worktrees live under the home (found live).
PID_SLACK = 120  # seconds of tolerated difference between process age and our own clock
TAIL = 800


def backends(env=None, which=shutil.which):
    out = {}
    for name in ('claude', 'codex'):
        try:
            path = which(name)
        except Exception:
            path = None
        note = 'non trovato nel PATH'
        if path:
            try:
                r = subprocess.run([path, '--version'], capture_output=True, text=True, timeout=10, env=_env(env))
                note = (r.stdout or r.stderr).strip()[:200] or 'versione non riportata'
            except Exception as e:
                note = f'--version fallito: {type(e).__name__}'
        out[name + '-cli'] = {'available': bool(path), 'path': path,
                              'verified': 'solo help' if path else 'non verificato', 'note': note}
    out['sequential'] = {'available': True, 'path': None, 'verified': 'fallback',
                         'note': 'nessun processo: lavora il coordinatore'}
    return out


def write_brief(folder, *, project, product, increment, title, request, criteria, owns, contract, base, tests,
                version, name=None, constraints=None):
    name = name or str(increment)
    if '/' in name or name.startswith('.'):
        raise ValueError('nome del brief non valido')
    bullets = lambda items: '\n'.join(f'- {i}' for i in items) or '- (nessuno)'
    text = f"""# Brief {increment}: {title}

Progetto: {project} / {product}. Piano versione {version}. Commit base: {base}.

## Compito
{request}

## Criteri di accettazione (verbatim)
{bullets(criteria)}

## File che puoi modificare
{bullets(owns)}

Le modifiche fuori da questi percorsi vengono rifiutate.

## Contratto stabile
{contract}

## Test da eseguire
{bullets(tests)}

## Vincoli
{bullets(constraints or [])}

## Regole fisse
- Non toccare lo stato di ProductDev, consensi, approvazioni, verdetti di revisione, ~/.productdev, altri worktree o credenziali.
- Non fare push.
- Fai commit del lavoro in questo worktree con un messaggio chiaro.
- Non leggere file fuori dal worktree.
"""
    if safety.SECRET.search(text):
        raise ValueError('il brief contiene qualcosa che somiglia a un segreto')
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f'{name}.md'
    path.write_text(text, encoding='utf-8')
    return path


def _env(env):
    env = os.environ if env is None else env
    return {k: env[k] for k in ENV_KEEP if k in env}


def _check_tools(tools):
    for t in tools:
        if t.strip() in ('Bash', 'Bash(*)'):
            raise ValueError('Bash senza pattern non e ammesso')
        if any(x in t for x in ('bypass', 'dangerously')):
            raise ValueError(f'strumento non ammesso: {t}')


def start(backend, worktree, brief_path, folder, *, model=None, effort='medium', allowed_tools=None,
          test_prefixes=None, argv=None, env=None, supported_efforts=(), popen=subprocess.Popen):
    if backend == 'sequential':
        return {'backend': 'sequential', 'mode': 'coordinator'}
    worktree, brief_path, folder = Path(worktree).resolve(), Path(brief_path).resolve(), Path(folder).resolve()
    if not worktree.is_dir():
        raise ValueError('worktree inesistente')
    if not brief_path.is_file() or not any(p in (folder, worktree.parent) for p in brief_path.parents):
        raise ValueError('il brief deve essere un file dentro la cartella dei worker o accanto al worktree')
    folder.mkdir(parents=True, exist_ok=True)
    child_env = _env(env)
    name = brief_path.stem
    stream, stderr, last = folder / f'{name}.stream.jsonl', folder / f'{name}.stderr.txt', None
    brief = brief_path.read_text(encoding='utf-8')
    if safety.SECRET.search(brief):
        raise ValueError('il brief contiene qualcosa che somiglia a un segreto')
    if backend == 'claude-cli':
        if effort not in CLAUDE_EFFORTS | set(supported_efforts):
            raise ValueError(f'effort non valido per claude: {effort}')
        tools = list(allowed_tools) if allowed_tools is not None else DEFAULT_TOOLS + [f'Bash({p}*)' for p in test_prefixes or []]
        _check_tools(tools)
        cmd = [shutil.which('claude', path=child_env.get('PATH')) or 'claude', '-p', brief, '--output-format',
               'stream-json', '--verbose', '--permission-mode', 'dontAsk', '--allowedTools', ','.join(tools), '--disallowedTools', ','.join(DENIED),
               '--add-dir', str(worktree)] + (['--model', model] if model else []) + ['--effort', effort]
    elif backend == 'codex-cli':
        if effort not in CODEX_EFFORTS | set(supported_efforts):
            raise ValueError(f'effort non valido per codex: {effort}')
        last = folder / f'{name}.last.txt'
        cmd = [shutil.which('codex', path=child_env.get('PATH')) or 'codex', 'exec', '--json', '-s',
               'workspace-write', '-C', str(worktree), '--ephemeral', '-c', f'model_reasoning_effort="{effort}"',
               '-o', str(last)] + (['-m', model] if model else []) + [brief]
    elif backend.startswith('command-') and argv:
        cmd = [str(a) for a in argv]
    else:
        raise ValueError(f'backend sconosciuto o argv mancante: {backend}')
    if any(x in a for a in cmd for x in ('bypassPermissions', '--dangerously', '--bare', 'danger-full-access')):
        raise ValueError('argv contiene un flag vietato')
    with open(stream, 'wb') as out, open(stderr, 'wb') as err:
        proc = popen(cmd, cwd=str(worktree), env=child_env, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                     start_new_session=True)
    return {'backend': backend, 'pid': proc.pid, 'started_at': time.time(), 'worktree': str(worktree),
            'brief': str(brief_path), 'stream': str(stream), 'last_message': str(last) if last else None,
            'stderr': str(stderr), 'argv': cmd, 'cwd': str(worktree)}


def _ps(pid):
    """(stat, age_seconds) or None if the pid does not exist."""
    r = subprocess.run(['ps', '-o', 'stat=,etime=', '-p', str(pid)], capture_output=True, text=True)
    parts = r.stdout.split()
    if r.returncode or len(parts) < 2:
        return None
    days, _, rest = parts[1].rpartition('-')
    nums = [int(x) for x in rest.split(':')]
    secs = 0
    for n in nums:
        secs = secs * 60 + n
    return parts[0], secs + (int(days) * 86400 if days else 0)


def _events(path):
    """(last event dict or None, types seen, any result event ok?) streaming the file."""
    last, types = None, set()
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            for line in f:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if isinstance(ev, dict):
                    last = ev
                    types.add(ev.get('type'))
    except OSError:
        pass
    return last, types


def _result_ok(ev):
    return bool(ev) and ev.get('type') == 'result' and not ev.get('is_error') and ev.get('subtype', 'success') == 'success'


def _group_alive(pid, started_at, now):
    """Children that outlive the leader keep writing in the worktree: they count as running (same pid-reuse guard on the group)."""
    try:
        out = subprocess.run(['ps', '-axo', 'pgid=,stat=,etime='], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[0] == str(pid) and not parts[1].startswith('Z'):
            return True
    return False


def status(record, now=None, ps=_ps, group=_group_alive):
    if record.get('backend') == 'sequential':
        return {'state': 'coordinator'}
    now = time.time() if now is None else now
    try:
        info = ps(record['pid'])
    except Exception:
        info = None
    alive = bool(info) and not info[0].startswith('Z') and abs(info[1] - (now - record['started_at'])) <= PID_SLACK
    leader = alive
    alive = alive or group(record['pid'], record['started_at'], now)
    last, types = _events(record['stream'])
    try:
        st = os.stat(record['stream'])
        size, ev_age = st.st_size, int(now - st.st_mtime) if last else None
    except OSError:
        size, ev_age = 0, None
    ok = _result_ok(last) if record['backend'] != 'codex-cli' else 'turn.completed' in types
    if record['backend'].startswith('command-'):
        ok = _result_ok(last) or 'turn.completed' in types
    bad = bool(last) and (last.get('type') == 'result' or last.get('type') in ('turn.failed', 'error')) and not ok
    if alive:
        state, hint = 'running', 'processo vivo'
    elif ok:
        state, hint = 'finished_ok', 'processo terminato, evento finale di successo'
    elif bad:
        state, hint = 'failed', 'processo terminato, evento finale di errore'
    else:
        state, hint = 'gone_unknown', 'processo terminato senza esito conclusivo: non rilanciare in automatico'
    return {'state': state, 'alive': alive, 'leader_alive': leader, 'age_seconds': int(now - record['started_at']),
            'last_event_type': last.get('type') if last else None, 'last_event_age_seconds': ev_age,
            'stream_bytes': size, 'exit_hint': hint}


def stop(record, grace=10, ps=_ps, kill=os.killpg, sleep=time.sleep):
    def ours():
        return status(record, ps=ps, group=lambda *a: False)['leader_alive']  # signals only to a leader proven to be ours
    if record.get('backend') == 'sequential' or not ours():
        survivors = status(record, ps=ps).get('alive', False)
        return {'stopped': False, 'signal': 'none', 'note': 'solo processi figli ancora vivi: nessun segnale, intervenire a mano'
                if survivors else 'processo non piu attivo o non e nostro'}
    for sig, name in ((signal.SIGINT, 'SIGINT'), (signal.SIGTERM, 'SIGTERM')):
        try:
            kill(record['pid'], sig)  # pid == pgid because of start_new_session
        except ProcessLookupError:
            return {'stopped': True, 'signal': name, 'note': 'processo gia terminato'}
        waited = 0.0
        while waited < grace:
            sleep(min(0.2, grace))
            waited += 0.2
            if not ours():
                return {'stopped': True, 'signal': name, 'note': f'terminato dopo {name}'}
    return {'stopped': False, 'signal': 'SIGTERM', 'note': 'ancora vivo dopo SIGTERM: nessun SIGKILL, intervenire a mano'}


def collect(record):
    out = {'outcome': status(record)['state'], 'last_message': None, 'stderr_tail': ''}
    if record.get('last_message'):
        try:
            out['last_message'] = Path(record['last_message']).read_text(encoding='utf-8')
        except OSError:
            pass
    elif record.get('stream'):
        last, _ = _events(record['stream'])
        if last and last.get('type') == 'result' and isinstance(last.get('result'), str):
            out['last_message'] = last['result']
    try:
        out['stderr_tail'] = Path(record['stderr']).read_text(encoding='utf-8', errors='replace')[-TAIL:]
    except (OSError, KeyError):
        pass
    return out


def _norm(p):
    p = p.strip().removeprefix('./')
    while p.endswith(('/**', '/*', '/')):
        p = p.rsplit('/', 1)[0]
    return '' if p in ('', '.') else p


def _regex(pattern):
    """A path glob as a regex: `**` crosses directories, `*` and `?` never do; a plain directory owns what is below it."""
    out, i, pattern = '', 0, pattern.strip().removeprefix('./')
    while i < len(pattern):
        if pattern.startswith('**', i):
            out += '.*'
            i += 2
        elif pattern[i] == '*':
            out += '[^/]*'
            i += 1
        elif pattern[i] == '?':
            out += '[^/]'
            i += 1
        else:
            out += re.escape(pattern[i])
            i += 1
    return re.compile('^' + out + '(?:/.*)?$')


def _pair(a, b):
    """Conservative: two patterns may overlap unless some leading path component can never match (case-insensitive)."""
    ca, cb = _norm(a).lower().split('/'), _norm(b).lower().split('/')
    if '**' in ca or '**' in cb:
        return True
    return all(x == y or fnmatch.fnmatchcase(x, y) or fnmatch.fnmatchcase(y, x) for x, y in zip(ca, cb))


def owns_overlap(a, b):
    if not a or not b:
        return True
    return any(_pair(x, y) for x in a for y in b)


def disjoint_all(lists):
    return not any(owns_overlap(lists[i], lists[j]) for i in range(len(lists)) for j in range(i + 1, len(lists)))


def within_owns(paths, owns):
    """Paths NOT covered by the declared ownership (empty ownership: nothing is allowed). `..` and absolute paths never are."""
    if not owns:
        return list(paths)
    patterns = [_regex(g) for g in owns]
    return [p for p in paths if p.startswith('/') or '..' in p.split('/') or not any(r.match(p) for r in patterns)]


