"""Adapter checks use synthetic CLI events and never contact providers."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from bridge import RateLimitError, call, command, digest, environment


def codex_events(text='{"synthetic":true}'):
    return '\n'.join(json.dumps(event) for event in [
        {'type': 'thread.started', 'thread_id': 'synthetic-codex-session'},
        {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': text}},
        {'type': 'turn.completed', 'usage': {'input_tokens': 10, 'output_tokens': 5}},
    ])


def claude_result(**fields):
    result = dict(type='result', subtype='success', is_error=False,
                session_id='synthetic-claude-session', result='{"synthetic":true}',
                permission_denials=[], modelUsage={'claude-sonnet-synthetic': {}})
    result.update(fields)
    return result


class BridgeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        (self.folder / 'ops').mkdir()
        (self.folder / 'ops/agent-instructions.md').write_text('Synthetic instructions without tools.')
        root_patch = patch('bridge.ROOT', self.folder)
        root_patch.start()
        self.addCleanup(root_patch.stop)
        self.prompt = 'RICHIESTA ORIGINALE: fixture sintetica senza tool.'

    def process(self, stdout, returncode=0, stderr=''):
        process = Mock(pid=9999, returncode=returncode)
        process.communicate.return_value = (stdout, stderr)
        return process

    def invoke(self, provider='codex', research=False):
        return call(self.folder, 'strategy', provider, self.prompt, 'synthetic-model', 'high', research=research)

    def receipt(self):
        return json.loads((self.folder / 'strategy.receipt.json').read_text())

    def schema(self):
        path = self.folder / 'schema.json'
        path.write_text(json.dumps({'type': 'object', 'properties': {'synthetic': {'type': 'boolean'}},
                                    'required': ['synthetic'], 'additionalProperties': False}))
        return path

    def test_codex_tools_disabled_and_subscription_forced(self):
        args = command('codex', 'synthetic-model', 'high', research=True)
        self.assertIn('--ignore-user-config', args)
        self.assertIn('default_permissions="productlab"', args)
        self.assertIn('model_instructions_file=' + json.dumps(str(self.folder / 'ops/agent-instructions.md')), args)
        self.assertIn('permissions.productlab.network.enabled=false', args)
        profile = next(value for value in args if value.startswith('permissions.productlab.filesystem='))
        self.assertIn('"/private/tmp"="deny"', profile)
        self.assertIn('"/private/var/folders"="deny"', profile)
        self.assertNotIn('bypass', ' '.join(args))
        for value in ('forced_login_method="chatgpt"', 'project_doc_max_bytes=0',
                      'web_search="disabled"', 'features.skip_host_skill_discovery=true'):
            self.assertIn(value, args)
        for feature in ('shell_tool', 'apps', 'plugins', 'browser_use', 'computer_use',
                        'view_image', 'multi_agent', 'multi_agent_v2', 'skill_search'):
            self.assertIn('features.' + feature + '=false', args)
        self.assertNotIn('--dangerously-bypass-approvals-and-sandbox', args)

    def test_claude_has_only_explicit_research_tools(self):
        for research in (False, True):
            args = command('claude', 'synthetic-model', 'medium', research)
            self.assertEqual(args[args.index('--tools') + 1], 'WebSearch,WebFetch' if research else '')
            self.assertIn('--restricted', args)
            self.assertIn('--strict-mcp-config', args)
            self.assertIn('{"mcpServers":{}}', args)
            self.assertIn('{"forceLoginMethod":"claudeai"}', args)
            self.assertNotIn('--safe-mode', args)
            self.assertNotIn('--dangerously-skip-permissions', args)

    def test_paid_environment_is_removed(self):
        with patch.dict('os.environ', {'OPENAI_API_KEY': 'synthetic', 'ANTHROPIC_API_KEY': 'synthetic',
                                       'CLAUDE_CODE_USE_BEDROCK': '1', 'TASK_SYNTHETIC_KEEP': 'yes'}):
            env = environment()
        self.assertNotIn('OPENAI_API_KEY', env)
        self.assertNotIn('ANTHROPIC_API_KEY', env)
        self.assertNotIn('CLAUDE_CODE_USE_BEDROCK', env)
        self.assertEqual(env['TASK_SYNTHETIC_KEEP'], 'yes')

    def test_completed_call_is_reused_and_input_preserved(self):
        with patch('bridge.subprocess.Popen', return_value=self.process(codex_events())) as popen:
            result, receipt = self.invoke()
            again, same = self.invoke()
        self.assertEqual(popen.call_count, 1)
        self.assertEqual(result, again)
        self.assertEqual(receipt, same)
        self.assertEqual(receipt['role'], 'strategy')
        self.assertEqual(receipt['input_sha256'], digest(self.prompt))
        self.assertEqual(receipt['prompt_chars'], len(self.prompt))
        self.assertEqual(receipt['prompt_bytes'], len(self.prompt.encode()))
        self.assertEqual(receipt['cli_input_tokens'], 10)
        self.assertEqual((self.folder / 'strategy.input.txt').read_text(), self.prompt)
        self.assertEqual(json.loads(result), {'synthetic': True})

    def test_cli_development_warning_is_recorded_separately_from_tools(self):
        warning = {'type': 'item.completed', 'item': {'type': 'error',
                   'message': 'Under-development features enabled: synthetic-feature'}}
        output = json.dumps(warning) + '\n' + codex_events()
        with patch('bridge.subprocess.Popen', return_value=self.process(output)):
            _, receipt = self.invoke()
        self.assertEqual(len(receipt['diagnostic_warnings']), 1)
        self.assertEqual(receipt['status'], 'completed')

    def test_changed_input_or_output_is_rejected_without_resubmission(self):
        with patch('bridge.subprocess.Popen', return_value=self.process(codex_events())) as popen:
            self.invoke()
            with self.assertRaises(RuntimeError):
                call(self.folder, 'strategy', 'codex', 'altered', 'synthetic-model', 'high')
            (self.folder / 'strategy.txt').write_text('altered')
            with self.assertRaises(RuntimeError):
                self.invoke()
        self.assertEqual(popen.call_count, 1)

    def test_exclusive_receipt_prevents_concurrent_submission(self):
        other = self.process(codex_events())

        def reenter(*args, **kwargs):
            with self.assertRaises(RuntimeError):
                self.invoke()
            return other

        with patch('bridge.subprocess.Popen', side_effect=reenter) as popen:
            self.invoke()
        self.assertEqual(popen.call_count, 1)

    def test_codex_rate_error_is_checkpointed_and_never_automatically_retried(self):
        output = json.dumps({'type': 'turn.failed', 'error': {'message': "You've hit your usage limit"}})
        with patch('bridge.subprocess.Popen', return_value=self.process(output, 1)) as popen:
            with self.assertRaises(RateLimitError):
                self.invoke()
            self.assertEqual(self.receipt()['status'], 'rate_limited')
            with self.assertRaises(RateLimitError):
                self.invoke()
        self.assertEqual(popen.call_count, 1)

    def test_claude_rate_response_is_checkpointed(self):
        event = dict(type='result', subtype='error_during_execution', is_error=True,
                     result="You've hit your limit; resets later", errors=[])
        with patch('bridge.subprocess.Popen', return_value=self.process(json.dumps(event), 1)):
            with self.assertRaises(RateLimitError):
                self.invoke('claude')
        self.assertEqual(self.receipt()['status'], 'rate_limited')

    def test_successful_model_quotation_is_not_a_rate_limit(self):
        with patch('bridge.subprocess.Popen', return_value=self.process(codex_events('rate_limit is a synthetic quotation'))):
            result, receipt = self.invoke()
        self.assertIn('rate_limit', result)
        self.assertEqual(receipt['status'], 'completed')

    def test_generic_failure_stops_without_retry(self):
        with patch('bridge.subprocess.Popen', return_value=self.process('', 1, 'Error: invalid configuration')) as popen:
            with self.assertRaises((RuntimeError, ValueError)):
                self.invoke()
            self.assertEqual(self.receipt()['status'], 'checkpoint')
            with self.assertRaises(RuntimeError):
                self.invoke()
        self.assertEqual(popen.call_count, 1)

    def test_research_tool_events_and_model_are_saved(self):
        events = [{'type': 'assistant', 'message': {'content': [
            {'type': 'tool_use', 'id': 'synthetic-web', 'name': 'WebFetch',
             'input': {'url': 'https://example.invalid/synthetic', 'prompt': 'fixture'}}]}},
            {'type': 'user', 'message': {'content': [{'type': 'tool_result', 'tool_use_id': 'synthetic-web',
                                                    'content': 'synthetic archived source'}]}},
            claude_result()]
        output = '\n'.join(json.dumps(e) for e in events)
        with patch('bridge.subprocess.Popen', return_value=self.process(output)):
            _, receipt = self.invoke('claude', research=True)
        self.assertEqual(receipt['actual_models'], ['claude-sonnet-synthetic'])
        self.assertEqual(receipt['tool_calls'][0]['name'], 'WebFetch')
        self.assertTrue(receipt['tool_calls'][0]['succeeded'])
        self.assertEqual((self.folder / 'strategy.events.jsonl').read_text(), output)

    def test_unexpected_tool_event_is_rejected(self):
        events = [{'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'name': 'Bash'}]}},
                  claude_result()]
        with patch('bridge.subprocess.Popen', return_value=self.process('\n'.join(json.dumps(e) for e in events))):
            with self.assertRaises(RuntimeError):
                self.invoke('claude', research=True)
        self.assertEqual(self.receipt()['status'], 'checkpoint')

    def test_failed_or_missing_web_result_does_not_prove_consultation(self):
        events = [{'type': 'assistant', 'message': {'content': [
            {'type': 'tool_use', 'id': 'failed-fetch', 'name': 'WebFetch',
             'input': {'url': 'https://example.invalid/synthetic'}}]}},
            {'type': 'user', 'message': {'content': [
                {'type': 'tool_result', 'tool_use_id': 'failed-fetch', 'is_error': True, 'content': 'synthetic denied'}]}},
            claude_result()]
        with patch('bridge.subprocess.Popen', return_value=self.process('\n'.join(json.dumps(e) for e in events))):
            _, receipt = self.invoke('claude', research=True)
        self.assertFalse(any(c['succeeded'] for c in receipt['tool_calls']))

    def test_timeout_keeps_checkpoint_and_partial_events(self):
        process = self.process('')
        process.communicate.side_effect = [subprocess.TimeoutExpired('synthetic', 300), ('partial', 'timeout')]
        with patch('bridge.subprocess.Popen', return_value=process):
            with self.assertRaises(RuntimeError):
                self.invoke()
        process.kill.assert_called_once()
        self.assertEqual(self.receipt()['status'], 'checkpoint')
        self.assertEqual((self.folder / 'strategy.events.jsonl').read_text(), 'partial')

    def test_schema_cli_receipt_and_original_output(self):
        schema = self.schema()
        original = '{ "synthetic": true }'
        with patch('bridge.subprocess.Popen', return_value=self.process(codex_events(original))) as popen:
            result, receipt = call(self.folder, 'strategy', 'codex', self.prompt,
                                   'synthetic-model', 'high', output_schema=schema)
            again, _ = call(self.folder, 'strategy', 'codex', self.prompt,
                            'synthetic-model', 'high', output_schema=schema)
        args = popen.call_args.args[0]
        self.assertEqual(args[args.index('--output-schema') + 1], str(schema.resolve()))
        self.assertEqual(receipt['output_schema_path'], str(schema.resolve()))
        self.assertEqual(receipt['output_schema_sha256'], digest(schema.read_text()))
        self.assertEqual(result, original)
        self.assertEqual(again, original)
        self.assertEqual((self.folder / 'strategy.txt').read_text(), original)
        self.assertEqual(popen.call_count, 1)

    def test_schema_invalid_original_is_saved_and_checkpointed_without_repair(self):
        schema = self.schema()
        original = '{"synthetic":"false"}'
        with patch('bridge.subprocess.Popen', return_value=self.process(codex_events(original))) as popen:
            with self.assertRaisesRegex(ValueError, 'non conforme allo schema'):
                call(self.folder, 'strategy', 'codex', self.prompt,
                     'synthetic-model', 'high', output_schema=schema)
            with self.assertRaisesRegex(RuntimeError, 'nessun reinvio automatico'):
                call(self.folder, 'strategy', 'codex', self.prompt,
                     'synthetic-model', 'high', output_schema=schema)
        self.assertEqual(self.receipt()['status'], 'checkpoint')
        self.assertEqual((self.folder / 'strategy.txt').read_text(), original)
        self.assertEqual(popen.call_count, 1)

    def test_schema_change_or_removal_cannot_replay_completed_response(self):
        schema = self.schema()
        with patch('bridge.subprocess.Popen', return_value=self.process(codex_events())) as popen:
            call(self.folder, 'strategy', 'codex', self.prompt,
                 'synthetic-model', 'high', output_schema=schema)
            with self.assertRaisesRegex(RuntimeError, 'Input cambiato'):
                self.invoke()
            schema.write_text(schema.read_text() + '\n')
            with self.assertRaisesRegex(RuntimeError, 'Input cambiato'):
                call(self.folder, 'strategy', 'codex', self.prompt,
                     'synthetic-model', 'high', output_schema=schema)
        self.assertEqual(popen.call_count, 1)

    def test_invalid_schema_is_rejected_before_submission(self):
        schema = self.schema()
        schema.write_text('{"type":"unsupported"}')
        with patch('bridge.subprocess.Popen') as popen:
            with self.assertRaisesRegex(ValueError, 'Schema di output non valido'):
                call(self.folder, 'strategy', 'codex', self.prompt,
                     'synthetic-model', 'high', output_schema=schema)
        popen.assert_not_called()
        self.assertFalse((self.folder / 'strategy.receipt.json').exists())

    def test_missing_schema_dependency_explains_interpreter_without_submission(self):
        schema = self.schema()
        with patch.dict('sys.modules', {'jsonschema': None}), patch('bridge.subprocess.Popen') as popen:
            with self.assertRaisesRegex(RuntimeError, 'pip install jsonschema'):
                call(self.folder, 'strategy', 'codex', self.prompt,
                     'synthetic-model', 'high', output_schema=schema)
        popen.assert_not_called()

    def test_claude_native_schema_preserves_wrapper_and_payload(self):
        schema = self.schema()
        payload = {'synthetic': True}
        output = json.dumps(claude_result(structured_output=payload, result='Native payload is separate'))
        with patch('bridge.subprocess.Popen', return_value=self.process(output)) as popen:
            result, receipt = call(self.folder, 'execution', 'claude', self.prompt,
                                   'synthetic-model', 'medium', output_schema=schema)
        args = popen.call_args.args[0]
        self.assertEqual(json.loads(args[args.index('--json-schema') + 1]), json.loads(schema.read_text()))
        self.assertEqual(json.loads(result), payload)
        self.assertEqual(receipt['output_transport'], 'structured_output')
        self.assertEqual((self.folder / 'execution.events.jsonl').read_text(), output)
        self.assertEqual(json.loads((self.folder / 'execution.txt').read_text()), payload)

    def test_claude_schema_requires_native_payload_without_text_fallback(self):
        schema = self.schema()
        output = json.dumps(claude_result(result='{"synthetic":true}'))
        with patch('bridge.subprocess.Popen', return_value=self.process(output)):
            with self.assertRaisesRegex(ValueError, 'structured_output nativo'):
                call(self.folder, 'execution', 'claude', self.prompt,
                     'synthetic-model', 'medium', output_schema=schema)
        receipt = json.loads((self.folder / 'execution.receipt.json').read_text())
        self.assertEqual(receipt['status'], 'checkpoint')
        self.assertEqual((self.folder / 'execution.events.jsonl').read_text(), output)

    def test_all_providers_reject_claimed_runner_metadata_without_stripping(self):
        schema = self.schema()
        payload = {'synthetic': True, 'runner_test_status': 'PASS', 'task_id': 'claimed'}
        for provider in ('codex', 'claude'):
            with self.subTest(provider=provider):
                folder = self.folder / provider
                output = (codex_events(json.dumps(payload)) if provider == 'codex' else
                          json.dumps(claude_result(structured_output=payload)))
                with patch('bridge.subprocess.Popen', return_value=self.process(output)) as popen:
                    with self.assertRaisesRegex(ValueError, 'non conforme allo schema'):
                        call(folder, 'execution', provider, self.prompt,
                             'synthetic-model', 'medium', output_schema=schema)
                receipt = json.loads((folder / 'execution.receipt.json').read_text())
                self.assertEqual(receipt['status'], 'checkpoint')
                self.assertEqual(json.loads((folder / 'execution.txt').read_text()), payload)
                self.assertEqual((folder / 'execution.events.jsonl').read_text(), output)
                self.assertEqual(popen.call_count, 1)

    def test_claude_native_payload_wrong_type_is_not_repaired(self):
        schema = self.schema()
        payload = '{"synthetic":true}'
        output = json.dumps(claude_result(structured_output=payload))
        with patch('bridge.subprocess.Popen', return_value=self.process(output)):
            with self.assertRaisesRegex(ValueError, 'non conforme allo schema'):
                call(self.folder, 'execution', 'claude', self.prompt,
                     'synthetic-model', 'medium', output_schema=schema)
        self.assertEqual(json.loads((self.folder / 'execution.txt').read_text()), payload)

    def test_instructions_change_rejects_replay_without_call(self):
        with patch('bridge.subprocess.Popen', return_value=self.process(codex_events())) as popen:
            self.invoke()
            (self.folder / 'ops/agent-instructions.md').write_text('Changed instructions')
            with self.assertRaisesRegex(RuntimeError, 'Input cambiato'):
                self.invoke()
        self.assertEqual(popen.call_count, 1)

    def test_prompt_bytes_and_complete_cached_cli_usage_are_measured_separately(self):
        self.prompt = 'Fixture sintetica: città e qualità'
        usage = {'input_tokens': 2, 'cache_read_input_tokens': 7, 'cache_creation_input_tokens': 3,
                 'output_tokens': 9, 'server_tool_use': {'web_search_requests': 0}}
        models = {'claude-sonnet-synthetic': {'inputTokens': 12, 'outputTokens': 9}}
        output = json.dumps(claude_result(usage=usage, modelUsage=models))
        with patch('bridge.subprocess.Popen', return_value=self.process(output)):
            _, receipt = self.invoke('claude')
        self.assertEqual(receipt['prompt_chars'], len(self.prompt))
        self.assertEqual(receipt['prompt_bytes'], len(self.prompt.encode()))
        self.assertIsNone(receipt['prompt_tokens'])
        self.assertEqual(receipt['cli_input_tokens'], 12)
        self.assertEqual(receipt['usage'], usage)
        self.assertEqual(receipt['model_usage'], models)

    def test_native_structured_transport_does_not_count_as_web_consultation(self):
        schema = self.schema()
        events = [{'type': 'assistant', 'message': {'content': [
            {'type': 'tool_use', 'id': 'native-json', 'name': 'StructuredOutput',
             'input': {'synthetic': True}}]}}, claude_result(structured_output={'synthetic': True})]
        output = '\n'.join(json.dumps(event) for event in events)
        with patch('bridge.subprocess.Popen', return_value=self.process(output)):
            _, receipt = call(self.folder, 'execution', 'claude', self.prompt,
                              'synthetic-model', 'medium', research=True, output_schema=schema)
        self.assertEqual(receipt['tool_calls'], [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
