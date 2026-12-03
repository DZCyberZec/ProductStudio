"""AliasMode as a dedicated, restricted research browser, driven by the engine and never by a model.

The MCP server offers 53 tools; only the ones listed here can be called. Every script run in a
page is written here. Hosts must be authorized: a page could otherwise drive the browser to local
services of the local machine.
A site that refuses access is a recorded gap: no retry, proxy, new identity or other workaround.
"""
import json
import os
from pathlib import Path
import re
import select
import subprocess
import time
from urllib.parse import urlsplit

from gates import GateError

from . import parse
from .archive import now

HELPER = '/Applications/AliasMode.app/Contents/MacOS/aliasmode-mcp'
PROFILE = 'ProductLab Research'
ALLOWED_TOOLS = frozenset({'aliasmode_profiles_list', 'aliasmode_browser_open', 'aliasmode_browser_close',
                           'browser_navigate', 'browser_snapshot', 'browser_type', 'browser_press_key',
                           'browser_click', 'browser_evaluate'})
BLOCKED = re.compile(r'request rejected|access denied|captcha|verify (that )?you are (a )?human|just a moment|'
                     r'403 forbidden|too many requests|accesso negato', re.I)
CALL_SECONDS = 90
# Automatic browsing stays off. A page loaded in the browser could reach local services and private networks,
# and the engine can neither intercept nor block those requests (browser_run_code fails on Firefox, no
# network-level confinement is available). Turn on only with a confinement that is demonstrated.
ENABLED = False

READ_PAGE = '''() => JSON.stringify({url: location.href, title: document.title,
  text: (document.body ? document.body.innerText : "").slice(0, %d),
  html: document.documentElement.outerHTML.slice(0, %d)})'''
READ_TABLE = '''() => { const wanted = %s;
  const cells = r => [...r.cells].map(c => c.innerText.replace(/\\s+/g, " ").trim());
  const tables = [...document.querySelectorAll("table")];
  for (let i = 0; i < tables.length; i++) {
    const head = tables[i].rows[0] ? cells(tables[i].rows[0]) : [];
    if (wanted.every((w, n) => head[n] === w)) {
      let rows = [...tables[i].rows].slice(1);
      if (!rows.length && tables[i + 1]) rows = [...tables[i + 1].rows];
      return JSON.stringify({head: head, rows: rows.slice(0, %d).map(cells).filter(r => r.length === head.length)});
    }
  }
  return JSON.stringify({head: null, rows: []}); }'''


class Browser:
    """One MCP session over stdio. The helper starts the desktop app if needed."""

    def __init__(self, helper=HELPER, profile=PROFILE, command=None):
        self.command = command or [helper, 'serve']
        self.profile_name, self.profile_id = profile, None
        self.process, self.buffer, self.number = None, b'', 0

    def __enter__(self):
        if not ENABLED:
            raise GateError('Browser automatico disabilitato: nessun confinamento effettivo verso servizi locali e reti private')
        env = {'HOME': os.environ.get('HOME', ''), 'PATH': '/usr/bin:/bin'}  # no keys or tokens reach it
        try:
            self.process = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=subprocess.DEVNULL, env=env)
        except OSError as error:
            raise GateError('AliasMode non disponibile') from error
        try:
            self._rpc('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {},
                                     'clientInfo': {'name': 'research-acquisition', 'version': '1'}})
            self._send({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
            self.profile_id = self._isolated_profile()
            self.tool('aliasmode_browser_open', {'profileId': self.profile_id, 'headless': True})
        except BaseException:
            self._stop()
            raise
        return self

    def __exit__(self, *exc):
        try:
            if self.profile_id:
                self.tool('aliasmode_browser_close', {'profileId': self.profile_id})
        except GateError:
            pass
        finally:
            self._stop()

    def _stop(self):
        if self.process is None:
            return
        try:
            self.process.stdin.close()
            self.process.wait(10)
        except (OSError, subprocess.TimeoutExpired):
            self.process.kill()
            self.process.wait()
        self.process.stdout.close()
        self.process = None

    def _send(self, message):
        try:
            self.process.stdin.write((json.dumps(message) + '\n').encode())
            self.process.stdin.flush()
        except OSError as error:
            raise GateError('AliasMode ha chiuso la connessione') from error

    def _rpc(self, method, params):
        self.number += 1
        self._send({'jsonrpc': '2.0', 'id': self.number, 'method': method, 'params': params})
        deadline = time.monotonic() + CALL_SECONDS
        while time.monotonic() < deadline:
            while b'\n' in self.buffer:
                line, self.buffer = self.buffer.split(b'\n', 1)
                try:
                    reply = json.loads(line)
                except ValueError:
                    continue
                if reply.get('id') == self.number:
                    if 'error' in reply:
                        raise GateError('AliasMode ha rifiutato la richiesta ' + method)
                    return reply['result']
            if select.select([self.process.stdout], [], [], 0.5)[0]:
                chunk = os.read(self.process.stdout.fileno(), 65536)
                if not chunk:
                    break
                self.buffer += chunk
        raise GateError('AliasMode non ha risposto in tempo')

    def tool(self, name, arguments=None):
        if name not in ALLOWED_TOOLS:
            raise GateError('Strumento browser non autorizzato: ' + name)
        result = self._rpc('tools/call', {'name': name, 'arguments': arguments or {}})
        text = '\n'.join(c.get('text', '') for c in result.get('content', []) if c.get('type') == 'text')
        if result.get('isError'):
            raise GateError(f'Strumento browser {name} fallito: {text[:200]}')
        return text

    def _isolated_profile(self):
        """The dedicated profile must already exist and carry no proxy; the engine never edits profiles."""
        try:
            found = [p for p in json.loads(self.tool('aliasmode_profiles_list'))['profiles']
                     if p.get('name') == self.profile_name]
        except (ValueError, KeyError, TypeError) as error:
            raise GateError('Elenco profili AliasMode non leggibile') from error
        if len(found) != 1:
            raise GateError(f'Serve un solo profilo AliasMode "{self.profile_name}"')
        if found[0].get('proxy'):
            raise GateError('Il profilo di ricerca ha un proxy: non autorizzato')
        return found[0]['id']

    def evaluate(self, script):
        """Run one engine-owned script that returns a JSON string."""
        output = self.tool('browser_evaluate', {'function': script})
        match = re.search(r'^### Result\n(".*")$', output, re.M)
        try:
            return json.loads(json.loads(match.group(1)))
        except (AttributeError, ValueError) as error:
            raise GateError('Risultato del browser non leggibile') from error

    def reference(self, pattern, after=None):
        snapshot = self.tool('browser_snapshot')
        if after is not None:
            if after not in snapshot:
                raise GateError('Elemento della pagina non trovato: ' + after)
            snapshot = snapshot[snapshot.index(after):][:2000]
        match = re.search(pattern + r'[^\n]*\[ref=(e\d+)\]', snapshot)
        if not match:
            raise GateError('Elemento della pagina non trovato')
        return match.group(1)

    def read(self, hosts, limit):
        page = self.evaluate(READ_PAGE % (limit, limit + 1))
        require_host(page['url'], hosts)
        if BLOCKED.search(page['title']) or (len(page['text']) < 3000 and BLOCKED.search(page['text'])):
            raise GateError('Accesso rifiutato dal sito: lacuna registrata, nessun altro tentativo')
        return page

    def open(self, url, hosts, limit, ready_text=None, settle=15):
        require_host(url, hosts)
        self.tool('browser_navigate', {'url': url})
        deadline = time.monotonic() + max(settle, 1) * 3
        while True:
            time.sleep(min(settle, 3))
            page = self.read(hosts, limit)
            ready = ready_text in page['text'] if ready_text else len(parse.html_page(page['html'])[0]) >= 400
            if ready or time.monotonic() >= deadline:
                break
        if ready_text and not ready:
            raise GateError('La pagina non ha mostrato il contenuto atteso')
        return page


def require_host(url, hosts):
    from sources import public_address, public_url  # shared SSRF rules, imported late to keep one direction
    clean, host = public_url(url)
    if host not in hosts:
        raise GateError('Dominio non autorizzato per il browser: ' + host)
    public_address(host)
    return clean


def render(url, hosts, bounds, browser=Browser):
    """A dynamic page as the same kind of result HTTP acquisition returns."""
    limit = bounds['bytes_per_response']['html']
    with browser() as session:
        page = session.open(url, hosts, limit)
    body = page['html'].encode()
    if len(body) > limit:
        raise GateError(f'Fonte oltre limite di {limit} byte per html')
    text = parse.html_page(page['html'])[0]
    if not text:
        raise GateError('Pagina vuota anche nel browser')
    return {'status': 200, 'final_url': page['url'], 'fetched_at': now(), 'redirects': [], 'body': body,
            'text': text, 'kind': 'html', 'content_type': 'text/html', 'charset': 'utf-8'}


def metric(text, label):
    """The value a dashboard shows under a title: the last of the numeric lines that follow it."""
    lines = [line.strip() for line in text.split('\n')]
    if label not in lines:
        return None
    value = None
    for line in lines[lines.index(label) + 1:]:
        if not re.fullmatch(r'[€$]?\s?[\d.,]+', line):
            break
        value = line
    return value


def search_portal(recipe, url, hosts, value, bounds, browser=Browser):
    """Use a portal's own search form once, like a visitor, and read the result table."""
    limit = bounds['bytes_per_response']['html']
    with browser() as session:
        session.open(url, hosts, limit, recipe['ready_text'], recipe['settle_seconds'])
        time.sleep(recipe['settle_seconds'])
        field = session.reference(r'combobox', after=f'heading "{recipe["field_heading"]}"')
        session.tool('browser_type', {'element': recipe['field_heading'], 'ref': field, 'text': value, 'slowly': True})
        time.sleep(3)
        for key in ('Enter', 'Escape'):
            session.tool('browser_press_key', {'key': key})
            time.sleep(1)
        button = session.reference(re.escape(f'button "{recipe["apply_button"]}"'))
        session.tool('browser_click', {'element': recipe['apply_button'], 'ref': button})
        script = READ_TABLE % (json.dumps(recipe['table_header']), bounds['research_records'])
        table, previous = None, None
        for _ in range(6):
            time.sleep(recipe['result_seconds'] if table is None else 5)
            table = session.evaluate(script)
            signature = json.dumps(table['rows'])
            if table['head'] and signature == previous:
                break
            previous = signature
        page = session.read(hosts, limit)
    if not table or not table['head']:
        raise GateError('Tabella dei risultati non trovata')
    column = table['head'].index(recipe['match_column'])
    # Portals match words, not phrases: every searched word must still be in every row.
    words = value.casefold().split()
    if any(not all(w in r[column].casefold() for w in words) for r in table['rows']):
        raise GateError('Filtro del portale non applicato: righe che non contengono le parole cercate')
    loose = sum(value.casefold() not in r[column].casefold() for r in table['rows'])
    if json.loads(signature) != json.loads(previous):
        raise GateError('Risultati del portale non stabili')
    total = metric(page['text'], recipe['total_label'])
    return {'url': page['url'], 'fetched_at': now(), 'head': table['head'], 'rows': table['rows'],
            'total': int(total.replace('.', '')) if total else None, 'rows_without_exact_phrase': loose,
            'value': metric(page['text'], recipe['value_label']),
            'body': json.dumps({'term': value, 'url': page['url'], 'table': table, 'page_text': page['text']},
                               ensure_ascii=False).encode(), 'host': urlsplit(page['url']).hostname}
