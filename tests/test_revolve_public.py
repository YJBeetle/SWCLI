"""Public acceptance oracles reject wrong saved content; no CAD is started."""

from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import unittest
import tempfile
from types import SimpleNamespace
from unittest import mock

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('_revolve_public_gate',ROOT/'scripts/ci/verify-revolve-public.py')
gate=importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)
IDENTITY=[1,0,0,0,1,0,0,0,1,0,0,0,1,0,0,0]


def profile():
    corners=[dict(x=0,y=-5,z=0),dict(x=10,y=-5,z=0),dict(x=10,y=15,z=0),dict(x=0,y=15,z=0)]
    segments=[dict(construction=False,geometry=dict(kind='line',start_mm=corners[i],end_mm=corners[(i+1)%4])) for i in range(4)]
    segments += [dict(construction=True,geometry=None),dict(construction=True,geometry=None)]
    return dict(geometry_complete=True,editing=False,profile_segment_count=4,segment_count=6,
                segments=segments,model_to_sketch_transform=IDENTITY[:])


class SavedProfileOracleTests(unittest.TestCase):
    def test_saved_rectangle_requires_same_four_sides_and_plane(self):
        saved=profile()
        gate.verify_saved_profile(saved,[0,-5,10,15],IDENTITY)
        saved['segments'].reverse()
        gate.verify_saved_profile(saved,[0,-5,10,15],IDENTITY)
        for edit in (
            lambda x:x.update(editing=True),
            lambda x:x.update(geometry_complete=False),
            lambda x:x['segments'][0]['geometry'].update(end_mm=dict(x=9,y=-5,z=0)),
            lambda x:x['segments'][1].update(geometry=deepcopy(x['segments'][0]['geometry'])),
            lambda x:x['model_to_sketch_transform'].__setitem__(4,-1),
            lambda x:x.update(model_to_sketch_transform=IDENTITY[:3])):
            changed=profile();edit(changed)
            with self.subTest(edit=edit),self.assertRaises(RuntimeError):
                gate.verify_saved_profile(changed,[0,-5,10,15],IDENTITY)

    def test_saved_partial_profile_keeps_native_axis_order(self):
        saved = profile()  # This fixture closes the rectangle from top-left to bottom-left.
        axis = [[0,-5,0],[0,15,0]]
        with self.assertRaisesRegex(RuntimeError,'ordered left-edge axis'):
            gate.verify_saved_profile(saved,[0,-5,10,15],IDENTITY,directed_axis=axis)
        left = saved['segments'][3]['geometry']
        left['start_mm'],left['end_mm'] = left['end_mm'],left['start_mm']
        gate.verify_saved_profile(saved,[0,-5,10,15],IDENTITY,directed_axis=axis)

    def test_partial_trace_rejects_missing_duplicate_or_refused_native_creation(self):
        rows = [dict(event='swcli.native-call', operation='feature.revolve',
                     request_id=str(index),call=call,phase=phase)
                for index in range(4)
                for call in ('Sketch.Select2','Axis.Select4','FeatureRevolve2','read-definition')
                for phase in ('begin','end')]
        refused = dict(rows[0],request_id='refused')
        with tempfile.TemporaryDirectory() as directory:
            trace = Path(directory)/'daemon.log'
            def write(events):
                trace.write_text(''.join(json.dumps(row)+'\n' for row in events))
            write(rows)
            self.assertEqual(gate.verify_partial_trace(trace),['0','1','2','3'])
            for bad in (rows[:-1], rows+rows[:2], [refused]+rows):
                write(bad)
                with self.assertRaises(RuntimeError):
                    gate.verify_partial_trace(trace)

    def test_120_trace_separates_common_worker_mode_from_activation_and_writes(self):
        def row(request, operation, stage, call, phase):
            return dict(event='swcli.native-call',request_id=request,operation=operation,
                        stage=stage,call=call,phase=phase)

        def request(request_id, operation, calls):
            return [row(request_id,operation,'operation',operation,'begin'),
                    *(row(request_id,operation,stage,call,phase)
                      for stage,call in calls for phase in ('begin','end')),
                    row(request_id,operation,'operation',operation,'end')]

        wrapper=[('command-mode','SldWorks.CommandInProgress.enter'),
                 ('command-mode','SldWorks.CommandInProgress.restore')]
        active=('document-activate','SldWorks.ActivateDoc3')
        restore=('document-restore','SldWorks.ActivateDoc3')
        plane='right'
        tag=lambda name: gate.request_120(plane,name)
        proof=[('revolve',name) for name in ('ISketch.GetReferenceEntity','IRefPlane.IsSame.forward','IRefPlane.IsSame.reverse')]
        native_calls=[('revolve',name) for name in ('Sketch.Select2','Axis.Select4','FeatureRevolve2','read-definition')]
        events=[]
        for name in gate.STANDARD_120_NEGATIVES:
            calls = [*wrapper]
            if name in ('read-only','profile-cas'):
                calls.extend((active,restore))
            events.extend(request(tag(name),'feature.revolve',calls))
        events.extend(request(tag('create'),'feature.revolve',[*proof,active,*proof,*native_calls,restore]))
        events.extend(request(tag('save'),'document.save-as',[('save','IModelDocExtension.SaveAs3')]))
        events.extend(request(tag('reopen'),'document.open',[('open','SldWorks.OpenDoc7')]))
        events.extend(request(tag('read-only-fixture-save'),'document.save-as',[('save','IModelDocExtension.SaveAs3')]))
        events.extend(request(tag('read-only-fixture-reopen'),'document.open',[('open','SldWorks.OpenDoc7')]))

        with tempfile.TemporaryDirectory() as directory:
            trace=Path(directory)/'daemon.log'

            def check(rows):
                trace.write_text(''.join(json.dumps(event)+'\n' for event in rows))
                return gate.verify_120_trace(trace,plane)

            self.assertEqual(check(events),[tag('create')])
            for method in ('ActivateDoc3','Sketch.Select2','Axis.Select4','FeatureRevolve2'):
                intruder=row(tag('outside-bounds'),'feature.revolve','revolve',method,'begin')
                with self.subTest(method=method),self.assertRaises(RuntimeError):
                    check([*events,intruder])
            for missing in ('ISketch.GetReferenceEntity','IRefPlane.IsSame.reverse','IModelDocExtension.SaveAs3','SldWorks.OpenDoc7'):
                with self.subTest(missing=missing),self.assertRaises(RuntimeError):
                    check([event for event in events if event['call']!=missing])

    def test_front_120_read_only_requires_actual_resolved_mode_observation(self):
        observed=dict(read_only=True,document=dict(modified=False),api_errors=0,api_warnings=0,
                      open_mode=dict(actual_read_only=True,actual='resolved',view_only=False))
        gate.verify_native_read_only(observed)
        for update in (dict(open_mode=None),dict(api_warnings=False),
                       dict(open_mode=dict(observed['open_mode'],actual_read_only=False)),
                       dict(open_mode=dict(observed['open_mode'],actual='quick-view')),
                       dict(open_mode=dict(observed['open_mode'],view_only=True)),
                       dict(open_mode=dict(observed['open_mode'],observation_error={'type':'read-failed'}))):
            with self.subTest(update=update),self.assertRaises(RuntimeError):
                gate.verify_native_read_only(dict(observed,**update))

    def test_120_route_binds_exact_branch_and_does_not_share_partial_matrix(self):
        with tempfile.TemporaryDirectory() as directory:
            output=Path(directory).resolve()/'run'
            wheel=output.parent/'swcli.whl'
            head,digest='a'*40,'b'*64
            entry=SimpleNamespace(exact_source=mock.Mock(return_value={'source_commit':head}),
                                  require_local_installation=mock.Mock(return_value={'executable':'SLDWORKS.exe'}),
                                  durable=mock.Mock())
            control=output.parent/'plane-control'
            args=['--angle-120-plane','right','--plane-control-dir',str(control),'--output-dir',str(output),'--expected-head',head,
                  '--wheel',str(wheel),'--wheel-sha256',digest]
            with mock.patch.object(gate,'load',return_value=entry),mock.patch.object(gate.subprocess,'run'), \
                 mock.patch.object(gate.subprocess,'Popen') as popen,mock.patch.object(gate,'verify_120_terminal') as terminal, \
                 mock.patch.object(gate,'verified_plane_control') as verified_control:
                with self.assertRaises(SystemExit),mock.patch.object(gate.sys,'stderr'):
                    gate.main([*args,'--partial-plane','front'])
                popen.return_value.wait.return_value=0
                self.assertEqual(gate.main(args),0)
            entry.exact_source.assert_called_once_with(head,local_wheel=wheel,wheel_sha256=digest,
                                                       local_ref=gate.STANDARD_120_PUBLIC_REF)
            self.assertIn('--angle-120-plane',popen.call_args.args[0])
            self.assertIn('right',popen.call_args.args[0])
            self.assertNotIn('--partial-plane',popen.call_args.args[0])
            terminal.assert_called_once_with(output,head,"right")
            verified_control.assert_called_once_with(control,head,digest,"right",{"executable":"SLDWORKS.exe"})

    def test_saved_offset_profile_preserves_construction_axis_and_diagonals(self):
        bounds=[2,-5,12,15]
        axis=[[0,-5,0],[0,15,0]]
        model=profile()
        for segment in model['segments'][:4]:
            for key in ('start_mm','end_mm'):
                point=segment['geometry'][key]
                segment['geometry'][key]=dict(point,x=point['x']+2)

        def construction(a,b):
            return dict(construction=True,geometry=dict(kind='line',start_mm=dict(zip('xyz',a)),end_mm=dict(zip('xyz',b))))
        model['segments'][4:]=[
            construction((2,-5,0),(12,15,0)),construction((12,-5,0),(2,15,0)),construction(*axis)]
        model['segment_count']=7
        gate.verify_saved_profile(model,bounds,IDENTITY,directed_axis=axis,construction_axis=True)
        axis_geometry=model['segments'][-1]['geometry']
        axis_geometry['start_mm'],axis_geometry['end_mm']=axis_geometry['end_mm'],axis_geometry['start_mm']
        with self.assertRaisesRegex(RuntimeError,'ordered construction axis'):
            gate.verify_saved_profile(model,bounds,IDENTITY,directed_axis=axis,construction_axis=True)

    def test_offset_public_trace_requires_exact_axis_proof_and_unactivated_refusals(self):
        from gate_support.revolve_offset import CONTROLS
        plane=('ISketch.GetReferenceEntity','IRefPlane.IsSame.forward','IRefPlane.IsSame.reverse')
        axis=('Axis.IsSame.forward','Axis.IsSame.reverse')
        writes=('Sketch.Select2','Axis.Select4','FeatureRevolve2','read-definition')
        activate='SldWorks.ActivateDoc3'
        create='offset-public-create'
        requests={
            **{f'offset-refuse-{name}':('feature.revolve',[('revolve',call) for call in plane]) for name in CONTROLS},
            create:('feature.revolve',[
                *(('revolve',call) for call in plane),('document-activate',activate),
                *(('revolve',call) for call in (*plane,*axis,*writes)),('document-restore',activate)]),
            'offset-public-save':('document.save-as',[('save','IModelDocExtension.SaveAs3')]),
            'offset-public-reopen':('document.open',[('open','SldWorks.OpenDoc7')]),
        }
        rows=[dict(event='swcli.native-call',request_id=request,operation=operation,stage=stage,call=call,phase=phase)
              for request,(operation,calls) in requests.items() for stage,call in calls for phase in ('begin','end')]
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'daemon.log'
            def verify(events):
                path.write_text(''.join(json.dumps(event)+'\n' for event in events),encoding='utf-8')
                return gate.verify_offset_public_trace(path)
            self.assertEqual(verify(rows),[create])
            for changed in ([row for row in rows if row['call']!=axis[1]],
                            [*rows,dict(rows[0],call=activate)],
                            [*rows,dict(rows[-1],call='SldWorks.OpenDoc6')]):
                with self.assertRaises(RuntimeError):
                    verify(changed)

    def test_offset_public_mode_binds_fixtures_and_exact_source_separately_from_other_routes(self):
        from gate_support import revolve_offset_fixtures

        with tempfile.TemporaryDirectory() as directory:
            output=Path(directory).resolve()/'run'
            wheel=output.parent/'swcli.whl'
            fixtures=output.parent/'fixtures'
            head,digest='a'*40,'b'*64
            installation={'executable':'SLDWORKS.exe'}
            entry=SimpleNamespace(exact_source=mock.Mock(return_value={'source_commit':head}),
                                  require_local_installation=mock.Mock(return_value=installation),
                                  durable=mock.Mock())
            options=['--front-offset-120','--offset-fixture-dir',str(fixtures),'--output-dir',str(output),
                     '--expected-head',head,'--wheel',str(wheel),'--wheel-sha256',digest]
            with mock.patch.object(gate,'load',return_value=entry),mock.patch.object(gate.subprocess,'run'), \
                 mock.patch.object(gate.subprocess,'Popen') as popen, \
                 mock.patch.object(revolve_offset_fixtures,'verified_fixtures',return_value={'files':{}}) as verify, \
                 mock.patch.object(gate,'verify_offset_terminal') as terminal, mock.patch.object(gate.sys,'stderr'):
                with self.assertRaises(SystemExit):
                    gate.main([*options,'--partial-plane','front'])
                with self.assertRaises(SystemExit):
                    gate.main(options[:1]+options[3:])
                popen.return_value.wait.return_value=0
                self.assertEqual(gate.main(options),0)
            entry.exact_source.assert_called_once_with(head,local_wheel=wheel,wheel_sha256=digest,
                                                      local_ref=revolve_offset_fixtures.REF)
            verify.assert_called_once_with(fixtures,head,digest,installation)
            terminal.assert_called_once_with(output,head,fixtures,digest)
            self.assertIn('--front-offset-120',popen.call_args.args[0])

    def test_shutdown_failure_preserves_the_first_group_error(self):
        first=RuntimeError('first startup failure')
        second=RuntimeError('secondary shutdown failure')
        runner=SimpleNamespace(record={},start=mock.Mock(side_effect=first),
                               stop=mock.Mock(side_effect=second),checkpoint=mock.Mock())
        runtime=SimpleNamespace(Runner=mock.Mock(return_value=runner))
        with mock.patch.object(gate,'load',return_value=runtime),mock.patch.dict(gate.os.environ,{},clear=True):
            with self.assertRaises(RuntimeError) as caught:gate.worker(Path('/unused-oracle-output'))
        self.assertIs(caught.exception,first)
        self.assertEqual(runner.record['error']['message'],'first startup failure')
        self.assertEqual(runner.record['shutdown_error']['message'],'secondary shutdown failure')
        runner.start.assert_called_once()

    def test_public_acceptance_is_only_marked_after_successful_owned_shutdown(self):
        for shutdown_error in (None,RuntimeError('shutdown failed')):
            with self.subTest(shutdown_error=shutdown_error),tempfile.TemporaryDirectory() as directory:
                runner=SimpleNamespace(record={},start=mock.Mock(),stop=mock.Mock(side_effect=shutdown_error),checkpoint=mock.Mock())
                runtime=SimpleNamespace(Runner=mock.Mock(return_value=runner))
                smoke=SimpleNamespace(record=dict(success=False,cleanup_errors=[],public_acceptance=False),
                                      cleanup=mock.Mock(),checkpoint=mock.Mock(),checkpoint_error=None)
                def completed(g):g.record.update(success=True,state='completed')
                with mock.patch.object(gate,'load',return_value=runtime), \
                     mock.patch.object(gate.modeling,'ModelingSmoke',return_value=smoke), \
                     mock.patch.object(gate,'run',side_effect=completed), \
                     mock.patch.dict(gate.os.environ,{},clear=True):
                    if shutdown_error is not None:
                        with self.assertRaises(RuntimeError) as caught:gate.worker(Path(directory))
                        self.assertIs(caught.exception,shutdown_error)
                        self.assertFalse(smoke.record['public_acceptance'])
                    else:
                        gate.worker(Path(directory))
                        self.assertTrue(smoke.record['public_acceptance'])
                runner.start.assert_called_once();runner.stop.assert_called_once()

    def test_public_gate_has_no_com_import_and_explicit_budget(self):
        import ast
        script=(ROOT/'scripts/ci/verify-revolve-public.py').read_text()
        tree=ast.parse(script)
        imports=[]
        for node in ast.walk(tree):
            if isinstance(node,ast.Import):imports.extend(x.name for x in node.names)
            if isinstance(node,ast.ImportFrom):imports.append(node.module or '')
        self.assertFalse(any('win32' in x or 'pythoncom' in x or x.startswith('swcli.hosts') for x in imports))
        self.assertIn('child.wait(timeout=1800)',script)
        self.assertIn('request_timeout_seconds=600',script)
        self.assertEqual(script.count('runner.start(item)'),1)
        self.assertIn('public_acceptance=False',script)
        self.assertIn("gate.record['public_acceptance']=True",script)


if __name__=='__main__':unittest.main()
