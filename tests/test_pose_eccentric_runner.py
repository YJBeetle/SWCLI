"""Check the Windows adapter without connecting to a daemon or touching CAD."""
import importlib.util
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest import TestCase, mock

from swcli.operation_schemas import validate_operation_request

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('x24_runner', ROOT/'scripts/ci/verify-pose-eccentric.py')
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class EccentricRunnerTests(TestCase):
    def test_nonwindows_refused_before_connection_or_output(self):
        args = ['--phase','writer','--endpoint','127.0.0.1:18495','--cad-pid','123',
                '--head','b'*40,'--wheel','candidate.whl','--wheel-sha256','a'*64,'--output','unused']
        with mock.patch.object(runner.sys,'platform','darwin'), mock.patch.object(runner,'Trial') as trial:
            with self.assertRaisesRegex(RuntimeError,'Windows x64'):
                runner.main(args)
        trial.assert_not_called()

    def test_health_protocol_is_distinct_from_typed_results(self):
        host = dict(owned_by_daemon=True, shared_interactive=False, visible=False,
                    platform='windows', revision='33.5.0', process_id=42)
        health = dict(worker_alive=True, host_connected=True, protocol_versions=['swcli/v1'],
                      recovery_required=False, recovery_error=None, host=host)
        def run(result, operation='daemon.health', wrong_id=False):
            with tempfile.TemporaryDirectory() as temp:
                trial = object.__new__(runner.Trial)
                trial.args = SimpleNamespace(output=Path(temp), cad_pid=42)
                trial.report = dict(requests=[])
                trial.session = 'x24-test'
                trial.client = SimpleNamespace(execute=lambda op, params, request_id:
                    SimpleNamespace(raw=dict(request_id='bad' if wrong_id else request_id,
                                             success=True, result=result)))
                return trial.call('probe', operation)
        self.assertEqual(run(health)['host'], host)
        for bad in (dict(worker_alive=False), dict(recovery_required=True), dict(recovery_error='error'),
                    dict(protocol_versions=[]), dict(host=dict(host, process_id=43))):
            with self.subTest(bad=bad), self.assertRaises(RuntimeError):
                run(dict(health, **bad))
        with self.assertRaisesRegex(RuntimeError, 'transport outcome'):
            run(health, wrong_id=True)
        with self.assertRaisesRegex(RuntimeError, 'typed result'):
            run(health, 'document.list')

    def test_host_unknowns_shared_wrong_revision_and_pid_refuse(self):
        host = dict(owned_by_daemon=True,shared_interactive=False,visible=False,platform='windows',
                    revision='33.5.0',process_id=42)
        runner.check_host(dict(host=host,host_connected=True),42)
        for field,value in (('owned_by_daemon',False),('shared_interactive',True),('visible',True),
                            ('revision','33.6.0'),('process_id',43),('process_id',True)):
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                runner.check_host(dict(host=dict(host,**{field:value}),host_connected=True),42)

    def test_census_wrong_reopen_pose_or_readonly_rejects(self):
        from copy import deepcopy
        census = dict(assembly=dict(readonly=True,modified=False),face_count=6,components=[
            dict(name='cylinder-1',fixed=True,transform=runner.ANCHOR,source_state=dict(readonly=True)),
            dict(name='cylinder-2',fixed=False,transform=runner.FINAL,source_state=dict(readonly=True))])
        runner.check_census(census)
        for field,value in (('readonly',False),('modified',True)):
            bad = deepcopy(census)
            bad['assembly'][field] = value
            with self.assertRaises(RuntimeError):
                runner.check_census(bad)
        for xyz in ([0,0,.025],[.001,.012,.022]):
            bad = deepcopy(census)
            bad['components'][1]['transform'][9:12] = xyz
            with self.assertRaises(RuntimeError):
                runner.check_census(bad)

    def test_writer_commands_validate_and_dispatch_exactly_one_move(self):
        for transport in ('cli','sdk','mcp'):
            with self.subTest(transport=transport), tempfile.TemporaryDirectory() as temp:
                trial = object.__new__(runner.Trial)
                trial.args = SimpleNamespace(output=Path(temp).resolve(),transport=transport)
                calls = []
                def call(label,operation,parameters=None,*,route='sdk',expected=True,expected_code=None,**context):
                    self.assertEqual(expected_code is not None, not expected)
                    parameters = parameters or {}
                    validate_operation_request(operation,parameters,**context)
                    calls.append((label,operation,route,expected))
                    doc = dict(document_id='d-aaaaaa',update_stamp=7,modified=False,active=True,type=1)
                    if operation == 'document.create':
                        doc['type'] = 1 if parameters['type'] == 'part' else 2
                    if operation == 'document.save-as':
                        Path(parameters['output']).write_text(label,encoding='utf-8')
                    if operation == 'document.open':
                        doc.update(path=parameters['path'])
                    return dict(ok=expected,document=doc,sketch=dict(sketch_id='s-aaaaaa'),
                                component=dict(name='cylinder-1' if label == 'insert-0' else 'cylinder-2'),
                                api_saved=True,save_errors=0,save_warnings=0,api_errors=0,
                                read_only=True,open_mode=dict(actual='resolved',actual_read_only=True,view_only=False),
                                lease=dict(lease_id='l-aaaaaaaaaaaa'),snapshot_id='pm-'+'a'*64,
                                transform=runner.FINAL,mutation=dict(attempted=True,may_have_changed=True,native_succeeded=True),
                                update_stamp=8,documents=[],count=0)
                trial.call = call
                result = trial.writer()
                self.assertEqual([c for c in calls if c[0] == 'move'], [('move','assembly.pose.move',transport,True)])
                self.assertEqual({c[0] for c in calls if not c[3]},
                                 {'fixed-refusal','cross-profile-refusal','stale-refusal','replay-refusal'})
                self.assertEqual(result['saved_sha256'], runner.digest(Path(temp)/'moved.SLDASM'))

    def test_first_error_retained_cleanup_separate_and_no_acceptance_claim(self):
        with tempfile.TemporaryDirectory() as temp:
            args = SimpleNamespace(output=Path(temp),endpoint='127.0.0.1:18495',phase='writer',transport='sdk',cad_pid=42)
            trial = runner.Trial(args)
            trial.call = mock.Mock(side_effect=RuntimeError('first failure'))
            trial.mcp.close = mock.Mock(side_effect=RuntimeError('cleanup failure'))
            self.assertEqual(trial.run(dict(head='a'*40)),1)
            self.assertEqual(trial.call.call_count,1)
            self.assertEqual(trial.report['first_error']['message'],'first failure')
            self.assertEqual(trial.report['cleanup_errors'],['cleanup failure'])
            self.assertFalse(trial.report['native_acceptance_pass'])
            self.assertFalse(trial.report['process_exit_verified'])
            self.assertIsNone(trial.report['cad_exit'])

    def test_record_never_overwrites(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp)/'one.json'
            runner.record(target,{'one':1})
            with self.assertRaises(FileExistsError):
                runner.record(target,{'two':2})
