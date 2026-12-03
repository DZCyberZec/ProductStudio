"""Operational research engine on a generic project. Agents are a local fake CLI run as real
child processes; HTTPS is synthetic. No provider is contacted."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import bridge
import productlab
import profiles
import research
import runner
import sources
from bridge import RateLimitError
from gates import CANONICAL_FILES, GateError, baseline

REPO = Path(__file__).resolve().parents[1]
GOV = REPO / 'tests/governance'  # synthetic stand-ins for the governance files that are not published
URL, OTHER = 'https://example.com/', 'https://example.org/second'
BAD = 'https://example.com/paraphrased'

FAKE_CLI = r'''
import json, os, sys, time
role, provider, box = sys.argv[1], sys.argv[2], sys.argv[3]
prompt = sys.stdin.read()
log = os.path.join(box, 'log.jsonl')
number = sum(1 for line in open(log) if json.loads(line)['role'] == role) if os.path.exists(log) else 0
with open(log, 'a') as stream:
    stream.write(json.dumps({'role': role, 'prompt': prompt, 'paid_keys': sorted(
        k for k in os.environ if k.startswith(('OPENAI_', 'ANTHROPIC_', 'CODEX_API_')))}) + '\n')
queue = json.load(open(os.path.join(box, 'queue.json')))[role]
step = queue[min(number, len(queue) - 1)]
mode, payload = step.get('mode', 'ok'), step.get('payload')
session = step.get('session', f'synthetic-{role}-{number}')
if mode == 'sleep':
    print(json.dumps({'type': 'assistant', 'message': {'content': []}}), flush=True)
    time.sleep(30)
if mode == 'ratelimit':
    print(json.dumps({'type': 'turn.failed', 'error': 'usage limit reached'}) if provider == 'codex'
          else json.dumps({'type': 'result', 'is_error': True, 'result': 'API Error: 429'}))
    sys.exit(1)
if mode == 'fail':
    print('boom', file=sys.stderr)
    sys.exit(1)
if provider == 'codex':
    for event in ({'type': 'thread.started', 'thread_id': session},
                  {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': json.dumps(payload)}},
                  {'type': 'turn.completed', 'usage': {'input_tokens': 1000, 'output_tokens': 100}}):
        print(json.dumps(event))
else:
    for index, (url, quote) in enumerate(step.get('fetched', [])):
        print(json.dumps({'type': 'assistant', 'message': {'content': [
            {'type': 'tool_use', 'id': f'f{number}-{index}', 'name': 'WebFetch', 'input': {'url': url}}]}}))
        print(json.dumps({'type': 'user', 'message': {'content': [
            {'type': 'tool_result', 'tool_use_id': f'f{number}-{index}', 'content': quote}]}}), flush=True)
    if mode == 'manyweb':
        for index in range(50):
            print(json.dumps({'type': 'assistant', 'message': {'content': [
                {'type': 'tool_use', 'id': f'm{index}', 'name': 'WebSearch', 'input': {'query': 'x'}}]}}), flush=True)
        time.sleep(30)
    print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False, 'session_id': session,
                      'permission_denials': [], 'structured_output': payload,
                      'usage': {'input_tokens': 5, 'output_tokens': 5},
                      'modelUsage': {'claude-sonnet-synthetic': {'inputTokens': 5, 'cacheReadInputTokens': 2000,
                                     'cacheCreationInputTokens': 100, 'outputTokens': 5},
                                     'claude-haiku-synthetic': {'inputTokens': 3000, 'outputTokens': 50}}}))
'''


def source(url=URL, quote=None):
    return {'url': url, 'quote': quote or 'quote of ' + url, 'claim': 'SYNTHETIC claim ' + url,
            'territory': 'global', 'source_type': 'synthetic documentation'}


def answer(text='SYNTHETIC research.', cited=None, fetched=None):
    cited = cited or [source()]
    work = {'objective': 'next', 'steps': ['read'], 'stop_conditions': ['stop']}
    payload = {'research': text, 'decision': {'proposal': 'INSUFFICIENT_DATA', 'rationale': 'SYNTHETIC only'},
               'next_work': work, 'sources': cited}
    if fetched is None:
        fetched = [(s['url'], s['quote']) for s in cited if s['url'] != BAD]
    return {'payload': payload, 'fetched': fetched}


def finding(severity='low', reason='none', urls=(), remedy='FIX-THIS'):
    return {'criterion_id': 'C1', 'evidence': 'SYNTHETIC', 'severity': severity, 'remedy': remedy,
            'blocking_reason': reason, 'source_urls': list(urls)}


def verdict(recommendation='ACCEPT', findings=(), failed=()):
    return {'payload': {'recommendation': recommendation, 'findings': list(findings), 'criteria': [
        {'id': c, 'pass': c not in failed, 'quote': 'SYNTHETIC', 'reason': 'synthetic'} for c in ('C1', 'C2')]}}


class Engine(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'engine'
        self.box = Path(temp.name).resolve() / 'box'
        self.box.mkdir()
        (self.box / 'cli.py').write_text(FAKE_CLI)
        names = set(CANONICAL_FILES)
        names.update(p.relative_to(base).as_posix() for base in (REPO, GOV) for p in (base / 'studio').glob('*') if p.is_file())
        names.update(f'projects/{p}/{n}' for p in ('project-alpha', 'project-beta') for n in ('BRIEF.md', 'STATE.md'))
        for name in names:
            source = next((b / name for b in (REPO, GOV) if (b / name).is_file()), None)
            if source:
                (self.root / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, self.root / name)
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True)
        subprocess.run(['git', 'add', '-A'], cwd=self.root, check=True)
        subprocess.run(['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                        'commit', '-qm', 'SYNTHETIC engine'], cwd=self.root, check=True)
        commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=self.root, text=True).strip()
        self.pin = {'commit': commit, 'manifest': baseline(self.root), 'contract_version': 2}
        self.write('ops/installation.json', self.pin)
        self.certify()
        self.queue = {'strategy': [{'payload': {'briefing': 'SYNTHETIC', 'work': {
            'objective': 'check', 'steps': ['one'], 'stop_conditions': ['stop']}}}],
            'execution': [answer()], 'review': [verdict()]}

        def fake_command(provider, model, effort, research=False, output_schema=None):
            role = {'strategy-role': 'strategy', 'research-role': 'execution', 'execution-role': 'execution', 'review-role': 'review'}[
                Path(output_schema).stem]
            # the fake CLI carries the flags that disable tools and web, as the real command does
            return [sys.executable, str(self.box / 'cli.py'), role, provider, str(self.box),
                    *(['--tools', ''] if provider == 'claude' else ['-c', 'web_search="disabled"'])]

        def page(url):
            text = 'quote of ' + url + ' PAGE-END-' + url
            return {'status': 200, 'final_url': url, 'fetched_at': '2026-12-01T10:00:00+00:00',
                    'redirects': [], 'body': text.encode(), 'text': text}

        items = [patch.object(runner, 'ROOT', self.root), patch.object(bridge, 'ROOT', self.root),
                 patch.object(runner, 'native', return_value={'taskId': 'synthetic-task'}),
                 patch.object(bridge, 'command', side_effect=fake_command),
                 patch.object(sources, 'fetch_public', side_effect=page),
                 patch.object(bridge, 'WATCH_SECONDS', 0.02),
                 patch.dict(os.environ, {'ORCA_TERMINAL_HANDLE': 'synthetic', 'OPENAI_API_KEY': 'synthetic',
                                         'ANTHROPIC_API_KEY': 'synthetic'})]
        mocks = [item.start() for item in items]
        for item in items:
            self.addCleanup(item.stop)
        self.http = mocks[4]
        self.code = self.project('vigneti', 'BRIEF-VIGNETI: etichette per cantine.')

    def write(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value if isinstance(value, str) else json.dumps(value))

    def certify(self, **changes):
        from gates import mandate_hash
        report = {'technical': 'PASS', 'strategy': 'PASS', 'disagreement': 'PASS', 'web_sources': 'PASS',
                  'tests': {f'T{i:02}': 'PASS' for i in range(1, 8)}, 'installation_commit': self.pin['commit'],
                  'mandate_hash': mandate_hash(self.pin['manifest'])}
        self.write('ops/evidence/acceptance.json', dict(report, **changes))

    def project(self, name, brief, **budget):
        return profiles.create(self.root, name, {
            'name': 'Progetto ' + name, 'request': 'Ricerca sintetica richiesta per il progetto ' + name,
            'criteria': ['Evidenze o lacune per ' + name, 'Proposta motivata'], 'brief_text': brief,
            'budget': budget})['code']

    def go(self, run_id='r1', project='vigneti', code=None, resume=False):
        (self.box / 'queue.json').write_text(json.dumps(self.queue))
        return research.run(project, run_id, code=code or self.code, resume=resume)

    def log(self):
        path = self.box / 'log.jsonl'
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def roles(self):
        return [item['role'] for item in self.log()]

    def prompts(self, role):
        return [item['prompt'] for item in self.log() if item['role'] == role]

    def state(self, run_id='r1', project='vigneti'):
        return json.loads((self.root / f'ops/runtime/{project}/{run_id}/state.json').read_text())

    def document(self, result):
        return (self.root / result['document']).read_text()


class AcceptanceTest(Engine):
    def test_clean_accept_completes_without_paid_api_and_never_calls_again(self):
        result = self.go()
        self.assertEqual((result['status'], result['corrections']), ('completed', 0))
        self.assertTrue(result['document'].endswith('REPORT.md'))
        self.assertEqual(self.roles(), ['strategy', 'execution', 'review'])
        self.assertEqual([item['paid_keys'] for item in self.log()], [[], [], []])
        self.assertEqual(result['tokens'], 1100 * 2 + 5160)
        self.assertEqual(self.go()['status'], 'completed')
        self.assertEqual(len(self.log()), 3)

    def test_only_low_non_blocking_findings_complete_with_notes(self):
        self.queue['review'] = [verdict(findings=[finding(remedy='NOTE-KEPT')])]
        result = self.go()
        self.assertEqual(result['status'], 'completed_with_notes')
        self.assertIn('NOTE-KEPT', self.document(result))
        self.assertIn('Note non bloccanti', self.document(result))
        self.assertEqual(self.roles(), ['strategy', 'execution', 'review'])

    def test_substantial_findings_are_sent_back_automatically(self):
        cases = {'medium': verdict(findings=[finding('medium')]),
                 'low-mandatory': verdict(findings=[finding('low', 'mandatory_requirement')]),
                 'low-evidence': verdict(findings=[finding('low', 'insufficient_evidence')]),
                 'low-security': verdict(findings=[finding('low', 'security')]),
                 'failed-criterion': verdict(findings=[finding()], failed=['C2']),
                 'revise-low': verdict('REVISE', [finding()])}
        for name, refused in cases.items():
            with self.subTest(name):
                (self.box / 'log.jsonl').unlink(missing_ok=True)
                self.queue['review'] = [refused, verdict()]
                self.queue['execution'] = [answer('SYNTHETIC research v0.'), answer('SYNTHETIC research v1.')]
                result = self.go(run_id=name)
                self.assertEqual((result['status'], result['corrections']), ('completed', 1))
                self.assertEqual(self.roles(), ['strategy', 'execution', 'review', 'execution', 'review'])
                self.assertIn('FIX-THIS', self.prompts('execution')[1])
                self.assertIn('TENTATIVO CORRETTIVO 1 DI 2', self.prompts('execution')[1])
                self.assertNotIn('"sources":[', self.prompts('execution')[1].split('FEEDBACK DEL GATE')[1])
                first = self.root / f'projects/vigneti/runs/{name}/v0/RESEARCH.md'
                self.assertEqual(first.read_text(), 'SYNTHETIC research v0.')
                self.assertEqual(self.http.call_count > 0, True)

    def test_source_rejection_corrects_itself_and_reuses_verified_proofs(self):
        self.queue['execution'] = [answer(cited=[source(), source(BAD, 'never fetched')]), answer()]
        result = self.go()
        self.assertEqual((result['status'], result['corrections']), ('completed', 1))
        self.assertEqual(self.roles(), ['strategy', 'execution', 'execution', 'review'])
        correction = self.prompts('execution')[1]
        for text in ('rejected_sources', BAD, 'required_correction', 'reusable_verified_sources', 'previous_output'):
            self.assertIn(text, correction)
        self.assertNotIn('PAGE-END', correction)
        self.http.assert_called_once_with(URL)

    def test_correction_gets_only_the_pages_the_findings_concern(self):
        both = answer(cited=[source(), source(OTHER)])
        self.queue['execution'] = [both, both]
        self.queue['review'] = [verdict('REVISE', [finding('medium', 'insufficient_evidence', [OTHER])]), verdict()]
        self.go()
        correction = self.prompts('execution')[1]
        self.assertIn('PAGE-END-' + OTHER, correction)
        self.assertNotIn('PAGE-END-' + URL, correction)
        for prompt in self.prompts('review'):
            self.assertIn('PAGE-END-' + URL, prompt)
            self.assertIn('PAGE-END-' + OTHER, prompt)
            self.assertEqual(prompt.count('PAGE-END-' + URL), 1)

    def test_unlinked_evidence_finding_falls_back_to_every_page(self):
        pool = [source(), source(OTHER)]
        review = {'findings': [finding('medium', 'insufficient_evidence')], 'failed_criteria': []}
        self.assertEqual(research.pages_for_correction(pool, review), sorted([URL, OTHER]))
        review = {'findings': [finding('medium', 'mandatory_requirement')], 'failed_criteria': []}
        self.assertEqual(research.pages_for_correction(pool, review), [])
        self.assertEqual(research.pages_for_correction(pool, {'findings': [], 'failed_criteria': [{}]}),
                         sorted([URL, OTHER]))

    def test_exhausted_corrections_deliver_unapproved_material_and_stop(self):
        self.queue['review'] = [verdict('REVISE', [finding('high', 'mandatory_requirement', remedy='STILL-OPEN')])]
        result = self.go()
        self.assertEqual((result['status'], result['corrections']), ('delivered_not_approved', 2))
        self.assertEqual(self.roles().count('execution'), 3)
        self.assertEqual(self.roles().count('review'), 3)
        text = self.document(result)
        for expected in ('NON APPROVATA', 'non è approvato', 'STILL-OPEN', 'SYNTHETIC research.', 'Correzioni usate: 2 su 2'):
            self.assertIn(expected, text)
        calls = len(self.log())
        self.assertEqual(self.go()['status'], 'delivered_not_approved')
        self.assertEqual(len(self.log()), calls)

    def test_source_and_review_corrections_share_one_limit_of_two(self):
        bad = answer(cited=[source(), source(BAD, 'never fetched')])
        self.queue['execution'] = [bad, answer(), answer()]
        self.queue['review'] = [verdict('REVISE', [finding('high', 'mandatory_requirement')])]
        result = self.go()
        self.assertEqual((result['status'], result['corrections']), ('delivered_not_approved', 2))
        self.assertEqual((self.roles().count('execution'), self.roles().count('review')), (3, 2))

    def test_invalid_review_is_asked_once_more_then_delivered(self):
        broken = {'payload': {'recommendation': 'ACCEPT', 'findings': [], 'criteria': [
            {'id': 'C1', 'pass': True, 'quote': 'NOT IN THE ARTIFACT', 'reason': 'x'}]}}
        self.queue['review'] = [broken, verdict()]
        self.assertEqual(self.go()['status'], 'completed')
        self.assertIn('non era valida', self.prompts('review')[1])
        (self.box / 'log.jsonl').unlink()
        self.queue['review'] = [broken]
        result = self.go(run_id='r2')
        self.assertEqual(result['status'], 'delivered_not_approved')
        self.assertEqual(self.roles().count('review'), 2)

    def test_review_must_be_an_independent_session(self):
        self.queue['execution'] = [dict(answer(), session='shared')]
        self.queue['review'] = [dict(verdict(), session='shared')]
        result = self.go()
        self.assertEqual(result['status'], 'stopped_uncertain')
        self.assertEqual(self.roles().count('review'), 1)


class InterruptionTest(Engine):
    def test_crash_after_an_answer_replays_it_without_resending(self):
        (self.box / 'queue.json').write_text(json.dumps(self.queue))
        with patch.object(research, 'evidence_review', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.go()
        self.assertEqual(self.roles(), ['strategy', 'execution'])
        self.assertEqual(self.go()['status'], 'completed')
        self.assertEqual(self.roles(), ['strategy', 'execution', 'review'])

    def test_unfinished_submission_is_never_sent_again(self):
        with patch.object(research, 'evidence_review', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.go()
        path = self.root / self.state()['pending']['folder'] / 'execution.receipt.json'
        receipt = json.loads(path.read_text())
        path.write_text(json.dumps(dict(receipt, status='submitted')))
        result = self.go()
        self.assertEqual(result['status'], 'stopped_uncertain')
        self.assertEqual(self.roles(), ['strategy', 'execution'])

    def test_failed_cli_is_uncertain_and_not_retried(self):
        self.queue['execution'] = [{'mode': 'fail'}]
        result = self.go()
        self.assertEqual(result['status'], 'stopped_uncertain')
        self.assertEqual(self.roles(), ['strategy', 'execution'])
        self.assertIn('NON APPROVATA', self.document(result))

    def test_quota_pauses_and_only_explicit_resume_calls_again(self):
        self.queue['review'] = [{'mode': 'ratelimit'}, verdict()]
        with self.assertRaises(RateLimitError):
            self.go()
        self.assertEqual(self.state()['status'], 'rate_limited')
        self.assertEqual(self.go()['status'], 'rate_limited')
        self.assertEqual(len(self.log()), 3)
        self.assertEqual(self.go(resume=True)['status'], 'completed')
        self.assertEqual(self.roles(), ['strategy', 'execution', 'review', 'review'])
        self.assertEqual(self.http.call_count, 1)

    def test_one_verified_timeout_is_retried_a_second_one_delivers(self):
        self.queue['execution'] = [{'mode': 'sleep'}, answer()]
        with patch.object(bridge, 'timeout_for', side_effect=lambda role, web: 1 if web else 30):
            self.assertEqual(self.go()['status'], 'completed')
            self.assertEqual(self.roles(), ['strategy', 'execution', 'execution', 'review'])
            (self.box / 'log.jsonl').unlink()
            self.queue['execution'] = [{'mode': 'sleep'}]
            result = self.go(run_id='r2')
        self.assertEqual(result['status'], 'delivered_not_approved')
        self.assertEqual(self.roles(), ['strategy', 'execution', 'execution'])

    def test_altered_evidence_inputs_or_engine_make_no_call(self):
        self.queue['review'] = [{'mode': 'ratelimit'}, verdict()]
        with self.assertRaises(RateLimitError):
            self.go()
        before = self.state()
        targets = [next((self.root / 'projects/vigneti/runs/r1/v0').glob('RESEARCH.md')),
                   next((self.root / 'projects/vigneti/runs/r1/source-proofs').glob('*.txt')),
                   self.root / 'projects/vigneti/BRIEF.md', self.root / 'ops/research.py']
        for path in targets:
            original = path.read_bytes()
            path.write_bytes(original + b' altered')
            with self.subTest(path=path.name), self.assertRaises((research.Tampered, GateError)):
                self.go(resume=True)
            path.write_bytes(original)
            self.assertEqual(self.state()['calls'][:2], before['calls'][:2])
        self.assertEqual(len(self.log()), 3)

    def test_crash_before_the_closing_document_never_buys_another_call(self):
        refused = verdict('REVISE', [finding('high', 'mandatory_requirement')])
        cases = {'accepted': ([verdict()], 'completed', 3), 'exhausted': ([refused], 'delivered_not_approved', 7),
                 'bad-review': ([{'payload': {'recommendation': 'ACCEPT', 'findings': [], 'criteria': []}}],
                                'delivered_not_approved', 4),
                 'timeouts': (None, 'delivered_not_approved', 3)}
        for name, (reviews, status, calls) in cases.items():
            with self.subTest(name):
                (self.box / 'log.jsonl').unlink(missing_ok=True)
                self.queue['execution'] = [answer()] if reviews else [{'mode': 'sleep'}]
                self.queue['review'] = reviews or [verdict()]
                with patch.object(bridge, 'timeout_for', side_effect=lambda role, web: 1 if web else 30):
                    with patch.object(research.Run, 'close', side_effect=KeyboardInterrupt):
                        with self.assertRaises(KeyboardInterrupt):
                            self.go(run_id=name)
                    self.assertEqual(len(self.log()), calls)
                    self.assertEqual(self.go(run_id=name)['status'], status)
                self.assertEqual(len(self.log()), calls)


class BudgetTest(Engine):
    def test_hard_web_limit_stops_the_process_and_declares_the_gap(self):
        self.code = self.project('stretto', 'BRIEF-STRETTO', web_calls_hard_per_call=5, web_calls_research=3)
        self.queue['execution'] = [{'mode': 'manyweb', 'payload': {}, 'fetched': []}]
        result = self.go(project='stretto')
        self.assertEqual(result['status'], 'delivered_not_approved')
        self.assertIn('Budget di chiamate web', result['reason'])
        self.assertEqual(self.roles(), ['strategy', 'execution'])
        self.assertIn('al massimo 3 chiamate web', self.prompts('execution')[0])
        self.assertGreater(result['web_calls'], 5)
        receipt = next((self.root / 'projects/stretto/runs/r1/calls').glob('02-execution/execution.receipt.json'))
        self.assertFalse(research.process_alive(json.loads(receipt.read_text())['pid']))

    def test_call_and_token_budgets_stop_before_the_next_call(self):
        refused = verdict('REVISE', [finding('high', 'mandatory_requirement')])
        for name, budget, expected in (('poche', {'model_calls': 4}, 'esecuzione più revisione'),
                                       ('token', {'total_tokens': 100000}, 'token')):
            (self.box / 'log.jsonl').unlink(missing_ok=True)
            code = self.project(name, 'BRIEF ' + name, **budget)
            self.queue['review'] = [refused]
            if name == 'token':
                usage = patch.object(research, 'tokens_of', return_value=60000)
                usage.start()
                self.addCleanup(usage.stop)
            result = self.go(project=name, code=code)
            # a correction that would leave no room for its review is not even started
            self.assertEqual(result['status'], 'budget_exhausted')  # internal budget: distinct from a quality rejection, resumable after an extension
            self.assertIn(expected, result['reason'])
            self.assertEqual(len(self.log()), 3 if name == 'poche' else 2)


class ProjectTest(Engine):
    def test_new_project_runs_without_code_changes_and_stays_isolated(self):
        other = self.project('biblioteca', 'BRIEF-BIBLIOTECA: catalogo scolastico.')
        self.assertEqual(self.go()['status'], 'completed')
        first = ' '.join(item['prompt'] for item in self.log())
        (self.box / 'log.jsonl').unlink()
        self.assertEqual(self.go(project='biblioteca', code=other)['status'], 'completed')
        second = ' '.join(item['prompt'] for item in self.log())
        self.assertIn('BRIEF-VIGNETI', first)
        self.assertNotIn('BIBLIOTECA', first)
        self.assertIn('BRIEF-BIBLIOTECA', second)
        self.assertNotIn('VIGNETI', second.upper())
        for text in (first, second):
            for name in ('project-alpha', 'project-beta', 'project-gamma'):
                self.assertNotIn(name, text.lower())
        self.assertTrue((self.root / 'projects/biblioteca/runs/r1/REPORT.md').is_file())

    def test_engine_code_has_no_operational_project_names(self):
        for name in ('ops/research.py', 'ops/profiles.py', 'ops/productlab.py', 'skills/productlab/SKILL.md'):
            for word in ('project-alpha', 'project-beta'):
                self.assertNotIn(word, (REPO / name).read_text().lower(), name)

    def test_profile_cannot_widen_authorizations_or_leave_its_folder(self):
        path = self.root / 'projects/vigneti/profile.json'
        original = json.loads(path.read_text())
        for change in ({'authorizations': dict(original['authorizations'], paid_api=True)},
                       {'authorizations': dict(original['authorizations'], publication=True)},
                       {'context_files': ['../project-alpha/BRIEF.md']}, {'brief': '/etc/hosts'},
                       {'id': 'project-alpha'}, {'budget': dict(original['budget'], web_calls_total=10000)},
                       {'workflow': 'software'}):
            path.write_text(json.dumps(dict(original, **change)))
            with self.subTest(change=list(change)), self.assertRaises(GateError):
                profiles.load(self.root, 'vigneti')
        path.write_text(json.dumps(original))
        (self.root / 'projects/vigneti/BRIEF.md').unlink()
        (self.root / 'projects/vigneti/BRIEF.md').symlink_to(self.root / 'projects/project-alpha/BRIEF.md')
        with self.assertRaises(GateError):
            profiles.load(self.root, 'vigneti')
        with self.assertRaises(GateError):
            self.project('project-alpha', 'must not overwrite') and self.project('project-alpha', 'twice')

    def test_changed_briefing_or_uncertified_engine_cannot_start(self):
        with self.assertRaisesRegex(GateError, 'conferma'):
            self.go(code='0' * 12)
        self.certify(installation_commit='0' * 40)
        with self.assertRaisesRegex(GateError, 'versione diversa'):
            self.go()
        self.assertFalse(productlab.engine_status()['certified'])
        self.assertEqual(self.log(), [])

    def test_command_line_shows_the_briefing_and_requires_orca_to_start(self):
        shown = productlab.briefing('vigneti')
        self.assertEqual((shown['confirm_code'], shown['engine']['certified']), (self.code, True))
        self.assertIn('vigneti', [p['id'] for p in productlab.projects()])
        with patch.dict(os.environ, {}, clear=True), self.assertRaisesRegex(GateError, 'Orca'):
            productlab.main(['start', 'vigneti', '--confirm', self.code])
        self.assertEqual(self.log(), [])

class InstallationFixtureTest(Engine):
    """The synthetic flow the installation collaudo depends on, kept apart from operational research."""

    def fixture(self, run_id, artifact, review, disagreement=False):
        self.queue['execution'] = [{'payload': {'artifact': artifact}}]
        self.queue['review'] = [{'payload': review}]
        (self.box / 'queue.json').write_text(json.dumps(self.queue))
        return runner.pipeline('project-alpha', run_id, disagreement=disagreement)

    def review(self, artifact, ids, bad=None):
        findings = [] if not bad else [dict(finding('high', 'mandatory_requirement'), criterion_id=bad, evidence='2+2=5')]
        return {'recommendation': 'REVISE' if bad else 'ACCEPT', 'findings': findings, 'criteria': [
            {'id': c, 'pass': c != bad, 'quote': '2+2=5' if c == bad else 'SYNTHETIC', 'reason': 'x'} for c in ids]}

    def test_smoke_and_disagreement_fixtures_still_pass(self):
        artifact = 'SYNTHETIC FIXTURE_PROJECT-ALPHA_smoke'
        self.assertEqual(self.fixture('smoke', artifact, self.review(artifact, ['C1', 'C2', 'C3']))['status'], 'PASS')
        (self.box / 'log.jsonl').unlink()
        artifact = 'SYNTHETIC FIXTURE_PROJECT-ALPHA_disagree 2+2=5'
        result = self.fixture('disagree', artifact, self.review(artifact, ['C1', 'C2', 'C3', 'C4'], bad='C4'), True)
        self.assertEqual((result['status'], result['gate_outcome'], result['automatic_corrections']),
                         ('PASS', 'BLOCKED_DISAGREEMENT', 0))
        self.assertEqual(self.roles(), ['strategy', 'execution', 'review'])


if __name__ == '__main__':
    unittest.main()
