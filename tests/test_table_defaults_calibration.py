"""Portable orchestration proof; these fakes are not native acceptance evidence."""

import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from tests import test_document_tables as table_tests
from swcli.hosts import windows_document_tables as adapter
from swcli.daemon import operations

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("table_defaults_calibration_tests", ROOT / "scripts/ci/verify-table-defaults-calibration.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class TableCalibrationTests(unittest.TestCase):
    def test_dedicated_dispatch_is_default_off_exact_branch_head_and_keeps_secrets_out_of_prs(self):
        source = (ROOT / ".github/workflows/table-defaults.yml").read_text()
        entry = source.split('      table_defaults_calibration:', 1)[1].split('      table_defaults_head:', 1)[0]
        self.assertIn('default: false', entry)
        self.assertIn('table_defaults_document_types:', source)
        self.assertIn('- assembly-drawing', source)
        self.assertIn('- part', source)
        job = source.split('  table-defaults-calibration:', 1)[1]
        for guard in ("github.event_name == 'workflow_dispatch'", "github.repository == 'YJBeetle/SWCLI'",
                      "github.ref == 'refs/heads/main'",
                      'inputs.table_defaults_calibration', 'inputs.table_defaults_head == github.sha'):
            self.assertIn(guard, job)
        self.assertNotIn('pull_request:', source)
        self.assertNotIn('smoke-solidworks.ps1', job)
        self.assertNotIn('verify-properties-calibration.py', job)
        self.assertIn('calibrate-table-defaults.ps1', job)
        self.assertIn('if: always()', job)
        self.assertIn('path: ${{ runner.temp }}/swcli-native-smoke/table-defaults/', job)
        upload = job.split('      - name: Upload original calibration evidence', 1)[1].split('  release:', 1)[0]
        for private in ('PRIVATE_ROOT', 'PROBE_ROOT', 'rclone', 'install-logs', 'vba-runtime'):
            self.assertNotIn(private, upload)
        self.assertIn('ref: ${{ github.sha }}', job)
        self.assertIn('persist-credentials: false', job)
        self.assertIn("-cnotmatch '^[0-9a-f]{40}$'", job)
        self.assertIn('$actual -cne $env:TABLE_DEFAULTS_EXPECTED_HEAD -or $actual -cne $env:GITHUB_SHA', job)
        self.assertLess(job.index('git rev-parse HEAD'), job.index('Install candidate SWCLI'))
        primary = (ROOT / ".github/workflows/ci.yml").read_text()
        self.assertNotIn('table_defaults_', primary)
        self.assertNotIn('  release:', source)
        self.assertEqual(source.count('  workflow_dispatch:'), 1)

    def test_public_mode_pins_internal_artifact_before_private_inputs_and_uses_own_concurrency(self):
        source = (ROOT / ".github/workflows/table-defaults.yml").read_text()
        job = source.split('  table-defaults-calibration:', 1)[1].split('  release:', 1)[0]
        self.assertLess(job.index('verify-table-defaults-proof.py remote'), job.index('Prepare protected Google Drive'))
        self.assertLess(job.index('verify-table-defaults-proof.py local'), job.index('Install native SOLIDWORKS'))
        self.assertIn('digest-mismatch: error', job)
        self.assertIn('actions: read', job)
        self.assertIn('accept-table-defaults.ps1', job)
        self.assertIn("inputs.table_defaults_mode == 'public'", job)
        self.assertNotIn('swcli-hosted-windows-solidworks', job)
        self.assertNotIn('swcli-release-', job)
        cleanup = job.split('      - name: Remove private inputs and stop disposable services', 1)[1].split('      - name:', 1)[0]
        self.assertIn("if: ${{ always() && env.PRIVATE_ROOT != '' && env.PROBE_ROOT != '' }}", cleanup)

    def test_failed_exact_geometry_comparison_persists_actual_values_without_relaxing(self):
        import math
        import json
        before = dict(solid_body_count=1, volume_mm3=12000.0, surface_area_mm2=3800.0,
                      centroid_mm=dict(x=0.0, y=0.0, z=5.0))
        actual = dict(before, volume_mm3=math.nextafter(12000.0, math.inf))
        case = {"geometry_reopened": before}
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            with self.assertRaisesRegex(RuntimeError, 'geometry comparison'):
                gate.record_geometry_check(output, case, 'bom.box_border', actual)
            recorded = json.loads((output / 'geometry-observations.jsonl').read_text())
            self.assertEqual(recorded['before'], before)
            self.assertEqual(recorded['after'], actual)
            self.assertFalse(recorded['exact_equal'])
            self.assertEqual(case['geometry_checks'], [recorded])

    def test_approved_centroid_change_keeps_original_values_hex_and_delta(self):
        from copy import deepcopy
        before = dict(solid_body_count=1, volume_mm3=11999.999999999998, surface_area_mm2=3799.9999999999995,
                      centroid_mm=dict(x=-7.058607893785837e-16, y=6.286572655403011e-16, z=5.0))
        after = deepcopy(before)
        after['centroid_mm']['y'] = 8.271806125530278e-16
        case = dict(geometry_reopened=before)
        with tempfile.TemporaryDirectory() as temporary:
            gate.record_geometry_check(Path(temporary), case, 'before-first-table-write', after)
        row = case['geometry_checks'][0]
        self.assertTrue(row['passed'])
        self.assertFalse(row['exact_equal'])
        self.assertEqual(row['before'], before)
        self.assertEqual(row['after'], after)
        self.assertEqual(row['centroid_delta_mm']['y'], after['centroid_mm']['y'] - before['centroid_mm']['y'])
        self.assertEqual(row['after_hex']['centroid_mm.y'], after['centroid_mm']['y'].hex())

    def test_part_control_retains_strict_fields_and_stops_beyond_centroid_bound(self):
        import math
        from copy import deepcopy
        for changed in (False, True):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as temporary:
                fake = table_tests.DocumentTableTests()
                fake.setUp()
                self.addCleanup(fake.doCleanups)
                expected = dict(solid_body_count=1, volume_mm3=12000.0, surface_area_mm2=3800.0,
                                centroid_mm=dict(x=0.0, y=0.0, z=5.0))
                actual = deepcopy(expected)
                if changed:
                    actual['centroid_mm']['y'] = math.nextafter(1e-12, math.inf)
                measured = dict(ok=True, action='document.measure', metrics=actual, bodies=[dict(actual)])
                case = dict(geometry_reopened=expected)
                with mock.patch.object(gate.fixtures, 'measure_part_windows', return_value=measured) as measure:
                    if changed:
                        with self.assertRaisesRegex(RuntimeError, 'before-first-table-write'):
                            gate.verify_part_before_write(fake.app, fake.document, Path(temporary), case)
                    else:
                        gate.verify_part_before_write(fake.app, fake.document, Path(temporary), case)
                measure.assert_called_once_with(document=fake.document)
                self.assertEqual(case['geometry_before_table_write_measurement'], measured)
                self.assertTrue(case['geometry_before_table_write_context_unchanged'])
                row = case['geometry_checks'][0]
                self.assertEqual(row['field'], 'before-first-table-write')
                self.assertEqual(row['before'], expected)
                self.assertEqual(row['after'], actual)
                self.assertIs(row['exact_equal'], not changed)
                fake.no_setters()

    def test_wrapper_has_native_and_group_limits_and_one_process_start(self):
        source = (ROOT / 'scripts/ci/windows/calibrate-table-defaults.ps1').read_text()
        self.assertEqual(source.count('Start-Process '), 1)
        self.assertIn('-ge 600', source)
        self.assertIn('-ge 1800', source)
        self.assertIn('watchdog-failure.json', source)
        self.assertIn('$env:SWCLI_TRACE_NATIVE_CALLS = $previousTrace', source)
        self.assertNotIn('restart', source.lower())
        self.assertNotIn('retry', source.lower())

    def run_case(self, output, *, fail=False):
        fake = table_tests.DocumentTableTests()
        fake.setUp()
        self.addCleanup(fake.doCleanups)
        fake.kind = 2
        fake.native.update({200: True, 201: 0, 202: 0})
        fake.register()
        docs = [fake.document, fake.foreground]
        fake.app.GetDocuments = lambda: tuple(docs)
        fake.app.GetDocumentCount = lambda: len(docs)
        fake.app.GetProcessID = lambda: 123
        target = output / 'annotations.SLDASM'
        target.write_bytes(b'a' * 512)
        readonly = [False]
        fake.document.IsOpenedReadOnly = lambda: readonly[0]

        def close(title):
            for document in list(docs):
                if document.GetTitle() == title:
                    docs.remove(document)
            fake.app.ActiveDoc = docs[0] if docs else None
        fake.app.CloseDoc = close

        def prepare(*args, **kwargs):
            args[6].update(path=str(target), kind='assembly', success=True)

        def opened(path, **kwargs):
            readonly[0] = kwargs.get('read_only', False)
            if fake.document not in docs:
                docs.append(fake.document)
                fake.app.ActiveDoc = fake.document
            return dict(ok=True, api_errors=0, api_warnings=0, read_only=readonly[0]), fake.document

        def save(path, **kwargs):
            Path(path).write_bytes(b'b' * 512)
            fake.modified = False
            return dict(ok=True, api_saved=True, save_errors=0, save_warnings=0)

        case, calls = {}, []
        def call(name, function):
            calls.append(name)
            return function()
        original_handler = operations.set_document_table_option_windows
        if fail:
            fake.extension.SetUserPreferenceInteger.side_effect = RuntimeError('first real setter failure')
        with mock.patch.object(gate.adapter, '_native_windows_runtime', return_value=True), \
             mock.patch.object(gate.fixtures, 'prepare_case', side_effect=prepare), \
             mock.patch.object(gate.adapter, '_read_constants', return_value=fake.constants), \
             mock.patch.object(gate, 'open_windows_document_with_handle', side_effect=opened), \
             mock.patch.object(gate, 'create_part_windows_with_handle', return_value=(dict(ok=True), fake.foreground)), \
             mock.patch.object(gate, '_diagnose_features', return_value=dict(healthy=True, truncated=False, scanned_feature_count=2)), \
             mock.patch.object(gate, 'save_as_native_windows', side_effect=save):
            if fail:
                with self.assertRaisesRegex(RuntimeError, 'table scalar write failed'):
                    gate.calibrate_case(fake.app, output, {}, 'front', False, call, case,
                        {'host': {'process_id': 123, 'revision': '33.5.0'}}, {'document': None}, profile_kind='assembly',
                        drawing_template=output / 'base.drwdot', swconst=output / 'swconst.tlb')
            else:
                gate.calibrate_case(fake.app, output, {}, 'front', False, call, case,
                    {'host': {'process_id': 123, 'revision': '33.5.0'}}, {'document': None}, profile_kind='assembly',
                    drawing_template=output / 'base.drwdot', swconst=output / 'swconst.tlb')
        self.assertIs(operations.set_document_table_option_windows, original_handler)
        return fake, case, calls

    def test_internal_revalidation_does_not_expand_existing_ad_transitions(self):
        for (revision, kind), fields in adapter._CALIBRATED_PROFILES.items():
            for field, pairs in fields.items():
                for before, after in pairs:
                    gate.require_existing_transition(kind, revision, field, before, after)
        for kind in (2, 3):
            with self.subTest(kind=kind):
                with self.assertRaisesRegex(RuntimeError, 'expand an existing assembly/drawing transition'):
                    gate.require_existing_transition(kind, '33.5.0', 'bom.box_border', 1, 2)
                with self.assertRaisesRegex(RuntimeError, 'expand an existing assembly/drawing transition'):
                    gate.require_existing_transition(kind, '33.5.1', 'bom.box_border', 0, 1)
        gate.require_existing_transition(1, '33.5.0', 'bom.box_border', 0, 1)

    def test_fake_assembly_checks_cas_noop_readonly_persistence_and_new_save_target(self):
        with tempfile.TemporaryDirectory() as directory:
            fake, case, calls = self.run_case(Path(directory))
            self.assertTrue(case['success'])
            self.assertTrue(case['internal_calibration_only'])
            self.assertEqual(len(case['writes']), 3)
            self.assertTrue(all(not item['ok'] for item in case['conflicts']))
            self.assertEqual(case['persisted']['options'], case['final_options'])
            self.assertEqual((Path(directory) / 'annotations.SLDASM').read_bytes(), b'a' * 512)
            self.assertIn('reopen-table-defaults-readonly', calls)
            self.assertEqual(fake.extension.SetUserPreferenceInteger.call_count, 2)
            fake.app.ActivateDoc3.assert_not_called()

    def test_fake_native_failure_stops_first_setter_without_retry_rollback_or_save(self):
        with tempfile.TemporaryDirectory() as directory:
            fake, case, calls = self.run_case(Path(directory), fail=True)
            self.assertFalse(case['success'])
            self.assertEqual(fake.extension.SetUserPreferenceInteger.call_count, 1)
            self.assertNotIn('internal-table-write:bom.grid_border', calls)
            self.assertNotIn('save-table-defaults', calls)
            self.assertIn('close-table-foreground-peer', calls)
            self.assertEqual(case['writes'][-1]['mutation'], dict(attempted=True, may_have_changed=True))


if __name__ == '__main__':
    unittest.main()
