"""Offline replay of the two modules that the reviewer rejected in the operational verification
(evidence archive, researcher output and engine query log are SYNTHETIC, built here with invented names and
identifiers, in the shape of the real App Store records). No network, no model."""
import json
from pathlib import Path
import tempfile
import unittest

import research
import sources
from acquisition import archive, excerpts, limits, query

BOUNDS = limits.load()
TERMS = ['garden', 'compost', 'pruning', 'trowel', 'giardino']
SHARED_URL = 'https://store.example/search?term=focus'
LONG, SHORT, SELLER = '1000000001', '1000000002', 'Zorblax Example Co'
# One neutral opening, then sentences that mention many terms: the old windowing keeps those and drops the header.
LONG_TEXT = ('A calm invented game for practice and play with colours and shapes, made up for this test only. ' * 3
             + 'Compost garden pruning with a trowel, giardino first. ' * 40)
RECORDS = [  # (trackId, trackName, sellerName, rating, count, description)
    (LONG, 'Example Focus Games', SELLER, '2.33333', '3', LONG_TEXT),
    (SHORT, 'Example Tiny Timer', 'Sample Studio One', '4.5', '120', 'A tiny invented timer. Phrase-short-alpha.'),
    ('1000000003', 'Example Colour Quest', 'Sample Studio Two', '3.8', '40', 'Invented quest. Phrase-beta-unique ' + 'x ' * 600),
    ('1000000004', 'Example Shape Shift', 'Sample Studio Three', '4.1', '77', 'Invented shapes. Phrase-gamma-unique ' + 'y ' * 600),
    ('1000000005', 'Example Word Pond', 'Sample Studio Four', '3.2', '9', 'Invented words. Phrase-delta-unique ' + 'z ' * 600),
    ('1000000006', 'Example Sound Garden', 'Sample Studio Five', '4.9', '501', 'Invented sounds. Phrase-epsilon-unique ' + 'w ' * 600),
    ('1000000007', 'Example Day Planner', 'Sample Studio Six', '2.0', '2', 'Invented planner. Phrase-zeta-unique ' + 'v ' * 600),
]


def build(folder):
    store = archive.Archive(folder)
    raw = store.raw(b'synthetic response body')
    for track, name, seller, rating, count, description in RECORDS:
        text = (f'trackId: {track} | trackName: {name} | sellerName: {seller} | primaryGenreName: Games | '
                f'formattedPrice: Free | currency: USD | averageUserRating: {rating} | userRatingCount: {count} | '
                f'description: {description}')
        store.add(SHARED_URL, text, raw, {'method': 'api record', 'connector': 'apple-search', 'record_id': track})
    return store


class OperationalReplayTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = build(Path(temp.name) / 'e')
        self.items = self.store.items()
        self.text = {i['id']: self.store.text(i) for i in self.items}

    def record(self, track):
        return next(i for i in self.items if f'trackId: {track} |' in self.text[i['id']])

    def pack(self, budget=BOUNDS['evidence_chars']):
        results = [{'items': [i['id'] for i in self.items], 'coverage': {}}]
        return excerpts.pack(self.store, results, TERMS, budget)[0]

    def test_a_long_record_keeps_identifier_title_and_essential_fields(self):
        item = self.record('1000000001')
        full = self.text[item['id']]
        old = excerpts.passages(full, TERMS, excerpts.RECORD_CHARS, 300)  # what the reviewer saw rejected
        self.assertNotIn('sellerName: Zorblax Example Co', old)  # the defect: the header was left out
        shown = next(c for c in self.pack() if c['evidence_id'] == item['id'])
        for field in ('trackId: 1000000001', 'trackName: Example Focus Games', 'sellerName: Zorblax Example Co',
                      'averageUserRating: 2.33333', 'userRatingCount: 3'):
            self.assertIn(field, shown['text'])
        self.assertFalse(shown['complete'])
        self.assertLess(len(shown['text']), excerpts.RECORD_CHARS + 200)
        self.assertEqual(shown['chars'], len(full))

    def test_every_record_of_the_connector_keeps_its_essential_fields_whatever_the_terms(self):
        for terms in ([], ['zzzz-nothing'], TERMS):
            results = [{'items': [i['id'] for i in self.items], 'coverage': {}}]
            chosen = excerpts.pack(self.store, results, terms, BOUNDS['evidence_chars'])[0]
            records = [c for c in chosen if 'record_id' in c]
            self.assertEqual(len(records), 7)
            for c in records:
                self.assertRegex(c['text'], r'^trackId: \d+ \| trackName: ')

    def test_short_records_and_other_sources_are_untouched(self):
        item = self.record('1000000002')
        if len(self.text[item['id']]) <= excerpts.RECORD_CHARS:
            shown = next(c for c in self.pack() if c['evidence_id'] == item['id'])
            self.assertEqual(shown['text'], self.text[item['id']])
        plain = {'provenance': {'method': 'http page'}}
        self.assertEqual(excerpts.shorten(plain, 'x ' * 2000, [], 500), excerpts.passages('x ' * 2000, [], 500, 300))

    def test_citations_of_a_shared_url_are_bound_when_the_quote_is_in_exactly_one_record(self):
        quotes = ['Phrase-short-alpha', 'Phrase-beta-unique', 'Phrase-gamma-unique', 'Phrase-delta-unique',
                  'Phrase-epsilon-unique', 'Phrase-zeta-unique', 'trackName: Example Focus Games']
        output = {'sources': [{'url': SHARED_URL, 'quote': q, 'claim': 'c', 'territory': 't', 'source_type': 's'}
                              for q in quotes]}
        cited = [s for s in output['sources'] if not s.get('evidence_id')]
        self.assertGreaterEqual(len(cited), 7)  # citations that the gate rejects for a missing id
        bound = research.bind_citations(output, (self.store, self.items))
        self.assertEqual(len(bound), len(cited))
        for source in cited:
            item = self.store.items([source['evidence_id']])[0]
            self.assertIn(sources.normalized(source['quote']), sources.normalized(self.store.text(item)))
            self.assertEqual(sources.evidence_match(self.store, self.items, sources.public_url(source['url'])[0],
                                                    sources.normalized(source['quote']), source['evidence_id'])['id'],
                             source['evidence_id'])

    def test_an_ambiguous_or_absent_quote_is_never_bound(self):
        shared = self.items[0]['url']
        twin = self.store.add(shared, 'trackId: 1 | trackName: Twin | note: dup-quote', self.items[0]['raw_sha256'],
                              {'method': 'api record', 'record_id': 'twin'})
        again = self.store.add(shared, 'trackId: 2 | trackName: Twin2 | note: dup-quote', self.items[0]['raw_sha256'],
                               {'method': 'api record', 'record_id': 'twin2'})
        items = self.store.items()
        output = {'sources': [{'url': shared, 'quote': 'dup-quote', 'claim': 'c', 'territory': 't', 'source_type': 's'},
                              {'url': shared, 'quote': 'nowhere in any record', 'claim': 'c', 'territory': 't', 'source_type': 's'},
                              {'url': shared, 'quote': 'trackName: Twin2', 'claim': 'c', 'territory': 't', 'source_type': 's'}]}
        self.assertEqual([b['evidence_id'] for b in research.bind_citations(output, (self.store, items))], [again])
        self.assertNotIn('evidence_id', output['sources'][0])
        self.assertNotIn('evidence_id', output['sources'][1])
        with self.assertRaisesRegex(sources.GateError, 'evidence_id'):
            sources.evidence_match(self.store, items, shared, 'dup-quote')
        self.assertTrue(twin != again)

    def test_the_reviewer_gets_the_engine_query_log_with_what_was_not_shown_at_first(self):
        ids = [f'{n:024x}' for n in range(1, 7)]
        hit = lambda *picked: {'matches': len(picked), 'items': [{'id': i, 'url': SHARED_URL, 'record_id': i[-3:]} for i in picked]}
        rounds = [[{'op': 'find', 'terms': ['813598-2026']}, hit(ids[0], ids[1])],
                  [{'op': 'find', 'terms': ['example buyer']}, hit(ids[1], ids[2], ids[3])],
                  [{'op': 'find', 'terms': ['lot']}, hit(ids[4])],
                  [{'op': 'find', 'terms': ['award']}, hit(ids[5], ids[0])]]
        asked = [(q, r) for q, r in rounds]
        self.assertEqual([q['op'] for q, _ in asked], ['find'] * 4)
        log = research.query_log(asked, shown=[])
        self.assertEqual(len(log['queries']), 4)
        self.assertEqual(log['queries'][0]['request']['terms'], ['813598-2026'])
        ids = {i['id'] for _, r in asked for i in r['items']}
        self.assertEqual(set(log['retrieved_that_were_not_shown_at_first']), ids)
        known = sorted(ids)[:2]
        self.assertEqual(set(research.query_log(asked, shown=known)['retrieved_that_were_not_shown_at_first']), ids - set(known))
        self.assertEqual(research.query_log([({'op': 'item', 'id': 'x'}, {'error': 'Budget'})], [])['queries'][0]['error'], 'Budget')

    def test_the_log_is_built_from_the_engine_answers_not_from_what_the_model_says(self):
        reader = query.Reader(self.store, dict(BOUNDS, query_calls=5))
        item = self.record('1000000001')
        answers = reader.answer([{'op': 'item', 'id': item['id']}, {'op': 'find', 'terms': ['Zorblax']}])
        log = research.query_log(answers, shown=[])
        self.assertIn(item['id'], log['retrieved_that_were_not_shown_at_first'])
        self.assertEqual(log['queries'][1]['matches'], 1)


    def test_a_rare_identifier_outranks_several_common_terms(self):
        raw = self.items[0]['raw_sha256']
        ids = [self.store.add(f'https://x.example/{n}', f'notice N-{n} | garden shed formation garden text', raw,
                              {'method': 'api record', 'record_id': str(n)}) for n in range(30)]
        rare = self.store.add('https://x.example/rare', 'notice ZZ-777 | unrelated', raw, {'method': 'api record', 'record_id': 'r'})
        results = [{'items': ids + [rare], 'coverage': {}}]
        first = excerpts.pack(self.store, results, ['garden shed', 'formation', 'garden', 'ZZ-777'], 3000)[0]
        self.assertEqual(first[0]['evidence_id'], rare)


if __name__ == '__main__':
    unittest.main()
