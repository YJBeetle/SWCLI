"""X24 bounded product candidate; mocks are NOT Windows acceptance evidence."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from types import SimpleNamespace
from unittest import TestCase, mock

from swcli import cli, mcp, assembly_pose as pose
from swcli import assembly_pose_profiles as profiles
from swcli.hosts import windows_assembly_pose as host
from swcli.operation_schemas import validate_operation_request, OPERATION_CATALOG
from swcli.sdk import Client
from swcli.sdk.runtime import ProtocolError
import test_assembly_pose as base


class EccentricTests(TestCase):
    def setUp(self):
        self.f = base.PoseTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)

    def call(self, token=None, **changes):
        return self.f.call(token, **dict(profile=profiles.ECCENTRIC.name, **changes))

    def test_success_exact_intent_and_single_attempt(self):
        before = list(self.f.fx.moving.Transform2.ArrayData)
        preview = self.call()
        self.assertEqual(self.f.fx.moving.Transform2.ArrayData, before)
        self.assertEqual(preview['motion'], profiles.ECCENTRIC.intent())
        self.assertNotIn('root_z_deg_about_instance_origin', preview)
        self.assertEqual(preview['transform'], list(profiles.ECCENTRIC.final))
        receipt = self.call(preview['snapshot_id'])
        self.assertTrue(receipt['ok'], receipt)
        self.assertTrue(all(receipt['mutation'].values()))
        self.assertEqual(receipt['transform'][9:12], [.001, .017, .023])
        self.f.context['expected_update_stamp'] = 8
        self.assertFalse(self.call(preview['snapshot_id'])['mutation']['attempted'])
        self.f.asm.EditRebuild3.assert_called_once()

    def test_hand_computed_points_and_reverse_order(self):
        expected = [(1,17,23), (8,17,23), (1,17,26), (1,6,23), (3,12,26)]
        for (_, actual), point in zip(profiles.ECCENTRIC.points_m(), expected):
            self.assertEqual(actual, tuple(v/1000 for v in point))
        # Reverse order is a valid rigid matrix, but a different target.
        reverse = list(profiles.ECCENTRIC.final)
        reverse[9:12] = [.001, .012, .022]
        profiles.rigid(reverse)
        with self.assertRaisesRegex(Exception, 'unexpected component pose'):
            host.verify_candidate(SimpleNamespace(ArrayData=reverse), motion=profiles.ECCENTRIC)

    def test_cross_profile_ticket_does_not_consume_current(self):
        token = self.call()['snapshot_id']
        self.assertFalse(self.f.call(token)['mutation']['attempted'])
        self.assertTrue(self.call(token)['ok'])

    def test_legacy_ticket_cannot_authorize_eccentric(self):
        token = self.f.call()['snapshot_id']
        self.assertFalse(self.call(token)['mutation']['attempted'])
        self.assertTrue(self.f.call(token)['ok'])

    def test_supersession_across_profiles(self):
        token = self.call()['snapshot_id']
        latest = self.f.call()['snapshot_id']
        self.assertFalse(self.call(token)['mutation']['attempted'])
        self.assertTrue(self.f.call(latest)['ok'])

    def test_explicit_legacy_matches_omitted(self):
        token = self.f.call(profile=profiles.LEGACY.name)['snapshot_id']
        self.assertTrue(self.f.call(token)['ok'])

    def test_unknown_profile_custom_axis_and_matrix_rejected(self):
        ctx = {k:v for k,v in self.f.context.items() if k != 'session_id'}
        for extra in ({'profile':'oblique-v1'}, {'profile':True}, {'profile':None},
                      {'axis_root':[1,0,0]}, {'pivot_root_mm':[0,10,30]},
                      {'transform':list(profiles.ECCENTRIC.final)}, {'angle_deg':90}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                validate_operation_request(pose.PREVIEW, dict(target='cylinder-2', **extra), **ctx)
        self.f.fx.math.CreateTransform.assert_not_called()
        self.f.asm.EditRebuild3.assert_not_called()
        spec = OPERATION_CATALOG[pose.PREVIEW]
        self.assertIn('eccentric-x-v1', json.dumps(spec.parameters))
        self.assertIn('awaits native acceptance', spec.parameters['description'])

    def test_pre_rotated_and_reserved_drift_refused_before_factory(self):
        initial = list(self.f.fx.moving.Transform2.ArrayData)
        for indices, values in ((range(9), [0,1,0,-1,0,0,0,0,1]), ([13], [1e-12]),
                                ([0], [-1]), ([12], [2]), ([1], [.01])):
            bad = initial.copy()
            for i, value in zip(indices, values):
                bad[i] = value
            with self.subTest(values=values), mock.patch.object(self.f.fx.moving.Transform2, 'ArrayData', bad):
                with self.assertRaises(Exception):
                    self.call()
        self.f.fx.math.CreateTransform.assert_not_called()
        self.f.asm.EditRebuild3.assert_not_called()

    def test_detached_wrong_origin_reverse_transpose_mirror_units_reserved(self):
        correct = list(profiles.ECCENTRIC.final)
        variants = []
        for xyz in ([.001,.012,.022], [.001,-.023,.003], [.001,.002,.028], [1,17,23]):
            bad = correct.copy()
            bad[9:12] = xyz
            variants.append(bad)
        bad = correct.copy()
        bad[:9] = [correct[3*j+i] for i in range(3) for j in range(3)]
        variants.append(bad)
        for index, value in ((0,-1), (12,2), (13,1e-12), (1,.01), (0,True), (11,float('nan'))):
            bad = correct.copy()
            bad[index] = value
            variants.append(bad)
        initial = list(self.f.fx.moving.Transform2.ArrayData)
        for bad in variants:
            token = self.call()['snapshot_id']
            with self.subTest(bad=bad), mock.patch.object(self.f.fx.math, 'CreateTransform',
                    return_value=SimpleNamespace(ArrayData=bad)):
                result = self.call(token)
            self.assertFalse(result['mutation']['attempted'])
            self.assertEqual(self.f.fx.moving.Transform2.ArrayData, initial)
        self.f.asm.EditRebuild3.assert_not_called()

    def test_wrong_native_point_mapping_refuses_before_setter(self):
        token = self.call()['snapshot_id']
        with mock.patch.object(self.f.fx.math, 'CreatePoint', return_value=SimpleNamespace(
                MultiplyTransform=lambda _: SimpleNamespace(ArrayData=[0,0,0]))):
            result = self.call(token)
        self.assertFalse(result['mutation']['attempted'])
        self.f.asm.EditRebuild3.assert_not_called()

    def test_post_set_point_failure_preserves_unknown_and_consumes(self):
        token = self.call()['snapshot_id']
        original = host._basis
        def check(utility, detached, motion=profiles.LEGACY):
            if self.f.fx.moving.Transform2 is detached:
                raise RuntimeError('immediate point mapping failed')
            return original(utility, detached, motion)
        with mock.patch.object(host, '_basis', side_effect=check):
            result = self.call(token)
        self.assertFalse(result['ok'])
        self.assertEqual(result['mutation'], dict(attempted=True, may_have_changed=True, native_succeeded=False))
        self.assertNotIn('transform', result)
        self.assertFalse(self.call(token)['mutation']['attempted'])
        self.f.asm.EditRebuild3.assert_not_called()

    def test_rebuild_drift_consumes_ticket_without_verified_result(self):
        token = self.call()['snapshot_id']
        def drift():
            self.f.fx.moving.Transform2.ArrayData = list(pose.FINAL)
            return self.f.rebuild()
        self.f.asm.EditRebuild3.side_effect = drift
        result = self.call(token)
        self.assertFalse(result['ok'])
        self.assertTrue(result['mutation']['may_have_changed'])
        self.assertFalse(result['mutation']['native_succeeded'])
        self.assertNotIn('motion', result)
        self.assertNotIn('transform', result)
        self.f.asm.EditRebuild3.assert_called_once()

    def frontends(self, name, result, *, valid=True, request_profile=profiles.ECCENTRIC.name):
        ctx = {k:v for k,v in self.f.context.items() if k != 'session_id'}
        params = dict(target=self.f.fx.moving.Name2, profile=request_profile)
        verb = name.split('.')[-1]
        args = ['--session','mates','--request-id','x24','assembly','pose',verb,
                '--target',params['target'],'--profile',request_profile,'--document',ctx['document_id'],
                '--if-update-stamp',str(ctx['expected_update_stamp']),'--lease',ctx['lease_id'],'--json']
        if name == pose.MOVE:
            params['snapshot_id'] = 'pm-'+'a'*64
            args += ['--snapshot-id',params['snapshot_id']]
        reply = dict(api_version='swcli/v1',request_id='x24',success=result['ok'],duration_ms=1,result=result)
        if not result['ok']:
            reply['error'] = dict(code=result['error']['type'], message=result['error']['message'])
        with mock.patch.object(cli,'call_daemon',return_value=reply) as wire, redirect_stdout(StringIO()) as out:
            code = cli.main(args)
        self.assertEqual(wire.call_args.args[:2], (name,params))
        self.assertEqual(code, 0 if valid and result['ok'] else 1)
        shown = json.loads(out.getvalue())
        text_args = [arg for arg in args if arg != '--json']
        with mock.patch.object(cli, 'call_daemon', return_value=reply), redirect_stdout(StringIO()) as text:
            self.assertEqual(cli.main(text_args), code)
        if valid and result['ok']:
            self.assertIn(json.dumps(result['transform']), text.getvalue())
            self.assertIn('update stamp: ' + str(result['update_stamp']), text.getvalue())
        if valid and result['ok'] and name == pose.PREVIEW:
            self.assertIn(result['snapshot_id'], text.getvalue())
        else:
            self.assertNotIn('pm-', text.getvalue())
        with mock.patch('swcli.sdk.client.call_daemon',return_value=reply) as wire:
            method = getattr(Client(session_id='mates').assembly.pose,verb)
            if valid:
                self.assertEqual(method(request_id='x24',**params,**ctx).result,result)
            else:
                with self.assertRaises(ProtocolError) as error:
                    method(request_id='x24',**params,**ctx)
                self.assertTrue(error.exception.outcome_unknown)
        self.assertEqual(wire.call_args.args[:2], (name,params))
        with mock.patch.object(mcp,'call_daemon',return_value=reply) as wire:
            tool = mcp.DaemonBridge(session_id='mates').call('execute',
                dict(operation=name,parameters=params,request_id='x24',**ctx))
        self.assertEqual(wire.call_args.args[:2], (name,params))
        if valid:
            self.assertEqual(tool,reply)
            self.assertEqual(shown,dict(result,request_id='x24'))
        else:
            self.assertTrue(tool['outcome_unknown'])
            self.assertTrue(shown['outcome_unknown'])
            self.assertNotIn('result',tool)

    def test_cli_sdk_mcp_success_and_profile_bound_receipts(self):
        preview = self.call()
        self.frontends(pose.PREVIEW,preview)
        self.frontends(pose.PREVIEW,preview,valid=False,request_profile=profiles.LEGACY.name)
        move = self.call(preview['snapshot_id'])
        move['snapshot_id'] = 'pm-'+'a'*64
        self.frontends(pose.MOVE,move)
        self.frontends(pose.MOVE,move,valid=False,request_profile=profiles.LEGACY.name)
        for field, value in (('frame','local'), ('order','translate_then_rotate'), ('axis_root',[0,0,1]),
                             ('pivot_root_mm',[0,0,0]), ('angle_deg',-90), ('translation_root_mm',[1,3,2])):
            bad = deepcopy(preview)
            bad['motion'][field] = value
            with self.subTest(field=field):
                self.frontends(pose.PREVIEW,bad,valid=False)
        self.frontends(pose.PREVIEW,dict(preview,root_z_deg_about_instance_origin=90),valid=False)
        self.frontends(pose.PREVIEW,{k:v for k,v in preview.items() if k != 'motion'},valid=False)

    def test_three_frontends_preserve_partial_failure(self):
        token = self.call()['snapshot_id']
        self.f.asm.EditRebuild3.side_effect = RuntimeError('rebuild failed')
        failure = self.call(token)
        self.frontends(pose.MOVE,failure)
        self.frontends(pose.MOVE,dict(failure,transform=list(profiles.ECCENTRIC.final)),valid=False)

    def test_eccentric_expired_and_lost_lease_are_zero_write(self):
        token = self.call()['snapshot_id']
        with mock.patch('swcli.daemon.assembly_pose_operations.time.monotonic',return_value=10**12):
            self.assertFalse(self.call(token)['mutation']['attempted'])
        token = self.call()['snapshot_id']
        self.f.docs.release_lease(self.f.context['lease_id'],session_id='mates')
        self.assertFalse(self.call(token)['mutation']['attempted'])
        self.f.asm.EditRebuild3.assert_not_called()

    def test_eccentric_unknown_host_and_source_state_are_zero_write(self):
        for obj,field,value in ((self.f.app,'RevisionNumber','33.6.0'), (self.f.app,'Visible',True),
                                (self.f.app,'GetDocumentCount',3), (self.f.part,'IsOpenedReadOnly',False),
                                (self.f.fx.moving,'IsSpeedPak',True), (self.f.fx.moving,'IsFixed',True)):
            token = self.call()['snapshot_id']
            with self.subTest(field=field), mock.patch.object(obj,field,value):
                self.assertFalse(self.call(token)['mutation']['attempted'])
        self.f.asm.EditRebuild3.assert_not_called()

    def test_eccentric_retains_generated_source_and_fixed_target_guards(self):
        for change in ({'isolated':False}, {'target':self.f.fx.fixed.Name2}):
            with self.assertRaises(Exception):
                self.call(**change)
        self.f.docs.pose_generation = None
        with self.assertRaises(Exception):
            self.call()
        self.f.fx.math.CreateTransform.assert_not_called()
        self.f.asm.EditRebuild3.assert_not_called()
