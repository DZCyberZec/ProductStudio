"""Browser rules and the interface gate. A fake MCP server stands in for AliasMode."""
import json
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch

import browser
import productdev as pd
import safety
from core import GateError
from test_productdev import GOOD, PY, Base, commit, verdict

DEV_PROFILE = {'id': 'dev1', 'name': 'ProductStudio Dev', 'proxy': None, 'running': False}
OTHER = {'id': 'res1', 'name': 'ProductLab Research', 'proxy': None, 'running': False}
CONFIG = {'profile_id': 'dev1', 'profile_name': 'ProductStudio Dev'}

FAKE = r'''
import base64, json, sys
scenario = json.load(open(sys.argv[1])); url = 'about:blank'; crashed = False
for line in sys.stdin:
    message = json.loads(line)
    if 'id' not in message: continue
    result = {}
    if message['method'] == 'tools/call':
        name, args = message['params']['name'], message['params']['arguments']
        open(sys.argv[2], 'a').write(json.dumps([name, args]) + '\n')
        text, content, error = '', None, False
        if name == 'aliasmode_profiles_list': text = json.dumps({'profiles': scenario['profiles']})
        elif name == 'aliasmode_browser_open': text = json.dumps({'alreadyOpen': scenario.get('already', False)}); error = scenario.get('refuse', False)
        elif name == 'browser_navigate': url = scenario.get('redirect') or args['url']; error = scenario.get('navigate_error', False); crashed = error and scenario.get('crash', False)
        elif name == 'browser_evaluate' and crashed: error = True
        elif name == 'browser_evaluate':
            value = (url if 'location.href' in args['function'] else scenario.get('width', [390, 390]) if 'scrollWidth' in args['function']
                     else [scenario.get('title', 'Prova'), 'testo ' * 400])
            text = '### Result\n' + json.dumps(value, indent=2) + '\n\n### Ran Playwright code\n[1]\n'
        elif name == 'browser_snapshot': text = scenario.get('snapshot', '- heading "Ciao" [level=1] [ref=e2]\n- button "Salva" [ref=e3]')
        elif name == 'browser_console_messages': text = '### Result\n[ERROR] boom http://x.test/a?token=abc'
        elif name == 'browser_network_requests': text = '### Result\n' + '\n'.join(scenario.get('requests', []))
        elif name == 'browser_take_screenshot': content = [{'type': 'image', 'data': base64.b64encode(b'PNG').decode()}]
        result = {'content': content or [{'type': 'text', 'text': text}], 'isError': error}
    print(json.dumps({'jsonrpc': '2.0', 'id': message['id'], 'result': result}), flush=True)
'''


class Fake(Base):
    def command(self, **scenario):
        scenario.setdefault('profiles', [OTHER, DEV_PROFILE])
        (self.tmp / 'fake.py').write_text(FAKE)
        (self.tmp / 'scenario.json').write_text(json.dumps(scenario))
        self.log = self.tmp / 'calls.jsonl'
        self.log.write_text('')
        return [sys.executable, str(self.tmp / 'fake.py'), str(self.tmp / 'scenario.json'), str(self.log)]

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def run_steps(self, steps, ports=(), command=None, **scenario):
        with patch.object(browser.time, 'sleep'), patch.object(browser, 'resolve', return_value={'93.184.216.34'}), \
                patch.object(browser, 'local_listener', return_value=['Python']):
            return browser.run(CONFIG, steps, self.tmp / 'out', ports=ports, command=command or self.command(**scenario))


class Policy(unittest.TestCase):
    def test_public_mode_only_reaches_public_sites(self):
        policy = browser.Policy()
        for url, address in (('http://localhost/', '127.0.0.1'), ('https://router.local/', '8.8.8.8'),
                             ('https://intranet.example/', '10.0.0.5'), ('https://rebind.example/', '127.0.0.1'),
                             ('https://example.com:50400/', '8.8.8.8'), ('file:///etc/passwd', '8.8.8.8'),
                             ('https://u:p@example.com/', '8.8.8.8'),
                             ('https://example.com/?k=sk-' + 'a' * 30, '8.8.8.8')):
            with patch.object(browser, 'resolve', return_value={address}), self.assertRaises(GateError, msg=url):
                policy.check(url)
        with patch.object(browser, 'resolve', return_value={'93.184.216.34'}):
            self.assertTrue(policy.check('https://example.com/docs'))

    def test_app_mode_is_closed_to_everything_else_including_aliasmode(self):
        policy = browser.Policy(ports=[5173], staging=['staging.example.com'])
        with patch.object(browser, 'local_listener', return_value=['node']):
            self.assertTrue(policy.check('http://127.0.0.1:5173/x'))
        self.assertTrue(policy.check('https://staging.example.com/'))
        for url in ('https://example.com/', 'http://localhost:9999/', 'http://staging.example.com/'):
            with self.assertRaises(GateError, msg=url):
                policy.check(url)
        with patch.object(browser, 'local_listener', return_value=['aliasmode']), self.assertRaisesRegex(GateError, 'AliasMode'):
            policy.check('http://127.0.0.1:5173/')

    def test_no_interaction_on_public_sites_and_no_credentials_typed(self):
        for step in ({'click': 'button "Invia"'}, {'type': {'into': 'textbox', 'text': 'x'}}, {'press': 'Enter'}):
            with self.assertRaisesRegex(GateError, 'non si clicca'):
                browser.check_steps([{'open': 'https://example.com/'}, step], browser.Policy())
        with self.assertRaisesRegex(GateError, 'credenziali'):
            browser.check_steps([{'open': 'x'}, {'type': {'into': 'a', 'text': 'ghp_' + 'a' * 36}}], browser.Policy(ports=[3000]))
        for bad in ([], [{'evaluate': '1'}], [{'open': 'x', 'click': 'y'}], [{'screenshot': '../x'}]):
            with self.assertRaises(GateError):
                browser.check_steps(bad, browser.Policy())

    def test_dangerous_tools_cannot_be_called(self):
        for name in ('aliasmode_profile_delete', 'aliasmode_profile_create', 'aliasmode_profile_new_identity',
                     'aliasmode_scripts_run', 'browser_run_code', 'browser_file_upload', 'browser_close'):
            self.assertNotIn(name, browser.ALLOWED_TOOLS)
            with self.assertRaisesRegex(GateError, 'non autorizzato'):
                browser.Browser(CONFIG).tool(name)


class Session(Fake):
    def test_fit_measures_horizontal_overflow(self):
        ok = self.run_steps([{'resize': [390, 844]}, {'open': 'https://example.com/'}, {'fit': True}])
        self.assertTrue(ok['passed'], ok)
        self.assertEqual(ok['steps'][-1]['detail'], 'larghezza scorrevole 390 px, viewport 390 px')
        wide = self.run_steps([{'open': 'https://example.com/'}, {'fit': True}], width=[620, 390])
        self.assertFalse(wide['passed'])
        self.assertIn('620 px', wide['steps'][-1]['detail'])
        with self.assertRaises(GateError):
            browser.check_steps([{'open': 'x'}, {'fit': 'document.body'}], browser.Policy())

    def test_only_the_configured_profile_is_opened_and_closed(self):
        report = self.run_steps([{'open': 'https://example.com/'}, {'expect': 'Ciao'}, {'screenshot': 'home'}, {'read': True}])
        self.assertTrue(report['passed'], report)
        opened = [a for n, a in self.calls() if n in ('aliasmode_browser_open', 'aliasmode_browser_close')]
        self.assertEqual([a['profileId'] for a in opened], ['dev1', 'dev1'])
        self.assertEqual(Path(report['screenshots'][0]).read_bytes(), b'PNG')
        self.assertIn('non attendibili', Path(report['pages'][0]).read_text())
        self.assertNotIn('token=abc', json.dumps(report))

    def test_wrong_name_proxy_running_or_taken_profile_is_refused_untouched(self):
        for profiles, already in (([dict(DEV_PROFILE, name='ProductLab Dev')], False),
                                  ([dict(DEV_PROFILE, proxy='h:1')], False),
                                  ([dict(DEV_PROFILE, running=True)], False), ([DEV_PROFILE], True)):
            with self.assertRaises(browser.Unavailable):
                self.run_steps([{'open': 'https://example.com/'}], profiles=profiles, already=already)
            self.assertNotIn('aliasmode_browser_close', [n for n, _ in self.calls()])

    def test_research_profile_is_never_configured_or_opened(self):
        command = self.command()
        with self.assertRaisesRegex(browser.Unavailable, 'riservato'):
            browser.setup(self.tmp, 'ProductLab Research', command=command)
        with self.assertRaisesRegex(browser.Unavailable, 'riservato'):
            browser.run({'profile_id': 'res1', 'profile_name': 'ProductLab Research'},
                        [{'open': 'http://127.0.0.1:3000/'}], self.tmp / 'o', ports=[3000], command=command)
        self.assertNotIn('aliasmode_browser_open', [n for n, _ in self.calls()])

    def test_a_refused_open_closes_nothing(self):
        with self.assertRaisesRegex(browser.Unavailable, 'rifiutato'):
            self.run_steps([{'open': 'https://example.com/'}], refuse=True)
        self.assertNotIn('aliasmode_browser_close', [n for n, _ in self.calls()])

    def test_tool_error_is_a_failed_step_only_if_the_browser_still_answers(self):
        step = [{'open': 'https://example.com/'}]
        self.assertFalse(self.run_steps(step, navigate_error=True)['passed'])
        with self.assertRaises(browser.Unavailable):
            self.run_steps(step, navigate_error=True, crash=True)

    def test_own_app_may_show_access_denied_and_pages_that_move_are_caught(self):
        local = [{'open': 'http://127.0.0.1:3000/'}, {'expect': 'Ciao'}]
        self.assertTrue(self.run_steps(local, ports=[3000], title='Accesso negato')['passed'])
        seen = []

        def moved(policy, url):
            seen.append(url)
            if len(seen) > 2:  # allowed to open, then the page is somewhere else
                raise GateError('spostata')
            return url
        with patch.object(browser.Policy, 'check', autospec=True, side_effect=moved):
            report = self.run_steps([{'open': 'https://example.com/'}, {'read': True}])
        self.assertEqual(report['pages'], [])
        for steps in ([{'resize': [390, 844]}, {'expect': 'x'}], [{'expect': 'x'}, {'open': 'y'}]):
            with self.assertRaisesRegex(GateError, 'open'):
                browser.check_steps(steps, browser.Policy())
        with self.assertRaises(GateError):
            browser.Policy(staging=['staging.example.com']).check('https://staging.example.com:22/')

    def test_setup_matches_the_exact_name_spaces_included(self):
        command = self.command()
        self.assertEqual(browser.setup(self.tmp, 'ProductStudio Dev', command=command)['profile_id'], 'dev1')
        with self.assertRaisesRegex(browser.Unavailable, 'esattamente'):
            browser.setup(self.tmp, 'ProductLab Dev', command=command)
        self.assertEqual(browser.load_config(self.tmp)['profile_id'], 'dev1')
        self.assertEqual({n for n, _ in self.calls()}, {'aliasmode_profiles_list'})

    def test_redirect_captcha_local_requests_and_missing_text_fail(self):
        step = [{'open': 'https://example.com/'}]
        with patch.object(browser.Policy, 'check', autospec=True, side_effect=self.reject_local):
            self.assertFalse(self.run_steps(step, redirect='http://127.0.0.1:50400/')['passed'])
        self.assertIn('rifiutato', self.run_steps(step, title='Just a moment...')['steps'][0]['detail'])
        report = self.run_steps(step, requests=['[GET] https://example.com/ => [200] OK',
                                                '[GET] http://127.0.0.1:50400/api/v1/status => [200] OK'])
        self.assertEqual(len(report['local_requests']), 1)
        self.assertFalse(report['passed'])
        report = self.run_steps(step + [{'expect': 'Assente'}, {'screenshot': 'mai'}])
        self.assertFalse(report['passed'])
        self.assertEqual(len(report['steps']), 2)

    @staticmethod
    def reject_local(policy, url):
        if '127.0.0.1' in url:
            raise GateError('Indirizzo locale non ammesso')
        return url


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class InterfaceGate(Fake):
    def setUp(self):
        super().setUp()
        self.port = free_port()
        pd.core.save(browser.config_path(pd.home()), CONFIG)
        self.ui = {'serve': [PY, '-m', 'http.server', str(self.port), '--bind', '127.0.0.1'], 'port': self.port,
                   'steps': [{'open': f'http://127.0.0.1:{self.port}/'}, {'expect': 'Ciao'}]}

    def ui_run(self, ui=None):
        spec = {'request': 'La somma deve sommare.', 'level': 'S', 'brief': 'b', 'criteria': ['c'],
                'tests': [[PY, '-B', '-c', 'pass']], 'setup': [], 'setup_network': False, 'base': 'main',
                'plan': None, 'ui': ui or self.ui}
        (self.tmp / 'spec.json').write_text(json.dumps(spec))
        made = pd.new_dev('demo', self.tmp / 'spec.json')
        pd.approve('demo', made['run'], made['confirm_code'])
        self.verify(made['run'])
        commit(self.tree, 'calc.py', GOOD)
        return made['run']

    def browser_answers(self, passed):
        seen = []

        def fake(config, steps, folder, ports=(), staging=(), command=None):
            seen.append(safety.port_open(self.port))
            return {'mode': 'app', 'passed': passed, 'screenshots': [], 'console_errors': [], 'requests': [],
                    'steps': [{'action': 'expect', 'ok': passed, 'detail': 'Ciao SEEN-BY-BROWSER'}]}
        return seen, patch.object(browser, 'run', side_effect=fake)

    def test_green_tests_are_not_enough_when_the_interface_fails(self):
        run = self.ui_run()
        seen, fake = self.browser_answers(False)
        with fake:
            self.assertEqual(self.verify(run)['status'], 'tests_failed')
        self.assertEqual(seen, [True])
        self.assertFalse(safety.port_open(self.port))

    def test_browser_evidence_reaches_review_and_delivery(self):
        run = self.ui_run()
        _, fake = self.browser_answers(True)
        with fake:
            self.assertEqual(self.verify(run)['status'], 'verified')
        self.answers = [verdict(quote='Ciao SEEN-BY-BROWSER')]
        self.assertEqual(pd.review('demo', run, self.tree)['status'], 'completed')
        self.assertIn('VERIFICA BROWSER', self.prompts[-1])
        self.assertIn('Verifica nel browser: superata', (Path(self.state(run)['folder']) / 'DELIVERY.md').read_text())

    def test_generic_report_fields_prove_nothing(self):
        run = self.ui_run()
        _, fake = self.browser_answers(True)
        with fake:
            self.verify(run)
        self.answers = [verdict(quote='"passed": true')]
        with self.assertRaises(GateError):
            pd.review('demo', run, self.tree)

    def test_files_made_by_tests_survive_a_browser_outage(self):
        run = self.ui_run()
        spec_state = self.state(run)
        self.assertTrue(spec_state['baseline']['ui_serves'])
        with patch.object(safety, 'run_command', side_effect=self.leaves_file), \
                patch.object(browser, 'run', side_effect=browser.Unavailable('giù')):
            with self.assertRaises(browser.Unavailable):
                self.verify(run)
        _, fake = self.browser_answers(True)
        with fake:
            self.assertEqual(self.verify(run)['status'], 'verified')

    def leaves_file(self, argv, tree, git_dir, state_home, log, network=False):
        (Path(tree) / 'report.xml').write_text('x')
        Path(log).write_text('ok')
        return {'command': argv, 'exit_code': 0}

    def test_unavailable_browser_spends_nothing(self):
        run = self.ui_run()
        with patch.object(browser, 'run', side_effect=browser.Unavailable('profilo chiuso')):
            with self.assertRaises(browser.Unavailable):
                self.verify(run)
        state = self.state(run)
        self.assertEqual((state['status'], state['corrections'], state['verified']), ('approved', 0, []))
        self.assertFalse(safety.port_open(self.port))

    def test_server_that_never_listens_and_occupied_port(self):
        run = self.ui_run(dict(self.ui, serve=[PY, '-c', 'pass']))
        self.assertEqual(self.verify(run)['status'], 'tests_failed')
        with socket.socket() as busy:
            busy.bind(('127.0.0.1', self.port))
            busy.listen()
            with self.assertRaisesRegex(GateError, 'occupata'):
                with safety.serving(self.ui['serve'], self.port, self.tree, self.repo / '.git', pd.home(), self.tmp / 's.log'):
                    pass

    def test_ui_spec_needs_a_check_and_stays_local(self):
        for steps in ([{'open': f'http://127.0.0.1:{self.port}/'}], [{'open': 'https://example.com/'}, {'expect': 'x'}]):
            with self.assertRaises(GateError):
                self.ui_run(dict(self.ui, steps=steps))

    def test_staging_needs_consent_per_host(self):
        steps = self.tmp / 'steps.json'
        steps.write_text(json.dumps([{'open': 'https://staging.example.com/'}]))
        with self.assertRaisesRegex(GateError, 'staging'):
            pd.browse(steps, 'demo', staging=['staging.example.com'])
        asked = pd.authorize('demo', 'staging', host='staging.example.com')
        pd.authorize('demo', 'staging', asked['confirm_code'], 'staging.example.com')
        with patch.object(browser, 'run', return_value={'passed': True}):
            self.assertTrue(pd.browse(steps, 'demo', staging=['staging.example.com'])['passed'])
        with self.assertRaises(GateError):
            pd.browse(steps, 'demo', staging=['altro.example.com'])


if __name__ == '__main__':
    unittest.main()
