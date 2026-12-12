"""The main-only STEP workflow keeps public acceptance and original readback separate."""
from itertools import product
from pathlib import Path
import unittest

import yaml

from test_step_export_ci import evaluate


WORKFLOW = Path(__file__).resolve().parents[1] / '.github/workflows/step-export.yml'


def selected(condition, values):
    return bool(evaluate(condition.removeprefix('${{').removesuffix('}}'), values))


class StepPublicWorkflow(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text()
        self.workflow = yaml.safe_load(self.text)
        self.job = self.workflow['jobs']['solidworks-e2e']
        self.steps = {step.get('id'): step for step in self.job['steps'] if step.get('id')}

    def test_job_is_manual_main_only_bounded_and_nonpublishing(self):
        events = self.workflow['on']
        self.assertEqual(set(events), {'workflow_dispatch'})
        inputs = events['workflow_dispatch']['inputs']
        self.assertEqual(set(inputs), {'media_path', 'assets_path', 'cleanup_profile', 'vfs_cache_gib',
                                       'native_step_import_diagnostic', 'native_step_import_head'})
        self.assertIs(inputs['native_step_import_diagnostic']['default'], False)
        self.assertEqual(inputs['native_step_import_head']['default'], '')
        self.assertEqual(set(self.workflow['jobs']), {'test', 'package', 'solidworks-e2e'})
        self.assertEqual(self.job['needs'], ['test', 'package'])
        self.assertEqual(self.job['concurrency'], {'group': 'swcli-step-public-${{ github.ref }}', 'cancel-in-progress': False})
        self.assertEqual(self.job['timeout-minutes'], 120)
        self.assertEqual(self.job['permissions'], {'contents': 'read', 'actions': 'read'})
        self.assertNotIn('contents: write', self.text)
        self.assertNotIn('codex/swcli-step-export-options', self.text)
        for repo, event, ref, test, package in product(
                ('YJBeetle/SWCLI', 'other/SWCLI'), ('workflow_dispatch', 'push', 'pull_request'),
                ('refs/heads/main', 'refs/heads/codex/swcli-step-export-options', 'refs/tags/v1'),
                ('success', 'failure'), ('success', 'failure')):
            values = {'github.repository': repo, 'github.event_name': event, 'github.ref': ref,
                      'needs.test.result': test, 'needs.package.result': package}
            with self.subTest(values=values):
                self.assertEqual(selected(self.job['if'], values), values == {
                    'github.repository': 'YJBeetle/SWCLI', 'github.event_name': 'workflow_dispatch',
                    'github.ref': 'refs/heads/main', 'needs.test.result': 'success', 'needs.package.result': 'success'})

    def test_modes_are_exclusive_and_public_keeps_its_two_gates(self):
        expected_steps = {
            'step_public': 'verify-step-export-public.py',
            'step_public_readback': 'verify-step-export-calibration.py',
            'step_original_diagnostic': 'verify-step-export-calibration.py',
        }
        for name, script in expected_steps.items():
            step = self.steps[name]
            self.assertEqual(step['run'].count(script), 1)
            self.assertEqual(step['timeout-minutes'], 31)
            self.assertIn('if ($LASTEXITCODE -ne 0) { throw', step['run'])
            self.assertNotIn('continue-on-error', step)
        for diagnostic, head, preflight, verify in product(
                (False, True), ('', 'a' * 40), ('success', 'failure', 'skipped'), ('success', 'failure', 'skipped')):
            values = {'github.ref': 'refs/heads/main', 'inputs.native_step_import_diagnostic': diagnostic,
                      'inputs.native_step_import_head': head, 'steps.step_original_preflight.outcome': preflight,
                      'steps.step_original_verify.outcome': verify}
            with self.subTest(values=values):
                self.assertEqual(selected(self.steps['step_original_preflight']['if'], values), diagnostic or bool(head))
                for name in ('step_public', 'step_public_readback'):
                    self.assertEqual(selected(self.steps[name]['if'], values), not diagnostic and not head)
                self.assertEqual(selected(self.steps['step_original_verify']['if'], values), diagnostic and preflight == 'success')
                self.assertEqual(selected(self.steps['step_original_diagnostic']['if'], values), diagnostic and verify == 'success')
        public_reader = self.steps['step_public_readback']['run']
        self.assertIn('--neutral-free-null-sketch-candidate', public_reader)
        self.assertIn(r'--export-report "$env:SWCLI_SMOKE_ROOT\step-public\report.json"', public_reader)

    def test_original_authentication_gates_install_and_reader_without_sharing_token(self):
        order = [step.get('id') for step in self.job['steps']]
        for step in ('native_distribution', 'native_paths', 'private_config', 'private_fetch', 'native_install'):
            self.assertLess(order.index('step_original_preflight'), order.index(step))
        self.assertLess(order.index('step_original_verify'), order.index('step_original_diagnostic'))
        for name, mode in (('step_original_preflight', 'prepare'), ('step_original_verify', 'verify')):
            step = self.steps[name]
            self.assertIn('prepare-step-import-original.py ' + mode, step['run'])
            self.assertIn('--expected-head "$env:EXPECTED_DIAGNOSTIC_HEAD"', step['run'])
            self.assertIn('if ($LASTEXITCODE -ne 0) { throw', step['run'])
            self.assertEqual(step['env']['GH_TOKEN'], '${{ github.token }}')
            self.assertNotIn('continue-on-error', step)
        reader = self.steps['step_original_diagnostic']
        self.assertEqual(reader['env'], {'SWCLI_TRACE_NATIVE_CALLS': '1'})
        self.assertIn(r'--export-report "$env:RUNNER_TEMP\swcli-step-import-original\source-public-report.json"', reader['run'])
        self.assertNotIn('--neutral-free-null-sketch-candidate', reader['run'])
        self.assertEqual(self.steps['native_cleanup']['if'], "${{ always() && steps.native_paths.outcome == 'success' }}")
        self.assertIn('windows-step-original-import-diagnostic', self.text)
        self.assertIn('swcli-step-original-import-diagnostic-${{ github.run_id }}-${{ github.run_attempt }}', self.text)
