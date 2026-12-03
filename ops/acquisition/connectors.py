"""Declarative public-data connectors: one pagination engine, one coverage ledger, no model calls.

The catalog is data. Adding a portal means adding an entry, not code.
"""
import hashlib
import json
from pathlib import Path
import re
import time
from urllib.parse import quote

from gates import GateError

from . import parse
from .archive import now

NO_DEMAND = 'Zero risultati significa che questa interrogazione non ha trovato nulla, non che la domanda non esista.'
PAUSE_SECONDS = 0.3
EU = frozenset('AT BE BG HR CY CZ DK EE FI FR DE GR HU IE IT LV LT LU MT NL PL PT RO SK SI ES SE'.split())
PLACEHOLDER = re.compile(r'\{([A-Za-z0-9_-]+)\}')


def catalog(path=None):
    return json.loads((path or Path(__file__).with_name('catalog.json')).read_text())


def describe(tags=(), territory=None):
    """What a plan author reads before choosing the primary data sources of a sector."""
    found = []
    for name, entry in catalog().items():
        if tags and not set(tags) & set(entry['tags']):
            continue
        wanted = {territory, 'storefront'} | ({'EU'} if territory in EU else set())
        if territory and not wanted & set(entry['territories']):
            continue
        found.append({'id': name, **{k: entry[k] for k in ('title', 'method', 'tags', 'territories', 'params', 'caveats')}})
    return found


def pick(record, path):
    for key in path.split('.'):
        record = record.get(key) if isinstance(record, dict) else None
    return record


def fill(template, values):
    """A whole-string placeholder keeps the value's type; nothing else is ever interpreted."""
    if isinstance(template, dict):
        return {k: fill(v, values) for k, v in template.items()}
    if isinstance(template, list):
        return [fill(v, values) for v in template]
    if isinstance(template, str):
        whole = PLACEHOLDER.fullmatch(template)
        if whole:
            return values[whole.group(1)]
    return template


def fill_url(template, values):
    return PLACEHOLDER.sub(lambda m: quote(str(values[m.group(1)]), safe=','), template)


def language_pick(value, languages):
    """Multilingual maps keep only the preferred languages: the same text is not repeated 24 times."""
    if isinstance(value, dict) and value and all(len(k) == 3 for k in value):
        chosen = {k: value[k] for k in languages if k in value}
        return list(chosen.values()) or [next(iter(value.values()))]
    return value


def project(entry, record):
    fields = entry['fields']
    pairs = fields.items() if isinstance(fields, dict) else ((f, f) for f in fields)
    return {name: language_pick(pick(record, path) if isinstance(fields, dict) else record.get(path),
                                entry.get('languages', [])) for name, path in pairs}


def check_params(entry, params):
    wanted = set(entry['params'])
    if not isinstance(params, dict) or set(params) != wanted:
        raise GateError('Parametri del connettore diversi da: ' + ', '.join(sorted(wanted)))
    for key, value in params.items():
        values = value if isinstance(value, list) else [value]
        if not values or any(not isinstance(v, str) or not v.strip() or len(v) > 2000 for v in values):
            raise GateError('Parametro del connettore non valido: ' + key)
        if '{' + key + '}' in entry.get('request', {}).get('url', '') \
                and re.fullmatch(r'country|id|ids|sort', key) and not re.fullmatch(r'[A-Za-z0-9,]+', str(value)):
            raise GateError('Parametro del connettore non valido: ' + key)


def keep(record_text, terms):
    folded = record_text.casefold()
    return not terms or any(t.casefold() in folded for t in terms)


def request_key(url, body):
    return hashlib.sha256(json.dumps([url, body], sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class Session:
    """Budgets and cache shared by every acquisition of one research unit."""

    def __init__(self, archive, bounds, fetch):
        self.archive, self.bounds, self.fetch = archive, bounds, fetch
        self.cached = 0
        spent = archive.usage()  # persisted: a restart resumes with what is already used
        self.requests, self.bytes, self.records = spent['requests'], spent['bytes'], spent['records']

    def request(self, url, body=None):
        key = request_key(url, body)
        previous = self.archive.response(key)
        if previous:
            self.cached += 1
            return dict(previous, cached=True)
        if self.requests >= self.bounds['research_requests']:
            raise GateError('Budget di richieste di acquisizione esaurito')
        if self.bytes >= self.bounds['research_total_bytes']:
            raise GateError('Budget di byte di acquisizione esaurito')
        self.requests += 1
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
        response = self.fetch(url, data=data, headers={'Content-Type': 'application/json'} if data else None,
                              text=False)
        self.bytes += len(response['body'])
        response['request'] = {'url': url, 'body': body}
        response['raw_sha256'] = self.archive.remember(key, response)
        return response

    def provenance(self, method, response):
        return {'method': method, 'status': response['status'], 'final_url': response['final_url'],
                'fetched_at': response['fetched_at'], 'redirects': response['redirects'],
                'request': response['request'], 'raw_sha256': response['raw_sha256']}


def new_coverage(name, entry, params, terms):
    return {'connector': name, 'source': entry['title'], 'territories': entry['territories'], 'params': params,
            'filter_terms': list(terms), 'started_at': now(), 'pages': 0, 'total_reported': None,
            'records_retrieved': 0, 'duplicates': 0, 'records_kept': 0, 'excluded_by_filter': [],
            'status': 'failed', 'stopped_because': None, 'gaps': [], 'caveats': entry['caveats'], 'note': NO_DEMAND}


def collect(session, name, params, terms=(), max_pages=None):
    """Run one query to the end of its results or to an explicit limit. Returns (coverage, item ids)."""
    entry = catalog().get(name)
    if entry is None or entry['method'] != 'api':
        raise GateError('Connettore API sconosciuto: ' + str(name))
    check_params(entry, params)
    coverage = new_coverage(name, entry, params, terms)
    paging = entry['pagination']
    size = paging.get('page_size', 0)
    limit = min(max_pages or session.bounds['pages_per_query'], session.bounds['pages_per_query'],
                paging.get('max_pages', session.bounds['pages_per_query']))
    seen, items, page, first = set(), [], 1, None
    try:
        if 'count' in entry:
            counted = session.request(entry['count']['url'], fill(entry['count']['body'], params))
            coverage['total_reported'] = pick(parse.load_json(counted['body']), entry['count']['path'])
        while True:
            values = dict(params, page=page, page_size=size, offset=(page - 1) * size)
            url = fill_url(entry['request']['url'], values)
            body = fill(entry['request']['body'], values) if 'body' in entry['request'] else None
            response = session.request(url, body)
            first = first or response
            data = parse.load_json(response['body'], response.get('charset'))
            records = pick(data, entry['records'])
            records = [records] if isinstance(records, dict) else (records or [])
            if not isinstance(records, list) or not isinstance(data, dict):
                raise GateError('Risposta del connettore con struttura inattesa')
            coverage['pages'] += 1
            if 'total' in entry:
                coverage['total_reported'] = pick(data, entry['total'])
            if entry.get('partial_flag') and data.get(entry['partial_flag']):
                coverage['gaps'].append('La fonte ha dichiarato una risposta incompleta (timeout interno)')
            fresh, newly = 0, 0
            for record in records:
                identity = str(pick(record, entry['id']) or '')
                if not identity:
                    continue
                coverage['records_retrieved'] += 1
                if identity in seen:
                    coverage['duplicates'] += 1
                    continue
                seen.add(identity)
                fresh += 1
                if not response.get('cached'):  # a replayed response was counted when it was first read
                    if session.records >= session.bounds['research_records']:
                        if newly:
                            session.archive.note_records(newly)
                        raise GateError('Budget di record della ricerca esaurito')
                    session.records += 1
                    newly += 1
                text = parse.record_line(project(entry, record))
                if not keep(text, terms):
                    coverage['excluded_by_filter'].append(identity)
                    continue
                cite = url if entry['cite_url'] == 'request' else fill_url(entry['cite_url'], record)
                items.append(session.archive.add(
                    cite, text, response['raw_sha256'],
                    dict(session.provenance('api record', response), connector=name, record_id=identity),
                    title=f'{name} {identity}'))
                coverage['records_kept'] += 1
            if newly:
                session.archive.note_records(newly)
            total = coverage['total_reported']
            if paging['type'] == 'none':
                more = False
            elif 'has_next' in entry:
                more = bool(pick(data, entry['has_next']))
            elif isinstance(total, int):
                more = bool(records) and page * size < total
            else:
                more = len(records) >= size and fresh > 0
            if not more:
                coverage['stopped_because'] = 'fine dei risultati'
                break
            if page >= limit:
                coverage['stopped_because'] = f'limite di {limit} pagine'
                coverage['gaps'].append('Paginazione interrotta: restano risultati non letti')
                break
            page += 1
            time.sleep(PAUSE_SECONDS)
    except (GateError, parse.ParseError) as error:
        coverage['stopped_because'] = str(error)
        coverage['gaps'].append('Interrogazione fallita o interrotta: ' + str(error))
    if coverage['pages']:
        total = coverage['total_reported']
        unique = coverage['records_retrieved'] - coverage['duplicates']
        if total is None and not unique:
            coverage['gaps'].append('Risposta vuota senza un totale che la confermi: la fonte può rispondere vuoto '
                                    'anche quando i dati esistono. Non vale come assenza')
        if isinstance(total, int) and total > unique:
            coverage['gaps'].append(f'Letti {unique} record unici su {total} dichiarati')
        if paging.get('max_pages') and coverage['pages'] >= paging['max_pages']:
            coverage['gaps'].append('Raggiunto il massimo di pagine offerto dalla fonte')
        if paging.get('cap') and coverage['records_retrieved'] >= paging['cap']:
            coverage['gaps'].append(f'Raggiunto il tetto di {paging["cap"]} risultati della fonte')
        if entry.get('expected_ids'):
            missing = sorted(set(params[entry['expected_ids']].split(',')) - seen)
            if missing:
                coverage['gaps'].append('Identificativi non restituiti per questa interrogazione: ' + ', '.join(missing))
        coverage['status'] = 'partial' if coverage['gaps'] else 'complete'
        summary = (f'Interrogazione {name} parametri {json.dumps(params, ensure_ascii=False, sort_keys=True)} | '
                   f'totale dichiarato: {total} | record unici letti: {unique} | pagine: {coverage["pages"]} | '
                   f'tenuti dal filtro: {coverage["records_kept"]} | copertura: {coverage["status"]}')
        url = first['request']['url']
        coverage['summary_item'] = session.archive.add(
            url, summary, first['raw_sha256'],
            dict(session.provenance('api query summary', first), connector=name), title=name + ' riepilogo query')
        items.append(coverage['summary_item'])
    return coverage, items
