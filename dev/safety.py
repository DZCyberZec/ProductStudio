"""What may leave the machine, and where test commands may reach."""
import contextlib
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import tempfile
import time

from core import GateError

SENSITIVE_NAME = re.compile(
    r'(^|/)(\.env(\..*)?|\.envrc|\.netrc|\.npmrc|\.pypirc|\.htpasswd|\.git-credentials|credentials|id_[a-z0-9]+'
    r'|[^/]*\.tfstate(\.backup)?|[^/]*\.(pem|key|p12|pfx|keystore|jks|mobileprovision)'
    r'|[^/]*(credential|secret)[^/]*\.(json|ya?ml|toml|ini|txt|env)|service[-_]?account[^/]*\.json)$', re.I)
SECRET = re.compile(
    r'-----BEGIN [A-Z ]*PRIVATE KEY-----|\bAKIA[0-9A-Z]{16}\b|\bsk-[A-Za-z0-9_-]{20,}|\bgh[pousr]_[A-Za-z0-9]{30,}'
    r'|\bgithub_pat_[A-Za-z0-9_]{30,}|\bxox[abprs]-[A-Za-z0-9-]{10,}|\bAIza[0-9A-Za-z_-]{35}'
    r'|\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}|[a-z]+://[^/\s:@\'"]+:[^/\s:@\'"]{6,}@'
    r'|(?i:api[_-]?key|secret|passw(?:or)?d|access[_-]?token)[\'"]?\s*[:=]\s*[\'"][^\'"\s]{12,}[\'"]')
RISK_PATH = re.compile(
    r'(auth|login|session|password|payment|billing|checkout|stripe|migrat|permission|security|crypto)'
    r'|(^|/)(package(-lock)?\.json|npm-shrinkwrap\.json|yarn\.lock|pnpm-lock\.yaml|bun\.lockb?|requirements[^/]*\.txt'
    r'|pyproject\.toml|poetry\.lock|uv\.lock|Pipfile(\.lock)?|setup\.(py|cfg)|Gemfile(\.lock)?|go\.(mod|sum)|Cargo\.(toml|lock)'
    r'|composer\.(json|lock)|pom\.xml|(build|settings)\.gradle(\.kts)?|libs\.versions\.toml|Podfile(\.lock)?|pubspec\.(yaml|lock)'
    r'|Package\.(swift|resolved)|[^/]*\.csproj|packages\.config)$', re.I)
# The home folder is closed by default: only these toolchain locations are readable by test commands.
HOME_TOOLCHAINS = ('.nvm/versions', '.volta', '.fnm', '.asdf', '.local/bin', '.local/share/mise', '.local/share/uv',
                   '.local/share/claude/versions', '.pyenv', '.rbenv', '.rustup', '.cargo/bin', '.sdkman/candidates',
                   '.bun/bin', '.deno/bin', 'go/pkg/mod', 'miniforge3', 'miniconda3', 'Library/Android/sdk',
                   'Library/Developer/Toolchains', 'Library/pnpm')
LOCALHOST = ['(allow network-bind (local ip "localhost:*"))', '(allow network-inbound (local ip "localhost:*"))',
             '(allow network-outbound (remote ip "localhost:*"))']


def git(repo, *args):
    result = subprocess.run(['git', '-c', 'core.quotepath=off', '-c', 'core.fsmonitor=false',
                             '-c', 'core.hooksPath=/dev/null', *args], cwd=repo, capture_output=True,
                            text=True, errors='replace', timeout=60)
    if result.returncode:
        raise GateError('git ' + args[0] + ' fallito: ' + result.stderr.strip()[:300])
    return result.stdout


def tracked(repo, commit='HEAD'):
    """name -> git mode, for the files of a commit. Ignored and untracked files never appear."""
    entries = git(repo, 'ls-tree', '-r', '-z', commit).split('\0')
    return {e.split('\t', 1)[1]: e.split(' ', 1)[0] for e in entries if e}


def blob(repo, commit, name):
    """Committed text of a regular, non sensitive file; None for binaries."""
    if SENSITIVE_NAME.search(name):
        raise GateError('File sensibile, non inviabile: ' + name)
    if tracked(repo, commit).get(name) not in ('100644', '100755'):
        raise GateError('Non è un file tracciato regolare: ' + name)
    text = git(repo, 'show', f'{commit}:{name}')
    return None if '\0' in text else text


def scan(text):
    """Refuse the whole packet: never send it redacted or truncated."""
    for number, line in enumerate(text.splitlines(), 1):
        if SECRET.search(line):
            raise GateError(f'Possibile segreto alla riga {number} del pacchetto: niente inviato. Rimuoverlo o escludere il file')
    return text


def risks(paths):
    return sorted(p for p in paths if RISK_PATH.search(p))


def quote(path):
    text = str(path)
    if '"' in text or '\\' in text:
        raise GateError('Percorso non supportato dalla sandbox: ' + text)
    return '"' + text + '"'


def profile(worktree, git_dir, scratch, state_home, network):
    home = Path.home().resolve()
    rules = ['(version 1)', '(allow default)', '(deny signal (target others))',
             '(deny appleevent-send)', '(deny lsopen)']
    if not network:
        rules += ['(deny network*)', *LOCALHOST]
    rules += ['(deny file-read-data (subpath %s))' % quote(p) for p in (home, '/Volumes', Path(state_home).resolve())]
    rules += ['(allow file-read-data (subpath %s))' % quote(home / name) for name in HOME_TOOLCHAINS]
    # Later rules win: the worktree and its git metadata stay readable even under a private folder.
    rules += ['(allow file-read-data (subpath %s))' % quote(p) for p in (worktree, git_dir, scratch)]
    rules += ['(deny file-write*)']
    rules += ['(allow file-write* (subpath %s))' % quote(p) for p in (worktree, scratch)]
    rules += ['(allow file-write* (subpath "/dev"))']
    # The worktree's .git decides what git executes outside the sandbox: never writable.
    rules += ['(deny file-write* (literal %s) (subpath %s))' % (quote(worktree / '.git'), quote(worktree / '.git'))]
    return '\n'.join(rules)


@contextlib.contextmanager
def sandboxed(argv, worktree, git_dir, state_home, log, network=False):
    """One approved command, sandboxed, with a minimal environment. Fails closed without sandbox-exec.
    The whole process group is killed on exit."""
    sandbox = shutil.which('sandbox-exec')
    if sandbox is None:
        raise GateError('sandbox-exec non disponibile: test non eseguiti')
    with tempfile.TemporaryDirectory(prefix='productdev-') as folder:
        scratch = Path(folder).resolve()
        env = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'LANG': os.environ.get('LANG', 'en_US.UTF-8'),
               'HOME': str(scratch), 'TMPDIR': str(scratch)}
        rules = profile(Path(worktree).resolve(), Path(git_dir).resolve(), scratch, state_home, network)
        with open(log, 'wb') as out:
            process = subprocess.Popen([sandbox, '-p', rules, *argv], cwd=worktree, env=env, stdout=out,
                                       stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
            try:
                yield process, out
            finally:
                try:
                    os.killpg(process.pid, 9)
                except (ProcessLookupError, PermissionError):
                    pass
                process.wait()


def run_command(argv, worktree, git_dir, state_home, log, network=False, timeout=900):
    started = time.time()
    with sandboxed(argv, worktree, git_dir, state_home, log, network) as (process, out):
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            code = -1
            out.write(b'\n[productdev] timeout\n')
    return {'command': argv, 'exit_code': code, 'seconds': round(time.time() - started, 1), 'network': network}


def port_open(port):
    for host in ('127.0.0.1', '::1'):
        try:
            with socket.create_connection((host, port), timeout=1):
                return True
        except OSError:
            pass
    return False


@contextlib.contextmanager
def serving(argv, port, worktree, git_dir, state_home, log, timeout=60):
    """The application under test, running in the sandbox until the browser check ends."""
    if port_open(port):
        raise GateError(f'Porta {port} già occupata: non provo un servizio che non ho avviato')
    with sandboxed(argv, worktree, git_dir, state_home, log) as (process, _):
        deadline = time.monotonic() + timeout
        while not port_open(port):
            if process.poll() is not None or time.monotonic() > deadline:
                yield False
                return
            time.sleep(0.2)
        yield True
