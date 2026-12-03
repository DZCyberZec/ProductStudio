"""Read-only questions about the evidence archived for ONE research unit.

No shell, no network, no write outside the audit log of the questions themselves. Budgets are explicit and are
derived from that log, so a restart cannot reset them. Every answer says what it cut.
"""
import hashlib
import json
import re

from .archive import now

IDENTITY = re.compile(r'[0-9a-f]{24}')
OPERATIONS = {'find': {'terms', 'limit', 'offset'}, 'item': {'id'}, 'section': {'id', 'start', 'length'}}
MAX_REQUESTS = 12  # per round
SNIPPET = 240


class Reader:
    def __init__(self, archive, bounds):
        self.archive, self.bounds = archive, bounds
        self.folder = archive.folder / 'queries'

    def spent(self):
        logs = [json.loads(p.read_text()) for p in self.folder.glob('*.json')]
        return {'calls': len(logs), 'chars': sum(entry['chars'] for entry in logs)}

    def answer(self, requests):
        """[(request, result)] for a round of requests. A repeated request is answered from the log, free."""
        if not isinstance(requests, list) or len(requests) > MAX_REQUESTS:
            return [({}, {'error': f'Al massimo {MAX_REQUESTS} richieste per giro'})]
        return [(request, self.one(request)) for request in requests]

    def one(self, request):
        try:
            self.check(request)
        except ValueError as error:
            return {'error': str(error)}
        key = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
        path = self.folder / (key + '.json')
        if path.is_file():
            return json.loads(path.read_text())['result']
        spent = self.spent()
        if spent['calls'] >= self.bounds['query_calls'] or spent['chars'] >= self.bounds['query_chars']:
            return {'error': 'Budget di interrogazioni esaurito',
                    'spent': spent, 'budget': {'calls': self.bounds['query_calls'], 'chars': self.bounds['query_chars']}}
        try:
            result = getattr(self, request['op'])(request, self.bounds['query_chars'] - spent['chars'])
        except (KeyError, OSError, ValueError) as error:
            return {'error': 'Prova non trovata o non integra: ' + str(error)}
        data = json.dumps({'request': request, 'result': result, 'chars': len(json.dumps(result, ensure_ascii=False)),
                           'at': now()}, ensure_ascii=False).encode()
        self.archive._write(path, data)
        return result

    @staticmethod
    def check(request):
        if not isinstance(request, dict) or request.get('op') not in OPERATIONS:
            raise ValueError('Operazione ammessa: find, item, section')
        if set(request) - OPERATIONS[request['op']] - {'op'}:
            raise ValueError('Campi non ammessi per ' + request['op'])
        if request['op'] != 'find' and not IDENTITY.fullmatch(str(request.get('id'))):
            raise ValueError('Identificativo di prova non valido')
        if request['op'] == 'find':
            terms = request.get('terms')
            if not isinstance(terms, list) or not 1 <= len(terms) <= 8 or any(
                    not isinstance(t, str) or not 2 <= len(t.strip()) <= 100 for t in terms):
                raise ValueError('terms: da 1 a 8 parole di 2-100 caratteri')
        for name, low in (('limit', 1), ('offset', 0), ('start', 0), ('length', 1)):
            if name in request and (type(request[name]) is not int or request[name] < low or request[name] > 10 ** 7):
                raise ValueError(name + ' non valido')
        if request['op'] == 'section' and not {'start', 'length'} <= set(request):
            raise ValueError('section richiede start e length')

    def describe(self, item):
        provenance = item['provenance']
        data = {'id': item['id'], 'url': item['url'], 'chars': item['chars'], 'method': provenance.get('method'),
                'fetched_at': provenance.get('fetched_at')}
        for key in ('record_id', 'truncated'):
            if provenance.get(key):
                data[key] = provenance[key]
        return data

    def find(self, request, room):
        terms = [t.strip().casefold() for t in request['terms']]
        limit, offset = min(request.get('limit', 20), 50), request.get('offset', 0)
        found = []
        for item in self.archive.items():
            text = self.archive.text(item)
            folded = text.casefold()
            counted = sum(1 for t in terms if t in folded)
            if counted:
                at = min(folded.find(t) for t in terms if t in folded)
                found.append((-counted, item['id'], item, text[max(0, at - 60):at + SNIPPET - 60]))
        found.sort(key=lambda row: row[:2])
        page = found[offset:offset + limit]
        return {'op': 'find', 'terms': request['terms'], 'matches': len(found), 'offset': offset, 'returned': len(page),
                'more': offset + len(page) < len(found),
                'items': [dict(self.describe(i), terms_matched=-n, snippet=snippet) for n, _, i, snippet in page]}

    def window(self, request, room, start, length):
        item = self.archive.items([request['id']])[0]
        text = self.archive.text(item)
        size = min(length, self.bounds['query_chars_per_call'], room)
        part = text[start:start + size]
        end = start + len(part)
        return dict(self.describe(item), op=request['op'], start=start, end=end, text=part,
                    cut_before=start > 0, cut_after=end < len(text),
                    **({'next_start': end} if end < len(text) else {}))

    def item(self, request, room):
        return self.window(request, room, 0, self.bounds['query_chars_per_call'])

    def section(self, request, room):
        return self.window(request, room, request['start'], request['length'])
