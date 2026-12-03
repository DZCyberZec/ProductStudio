"""Chooses the acquisition method and runs a plan. Deterministic and resumable; no model calls.

API connector when one exists; direct HTTPS for documents and static pages; the dedicated
browser only for portals and for pages that answer normally with an empty JavaScript shell.
A refusal (403, 429, anti-bot page) never moves a request to another method.
"""
import hashlib
import json
from urllib.parse import urlsplit

from gates import GateError

from . import browser, connectors, parse, strategy
from .archive import now


class Collector:
    def __init__(self, archive, bounds, fetch, browser_hosts=(), render=browser.render,
                 search_portal=browser.search_portal):
        self.session = connectors.Session(archive, bounds, fetch)
        self.archive, self.bounds, self.fetch = archive, bounds, fetch
        self.browser_hosts = {h.lower() for h in browser_hosts}
        self.render, self.search_portal = render, search_portal

    def run(self, task):
        """One plan entry: {id, connector, params[, filter_terms, max_pages]} or {id, url}."""
        if 'url' in task:
            return self.page(task['url'])
        entry = connectors.catalog().get(task['connector'])
        if entry and entry['method'] == 'manual':
            return self.manual(task['connector'], entry, task['params'])
        if entry and entry['method'] == 'browser':
            return self.portal(task['connector'], entry, task['params'])
        coverage, items = connectors.collect(self.session, task['connector'], task['params'],
                                             task.get('filter_terms', ()), task.get('max_pages'))
        for variant in task.get('variants', ())[:strategy.MAX_VARIANTS]:
            extra, more = connectors.collect(self.session, task['connector'], variant['params'],
                                             variant.get('filter_terms', task.get('filter_terms', ())),
                                             task.get('max_pages'))
            strategy.merge(coverage, items, variant, extra, more)
        return coverage, items

    def page(self, url):
        coverage = {'connector': 'page', 'source': url, 'params': {'url': url}, 'started_at': now(),
                    'status': 'failed', 'method': 'http', 'gaps': [], 'note': connectors.NO_DEMAND}
        try:
            response = self.session.request(url)
            kind = response.get('kind')
            dynamic = kind == 'html' and parse.needs_browser(
                response['body'].decode(response.get('charset') or 'utf-8', errors='replace'))
            host = (urlsplit(response['final_url']).hostname or '').lower()
            cuts = []
            if dynamic and host in self.browser_hosts and browser.ENABLED:
                response = self.render(response['final_url'], self.browser_hosts, self.bounds)
                response['request'] = {'url': url, 'body': None}
                response['raw_sha256'] = self.archive.raw(response['body'])
                coverage['method'] = 'browser'
                text = response['text']
            else:
                needs = 'Pagina forse dinamica: il browser è disabilitato o il dominio non è autorizzato: ' + host
                try:
                    text = parse.to_text(kind, response['body'], response.get('charset'), self.bounds, cuts)
                except parse.ParseError as error:
                    raise GateError(needs if dynamic else str(error)) from error
                if dynamic:
                    coverage['gaps'].append(needs + '. Archiviato solo il testo statico')
                coverage['gaps'] += cuts
            provenance = self.session.provenance(coverage['method'] + ' page', response)
            if cuts:
                provenance['truncated'] = cuts
            identity = self.archive.add(url, text, response['raw_sha256'], provenance, title=url)
            coverage['status'] = 'partial' if coverage['gaps'] else 'complete'
            return coverage, [identity]
        except (GateError, parse.ParseError) as error:
            coverage['gaps'].append(str(error))
            return coverage, []

    def manual(self, name, entry, params):
        """A source meant to be consulted by a person: recorded as a gap, never fetched."""
        coverage = connectors.new_coverage(name, entry, params, ())
        coverage['method'] = 'manual'
        coverage['stopped_because'] = 'fonte da consultare manualmente'
        coverage['gaps'].append('Non acquisita automaticamente: consultare ' + entry['manual_url'] + ' a mano o tramite '
                                'un\'interfaccia ufficialmente autorizzata. Nessun dato di questa fonte è nelle prove')
        coverage['status'] = 'not_queried'
        return coverage, []

    def portal(self, name, entry, params):
        connectors.check_params(entry, params)
        coverage = connectors.new_coverage(name, entry, params, ())
        coverage['method'] = 'browser'
        recipe, value = entry['recipe'], params[entry['recipe']['value_param']]
        try:
            found = self.search_portal(recipe, entry['url'], set(entry['hosts']), value, self.bounds)
        except GateError as error:
            coverage['stopped_because'] = str(error)
            coverage['gaps'].append('Interrogazione fallita o interrotta: ' + str(error))
            return coverage, []
        raw = self.archive.raw(found['body'])
        provenance = {'method': 'browser portal', 'status': 200, 'final_url': found['url'],
                      'fetched_at': found['fetched_at'], 'redirects': [],
                      'request': {'url': entry['url'], 'body': {recipe['field_heading']: value}},
                      'raw_sha256': raw, 'connector': name}
        items, seen = [], set()
        column = found['head'].index(recipe['id'])
        for row in found['rows']:
            record = dict(zip(found['head'], row))
            identity = row[column]
            if identity in seen:
                coverage['duplicates'] += 1
                continue
            seen.add(identity)
            items.append(self.archive.add(entry['url'], parse.record_line(record), raw,
                                          dict(provenance, record_id=identity), title=f'{name} {identity}'))
        total = found['total']
        if found.get('rows_without_exact_phrase'):
            coverage['caveats'] = coverage['caveats'] + [
                f'{found["rows_without_exact_phrase"]} righe contengono le parole cercate ma non la frase esatta.']
        coverage.update(pages=1, total_reported=total, records_retrieved=len(found['rows']),
                        records_kept=len(items), value_reported=found['value'],
                        stopped_because='tabella visibile letta')
        if total is None:
            coverage['gaps'].append('Il portale non ha mostrato un totale leggibile')
        elif total > len(seen):
            coverage['gaps'].append(f'Il portale mostra {len(seen)} righe su {total}: le altre non sono state lette')
        coverage['status'] = 'partial' if coverage['gaps'] else 'complete'
        summary = (f'Interrogazione {name} {recipe["field_heading"]}={value} | totale dichiarato: {total} | '
                   f'valore dichiarato: {found["value"]} | righe lette: {len(seen)} | copertura: {coverage["status"]}')
        coverage['summary_item'] = self.archive.add(entry['url'], summary, raw, provenance, title=name + ' riepilogo query')
        return coverage, items + [coverage['summary_item']]


def task_key(task):
    return hashlib.sha256(json.dumps(task, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def run_plan(collector, tasks, folder):
    """Each task is persisted when it ends: a restart repeats only what never finished."""
    folder.mkdir(parents=True, exist_ok=True)
    results = []
    for task in tasks:
        path = folder / f'{task["id"]}-{task_key(task)}.json'
        if path.is_file():
            results.append(json.loads(path.read_text()))
            continue
        coverage, items = collector.run(task)
        result = {'task': task, 'coverage': coverage, 'items': list(dict.fromkeys(items)), 'finished_at': now()}
        with path.open('x') as stream:
            json.dump(result, stream, ensure_ascii=False, indent=2)
        results.append(result)
    return results
