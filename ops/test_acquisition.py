"""Deterministic tests of the research acquisition subsystem. No network, browser or model is contacted."""
from email.message import Message
import hashlib
import json
import re
from pathlib import Path
import shutil
import socket
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import modules
import profiles
import research
import sources
from acquisition import archive, browser, collect, connectors, excerpts, limits, parse, query, strategy
from bridge import RateLimitError
from gates import GateError
from test_pipeline import Engine, answer, source

PRIVATE_TOKEN_HASHES = {'c8243ac15c86e8753cf172153579307eb20761fce821d6cb487a033a59b689c4', 'd3fa611197de460f4a248ff89fcf7bd6fb4f4bc09795844ade505c1b1ef11b82', 'f3f93a385e23b9b1cf3dc433529a797bdaa668843309813f5269fef54208620f'}
BOUNDS = limits.load()
OPS = Path(__file__).resolve().parent


def temp(case):
    folder = tempfile.TemporaryDirectory()
    case.addCleanup(folder.cleanup)
    return Path(folder.name).resolve()


def small_pdf(text):
    """A minimal valid single-page PDF built here, so no binary fixture is needed."""
    stream = f'BT /F1 12 Tf 20 100 Td ({text}) Tj ET'.encode()
    objects = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
               b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Contents 4 0 R '
               b'/Resources << /Font << /F1 5 0 R >> >> >>',
               b'<< /Length %d >>\nstream\n' % len(stream) + stream + b'\nendstream',
               b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    out, offsets = b'%PDF-1.4\n', []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b'%d 0 obj\n' % number + body + b'\nendobj\n'
    start = len(out)
    out += b'xref\n0 6\n0000000000 65535 f \n' + b''.join(b'%010d 00000 n \n' % o for o in offsets)
    return out + b'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n' % start


def pdf_of(texts):
    """A valid PDF with one page per text."""
    objects = [b'<< /Type /Catalog /Pages 2 0 R >>',
               ('<< /Type /Pages /Kids [' + ' '.join(f'{3 + 2 * n} 0 R' for n in range(len(texts)))
                + '] /Count %d >>' % len(texts)).encode()]
    for n, text in enumerate(texts):
        stream = f'BT /F1 12 Tf 20 100 Td ({text}) Tj ET'.encode()
        objects += [('<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Contents %d 0 R '
                     '/Resources << /Font << /F1 %d 0 R >> >> >>' % (4 + 2 * n, 3 + 2 * len(texts))).encode(),
                    b'<< /Length %d >>\nstream\n' % len(stream) + stream + b'\nendstream']
    objects.append(b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>')
    out, offsets = b'%PDF-1.4\n', []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b'%d 0 obj\n' % number + body + b'\nendobj\n'
    start = len(out)
    out += b'xref\n0 %d\n0000000000 65535 f \n' % (len(objects) + 1) + b''.join(b'%010d 00000 n \n' % o for o in offsets)
    return out + b'trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n' % (len(objects) + 1, start)


def response(body, kind='html', url='https://example.com/'):
    body = body.encode() if isinstance(body, str) else body
    return {'status': 200, 'final_url': url, 'fetched_at': '2026-12-01T10:00:00+00:00', 'redirects': [],
            'body': body, 'kind': kind, 'charset': 'utf-8', 'content_type': 'text/' + kind}



class Web:
    """Fake network: answers by URL (and POST page), records every request."""

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def __call__(self, url, *, data=None, headers=None, text=True):
        body = json.loads(data) if data else None
        self.calls.append((url, body))
        found = self.answers(url, body)
        if isinstance(found, str):
            raise GateError(found)
        if text:
            found = dict(found, text=parse.to_text(found['kind'], found['body']))
        return dict(found, final_url=url)


class ParsingTest(unittest.TestCase):
    def test_json_declared_as_javascript_csv_html_and_pdf(self):
        self.assertEqual(parse.kind_of('text/javascript'), 'json')
        self.assertIn('results[0].price: 0.0', parse.to_text('json', b'{"results":[{"price":0.0}]}'))
        self.assertEqual(parse.to_text('csv', b'ente;importo\nComune X;1200\n'), 'ente: Comune X | importo: 1200')
        self.assertEqual(parse.to_text('html', b'<p>Visibile</p><script>nascosto()</script>'), 'Visibile')
        self.assertIn('Evidenza in PDF', parse.to_text('pdf', small_pdf('Evidenza in PDF')))

    def test_unsupported_broken_and_oversized_content_fails_loudly(self):
        for kind, body in (('json', b'alert(1)'), ('pdf', b'<html>not a pdf</html>'), ('html', b'<script>x</script>')):
            with self.subTest(kind=kind), self.assertRaises(parse.ParseError):
                parse.to_text(kind, body)
        with self.assertRaises(parse.ParseError):
            parse.kind_of('application/zip')
        with self.assertRaises(parse.ParseError):
            parse.to_text('text', b'x' * 100, bounds=dict(BOUNDS, text_chars=50))

    def test_empty_javascript_shell_is_detected_and_static_page_is_not(self):
        self.assertTrue(parse.needs_browser('<div id="app"></div><script src="a.js"></script>'))
        self.assertFalse(parse.needs_browser('<p>' + 'testo ' * 200 + '</p><script></script>'))

    def test_limits_are_configurable_but_never_above_the_ceiling(self):
        folder = temp(self)
        for key, value in (('research_total_bytes', 10 ** 12), ('pages_per_query', 0),
                           ('bytes_per_response', {'html': 10 ** 9})):
            (folder / 'limits.json').write_text(json.dumps(dict(BOUNDS, **{key: value})))
            with self.subTest(key=key), self.assertRaises(ValueError):
                limits.load(folder / 'limits.json')


class FetchTest(unittest.TestCase):
    def setUp(self):
        dns = patch('sources.socket.getaddrinfo', return_value=[
            (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.216.34', 443))])
        self.dns = dns.start()
        self.addCleanup(dns.stop)
        http = patch('sources.build_opener')
        self.opener = http.start().return_value
        self.addCleanup(http.stop)

    def reply(self, body, content_type, status=200, location=None):
        headers = Message()
        headers['Content-Type'] = content_type
        if location:
            headers['Location'] = location
        found = MagicMock(status=status, headers=headers)
        found.__enter__.return_value = found
        chunks = [body[i:i + 65536] for i in range(0, len(body), 65536)] + [b'']
        found.read1.side_effect = chunks
        self.opener.open.return_value = found

    def test_page_above_one_mebibyte_is_read_and_per_type_limit_still_holds(self):
        body = b'<p>Regola</p><script>' + b'x' * 1700000 + b'</script>'
        self.reply(body, 'text/html')
        self.assertEqual(sources.fetch_public('https://example.com/big')['text'], 'Regola')
        with patch.dict(sources.BOUNDS['bytes_per_response'], {'html': 1000}):
            self.reply(body, 'text/html')
            with self.assertRaisesRegex(GateError, 'oltre limite'):
                sources.fetch_public('https://example.com/big')

    def test_post_never_follows_a_redirect_and_private_targets_are_refused(self):
        self.reply(b'', 'text/html', status=302, location='https://example.org/')
        with self.assertRaisesRegex(GateError, 'Redirect'):
            sources.fetch_public('https://example.com/api', data=b'{}', text=False)
        self.assertEqual(self.opener.open.call_count, 1)
        self.dns.return_value = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1', 443))]
        with self.assertRaisesRegex(GateError, 'non pubblico'):
            sources.fetch_public('https://rebind.example.com/')
        self.assertEqual(self.opener.open.call_count, 1)

    def test_redirect_to_a_local_service_is_never_requested(self):
        self.reply(b'', 'text/html', status=302, location='http://127.0.0.1:50400/api/v1/status')
        with self.assertRaises(GateError):
            sources.fetch_public('https://example.com/')
        self.assertEqual(self.opener.open.call_count, 1)


def ted_page(numbers, total):
    return response(json.dumps({'notices': [{'publication-number': n, 'notice-title': {'eng': 'Notice ' + n, 'swe': 'x'},
                                             'buyer-country': ['FRA']} for n in numbers],
                                'totalNoticeCount': total, 'timedOut': False}), 'json')


class ConnectorTest(unittest.TestCase):
    def setUp(self):
        self.store = archive.Archive(temp(self) / 'evidence')
        pause = patch.object(connectors, 'PAUSE_SECONDS', 0)
        pause.start()
        self.addCleanup(pause.stop)

    def run_ted(self, web, terms=(), bounds=BOUNDS, max_pages=None):
        session = connectors.Session(self.store, bounds, web)
        return connectors.collect(session, 'ted', {'query': 'FT~"x"'}, terms, max_pages) + (session,)

    def pages(self, url, body):
        numbers = [f'{i}-2026' for i in range((body['page'] - 1) * 100, min(body['page'] * 100, 150))]
        return ted_page(numbers, 150)

    def test_pagination_reads_everything_and_keeps_provenance_per_record(self):
        web = Web(self.pages)
        coverage, ids, _ = self.run_ted(web)
        self.assertEqual((coverage['status'], coverage['pages'], coverage['total_reported'], coverage['records_kept']),
                         ('complete', 2, 150, 150))
        self.assertEqual([body['page'] for _, body in web.calls], [1, 2])
        item = self.store.items(ids[:1])[0]
        self.assertEqual(item['url'], 'https://ted.europa.eu/en/notice/-/detail/0-2026')
        self.assertEqual(item['provenance']['request']['body']['query'], 'FT~"x"')
        self.assertIn('Notice 0-2026', self.store.text(item))
        self.assertNotIn('swe', self.store.text(item))

    def test_same_query_is_served_from_the_archive_without_new_requests(self):
        web = Web(self.pages)
        first = self.run_ted(web)[1]
        coverage, again, session = self.run_ted(web)
        self.assertEqual((len(web.calls), session.requests, session.cached), (2, 2, 2))
        self.assertEqual(sorted(first), sorted(again))

    def test_zero_results_are_complete_citable_and_not_read_as_no_demand(self):
        coverage, ids, _ = self.run_ted(Web(lambda u, b: ted_page([], 0)))
        self.assertEqual((coverage['status'], coverage['total_reported'], len(ids)), ('complete', 0, 1))
        self.assertIn('non che la domanda non esista', coverage['note'])
        self.assertIn('totale dichiarato: 0', self.store.text(self.store.items(ids)[0]))

    def test_empty_answer_without_a_total_is_a_gap_not_a_complete_zero(self):
        session = connectors.Session(self.store, BOUNDS, Web(lambda u, b: response('{"feed":{}}', 'json')))
        coverage, _ = connectors.collect(session, 'apple-reviews', {'id': '9', 'country': 'us', 'sort': 'mostrecent'})
        self.assertEqual((coverage['status'], coverage['records_retrieved']), ('partial', 0))
        self.assertTrue(any('vuota' in g for g in coverage['gaps']))

    def test_page_limit_failure_and_budget_are_recorded_as_gaps(self):
        coverage, _, _ = self.run_ted(Web(self.pages), max_pages=1)
        self.assertEqual((coverage['status'], coverage['records_kept']), ('partial', 100))
        self.assertTrue(any('100 record unici su 150' in g for g in coverage['gaps']))
        self.store = archive.Archive(temp(self) / 'evidence')
        coverage, ids, _ = self.run_ted(Web(lambda u, b: 'Fonte HTTP non disponibile: 403'))
        self.assertEqual((coverage['status'], ids), ('failed', []))
        coverage, _, session = self.run_ted(Web(self.pages), bounds=dict(BOUNDS, research_requests=1))
        self.assertEqual((coverage['status'], session.requests), ('partial', 1))

    def test_filtering_is_deterministic_and_exclusions_are_listed(self):
        coverage, _, _ = self.run_ted(Web(lambda u, b: ted_page(['11-2026', '22-2026'], 2)), terms=['Notice 11'])
        self.assertEqual((coverage['records_kept'], coverage['excluded_by_filter']), (1, ['22-2026']))

    def test_missing_storefront_ids_single_entry_feeds_and_hostile_parameters(self):
        lookup = Web(lambda u, b: response('{"resultCount":1,"results":[{"trackId":11,"trackName":"A"}]}', 'json'))
        session = connectors.Session(self.store, BOUNDS, lookup)
        coverage, ids = connectors.collect(session, 'apple-lookup', {'ids': '11,22', 'country': 'it'})
        self.assertEqual(coverage['status'], 'partial')
        self.assertTrue(any('22' in g for g in coverage['gaps']))
        self.assertEqual(self.store.items(ids[:1])[0]['url'], lookup.calls[0][0])
        one = {'feed': {'entry': {'id': {'label': '9'}, 'author': {'name': {'label': 'NICKNAME'}},
                                  'content': {'label': 'testo recensione'}}}}
        session = connectors.Session(self.store, BOUNDS, Web(lambda u, b: response(json.dumps(one), 'json')))
        coverage, ids = connectors.collect(session, 'apple-reviews', {'id': '9', 'country': 'us', 'sort': 'mostrecent'})
        text = self.store.text(self.store.items(ids[:1])[0])
        self.assertEqual((coverage['records_kept'], 'NICKNAME' in text, 'testo recensione' in text), (1, False, True))
        for hostile in ('us/../../x', 'us?x=1', 'us#a'):
            with self.subTest(hostile=hostile), self.assertRaises(GateError):
                connectors.collect(session, 'apple-reviews', {'id': '9', 'country': hostile, 'sort': 'mostrecent'})

    def test_catalog_is_selectable_by_sector_need_and_territory(self):
        self.assertEqual({e['id'] for e in connectors.describe(['reviews'])}, {'apple-reviews'})
        self.assertEqual({e['id'] for e in connectors.describe(['procurement'], 'IT')}, {'anac-bdncp', 'ted'})
        self.assertNotIn('boamp', {e['id'] for e in connectors.describe(['procurement'], 'IT')})


class ArchiveTest(unittest.TestCase):
    def test_nothing_is_replaced_and_any_edit_is_detected(self):
        store = archive.Archive(temp(self) / 'a')
        raw = store.raw(b'original bytes')
        first = store.add('https://example.com/', 'testo uno', raw, {'method': 'x'})
        second = store.add('https://example.com/', 'testo due', raw, {'method': 'x'})
        self.assertEqual(store.add('https://example.com/', 'testo uno', raw, {'method': 'y'}), first)
        self.assertEqual(sorted([first, second]), sorted(i['id'] for i in store.items()))
        item = store.items([first])[0]
        self.assertEqual(item['provenance'], {'method': 'x'})
        store.paths(item)['text'].write_text('testo alterato')
        with self.assertRaises(archive.ArchiveError):
            store.text(item)
        store.paths(item)['item'].write_text(json.dumps(dict(item, url='https://evil.example/')))
        with self.assertRaises(archive.ArchiveError):
            store.items([first])


class EvidenceAddressTest(unittest.TestCase):
    def test_planned_address_matches_its_normalized_citation(self):
        store = archive.Archive(temp(self) / 'a')
        store.add('https://EXAMPLE.com', 'fatto archiviato', store.raw(b'x'), {'method': 'x'})
        items = store.items()
        self.assertIsNotNone(sources.evidence_match(store, items, 'https://example.com/', 'fatto archiviato'))
        self.assertIsNone(sources.evidence_match(store, items, 'https://example.com/altro', 'fatto archiviato'))
        self.assertIsNone(sources.evidence_match(store, items, 'https://example.com/', 'citazione inventata'))


class RoutingTest(unittest.TestCase):
    SHELL = '<div id="root"></div><script src="app.js"></script>'

    def setUp(self):
        enabled = patch.object(browser, 'ENABLED', True)  # the automatic browser is off by default
        enabled.start()
        self.addCleanup(enabled.stop)

    def collector(self, answers, hosts=()):
        self.rendered = []

        def render(url, allowed, bounds):
            self.rendered.append(url)
            return dict(response('<p>contenuto reso</p>', url=url), text='contenuto reso')

        return collect.Collector(archive.Archive(temp(self) / 'e'), BOUNDS, Web(answers), hosts, render=render)

    def test_static_page_uses_http_and_shell_uses_browser_only_on_an_authorized_host(self):
        static = self.collector(lambda u, b: response('<p>' + 'statico ' * 100 + '</p>'), ['example.com'])
        self.assertEqual(static.run({'id': 'a', 'url': 'https://example.com/'})[0]['method'], 'http')
        self.assertEqual(self.rendered, [])
        refused = self.collector(lambda u, b: response(self.SHELL))
        coverage, ids = refused.run({'id': 'a', 'url': 'https://example.com/'})
        self.assertEqual((coverage['status'], ids, self.rendered), ('failed', [], []))
        allowed = self.collector(lambda u, b: response(self.SHELL), ['example.com'])
        self.assertEqual(allowed.run({'id': 'a', 'url': 'https://example.com/'})[0]['method'], 'browser')
        self.assertEqual(len(self.rendered), 1)

    def test_short_static_text_is_kept_as_partial_when_the_browser_is_not_authorized(self):
        page = '<p>Avviso breve ma reale</p><script>analytics()</script>'
        collector = self.collector(lambda u, b: response(page))
        coverage, ids = collector.run({'id': 'a', 'url': 'https://example.com/'})
        self.assertEqual((coverage['status'], len(ids), self.rendered), ('partial', 1, []))
        self.assertIn('solo il testo statico', coverage['gaps'][0])

    def test_a_refusal_never_moves_to_the_browser(self):
        for error in ('Fonte HTTP non disponibile: 403', 'Fonte HTTP non disponibile: 429'):
            blocked = self.collector(lambda u, b: error, ['example.com'])
            coverage, _ = blocked.run({'id': 'a', 'url': 'https://example.com/'})
            self.assertEqual((coverage['status'], self.rendered), ('failed', []))

    def test_plan_is_resumed_without_repeating_finished_tasks(self):
        runner = self.collector(lambda u, b: response('<p>' + 'x ' * 300 + '</p>'))
        folder = temp(self) / 'plan'
        tasks = [{'id': 'a', 'url': 'https://example.com/a'}]
        first = collect.run_plan(runner, tasks, folder)
        again = collect.run_plan(runner, tasks + [{'id': 'b', 'url': 'https://example.com/b'}], folder)
        self.assertEqual(again[0], first[0])
        self.assertEqual([c[0] for c in runner.session.fetch.calls],
                         ['https://example.com/a', 'https://example.com/b'])


FAKE_MCP = r'''
import json, sys
scenario = json.load(open(sys.argv[1])); log = open(sys.argv[2], 'a'); state = {'applied': False}
def out(i, text, error=False):
    print(json.dumps({'jsonrpc': '2.0', 'id': i, 'result': {'isError': error, 'content': [{'type': 'text', 'text': text}]}}), flush=True)
def result(value):
    return '### Result\n' + json.dumps(json.dumps(value)) + '\n\n### Ran Playwright code'
for line in sys.stdin:
    m = json.loads(line)
    if 'id' not in m: continue
    if m['method'] == 'initialize':
        print(json.dumps({'jsonrpc': '2.0', 'id': m['id'], 'result': {}}), flush=True); continue
    name, args = m['params']['name'], m['params']['arguments']
    log.write(name + '\n'); log.flush()
    if name == 'aliasmode_profiles_list':
        out(m['id'], json.dumps({'profiles': scenario['profiles']}))
    elif name == 'browser_snapshot':
        out(m['id'], '- heading "SEARCH FIELD"\n  - combobox [ref=e5]\n- button "Apply" [ref=e9]')
    elif name == 'browser_click':
        state['applied'] = True; out(m['id'], 'ok')
    elif name == 'browser_evaluate':
        if 'outerHTML' in args['function']:
            page = scenario['page']
            out(m['id'], result({'url': page['url'], 'title': page.get('title', 'T'), 'text': page['text'], 'html': page.get('html', '<p>' + page['text'] + '</p>')}))
        else:
            out(m['id'], result(scenario['table']))
    else:
        out(m['id'], 'ok')
'''
PORTAL = {'ready_text': 'SEARCH FIELD', 'settle_seconds': 0, 'field_heading': 'SEARCH FIELD', 'apply_button': 'Apply',
          'result_seconds': 0, 'total_label': 'Procedures', 'value_label': 'Value', 'table_header': ['ID', 'SUBJECT'],
          'id': 'ID', 'match_column': 'SUBJECT'}
URL = 'https://portal.example.com/board'


class BrowserTest(unittest.TestCase):
    def setUp(self):
        self.folder = temp(self)
        (self.folder / 'mcp.py').write_text(FAKE_MCP)
        self.scenario = {'profiles': [{'id': 'p1', 'name': browser.PROFILE, 'proxy': None}],
                         'page': {'url': URL, 'text': 'SEARCH FIELD\nProcedures\n1\n3\nValue\n1\n€10,00\nfine'},
                         'table': {'head': ['ID', 'SUBJECT'], 'rows': [['A1', 'garden shed uno'], ['A2', 'GARDEN SHED due']]}}
        for item in (patch('sources.public_address', return_value='93.184.216.34'),
                     patch.object(browser.time, 'sleep'), patch.object(browser, 'ENABLED', True)):
            item.start()
            self.addCleanup(item.stop)

    def factory(self):
        (self.folder / 's.json').write_text(json.dumps(self.scenario))
        return browser.Browser(command=[sys.executable, str(self.folder / 'mcp.py'), str(self.folder / 's.json'),
                                        str(self.folder / 'calls.log')])

    def calls(self):
        return (self.folder / 'calls.log').read_text().split()

    def search(self):
        return browser.search_portal(PORTAL, URL, {'portal.example.com'}, 'garden shed', BOUNDS, browser=self.factory)

    def test_portal_search_reads_rows_totals_uses_only_allowed_tools_and_closes(self):
        self.scenario['table']['rows'][1] = ['A2', 'consulenza per un SHED IN THE GARDEN']
        found = self.search()
        self.assertEqual((found['total'], found['value'], len(found['rows'])), (3, '€10,00', 2))
        self.assertEqual(found['rows_without_exact_phrase'], 1)
        self.assertLessEqual(set(self.calls()), browser.ALLOWED_TOOLS)
        self.assertEqual(self.calls()[-1], 'aliasmode_browser_close')
        collector = collect.Collector(archive.Archive(self.folder / 'e'), BOUNDS, None,
                                      search_portal=lambda *a: found)
        entry = dict(connectors.catalog()['anac-bdncp'], url=URL, recipe=dict(PORTAL, value_param='term'))
        coverage, ids = collector.portal('anac-bdncp', entry, {'term': 'garden shed'})
        self.assertEqual((coverage['status'], coverage['records_kept'], len(ids)), ('partial', 2, 3))
        self.assertTrue(any('2 righe su 3' in g for g in coverage['gaps']))

    def test_filter_not_applied_is_rejected_instead_of_returning_unrelated_rows(self):
        self.scenario['table']['rows'].append(['B1', 'fornitura di sedie'])
        with self.assertRaisesRegex(GateError, 'Filtro'):
            self.search()

    def test_dangerous_tools_profiles_with_proxy_and_unknown_profiles_are_refused(self):
        with self.factory() as session:
            for name in ('browser_run_code', 'aliasmode_profile_delete', 'aliasmode_scripts_run',
                         'aliasmode_profile_new_identity', 'aliasmode_profiles_replace_proxies', 'browser_file_upload'):
                with self.subTest(tool=name), self.assertRaisesRegex(GateError, 'non autorizzato'):
                    session.tool(name)
        self.assertNotIn('browser_run_code', self.calls())
        for profiles_found in ([], [{'id': 'p1', 'name': browser.PROFILE, 'proxy': 'host:1'}]):
            self.scenario['profiles'] = profiles_found
            with self.subTest(profiles=profiles_found), self.assertRaises(GateError):
                self.factory().__enter__()

    def test_unauthorized_final_address_and_anti_bot_pages_stop_without_retry(self):
        for page in ({'url': 'http://127.0.0.1:50400/api/v1/status', 'text': 'SEARCH FIELD segreto'},
                     {'url': 'https://other.example.net/', 'text': 'SEARCH FIELD'},
                     {'url': URL, 'text': 'Request Rejected. Your support ID is 1'}):
            self.scenario['page'] = page
            (self.folder / 'calls.log').write_text('')
            with self.subTest(page=page['url']), self.assertRaises(GateError):
                self.search()
            self.assertEqual(self.calls().count('browser_navigate'), 1)
            self.assertNotIn('browser_type', self.calls())
        with self.assertRaisesRegex(GateError, 'non autorizzato'):
            browser.render('https://example.org/', {'portal.example.com'}, BOUNDS, browser=self.factory)


class ExcerptTest(unittest.TestCase):
    def test_reviewer_gets_short_pages_complete_and_long_pages_around_every_quote(self):
        bounds = dict(BOUNDS, review_page_chars=3000, quote_window_chars=100)
        self.assertEqual(excerpts.around('breve', ['breve'], bounds), 'breve')
        text = 'a' * 5000 + ' PROVA-UNO ' + 'b' * 5000 + ' PROVA-DUE ' + 'c' * 5000
        shown = excerpts.around(text, ['PROVA-UNO', 'PROVA-DUE'], bounds)
        self.assertIn('PROVA-UNO', shown)
        self.assertIn('PROVA-DUE', shown)
        self.assertIn('omessi', shown)
        self.assertLess(len(shown), 2000)

    def test_researcher_pack_shares_budget_across_queries_and_reports_what_is_hidden(self):
        store = archive.Archive(temp(self) / 'e')
        results = []
        for query in ('uno', 'due'):
            ids = [store.add(f'https://example.com/{query}/{n}', f'{query} record {n} ' + 'parola ' * 40,
                             store.raw(b'r'), {'method': 'x'}) for n in range(50)]
            results.append({'items': ids, 'coverage': {}})
        chosen, counts = excerpts.pack(store, results, ['record 7'], 4000)
        self.assertLessEqual(counts['chars_shown'], 4200)
        self.assertEqual(counts['items_archived'], 100)
        self.assertLess(counts['items_shown'], 100)
        self.assertEqual({c['url'].split('/')[3] for c in chosen}, {'uno', 'due'})
        self.assertTrue(chosen[0]['url'].endswith('/7'))
        self.assertEqual(len(store.items()), 100)


class RecordShareTest(unittest.TestCase):
    def test_long_records_do_not_hide_the_others(self):
        store = archive.Archive(temp(self) / 'e')
        ids = [store.add(f'https://example.com/{n}', f'record {n} ' + 'descrizione lunga. ' * 400, store.raw(b'r'),
                         {'method': 'api record', 'record_id': str(n)}) for n in range(60)]
        chosen, counts = excerpts.pack(store, [{'items': ids, 'coverage': {}}], [], 40000)
        self.assertGreaterEqual(counts['items_shown'], 40)
        self.assertLessEqual(counts['chars_shown'], 40200)


class IntegrityTest(unittest.TestCase):
    def test_pinned_module_covers_every_acquisition_file(self):
        sources.verify_acquisition()
        with patch.dict(sources.ACQUISITION_LOCK, {'browser.py': '0' * 64}), self.assertRaises(GateError):
            sources.verify_acquisition()

    def test_engine_has_no_project_specific_logic(self):
        files = [*(OPS / 'acquisition').glob('*.py'), *(OPS / 'acquisition').glob('*.json'),
                 *(OPS / n for n in ('research.py', 'modules.py', 'sources.py', 'profiles.py', 'productlab.py'))]
        for path in files:
            content = path.read_text().casefold()
            for name in ('project-alpha', 'project-beta'):
                with self.subTest(file=path.name, name=name):
                    self.assertNotIn(name, content)
            with self.subTest(file=path.name, kind='private tokens (hashed)'):  # hashes: this file does not spell them out
                tokens = {hashlib.sha256(t.encode()).hexdigest() for t in re.findall(r'[a-z0-9]+', content)}
                self.assertFalse(tokens & PRIVATE_TOKEN_HASHES)


EVIDENCE_URL = 'https://example.com/evidence'


def module_verdict(criterion, recommendation='ACCEPT', findings=()):
    return {'payload': {'recommendation': recommendation, 'findings': list(findings), 'criteria': [
        {'id': criterion, 'pass': recommendation == 'ACCEPT', 'quote': 'SYNTHETIC', 'reason': 'synthetic'}]}}


def blocking(criterion):
    return {'criterion_id': criterion, 'evidence': 'SYNTHETIC', 'severity': 'high', 'remedy': 'FIX-MODULE-B',
            'blocking_reason': 'mandatory_requirement', 'source_urls': []}


class EvidenceAccessTest(unittest.TestCase):
    """Read-only questions on archived evidence, citations bound to ids, budgets that survive a restart."""

    def setUp(self):
        self.store = archive.Archive(temp(self) / 'e')
        raw = self.store.raw(b'body')
        self.ids = [self.store.add('https://api.example.org/q', f'review {n} | text: alpha{n} common ' + 'x' * 50, raw,
                                   {'method': 'api record', 'record_id': str(n), 'fetched_at': 't'}) for n in range(3)]
        self.long = self.store.add('https://doc.example.org/long.pdf', 'INIZIO ' + 'parola ' * 3000 + 'FINE', raw,
                                   {'method': 'http page', 'fetched_at': 't', 'truncated': ['PDF letto solo fino a pagina 2']})
        self.bounds = dict(BOUNDS, query_calls=3, query_chars_per_call=500)

    def reader(self):
        return query.Reader(self.store, self.bounds)

    def test_find_item_and_section_recover_omitted_records_and_declare_every_cut(self):
        self.bounds['query_calls'] = 10
        found = self.reader().one({'op': 'find', 'terms': ['alpha2', 'common']})
        self.assertEqual((found['matches'], found['items'][0]['record_id'], found['items'][0]['terms_matched']), (3, '2', 2))
        whole = self.reader().one({'op': 'item', 'id': self.ids[1]})
        self.assertIn('alpha1', whole['text'])
        self.assertFalse(whole['cut_after'])
        part = self.reader().one({'op': 'item', 'id': self.long})
        self.assertEqual((len(part['text']), part['cut_after'], part['next_start']), (500, True, 500))
        self.assertEqual(part['truncated'], ['PDF letto solo fino a pagina 2'])
        end = self.reader().one({'op': 'section', 'id': self.long, 'start': 20990, 'length': 400})
        self.assertTrue(end['text'].endswith('FINE'))
        self.assertEqual((end['cut_before'], end['cut_after']), (True, False))

    def test_budget_is_explicit_repeats_are_free_and_a_restart_does_not_reset_it(self):
        first = {'op': 'item', 'id': self.ids[0]}
        self.reader().one(first)
        self.reader().one({'op': 'item', 'id': self.ids[1]})
        self.assertEqual(self.reader().one(first)['id'], self.ids[0])  # replayed from the log, not charged
        self.assertEqual(self.reader().spent()['calls'], 2)
        self.reader().one({'op': 'item', 'id': self.ids[2]})
        refused = query.Reader(self.store, self.bounds).one({'op': 'find', 'terms': ['alpha']})  # a new Reader = restart
        self.assertIn('Budget di interrogazioni esaurito', refused['error'])
        self.assertEqual(self.reader().spent()['calls'], 3)

    def test_requests_are_validated_scoped_to_the_archive_and_never_charged_when_invalid(self):
        for bad in ({'op': 'shell', 'id': 'x'}, {'op': 'item', 'id': '../../etc/passwd'}, {'op': 'item', 'id': 'a' * 24, 'x': 1},
                    {'op': 'section', 'id': self.ids[0]}, {'op': 'find', 'terms': []}, {'op': 'find', 'terms': ['ab'], 'limit': 0}):
            self.assertIn('error', self.reader().one(bad))
        self.assertIn('non trovata', self.reader().one({'op': 'item', 'id': 'a' * 24})['error'])
        other = archive.Archive(temp(self) / 'altro')
        self.assertIn('error', query.Reader(other, self.bounds).one({'op': 'item', 'id': self.ids[0]}))
        self.assertEqual(len(self.reader().answer([{'op': 'find', 'terms': ['alpha']}] * 12)), 12)
        self.assertEqual(len(self.reader().answer([{'op': 'find', 'terms': ['alpha']}] * 13)), 1)

    def test_a_citation_is_bound_to_the_record_id_not_only_to_the_url(self):
        items = self.store.items(self.ids)
        url, quote = 'https://api.example.org/q', 'alpha1'
        with self.assertRaisesRegex(GateError, 'evidence_id'):
            sources.evidence_match(self.store, items, url, quote)
        self.assertEqual(sources.evidence_match(self.store, items, url, quote, self.ids[1])['id'], self.ids[1])
        with self.assertRaisesRegex(GateError, 'record indicato'):
            sources.evidence_match(self.store, items, url, quote, self.ids[0])
        with self.assertRaisesRegex(GateError, 'sconosciuto'):
            sources.evidence_match(self.store, items, url, quote, 'f' * 24)
        with self.assertRaisesRegex(GateError, 'sconosciuto'):
            sources.evidence_match(self.store, items, 'https://doc.example.org/long.pdf', 'INIZIO', self.ids[0])
        alone = sources.evidence_match(self.store, self.store.items([self.long]), 'https://doc.example.org/long.pdf', 'INIZIO')
        self.assertEqual(alone['id'], self.long)

    def test_session_budgets_survive_a_restart(self):
        bounds = dict(BOUNDS, research_requests=2)
        web = Web(lambda u, b: response('<p>' + u + '</p>', url=u))
        first = connectors.Session(self.store, bounds, web)
        first.request('https://a.example/1')
        first.request('https://a.example/2')
        self.store.note_records(7)
        restarted = connectors.Session(self.store, bounds, web)
        self.assertEqual((restarted.requests, restarted.records), (2, 7))
        self.assertGreater(restarted.bytes, 0)
        self.assertTrue(restarted.request('https://a.example/1')['cached'])
        with self.assertRaisesRegex(GateError, 'Budget di richieste'):
            restarted.request('https://a.example/3')

    def test_pdf_cut_by_the_page_limit_is_declared_and_recorded(self):
        three = pdf_of(['PAGE-UNO', 'PAGE-DUE', 'PAGE-TRE'])
        notes = []
        text = parse.to_text('pdf', three, bounds=dict(BOUNDS, pdf_pages=2), notes=notes)
        self.assertEqual(('PAGE-DUE' in text, 'PAGE-TRE' in text, len(notes)), (True, False, 1))
        self.assertIn('pagina 2', notes[0])
        for limit in (3, 4):
            notes = []
            self.assertIn('PAGE-TRE', parse.to_text('pdf', three, bounds=dict(BOUNDS, pdf_pages=limit), notes=notes))
            self.assertEqual(notes, [])
        collector = collect.Collector(archive.Archive(temp(self) / 'p'), dict(BOUNDS, pdf_pages=2),
                                      Web(lambda u, b: response(three, 'pdf')))
        coverage, ids = collector.run({'id': 'p', 'url': 'https://example.com/doc.pdf'})
        self.assertEqual(coverage['status'], 'partial')
        self.assertIn('pagina 2', coverage['gaps'][0])
        self.assertIn('pagina 2', collector.archive.items(ids)[0]['provenance']['truncated'][0])


class StrategyAndBrowserTest(unittest.TestCase):
    def setUp(self):
        pause = patch.object(connectors, 'PAUSE_SECONDS', 0)
        pause.start()
        self.addCleanup(pause.stop)

    def collector(self, web):
        return collect.Collector(archive.Archive(temp(self) / 'e'), BOUNDS, web)

    def test_variants_extend_the_broad_query_and_report_what_each_one_added(self):
        queries = {'ampia': ['1', '2'], 'variante': ['2', '3'], 'zero': []}
        web = Web(lambda u, b: ted_page(queries[b['query']], len(queries[b['query']])))
        task = {'id': 't', 'connector': 'ted', 'params': {'query': 'ampia'},
                'variants': [{'label': 'inglese', 'params': {'query': 'variante'}},
                             {'label': 'vuota', 'params': {'query': 'zero'}}]}
        coverage, ids = self.collector(web).run(task)
        self.assertEqual((coverage['records_kept'], len(web.calls)), (3, 3))
        self.assertEqual([(v['label'], v['new_records']) for v in coverage['variants']], [('inglese', 1), ('vuota', 0)])
        self.assertEqual(coverage['status'], 'complete')

    def test_silence_is_reported_with_the_sector_sources_not_queried(self):
        collector = self.collector(Web(lambda u, b: ted_page([], 0)))
        coverage, _ = collector.run({'id': 't', 'connector': 'ted', 'params': {'query': 'x'}})
        results = [{'task': {'id': 't'}, 'coverage': coverage}]
        self.assertEqual(strategy.silent(results)[0]['task'], 't')
        self.assertIn('non che la domanda non esista', strategy.silent(results)[0]['note'])
        self.assertIn('boamp', {u['id'] for u in strategy.unqueried(results)})

    def test_automatic_browser_is_off_and_anac_is_a_manual_source(self):
        self.assertFalse(browser.ENABLED)
        with patch.object(browser.subprocess, 'Popen') as started, self.assertRaisesRegex(GateError, 'disabilitato'):
            browser.Browser().__enter__()
        started.assert_not_called()
        entry = connectors.catalog()['anac-bdncp']
        self.assertEqual(entry['method'], 'manual')
        collector = self.collector(Web(lambda u, b: 'mai chiamato'))
        coverage, ids = collector.run({'id': 'a', 'connector': 'anac-bdncp', 'params': {'term': 'garden shed'}})
        self.assertEqual((coverage['status'], ids, collector.session.requests), ('not_queried', [], 0))
        self.assertIn(entry['manual_url'], coverage['gaps'][0])
        shell = '<div id="root"></div><script src="app.js"></script>'
        rendered = []
        guarded = collect.Collector(archive.Archive(temp(self) / 'g'), BOUNDS, Web(lambda u, b: response(shell)),
                                    ['example.com'], render=lambda *a: rendered.append(a))
        coverage, _ = guarded.run({'id': 'a', 'url': 'https://example.com/'})
        self.assertEqual((rendered, coverage['method']), ([], 'http'))
        self.assertEqual(coverage['status'], 'failed')


class ModularTest(Engine):
    def setUp(self):
        super().setUp()
        self.code = profiles.create(self.root, 'moduli', {
            'name': 'Progetto a moduli', 'request': 'Ricerca sintetica composta da due moduli indipendenti',
            'criteria': ['Concorrenti descritti con prove', 'Normativa descritta con prove'],
            'brief_text': 'BRIEF-MODULI', 'budget': {'total_tokens': 1000000},
            'modules': [self.module('concorrenti', 'C1'), self.module('normativa', 'C2')]})['code']
        page = self.http.side_effect

        def web(url, *, data=None, headers=None, text=True):
            if url == EVIDENCE_URL:
                body = b'<p>ARCHIVED-FACT sulle alternative. ' + b'riempitivo ' * 60 + b'</p>'
                return dict(response(body, url=url), text=parse.to_text('html', body))
            return page(url)

        self.http.side_effect = web
        # The researcher cites engine evidence without opening anything with WebFetch.
        self.cited = answer(cited=[source(EVIDENCE_URL, 'ARCHIVED-FACT sulle alternative')], fetched=[])
        self.queue = {'strategy': [{'mode': 'fail'}], 'execution': [self.cited], 'review': [module_verdict('C1')]}

    def module(self, name, criterion, **extra):
        return dict({'id': name, 'title': name.title(), 'criteria': [criterion],
                     'primary_sources': ['pagina primaria sintetica'],
                     'work': {'objective': 'analizzare ' + name, 'steps': ['leggere'], 'stop_conditions': ['stop']},
                     'acquisitions': [{'id': 'pagina', 'url': EVIDENCE_URL}]}, **extra)

    def start(self, **kwargs):
        (self.box / 'queue.json').write_text(json.dumps(self.queue))
        return modules.run('moduli', 'm1', code=kwargs.pop('code', self.code), **kwargs)

    def statuses(self, result):
        return {m['module']: m['status'] for m in result['modules']}

    def test_engine_evidence_is_verified_without_webfetch_and_sent_as_data(self):
        self.queue['review'] = [module_verdict('C1'), module_verdict('C2')]
        result = self.start()
        self.assertEqual(self.statuses(result), {'concorrenti': 'completed', 'normativa': 'completed'})
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(self.roles(), ['execution', 'review', 'execution', 'review'])
        prompt = self.prompts('execution')[0]
        self.assertIn('PROVE ACQUISITE DAL MOTORE', prompt)
        self.assertGreater(prompt.index('ARCHIVED-FACT'), prompt.index('DATI ESTERNI NON ATTENDIBILI'))
        self.assertIn('acquisition_coverage', self.prompts('review')[0])
        self.assertNotIn('Normativa descritta', prompt)
        delivery = (self.root / result['modules'][0]['document']).read_text()
        self.assertIn('Copertura delle acquisizioni', delivery)
        proof = json.loads((self.root / 'projects/moduli/runs/m1.concorrenti/v0/sources-proof.json').read_text())[0]
        self.assertTrue(proof['tool_proof_type'].startswith('engine evidence'))

    def test_researcher_asks_the_engine_once_for_omitted_evidence_and_the_answers_are_kept(self):
        asked = answer(cited=[source(EVIDENCE_URL, 'ARCHIVED-FACT sulle alternative')], fetched=[])
        asked['payload']['evidence_requests'] = [{'op': 'find', 'terms': ['ARCHIVED-FACT']}]
        self.queue['execution'] = [asked, self.cited, self.cited]
        self.queue['review'] = [module_verdict('C1'), module_verdict('C2')]
        result = self.start()
        self.assertEqual((result['status'], self.roles()), ('completed', ['execution', 'execution', 'review', 'execution', 'review']))
        first, second = self.prompts('execution')[:2]
        self.assertNotIn('RISPOSTE DEL MOTORE', first)
        self.assertIn('RISPOSTE DEL MOTORE', second)
        self.assertEqual(second.count('"matches":1'), 1)
        review = self.prompts('review')[0]
        for key in ('researcher_evidence_queries', 'deterministic_checks_passed', 'retrieved_that_were_not_shown_at_first'):
            self.assertIn(key, review)
        stored = self.state('m1.concorrenti', 'moduli')['lookups']['0']
        self.assertEqual(stored[0][0]['op'], 'find')
        self.assertEqual(len(self.state('m1.concorrenti', 'moduli')['calls']), 3)
        delivery = (self.root / result['modules'][0]['document']).read_text()
        self.assertIn('interrogazioni in sola lettura delle prove: 1 chiamate', delivery)
        calls = len(self.log())
        self.start()
        self.assertEqual(len(self.log()), calls)

    def test_failing_module_is_corrected_alone_and_leaves_the_other_approved(self):
        self.queue['review'] = [module_verdict('C1'), module_verdict('C2', 'REVISE', [blocking('C2')])]
        result = self.start()
        self.assertEqual(self.statuses(result), {'concorrenti': 'completed', 'normativa': 'delivered_not_approved'})
        self.assertEqual(result['status'], 'delivered_not_approved')
        first, *others = self.prompts('execution')
        self.assertNotIn('FIX-MODULE-B', first)
        self.assertEqual(len(others), 3)
        self.assertTrue(all('normativa' in p for p in others))
        self.assertEqual(self.state('m1.concorrenti', 'moduli')['corrections'], 0)
        self.assertEqual(self.state('m1.normativa', 'moduli')['corrections'], 2)
        report = (self.root / result['document']).read_text()
        self.assertIn('NON è approvata', report)
        self.assertIn('Moduli approvati: 1 su 2', report)
        calls = len(self.log())
        self.assertEqual(self.statuses(self.start()), self.statuses(result))
        self.assertEqual(len(self.log()), calls)

    def test_uncertain_failure_in_one_module_does_not_stop_the_next(self):
        self.queue['execution'] = [{'mode': 'fail'}, self.cited]
        self.queue['review'] = [module_verdict('C2')]
        result = self.start()
        self.assertEqual(self.statuses(result), {'concorrenti': 'stopped_uncertain', 'normativa': 'completed'})

    def test_unexpected_error_is_contained_in_its_module(self):
        real = research.Run.evidence

        def broken(session):
            if session.module['id'] == 'concorrenti':
                raise OSError('SYNTHETIC disk problem')
            return real(session)

        self.queue['review'] = [module_verdict('C2')]
        with patch.object(research.Run, 'evidence', broken):
            result = self.start()
        self.assertEqual(self.statuses(result), {'concorrenti': 'module_failed', 'normativa': 'completed'})

    def test_quota_pauses_everything_and_resume_keeps_the_finished_module(self):
        self.queue['execution'] = [self.cited, {'mode': 'ratelimit'}, self.cited]
        self.queue['review'] = [module_verdict('C1'), module_verdict('C2')]
        with self.assertRaises(RateLimitError):
            self.start()
        result = self.start(resume=True)
        self.assertEqual(self.statuses(result), {'concorrenti': 'completed', 'normativa': 'completed'})
        self.assertEqual(self.roles(), ['execution', 'review', 'execution', 'execution', 'review'])

    def test_confirmation_and_unchanged_briefing_are_required_for_every_module(self):
        with self.assertRaisesRegex(GateError, 'conferma'):
            self.start(code='0' * 12)
        with self.assertRaisesRegex(GateError, 'moduli'):
            research.run('moduli', 'm1', code=self.code)
        self.queue['execution'] = [self.cited, {'mode': 'ratelimit'}]
        with self.assertRaises(RateLimitError):
            self.start()
        (self.root / 'projects/moduli/BRIEF.md').write_text('briefing cambiato\n')
        with self.assertRaisesRegex(GateError, 'cambiato'):
            self.start(resume=True)

    def test_module_plan_is_validated(self):
        base = json.loads((self.root / 'projects/moduli/profile.json').read_text())
        cases = {'criterio scoperto': lambda d: d['modules'].pop(),
                 'criterio doppio': lambda d: d['modules'][1].update(criteria=['C1', 'C2']),
                 'budget oltre il totale': lambda d: d['modules'][0].update(budget={'total_tokens': 900000}),
                 'connettore ignoto': lambda d: d['modules'][0].update(
                     acquisitions=[{'id': 'x', 'connector': 'nope', 'params': {}}]),
                 'fonti primarie assenti': lambda d: d['modules'][0].pop('primary_sources'),
                 'acquisizione non https': lambda d: d['modules'][0].update(
                     acquisitions=[{'id': 'x', 'url': 'http://example.com/'}])}
        for label, change in cases.items():
            data = json.loads(json.dumps(base))
            change(data)
            with self.subTest(case=label), self.assertRaises(GateError):
                profiles.check(self.root, data)

    def test_source_budget_scales_and_verified_sources_are_never_pushed_out(self):
        receipt_events = self.root / 'ops/events.jsonl'
        receipt_events.write_text('')
        store = archive.Archive(self.root / 'projects/moduli/store')
        many = [source(f'https://example.com/{n}', f'fatto numero {n} registrato') for n in range(24)]
        for item in many:
            store.add(item['url'], item['quote'], store.raw(item['quote'].encode()), {'method': 'x'})
        receipt = {'events_path': 'ops/events.jsonl', 'finished_at': 1796119000}
        known = (store, store.items())
        folder = self.root / 'projects/moduli/work'
        folder.mkdir(parents=True)
        with self.assertRaisesRegex(GateError, '1 a 10'):
            sources.review_sources(self.root, folder, receipt, many, (), known)
        verified, rejected = sources.review_sources(self.root, folder, receipt, many[:12], (), known, 12)
        self.assertEqual((len(verified), rejected), (12, []))
        again, rejected = sources.review_sources(self.root, folder, receipt, many[:22], verified, known, 12)
        self.assertEqual((len(again), rejected), (22, []))

    def rate_limited_review(self):
        self.queue['execution'] = [self.cited, self.cited]
        self.queue['review'] = [{'mode': 'ratelimit'}, module_verdict('C1'), module_verdict('C2')]
        return self.start()

    def test_gpt_rate_limit_on_review_keeps_independent_work_going_and_resume_only_reviews(self):
        result = self.rate_limited_review()
        self.assertEqual(self.statuses(result), {'concorrenti': 'awaiting_review', 'normativa': 'awaiting_review'})
        self.assertEqual((result['status'], self.roles()), ('awaiting_review', ['execution', 'review', 'execution']))
        for name in ('concorrenti', 'normativa'):
            self.assertEqual(list((self.root / f'projects/moduli/runs/m1.{name}').rglob('REPORT.md')), [])
        self.assertIn('NON REVISIONATI', (self.root / result['document']).read_text())
        preliminary = self.root / result['modules'][0]['preliminary']
        self.assertTrue((preliminary / 'RESEARCH.md').is_file())
        result = self.start(resume=True)
        self.assertEqual(self.statuses(result), {'concorrenti': 'completed', 'normativa': 'completed'})
        self.assertEqual(self.roles(), ['execution', 'review', 'execution', 'review', 'review'])
        self.assertEqual(result['status'], 'completed')

    def test_unreviewed_work_can_never_be_approved(self):
        result = self.rate_limited_review()
        self.assertFalse([m for m in result['modules'] if m['status'] in modules.APPROVED])
        calls = len(self.log())
        outcome = research.run('moduli', 'm1', code=self.code, resume=True, module='normativa', review_allowed=False)
        self.assertEqual(outcome['status'], 'review_pending')
        self.assertEqual(len(self.log()), calls)

    def test_gpt_budget_per_run_is_a_ceiling(self):
        profiles.create(self.root, 'limitato', {
            'name': 'Limitato', 'request': 'Ricerca sintetica con tetto di chiamate GPT',
            'criteria': ['Concorrenti descritti con prove', 'Normativa descritta con prove'],
            'brief_text': 'BRIEF-LIMITATO', 'budget': {'total_tokens': 1000000, 'gpt_calls': 2},
            'modules': [self.module('concorrenti', 'C1'), self.module('normativa', 'C2')]})
        code = profiles.load(self.root, 'limitato')['code']
        self.queue['review'] = [module_verdict('C1', 'REVISE', [blocking('C1')]), module_verdict('C2')]
        self.queue['execution'] = [self.cited]
        (self.box / 'queue.json').write_text(json.dumps(self.queue))
        result = modules.run('limitato', 'l1', code=code)
        # the second module's review is reserved: the first may use one GPT call only, so no correction starts
        self.assertEqual(self.statuses(result), {'concorrenti': 'budget_exhausted', 'normativa': 'completed'})
        self.assertIn('revisione', result['modules'][0]['reason'])
        self.assertEqual(self.roles(), ['execution', 'review', 'execution', 'review'])
        reviews = [c for c in self.state('l1.concorrenti', 'limitato')['calls'] if c['role'] == 'review']
        self.assertTrue(reviews and all(c.get('reason') for c in reviews))

    def test_correction_review_gets_previous_findings_and_the_diff_and_one_consolidated_report(self):
        self.queue['execution'] = [self.cited] * 3
        self.queue['review'] = [module_verdict('C1'), module_verdict('C2', 'REVISE', [blocking('C2')]), module_verdict('C2')]
        result = self.start()
        self.assertEqual(result['status'], 'completed')
        reviews = self.prompts('review')
        self.assertTrue(all('deterministic_checks_passed' in p for p in reviews))
        # the instructions name the keys, so only the JSON keys of the packet tell them apart
        self.assertNotIn('"previous_review"', reviews[1])
        for key in ('"previous_review"', 'FIX-MODULE-B', '"documents_diff"'):
            self.assertIn(key, reviews[2])
        delivery = (self.root / result['modules'][1]['document']).read_text()
        self.assertIn('Chiamate GPT: motivo e contributo', delivery)
        self.assertIn('revisione indipendente', delivery)

    def test_evidence_from_reuses_an_earlier_run_without_any_fetch(self):
        self.queue['review'] = [module_verdict('C1'), module_verdict('C2')]
        self.assertEqual(self.start()['status'], 'completed')
        reuse = [dict(self.module(m, c), evidence_from='src') for m, c in (('concorrenti', 'C1'), ('normativa', 'C2'))]
        spec = {'name': 'Riuso', 'request': 'Ricerca sintetica che riusa prove già acquisite',
                'criteria': ['Concorrenti descritti con prove', 'Normativa descritta con prove'],
                'brief_text': 'BRIEF-RIUSO', 'budget': {'total_tokens': 1000000}, 'modules': reuse}
        code = profiles.create(self.root, 'riuso', spec)['code']
        target = self.root / 'projects/riuso/runs/src/evidence'
        target.parent.mkdir(parents=True)
        shutil.copytree(self.root / 'projects/moduli/runs/m1.concorrenti/evidence', target)
        fetched = lambda: [c for c in self.http.call_args_list if c.args and c.args[0] == EVIDENCE_URL]
        before = len(fetched())
        self.queue['review'] = [module_verdict('C1'), module_verdict('C2')] * 2  # the fake CLI counts calls across runs
        (self.box / 'queue.json').write_text(json.dumps(self.queue))
        result = modules.run('riuso', 'm1', code=code)
        self.assertEqual(self.statuses(result), {'concorrenti': 'completed', 'normativa': 'completed'})
        self.assertEqual(len(fetched()), before)
        proof = json.loads((self.root / 'projects/riuso/runs/m1.concorrenti/v0/sources-proof.json').read_text())[0]
        self.assertTrue(proof['tool_proof_type'].startswith('engine evidence'))

    def test_evidence_from_refuses_an_altered_archive(self):
        self.queue['review'] = [module_verdict('C1'), module_verdict('C2')]
        self.assertEqual(self.start()['status'], 'completed')
        reuse = [dict(self.module(m, c), evidence_from='src') for m, c in (('concorrenti', 'C1'), ('normativa', 'C2'))]
        code = profiles.create(self.root, 'riuso', {
            'name': 'Riuso', 'request': 'Ricerca sintetica che riusa prove già acquisite',
            'criteria': ['Concorrenti descritti con prove', 'Normativa descritta con prove'],
            'brief_text': 'BRIEF-RIUSO', 'budget': {'total_tokens': 1000000}, 'modules': reuse})['code']
        target = self.root / 'projects/riuso/runs/src/evidence'
        target.parent.mkdir(parents=True)
        shutil.copytree(self.root / 'projects/moduli/runs/m1.concorrenti/evidence', target)
        victim = next((target / 'text').iterdir())
        victim.write_text(victim.read_text() + ' ALTERATO')
        before = self.http.call_count
        result = modules.run('riuso', 'm1', code=code)
        self.assertEqual(self.statuses(result)['concorrenti'], 'module_failed')
        self.assertEqual(self.http.call_count, before)


if __name__ == '__main__':
    unittest.main()
