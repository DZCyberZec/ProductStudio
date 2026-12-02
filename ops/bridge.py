"""Subscription-only local CLI adapter. Models return text; only the runner writes files."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
PERMISSION_ARGS = ['-c', 'permissions.productlab.filesystem={":minimal"="read",":workspace_roots"="read","/opt/homebrew"="read","/private/tmp"="deny","/private/var/folders"="deny"}',
                   '-c', 'permissions.productlab.network.enabled=false']


class RateLimitError(RuntimeError):
    pass


class CallTimeout(RuntimeError):
    pass


class BudgetExceeded(RuntimeError):
    pass


TIMEOUT_REASON = 'Timeout: checkpoint, nessun retry automatico'
BUDGET_REASON = 'Budget di chiamate web esaurito: processo fermato'
HEARTBEAT_SECONDS = 30
WATCH_SECONDS = 1


def timeout_for(role, research):
    """Seconds allowed per role; web research has its own limit."""
    limits = json.loads(Path(__file__).with_name('timeouts.json').read_text())
    value = limits['research' if research else role]
    if type(value) is not int or not 0 < value <= 3600:
        raise ValueError('Timeout non valido in ops/timeouts.json')
    return value


def clock(seconds):
    return f'{int(seconds) // 60:02}:{int(seconds) % 60:02}'


@contextlib.contextmanager
def progress(role, research, limit):
    """Local terminal indicator only: no model calls, silent when output is captured."""
    stream, done, started = sys.stderr, threading.Event(), time.monotonic()

    def report():
        while not done.wait(HEARTBEAT_SECONDS):
            print(f'[in corso] ruolo {role}, fase {"ricerca web" if research else "generazione"}, '
                  f'trascorso {clock(time.monotonic() - started)} / {clock(limit)}', file=stream, flush=True)

    thread = threading.Thread(target=report, daemon=True)
    if stream.isatty():
        thread.start()
    try:
        yield
    finally:
        done.set()
        if thread.is_alive():
            thread.join()


def web_calls(lines):
    """Distinct web tool uses seen in a Claude event stream."""
    seen = set()
    for line in lines:
        try:
            content = json.loads(line).get('message', {}).get('content', [])
        except (ValueError, AttributeError):
            continue
        for block in content if isinstance(content, list) else []:
            if isinstance(block, dict) and block.get('type') == 'tool_use' and block.get('name') in ('WebSearch', 'WebFetch'):
                seen.add(block.get('id'))
    return len(seen)


def watched(process, prompt, seconds, out_path, err_path, web_limit):
    """Wait for a research process whose output goes to disk, enforcing time and web-call limits."""
    def feed():
        try:
            process.stdin.write(prompt)
            process.stdin.close()
        except (BrokenPipeError, ValueError):
            pass

    writer = threading.Thread(target=feed, daemon=True)
    writer.start()
    deadline = time.monotonic() + seconds
    stop = None
    try:
        while stop is None:
            # The child is still writing: the last bytes may be half of a multibyte character.
            if web_calls(out_path.read_bytes().decode(errors='replace').splitlines()) > web_limit:
                stop = BudgetExceeded(BUDGET_REASON)
            elif process.poll() is not None:
                break
            elif time.monotonic() >= deadline:
                stop = CallTimeout(TIMEOUT_REASON)
            else:
                time.sleep(WATCH_SECONDS)
    finally:
        # No exit path may leave a model process spending quota.
        if process.poll() is None:
            process.kill()
        process.wait()
        writer.join(timeout=5)
    return out_path.read_text(), err_path.read_text(), stop


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    temp.replace(path)


def environment():
    env = dict(os.environ)
    for key in list(env):
        if key.startswith(('ANTHROPIC_', 'OPENAI_', 'AZURE_', 'AWS_', 'GOOGLE_',
                           'CLAUDE_CODE_USE_', 'CODEX_API_')) or key in (
                'CLAUDE_CODE_OAUTH_TOKEN', 'CLAUDE_CONFIG_DIR', 'CLAUDECODE'):
            del env[key]
    return env


def command(provider, model, effort, research=False, output_schema=None):
    if provider == 'codex':
        args = ['codex', 'exec', '--ignore-user-config', '--ephemeral', '--json',
                '--model', model, '-c', 'default_permissions="productlab"',
                '-c', 'approval_policy="on-request"',
                '-c', 'forced_login_method="chatgpt"',
                '-c', 'model_instructions_file=' + json.dumps(str(ROOT / 'ops/agent-instructions.md')),
                '-c', 'model_reasoning_effort=' + json.dumps(effort),
                '-c', 'project_doc_max_bytes=0', '-c', 'web_search="disabled"',
                '-c', 'suppress_unstable_features_warning=true',
                '-c', 'features.skip_host_skill_discovery=true']
        for feature in ('shell_tool', 'shell_snapshot', 'apps', 'plugins',
                        'multi_agent', 'multi_agent_v2', 'computer_use',
                        'browser_use', 'browser_use_external', 'view_image',
                        'goals', 'sleep_tool', 'skill_search'):
            args += ['-c', 'features.' + feature + '=false']
        if output_schema is not None:
            args += ['--output-schema', str(output_schema)]
        return args + PERMISSION_ARGS + ['-']
    if provider == 'claude':
        args = ['claude', '--print', '--output-format', 'stream-json' if research else 'json', '--model', model,
                '--effort', effort, '--restricted', '--tools', 'WebSearch,WebFetch' if research else '',
                '--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}',
                '--setting-sources', '', '--settings', '{"forceLoginMethod":"claudeai"}',
                '--permission-mode', 'manual', '--permission-prompts', 'none',
                '--disable-slash-commands']
        if output_schema is not None:
            args += ['--json-schema', Path(output_schema).read_text()]
        return args + ['--verbose', '--allowedTools', 'WebSearch,WebFetch'] if research else args
    raise ValueError('Provider non autorizzato')


def authenticate():
    env = environment()
    c = subprocess.run(['claude', 'auth', 'status'], env=env, text=True,
                       capture_output=True, check=True, timeout=30)
    account = json.loads(c.stdout)
    if not (account.get('loggedIn') and account.get('authMethod') == 'claude.ai'
            and account.get('planTier') == 'max_5x'):
        raise RuntimeError('Claude Max 5x ufficiale non verificato')
    d = subprocess.run(['codex', 'login', 'status'], env=env, text=True,
                       capture_output=True, timeout=30)
    if d.returncode or 'using ChatGPT' not in d.stdout + d.stderr:
        raise RuntimeError('Login Codex ChatGPT non verificato')
    return {'claude': {k: account[k] for k in ('authMethod', 'planTier')},
            'codex': 'ChatGPT', 'paid_api_environment_removed': True}


def rate_limited(provider, events, stderr, exit_code):
    errors = []
    for event in events:
        if provider == 'codex' and event.get('type') in ('error', 'turn.failed'):
            errors.append(event.get('error', event.get('message', '')))
        elif provider == 'claude' and event.get('is_error') is True:
            errors.extend([event.get('errors', []), event.get('result', '')])
        elif event.get('type') == 'rate_limit_event' and event.get('rate_limit_info', {}).get('status') == 'rejected':
            return True
    pattern = r'rate[_ -]?limit|usage[_ -]?limit|(?:hit|reached) your (?:usage )?limit|quota[_ -]?(?:exceeded|exhausted)|insufficient_quota|too many requests|API Error: 429'
    if any(re.search(pattern, json.dumps(error), re.I) for error in errors):
        return True
    return bool(exit_code and any(re.match(r'\s*(?:Error:|API Error:)\s*.*(?:429|rate[_ -]?limit|usage[_ -]?limit|quota)', line, re.I)
                                 for line in stderr.splitlines()))


def claude_tool_calls(events, structured=False):
    calls = []
    completed = {}
    for event in events:
        for block in event.get('message', {}).get('content', []):
            if isinstance(block, dict) and block.get('type') == 'tool_result':
                completed[block.get('tool_use_id')] = not block.get('is_error', False)
    for event in events:
        if event.get('type') != 'assistant':
            continue
        for block in event.get('message', {}).get('content', []):
            if block.get('type') != 'tool_use':
                continue
            name = block.get('name')
            if structured and name == 'StructuredOutput':
                continue
            if name not in ('WebSearch', 'WebFetch'):
                raise RuntimeError('Uso tool non web inatteso')
            inputs = block.get('input', {})
            calls.append({'name': name, 'succeeded': completed.get(block.get('id'), False),
                          **{key: inputs[key] for key in ('url', 'query')
                                         if isinstance(inputs.get(key), str)}})
    return calls


def validate_output(text, validator):
    if validator is not None:
        error = next(validator.iter_errors(json.loads(text)), None)
        if error is not None:
            raise ValueError('Risposta originale non conforme allo schema: ' + error.message)


def call(folder, role, provider, prompt, model, effort, research=False, output_schema=None, web_limit=None):
    """Never replay a submitted call, including calls interrupted by a process crash."""
    if role not in ('strategy', 'execution', 'review'):
        raise ValueError('Ruolo non autorizzato')
    schema_path = Path(output_schema).resolve() if output_schema is not None else None
    schema_hash = None
    validator = None
    if schema_path is not None:
        try:
            import jsonschema
        except ImportError as error:
            raise RuntimeError('Validazione schema richiede il pacchetto jsonschema (pip install jsonschema)') from error
        schema_bytes = schema_path.read_bytes()
        schema_hash = hashlib.sha256(schema_bytes).hexdigest()
        schema = json.loads(schema_bytes)
        try:
            jsonschema.Draft202012Validator.check_schema(schema)
        except jsonschema.exceptions.SchemaError as error:
            raise ValueError('Schema di output non valido: ' + error.message) from error
        validator = jsonschema.Draft202012Validator(schema)
    args = command(provider, model, effort, research, schema_path)
    instructions_path = ROOT / 'ops/agent-instructions.md' if provider == 'codex' else None
    instructions_hash = digest(instructions_path.read_text()) if instructions_path is not None else None
    limit = timeout_for(role, research)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (role + '.receipt.json')
    receipt = {'role': role, 'provider': provider, 'model': model, 'effort': effort,
               'research': research, 'input_sha256': digest(prompt), 'status': 'submitted', 'argv': args,
               'output_schema_path': str(schema_path) if schema_path is not None else None,
               'output_schema_sha256': schema_hash,
               'instructions_sha256': instructions_hash,
               'prompt_chars': len(prompt), 'prompt_bytes': len(prompt.encode()),
               'prompt_tokens': None, 'prompt_token_source': 'CLI does not isolate user-prompt tokens',
               'orca_terminal': os.environ.get('ORCA_TERMINAL_HANDLE'),
               'started_at': time.time(), 'api_spend_usd': 0, 'timeout_seconds': limit}
    try:
        with target.open('x') as stream:
            json.dump(receipt, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError:
        receipt = json.loads(target.read_text())
        if (receipt['input_sha256'] != digest(prompt) or receipt.get('role') != role
                or receipt.get('provider') != provider or receipt.get('model') != model
                or receipt.get('effort') != effort or receipt.get('research', False) != research
                or receipt.get('output_schema_path') != (str(schema_path) if schema_path is not None else None)
                or receipt.get('output_schema_sha256') != schema_hash
                or receipt.get('instructions_sha256') != instructions_hash):
            raise RuntimeError('Input cambiato: replay rifiutato')
        if receipt['status'] == 'rate_limited':
            raise RateLimitError('Checkpoint rate limit: ripresa esplicita con nuovo tentativo')
        if receipt['status'] != 'completed':
            raise RuntimeError('Checkpoint chiamata sospesa: nessun reinvio automatico')
        result = (folder / (role + '.txt')).read_text()
        if digest(result) != receipt['output_sha256']:
            raise RuntimeError('Output alterato')
        validate_output(result, validator)
        return result, receipt
    try:
        (folder / (role + '.input.txt')).write_text(prompt)
        monitored = research and web_limit is not None
        out_path, err_path = folder / (role + '.events.jsonl'), folder / (role + '.stderr.txt')
        if monitored:
            # Output goes straight to disk: partial evidence survives and web calls can be counted live.
            with out_path.open('x') as out, err_path.open('x') as err:
                process = subprocess.Popen(args, cwd=folder, env=environment(),
                                           stdin=subprocess.PIPE, stdout=out, stderr=err, text=True)
                receipt['pid'] = process.pid
                receipt['web_limit'] = web_limit
                save(target, receipt)
                with progress(role, research, limit):
                    stdout, stderr, stop = watched(process, prompt, limit, out_path, err_path, web_limit)
        else:
            process = subprocess.Popen(args, cwd=folder, env=environment(),
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, text=True)
            receipt['pid'] = process.pid
            save(target, receipt)
            stop = None
            try:
                with progress(role, research, limit):
                    stdout, stderr = process.communicate(prompt, timeout=limit)
            except subprocess.TimeoutExpired:
                process.kill()
                stdout, stderr = process.communicate()
                stop = CallTimeout(TIMEOUT_REASON)
        if stop is not None:
            out_path.write_text(stdout)
            err_path.write_text(stderr)
            receipt['exit_code'] = process.returncode
            receipt['timed_out'] = isinstance(stop, CallTimeout)
            raise stop
        (folder / (role + '.events.jsonl')).write_text(stdout)
        (folder / (role + '.stderr.txt')).write_text(stderr)
        receipt['exit_code'] = process.returncode
        try:
            events = ([json.loads(line) for line in stdout.splitlines() if line.strip()]
                      if provider == 'codex' or research else [json.loads(stdout)])
        except ValueError:
            if rate_limited(provider, [], stderr, process.returncode):
                raise RateLimitError('Limite di utilizzo CLI: checkpoint salvato')
            raise
        if rate_limited(provider, events, stderr, process.returncode):
            raise RateLimitError('Limite di utilizzo CLI: checkpoint salvato')
        if process.returncode:
            raise RuntimeError('CLI fallita; consultare prova locale')
        if provider == 'codex':
            receipt['session_id'] = next(e['thread_id'] for e in events
                                         if e['type'] == 'thread.started')
            if not any(e['type'] == 'turn.completed' for e in events):
                raise RuntimeError('Turno Codex incompleto')
            items = [e['item'] for e in events if e['type'] == 'item.completed']
            warnings = [i for i in items if i['type'] == 'error' and
                        i.get('message', '').startswith('Under-development features enabled:')]
            receipt['diagnostic_warnings'] = [i['message'] for i in warnings]
            if any(i['type'] not in ('agent_message', 'reasoning') and i not in warnings for i in items):
                raise RuntimeError('Uso tool inatteso: gate rifiutato')
            result = '\n'.join(i['text'] for i in items if i['type'] == 'agent_message')
            receipt['usage'] = next(e['usage'] for e in events if e['type'] == 'turn.completed')
            receipt['cli_input_tokens'] = receipt['usage'].get('input_tokens')
            receipt['model_evidence'] = 'explicit CLI model/effort; completed response, no fallback configured'
        else:
            receipt['tool_calls'] = claude_tool_calls(events, structured=schema_path is not None)
            if receipt['tool_calls'] and not research:
                raise RuntimeError('Uso tool inatteso nel collaudo')
            event = next(e for e in reversed(events) if e.get('type') == 'result' or 'subtype' in e)
            if event.get('is_error') or event.get('subtype') != 'success':
                raise RuntimeError('Claude non completato')
            if event.get('permission_denials'):
                raise RuntimeError('Claude ha richiesto tool non consentiti')
            receipt['session_id'] = event['session_id']
            receipt['actual_models'] = list(event.get('modelUsage', {}))
            receipt['model_usage'] = event.get('modelUsage', {})
            receipt['usage'] = event.get('usage')
            usage = receipt['usage'] or {}
            receipt['cli_input_tokens'] = (sum(usage.get(key, 0) for key in (
                'input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens'))
                if 'input_tokens' in usage else None)
            receipt['provider_usage_cost_estimate_usd'] = event.get('total_cost_usd')
            if schema_path is not None:
                if 'structured_output' not in event:
                    raise ValueError('Claude non ha restituito structured_output nativo')
                result = json.dumps(event['structured_output'], ensure_ascii=False)
                receipt['output_transport'] = 'structured_output'
            else:
                result = event['result']
        if not result.strip():
            raise RuntimeError('Risultato vuoto')
        (folder / (role + '.txt')).write_text(result)
        receipt['output_sha256'] = digest(result)
        validate_output(result, validator)
        receipt.update(status='completed', finished_at=time.time())
        save(target, receipt)
        return result, receipt
    except (OSError, RuntimeError, ValueError, KeyError, StopIteration) as error:
        receipt.update(status='rate_limited' if isinstance(error, RateLimitError) else 'checkpoint', reason=str(error))
        save(target, receipt)
        raise


def object_response(text):
    stripped = text.strip()
    if stripped.startswith('```json') and stripped.endswith('```'):
        stripped = stripped[7:-3].strip()
    result = json.loads(stripped)
    if not isinstance(result, dict):
        raise ValueError('Risposta JSON deve essere un oggetto')
    return result
