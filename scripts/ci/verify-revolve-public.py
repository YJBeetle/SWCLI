"""Public CLI/daemon revolve acceptance; never imports COM or calibrates a host.

Requires an enabled, evidence-backed operation. One fresh owned daemon/host,
600s native requests and 1800s group, no retry/restart inside the group.
"""

import argparse
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
from types import SimpleNamespace

from swcli.revolve_geometry import (
    STANDARD_PLANE_REVOLVE_ANGLE, STANDARD_REVOLVE_FRAMES, PARTIAL_REVOLVE_ANGLES,
    PARTIAL_REVOLVE_BOUNDS_MM, PARTIAL_REVOLVE_ROTATION_SIGN,
    cylinder_expectation, sector_expectation, verify_cylinder_metrics, verify_sector_metrics,
    OFFSET_RECTANGLE_AXIS_MM, OFFSET_RECTANGLE_BOUNDS_MM, OFFSET_RECTANGLE_POINTS_MM, offset_revolve_intent,
)
from swcli.result_schemas import validate_operation_result


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


modeling = load('_revolve_public_modeling', 'verify-modeling.py')
require = modeling.require

STANDARD_120_PUBLIC_REF = 'refs/heads/codex/revolve-120-three-planes-20261130'
STANDARD_120_NEGATIVES = {
    'foreign-document': 'SketchNotFound',
    'lease': 'DocumentLeaseConflict',
    'stamp': 'DocumentUpdateConflict',
    'unknown-angle': 'RevolveNotCalibrated',
    'outside-bounds': 'RevolveNotCalibrated',
    'profile-cas': 'RevolveProfileConflict',
    'read-only': 'DocumentReadOnly',
}


def profile_120(plane):
    return f'{plane}-120-revolve-public'


def request_120(plane, name):
    return f'{plane}120-{name}'


def tagged_120(plane, name):
    return {'request_id': request_120(plane, name)} if plane else {}


def reference_metrics_120(plane):
    # Fixed 10 by 20 mm sector, independently integrated. Give the model
    # coordinate axes explicitly rather than reusing the adapter transform.
    x = 5 * math.sqrt(3) / math.pi
    z = -15 / math.pi
    centers = {'front': (x,5,z), 'top': (x,z,-5), 'right': (z,5,-x)}
    return dict(solid_body_count=1, volume_mm3=2000*math.pi/3, surface_area_mm2=200*math.pi+400,
                centroid_mm=dict(zip('xyz',centers[plane])))


def arguments(sketch, bounds, stamp, *, axis=None, angle=360):
    return ['feature','revolve',sketch,'--expected-profile-mm',*bounds,
            '--axis-mm',*(axis or [0,bounds[1],0,bounds[3]]),'--angle-deg',angle,'--if-update-stamp',stamp]


def verify_creation(result, bounds, transform, angle=360):
    validate_operation_result('feature.revolve',result)
    require(result['ok'] is True and result['verified'] is True and not result['cleanup_errors']
            and result['feature']['type'] == 'Revolution'
            and re.fullmatch(r'f-[a-z0-9]{6}',result['feature']['feature_id'])
            and result['mutation'] == dict(attempted=True,creation_returned=True,may_have_changed=True),
            'native editable revolve creation/partial-state evidence is incomplete')
    require(result['angle_deg'] == angle and result['expected_profile_mm'] == bounds
            and all(math.isclose(a,b,rel_tol=0,abs_tol=1e-12)
                    for a,b in zip(result['model_to_sketch_transform'],transform)),
            'native revolve receipt differs from the requested angle, profile or sketch frame')
    if offset_revolve_intent(bounds,result['axis_mm'],angle):
        from gate_support.revolve_offset import reference_metrics
        expected = reference_metrics()
    else:
        expected = (cylinder_expectation(bounds, transform) if angle == 360 else
                    sector_expectation(bounds, transform, angle, rotation_sign=PARTIAL_REVOLVE_ROTATION_SIGN))
    verify_metrics = verify_cylinder_metrics if angle == 360 else verify_sector_metrics
    verify_metrics(result['metrics'], expected)
    require(result['definition']['axis_matches'] is True and result['definition']['boss'] is True
            and result['definition']['thin'] is False and result['definition']['reverse'] is False
            and math.isclose(result['definition']['angle_rad'],math.radians(angle),rel_tol=0,abs_tol=1e-12),
            'public result lacks exact axis/native definition evidence')
    return expected


def unchanged(gate, document, before, result):
    require(result['ok'] is False and result.get('mutation') ==
            dict(attempted=False,creation_returned=False,may_have_changed=False),
            'refused operation reached the native write boundary')
    require(gate.command('document','inspect',document=document)['document'] == before,
            'refused operation changed document state')



def verify_saved_profile(observed, bounds, transform, *, directed_axis=None, construction_axis=False):
    require(observed['geometry_complete'] is True and observed['editing'] is False
            and observed['profile_segment_count']==4 and observed['segment_count']==(7 if construction_axis else 6),
            'saved profile geometry is incomplete or not the original center rectangle')
    x0,y0,x1,y1=bounds
    corners=((x0,y0,0),(x1,y0,0),(x1,y1,0),(x0,y1,0))
    edges=[]
    ordered_axis=None
    construction=[]
    for segment in observed['segments']:
        if segment['construction']:
            if construction_axis:
                geometry=segment['geometry']
                require(geometry is not None and geometry['kind']=='line','offset construction is not a straight native line')
                construction.append(tuple(tuple(geometry[key][axis] for axis in 'xyz')
                                          for key in ('start_mm','end_mm')))
            continue
        geometry=segment['geometry']
        require(geometry is not None and geometry['kind']=='line','saved profile has a nonline')
        pair=[]
        for point in (geometry['start_mm'],geometry['end_mm']):
            ids=[i for i,c in enumerate(corners) if all(math.isclose(point[a],c[j],rel_tol=0,abs_tol=1e-6)
                    for j,a in enumerate('xyz'))]
            require(len(ids)==1,'saved profile endpoint differs from an exact expected corner')
            pair.append(ids[0])
        if set(pair) == {0, 3}:
            ordered_axis = [list(geometry[key][coordinate] for coordinate in 'xyz')
                            for key in ('start_mm', 'end_mm')]
        edges.append(tuple(sorted(pair)))
    require(len(edges)==4 and set(edges)=={(0,1),(1,2),(2,3),(0,3)},'saved profile is not the same simple closed rectangle')
    if construction_axis:
        from gate_support.revolve_direction import points_match
        matches = [pair for pair in construction if points_match(pair,directed_axis)]
        require(len(construction)==3 and len(matches)==1,'saved offset sketch changed the ordered construction axis')
        construction.remove(matches[0])
        for index_a,index_b in ((0,2),(1,3)):
            wanted = corners[index_a],corners[index_b]
            matches = [pair for pair in construction if points_match(pair,wanted) or points_match(pair[::-1],wanted)]
            require(len(matches)==1,'saved offset sketch changed a construction diagonal')
            construction.remove(matches[0])
    elif directed_axis is not None:
        require(ordered_axis is not None and all(math.isclose(a,b,rel_tol=0,abs_tol=1e-6)
                for point,wanted in zip(ordered_axis,directed_axis) for a,b in zip(point,wanted)),
                'saved sketch changed the ordered left-edge axis')
    require(len(observed['model_to_sketch_transform'])==len(transform)==16 and
            all(math.isclose(a,b,rel_tol=0,abs_tol=1e-12) for a,b in
                zip(observed['model_to_sketch_transform'],transform)), 'saved sketch plane transform changed')


def run(gate, *, partial_plane=None, plane_120=None, source_commit=None):
    if plane_120:
        require(partial_plane is None, '120-degree acceptance cannot be combined with the old matrix')
        profile = profile_120(plane_120)
        from gate_support.revolve_direction import PLANES
        partial_frame = list(PLANES[plane_120])
        plan = [(plane_120,list(PARTIAL_REVOLVE_BOUNDS_MM),STANDARD_PLANE_REVOLVE_ANGLE)]
    elif partial_plane is None:
        profile = 'bounded-revolve-public'
        plan = [(plane, bounds, 360) for plane,bounds in (
            ('front',[0,-5,10,15]), ('top',[0,3,7,21]), ('right',[0,-14,4,10]))]
    else:
        profile = 'discrete-partial-revolve-public'
        from gate_support.revolve_direction import PLANES
        partial_frame = list(PLANES[partial_plane])
        plan = [(partial_plane, list(PARTIAL_REVOLVE_BOUNDS_MM), angle)
                for angle in (90, *(angle for angle in PARTIAL_REVOLVE_ANGLES if angle != 90))]
    partial = plane_120 is not None or partial_plane is not None
    gate.record.update(profile=profile,success=False,public_acceptance=False,
                       source_commit=source_commit or os.environ.get('GITHUB_SHA'),revolve_cases=[],
                       planned_cases=[dict(plane=plane,bounds_mm=bounds,angle_deg=angle)
                                      for plane,bounds,angle in plan])
    if plane_120:
        gate.record.update(planned_refusals=STANDARD_120_NEGATIVES,refusals={})
    gate.checkpoint('revolve-public-plan')
    host=gate.record['host']=gate.health()['host']
    require(host['owned_by_daemon'] is True and host['shared_interactive'] is False and host['visible'] is False,
            'revolve public gate requires an exclusive hidden daemon-owned host')
    if partial:
        require(host.get('revision') == '33.5.0', 'partial revolve requires SOLIDWORKS 33.5.0')
    gate.require_empty()
    if plane_120:
        verify_120_refusals(gate, plane_120)
    for plane,bounds,angle in plan:
        verify_metrics = verify_cylinder_metrics if angle == 360 else verify_sector_metrics
        case=dict(plane=plane,bounds_mm=bounds,angle_deg=angle,success=False)
        label = plane if angle == 360 else f'{plane}-{angle}'
        gate.record['revolve_cases'].append(case)
        document=gate.create()
        gate.command('document','lease','acquire','--ttl-seconds',600,document=document)
        foreground=gate.create()
        made=case['sketch']=gate.rectangle(document,plane=plane,width=bounds[2],height=bounds[3]-bounds[1],
                                          x=bounds[2]/2,y=(bounds[1]+bounds[3])/2)
        sketch=made['sketch']['sketch_id']
        gate.background(made,document)
        before=gate.command('document','inspect',document=document)['document']
        stamp=before['update_stamp']
        foreground_stamp=gate.command('document','inspect',document=foreground)['document']['update_stamp']
        case['foreign_document_refusal']=gate.command(*arguments(sketch,bounds,foreground_stamp,angle=angle),document=foreground,
                                                       expected_error='SketchNotFound',
                                                       **tagged_120(plane_120,'foreign-document'))
        case['lease_refusal']=gate.command(*arguments(sketch,bounds,stamp,angle=angle),document=document,
                                            session=gate.session+'-contender',expected_error='DocumentLeaseConflict',
                                            **tagged_120(plane_120,'lease'))
        case['stamp_refusal']=gate.write(*arguments(sketch,bounds,stamp+1,angle=angle),document=document,
                                          expected_error='DocumentUpdateConflict',
                                          **tagged_120(plane_120,'stamp'))
        require(gate.command('document','inspect',document=document)['document']==before,
                'identity/lease/stamp refusal changed target state')
        wrong=list(bounds);wrong[2]+=1
        if partial:
            if angle == 90 or plane_120:
                for key,tag,refused_bounds,refused_angle in (
                        ('unevidenced_angle','unknown-angle',bounds,60),
                        ('unevidenced_bounds','outside-bounds',wrong,angle)):
                    case[key+'_refusal'] = gate.write(*arguments(sketch,refused_bounds,stamp,angle=refused_angle),
                        document=document,expected_error='RevolveNotCalibrated',**tagged_120(plane_120,tag))
                    unchanged(gate,document,before,case[key+'_refusal'])
        if plane_120:
            for name,key in (
                    ('foreign-document','foreign_document'),('lease','lease'),('stamp','stamp'),
                    ('unknown-angle','unevidenced_angle'),('outside-bounds','unevidenced_bounds')):
                gate.record['refusals'][name] = case[key+'_refusal']
        elif not partial:
            case['profile_cas_refusal']=gate.write(*arguments(sketch,wrong,stamp),document=document,
                                                   expected_error='RevolveProfileConflict')
            unchanged(gate,document,before,case['profile_cas_refusal'])
        transform = made['model_to_sketch_transform']
        if partial:
            require(len(transform) == 16 and all(math.isclose(a,b,rel_tol=0,abs_tol=1e-12)
                    for a,b in zip(transform,partial_frame)), 'created sketch is outside the planned origin plane')
            transform = partial_frame
        case['creation']=gate.write(*arguments(sketch,bounds,stamp,angle=angle),document=document,
                                     **tagged_120(plane_120,'create'))
        gate.background(case['creation'],document)
        expected=verify_creation(case['creation'],bounds,transform,angle)
        if plane_120:
            expected = reference_metrics_120(plane_120)
            verify_sector_metrics(case['creation']['metrics'],expected)
            verify_sector_metrics(case['creation']['expected_metrics'],expected)
        case['measured']=gate.measure(document)['metrics']
        verify_metrics(case['measured'],expected)
        path=gate.directory/(label+'-public.SLDPRT')
        case['save']=gate.write('document','save-as',str(path),document=document,**tagged_120(plane_120,'save'))
        if partial:
            require(case['save'].get('save_attempted') is True and case['save'].get('api_saved') is True
                    and all(type(case['save'].get(key)) is int for key in ('save_errors','save_warnings')),
                    'public save lacks the actual SaveAs3 status and integer error/warning receipts')
        require(case['save']['save_errors']==0 and case['save']['save_warnings'] == 0
                and case['save']['document']['modified'] is False and path.is_file()
                and case['save']['artifact']['size_bytes']==path.stat().st_size>=512,
                'public revolve native output did not save cleanly')
        digest=case['file_sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
        gate.close(document)
        if plane_120:
            opened=case['reopen']=gate.command('document','open',str(path),'--read-only','--mode','resolved',
                                               request_id=request_120(plane_120,'reopen'))
            verify_native_read_only(opened)
        else:
            opened=case['reopen']=gate.command('document','open',str(path),'--read-only')
        fresh=opened['document']['document_id']
        require(fresh!=document and opened['read_only'] is True
                and opened['api_errors']==opened['api_warnings']==0 and opened['document']['modified'] is False,
                'saved public revolve did not reopen cleanly read-only')
        structure=case['reopened_structure']=gate.command('document','inspect','--detail','structure',document=fresh)
        features=structure['structure']['features']
        require(not features['truncated'] and sum(f['type']=='Revolution' for f in features['items'])==1,
                'saved public output does not retain exactly one editable Revolution feature')
        sketches=gate.command('sketch','list',document=fresh)
        candidates=[s for s in sketches['sketches'] if s['absorbed'] and s['owner']['type']=='Revolution']
        require(len(candidates)==1 and candidates[0]['sketch_id']!=sketch,
                'saved revolution does not own exactly one freshly registered absorbed profile')
        observed=case['reopened_profile']=gate.command('sketch','inspect',candidates[0]['sketch_id'],document=fresh)
        require(observed['coordinate_system']=='sketch-local' and observed['profile_segment_count']==4,
                'saved editable profile is not the original four-edge section')
        verify_saved_profile(observed,bounds,transform,
                             directed_axis=case['creation']['definition'].get('axis_points_mm'))
        case['reopened_metrics']=gate.measure(fresh)['metrics']
        verify_metrics(case['reopened_metrics'],expected)
        diagnostic=case['reopened_diagnostics']=gate.command('document','diagnose',document=fresh)
        require(diagnostic['diagnostics']['healthy'] and not diagnostic['diagnostics']['truncated']
                and diagnostic['needs_rebuild']==0,'saved public output is not healthy')
        require(hashlib.sha256(path.read_bytes()).hexdigest()==digest,
                'read-only public verification altered the actual saved file contents')
        gate.close(fresh)
        gate.close(foreground)
        gate.require_empty(after_case='revolve-'+label)
        case['success']=True
        gate.checkpoint('revolve-'+label+'-verified')
    if partial:
        if not plane_120:
            verify_partial_refusals(gate, partial_plane)
        finish_cases(gate, host)
        return
    # A saved unabsorbed profile is necessary to exercise the read-only guard
    # before the absorbed-profile guard, with the exact same public intent.
    document=gate.create()
    made=gate.rectangle(document,width=10,height=20,x=5,y=5)
    path=gate.directory/'read-only-profile.SLDPRT'
    gate.write('document','save-as',str(path),document=document)
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    gate.close(document)
    opened=gate.command('document','open',str(path),'--read-only')
    fresh=opened['document']['document_id']
    sketches=gate.command('sketch','list',document=fresh)['sketches']
    require(len(sketches)==1 and not sketches[0]['absorbed'],'read-only fixture lacks exact unabsorbed profile')
    foreground=gate.create()
    before=gate.command('document','inspect',document=fresh)['document']
    refused=gate.record['read_only_refusal']=gate.write(*arguments(sketches[0]['sketch_id'],[0,-5,10,15],before['update_stamp']),
                                                      document=fresh,expected_error='DocumentReadOnly')
    unchanged(gate,fresh,before,refused)
    require(hashlib.sha256(path.read_bytes()).hexdigest()==digest,'read-only refusal altered saved bytes')
    gate.close(fresh);gate.close(foreground)
    # Crossing section and a nonrectangle both fail before mutation.
    for name,kind,error in (('crossing','rectangle','RevolveProfileConflict'),('circle','circle','UnsupportedDimensionProfile')):
        document=gate.create();foreground=gate.create()
        made=gate.rectangle(document,width=10,height=20,x=0,y=5) if kind=='rectangle' else gate.circle(document,radius=5,x=5,y=5)
        before=gate.command('document','inspect',document=document)['document']
        refused=gate.record[name+'_refusal']=gate.write(*arguments(made['sketch']['sketch_id'],[0,-5,10,15],before['update_stamp']),
                                                       document=document,expected_error=error)
        unchanged(gate,document,before,refused)
        gate.close(document);gate.close(foreground)
    document=gate.create();foreground=gate.create()
    for x in (5,35):
        made=gate.rectangle(document,width=10,height=20,x=x,y=5)
        gate.write('feature','extrude',made['sketch']['sketch_id'],'--depth-mm',10,'--no-merge',document=document)
    require(gate.measure(document)['metrics']['solid_body_count']==2,'public negative fixture is not multibody')
    made=gate.rectangle(document,width=10,height=20,x=5,y=5)
    before=gate.command('document','inspect',document=document)['document']
    refused=gate.record['multibody_refusal']=gate.write(*arguments(made['sketch']['sketch_id'],[0,-5,10,15],before['update_stamp']),
                                                      document=document,expected_error='UnsupportedRevolveBodyScope')
    unchanged(gate,document,before,refused)
    gate.close(document);gate.close(foreground)
    finish_cases(gate, host)


def verify_partial_refusals(gate, plane):
    bounds = list(PARTIAL_REVOLVE_BOUNDS_MM)
    document = gate.create()
    foreground = gate.create()
    made = gate.rectangle(document, plane=plane, width=11, height=20, x=5.5, y=5)
    before = gate.command('document','inspect',document=document)['document']
    refusal = gate.record['profile_cas_refusal'] = gate.write(
        *arguments(made['sketch']['sketch_id'],bounds,before['update_stamp'],angle=90),
        document=document,expected_error='RevolveProfileConflict')
    unchanged(gate,document,before,refusal)
    gate.close(document)
    gate.close(foreground)


def verify_native_read_only(opened):
    mode = opened.get('open_mode') or {}
    require(mode.get('actual_read_only') is True and mode.get('actual')=='resolved'
            and mode.get('view_only') is False and 'observation_error' not in mode,
            'SOLIDWORKS did not confirm the actual resolved read-only state')
    require(opened.get('read_only') is True and opened['document']['modified'] is False
            and all(type(opened.get(k)) is int and opened[k]==0 for k in ('api_errors','api_warnings')),
            'public read-only reopen did not return clean integer error/warning receipts')


def verify_120_refusals(gate, plane):
    bounds = list(PARTIAL_REVOLVE_BOUNDS_MM)
    outcomes = gate.record['refusals']

    def refuse(name, document, sketch, foreground):
        before = gate.command('document','inspect',document=document)['document']
        foreground_before = gate.command('document','inspect',document=foreground)['document']
        require(before['active'] is False and foreground_before['active'] is True,
                f'{name} needs a separate active foreground part')
        result = outcomes[name] = gate.write(
            *arguments(sketch,bounds,before['update_stamp'],angle=STANDARD_PLANE_REVOLVE_ANGLE),
            document=document,expected_error=STANDARD_120_NEGATIVES[name],**tagged_120(plane,name))
        unchanged(gate,document,before,result)
        require(gate.command('document','inspect',document=foreground)['document']==foreground_before,
                f'{name} changed the separate foreground')
        gate.checkpoint(request_120(plane,name)+'-refused')

    target = gate.create()
    foreground = gate.create()
    made = gate.rectangle(target,plane=plane,width=11,height=20,x=5.5,y=5)
    gate.background(made,target)
    refuse('profile-cas',target,made['sketch']['sketch_id'],foreground)
    gate.close(target)
    gate.close(foreground)

    target = gate.create()
    gate.rectangle(target,plane=plane,width=10,height=20,x=5,y=5)
    fixture = gate.directory/f'{plane}120-read-only-profile.SLDPRT'
    saved = gate.record['read_only_fixture_save'] = gate.write(
        'document','save-as',str(fixture),document=target,request_id=request_120(plane,'read-only-fixture-save'))
    require(saved.get('save_attempted') is True and saved.get('api_saved') is True
            and all(type(saved.get(k)) is int and saved[k]==0 for k in ('save_errors','save_warnings')),
            'native read-only control fixture did not save cleanly')
    digest = hashlib.sha256(fixture.read_bytes()).hexdigest()
    gate.close(target)
    opened = gate.record['read_only_fixture_reopen'] = gate.command(
        'document','open',str(fixture),'--read-only','--mode','resolved',request_id=request_120(plane,'read-only-fixture-reopen'))
    verify_native_read_only(opened)
    target = opened['document']['document_id']
    sketches = gate.command('sketch','list',document=target)['sketches']
    require(len(sketches)==1 and not sketches[0]['absorbed'],'control fixture needs the unabsorbed profile')
    foreground = gate.create()
    refuse('read-only',target,sketches[0]['sketch_id'],foreground)
    require(hashlib.sha256(fixture.read_bytes()).hexdigest()==digest,'read-only refusal modified native bytes')
    gate.record['read_only_fixture_sha256'] = digest
    gate.close(target)
    gate.close(foreground)


def finish_cases(gate, host):
    gate.require_empty(after_case='revolve-negative-cases')
    gate.record['host_after']=gate.health()['host']
    require(gate.record['host_after']==host,'public revolve group replaced its owned host')
    gate.record.update(success=True,state='completed')


def verify_partial_trace(path):
    calls = []
    for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
        if '"event": "swcli.native-call"' in line:
            event = json.loads(line)
            if event['operation'] == 'feature.revolve' and event['call'] in (
                    'Sketch.Select2', 'Axis.Select4', 'FeatureRevolve2', 'read-definition'):
                calls.append((event['request_id'], event['call'], event['phase']))
    request_order = list(dict.fromkeys(event[0] for event in calls))
    require(len(request_order) == len(PARTIAL_REVOLVE_ANGLES),
            'the native revolve trace does not identify exactly four creation requests')
    expected = [(request, call, phase) for request in request_order
                for call in ('Sketch.Select2', 'Axis.Select4', 'FeatureRevolve2', 'read-definition')
                for phase in ('begin', 'end')]
    require(calls == expected, 'native revolve trace does not contain one complete sequence per accepted request')
    return request_order


def verify_120_trace(path, plane):
    requests = {}
    for line in path.read_text(encoding='utf-8',errors='replace').splitlines():
        if '"event": "swcli.native-call"' in line:
            event = json.loads(line)
            requests.setdefault(event['request_id'],[]).append(event)

    def require_request(request, operation):
        events = requests.get(request, [])
        lifecycle = [row['phase'] for row in events if row['stage']=='operation']
        require(lifecycle in (['begin','end'],['begin','error']) and all(row['operation']==operation for row in events),
                f'{request} has no complete {operation} trace')
        return events

    activation = 'SldWorks.ActivateDoc3'
    selection = ('Sketch.Select2','Axis.Select4','FeatureRevolve2','read-definition')
    positive = request_120(plane,'create')
    guarded = {positive, *(request_120(plane,name) for name in STANDARD_120_NEGATIVES)}
    revolve_requests = {key for key,events in requests.items() if events[0]['operation']=='feature.revolve'}
    require(revolve_requests==guarded,'expected exactly the planned 120-degree public revolve requests')
    for name in STANDARD_120_NEGATIVES:
        request = request_120(plane,name)
        events = require_request(request,'feature.revolve')
        require(not any(row['call'].split('.')[-1] in ('Select2','Select4','FeatureRevolve2','read-definition')
                        for row in events), f'{request} crossed the native revolve selection or write boundary')
        if name not in ('read-only','profile-cas'):
            # CommandInProgress enter/restore belongs to the common worker
            # wrapper. It does not activate or change the selected document.
            require(not any(row['call'].split('.')[-1] in ('ActivateDoc','ActivateDoc2','ActivateDoc3')
                            for row in events), f'{request} activated a document during read-only refusal')
    events = require_request(positive,'feature.revolve')
    plane_reads = ('ISketch.GetReferenceEntity','IRefPlane.IsSame.forward','IRefPlane.IsSame.reverse')
    relevant = (activation,*plane_reads,*selection)
    observed = [(row['stage'],row['call'],row['phase']) for row in events if row['call'] in relevant]
    expected_calls = [*(('revolve',call) for call in plane_reads),('document-activate',activation),
                      *(('revolve',call) for call in plane_reads),*(('revolve',call) for call in selection),
                      ('document-restore',activation)]
    require(observed==[(stage,call,phase) for stage,call in expected_calls for phase in ('begin','end')],
            'positive 120-degree trace must show both native plane reads, one activation/restore and only one create')
    for request,operation,method in (
            (request_120(plane,'save'),'document.save-as','IModelDocExtension.SaveAs3'),
            (request_120(plane,'reopen'),'document.open','SldWorks.OpenDoc7'),
            (request_120(plane,'read-only-fixture-save'),'document.save-as','IModelDocExtension.SaveAs3'),
            (request_120(plane,'read-only-fixture-reopen'),'document.open','SldWorks.OpenDoc7')):
        events = require_request(request,operation)
        family = ('OpenDoc6','OpenDoc7') if operation=='document.open' else ('SaveAs','SaveAs2','SaveAs3')
        calls = [(row['call'],row['phase']) for row in events if row['call'].split('.')[-1] in family]
        require(calls==[(method,'begin'),(method,'end')],
                f'{request} did not capture exactly one successful {method}')
    return [positive]


def run_public_offset(gate, fixtures, source_commit):
    from gate_support.revolve_offset import CONTROLS, CASE, reference_metrics, require_save
    from gate_support.revolve_offset_fixtures import CASES, PUBLIC_PROFILE, verified_fixtures

    before_proof = json.loads((gate.directory/'source-proof.json').read_bytes())
    seeds = before_proof['offset_fixture_proof']
    gate.record.update(profile=PUBLIC_PROFILE,source_commit=source_commit,public_acceptance=False,
                       planned_case=CASE,refusals={},seed_inputs=seeds['files'])
    gate.checkpoint('offset-public-plan')
    host = gate.record['host'] = gate.health()['host']
    require(host.get('revision')=='33.5.0' and host['owned_by_daemon'] is True
            and host['shared_interactive'] is False and host['visible'] is False,
            'offset public gate requires the exact fresh Windows daemon-owned native host')
    gate.require_empty()
    bounds = list(OFFSET_RECTANGLE_BOUNDS_MM)
    axis = list(OFFSET_RECTANGLE_AXIS_MM)
    frame = STANDARD_REVOLVE_FRAMES['front']
    for name in CASES:
        path = fixtures/f'{name}.SLDPRT'
        seed = seeds['files'][name]
        require(hashlib.sha256(path.read_bytes()).hexdigest()==seed['sha256'],'offset seed changed before public open')
        opened = gate.command('document','open',str(path),'--mode','resolved',request_id=f'offset-open-{name}')
        mode = opened['open_mode']
        require(mode['actual']=='resolved' and mode['actual_read_only'] is False and mode['view_only'] is False
                and 'observation_error' not in mode and opened['document']['modified'] is False,
                'offset seed did not open resolved and writable')
        target = opened['document']['document_id']
        foreground = gate.create()
        sketches = gate.command('sketch','list',document=target)['sketches']
        selected = [item for item in sketches if item['name']==seed['sketch_name'] and not item['absorbed']]
        require(len(selected)==1,'offset seed does not expose exactly its planned unabsorbed sketch')
        sketch = selected[0]['sketch_id']
        state = gate.command('document','inspect',document=target)['document']
        foreground_state = gate.command('document','inspect',document=foreground)['document']
        require(state['active'] is False and foreground_state['active'] is True,
                'offset application requires an independent foreground')
        command = arguments(sketch,bounds,state['update_stamp'],axis=axis,angle=120)
        if name in CONTROLS:
            refused = gate.write(*command,document=target,expected_error=CONTROLS[name],
                                 request_id=f'offset-refuse-{name}')
            gate.record['refusals'][name] = refused
            unchanged(gate,target,state,refused)
        else:
            case = gate.record['offset_case'] = dict(success=False)
            result = case['creation'] = gate.write(*command,document=target,request_id='offset-public-create')
            gate.background(result,target)
            expected = verify_creation(result,bounds,frame,120)
            require(result['construction_axis_verified'] is True,'public result lacks the native construction-axis proof')
            case['measured'] = gate.measure(target)['metrics']
            verify_sector_metrics(case['measured'],expected)
            output = gate.directory/'front-120-offset-public.SLDPRT'
            case['save'] = gate.write('document','save-as',str(output),document=target,request_id='offset-public-save')
            artifact = case['save']['artifact']
            require_save(dict(save=case['save'],file_size_bytes=output.stat().st_size))
            require(artifact['size_bytes']==output.stat().st_size,'offset save size differs from original output')
            case['file_sha256'] = hashlib.sha256(output.read_bytes()).hexdigest()
        require(gate.command('document','inspect',document=foreground)['document']==foreground_state,
                'offset request changed the separate foreground part')
        gate.close(target)
        gate.close(foreground)
        require(hashlib.sha256(path.read_bytes()).hexdigest()==seed['sha256'],'public route changed the original seed')
        gate.checkpoint(f'offset-public-{name}')
    case = gate.record['offset_case']
    output = gate.directory/'front-120-offset-public.SLDPRT'
    opened = case['reopen'] = gate.command('document','open',str(output),'--read-only','--mode','resolved',
                                           request_id='offset-public-reopen')
    verify_native_read_only(opened)
    fresh = opened['document']['document_id']
    structure = case['reopened_structure'] = gate.command('document','inspect','--detail','structure',document=fresh)
    features = structure['structure']['features']
    require(not features['truncated'] and sum(item['type']=='Revolution' for item in features['items'])==1,
            'saved offset model lacks exactly one editable Revolution')
    sketches = gate.command('sketch','list',document=fresh)['sketches']
    absorbed = [item for item in sketches if item['absorbed'] and item['owner']['type']=='Revolution']
    require(len(absorbed)==1 and absorbed[0]['sketch_id']!=case['creation']['sketch_id'],
            'saved offset model lacks its freshly registered absorbed source')
    profile = case['reopened_profile'] = gate.command('sketch','inspect',absorbed[0]['sketch_id'],document=fresh)
    verify_saved_profile(profile,bounds,frame,directed_axis=OFFSET_RECTANGLE_POINTS_MM,construction_axis=True)
    case['reopened_metrics'] = gate.measure(fresh)['metrics']
    verify_sector_metrics(case['reopened_metrics'],reference_metrics())
    diagnosed = case['reopened_diagnostics'] = gate.command('document','diagnose',document=fresh)
    require(diagnosed['diagnostics']['healthy'] and not diagnosed['diagnostics']['truncated']
            and diagnosed['needs_rebuild']==0,'saved offset model is unhealthy')
    gate.close(fresh)
    require(hashlib.sha256(output.read_bytes()).hexdigest()==case['file_sha256'],'read-only reopen changed the saved bytes')
    require(verified_fixtures(fixtures,source_commit,before_proof['wheel_sha256'],before_proof['installation'])==seeds,
            'offset seed provenance changed during public acceptance')
    case['success'] = True
    finish_cases(gate,host)


def verify_offset_public_trace(path):
    from gate_support.revolve_offset import CONTROLS

    events = {}
    for line in path.read_text(encoding='utf-8',errors='replace').splitlines():
        if '"event": "swcli.native-call"' in line:
            row = json.loads(line)
            events.setdefault(row['request_id'],[]).append(row)
    negatives = {f'offset-refuse-{name}' for name in CONTROLS}
    create = 'offset-public-create'
    require({key for key,rows in events.items() if rows[0]['operation']=='feature.revolve'}==negatives|{create},
            'offset group performed an unexpected revolve request')
    activation = 'SldWorks.ActivateDoc3'
    plane = ('ISketch.GetReferenceEntity','IRefPlane.IsSame.forward','IRefPlane.IsSame.reverse')
    axis = ('Axis.IsSame.forward','Axis.IsSame.reverse')
    writes = ('Sketch.Select2','Axis.Select4','FeatureRevolve2','read-definition')
    for request in negatives:
        rows = events[request]
        require([(row['call'],row['phase']) for row in rows if row['call'] in plane] ==
                [(call,phase) for call in plane for phase in ('begin','end')],
                'offset refusal lacks its three exact native plane calls')
        require(not any(row['call'].split('.')[-1] in
                        ('ActivateDoc','ActivateDoc2','ActivateDoc3','Select2','Select4','FeatureRevolve2','read-definition')
                        for row in rows),'offset refusal crossed activation, selection or creation')
    names = (activation,*plane,*axis,*writes)
    expected = [*(('revolve',call) for call in plane),('document-activate',activation),
                *(('revolve',call) for call in (*plane,*axis,*writes)),('document-restore',activation)]
    require([(row['stage'],row['call'],row['phase']) for row in events[create] if row['call'] in names] ==
            [(stage,call,phase) for stage,call in expected for phase in ('begin','end')],
            'offset positive trace lacks the two proofs and exactly one native creation')
    for request,operation,method,family in (
            ('offset-public-save','document.save-as','IModelDocExtension.SaveAs3',('SaveAs','SaveAs2','SaveAs3','Save3')),
            ('offset-public-reopen','document.open','SldWorks.OpenDoc7',('OpenDoc6','OpenDoc7'))):
        rows = events.get(request,[])
        require([(r['call'],r['phase']) for r in rows if r['call'].split('.')[-1] in family] ==
                [(method,'begin'),(method,'end')] and all(r['operation']==operation for r in rows),
                'offset save or reopen trace is not the single requested native API')
    return [create]


def verify_offset_terminal(output, head, fixtures, digest):
    from gate_support.revolve_offset import CONTROLS, CASE, require_save, reference_metrics
    from gate_support.revolve_offset_fixtures import PUBLIC_PROFILE, verified_fixtures

    def read(name):
        return json.loads((output/name).read_text(encoding='utf-8'))
    proof = read('source-proof.json')
    report = read('revolve-public.json')
    runtime = read('runtime-sets.json')
    require(proof==read('source-proof-parent.json') and proof['source_commit']==report['source_commit']==head
            and proof['profile']==report['profile']==PUBLIC_PROFILE and proof['wheel_sha256']==digest
            and proof['offset_fixture_proof']==verified_fixtures(fixtures,head,digest,proof['installation'])
            and report['success'] is True and report['public_acceptance'] is True and not report['cleanup_errors'],
            'offset public candidate did not complete from the expected source and fixtures')
    owned, = runtime['sets']
    require(runtime['success'] is True and runtime['completed'] is True and not runtime['cleanup_errors']
            and owned['host']==report['host']==report['host_after']
            and type(owned['server_exit_code']) is int and owned['server_exit_code']==0
            and all(owned[stage]['verified'] is True and owned[stage]['native_process_ids']==[]
                    for stage in ('before_start','after_stop')),'offset daemon and owned CAD exit evidence is incomplete')
    expected_mutation = dict(attempted=False,creation_returned=False,may_have_changed=False)
    require(report['planned_case']==CASE and report['refusals'].keys()==CONTROLS.keys()
            and all(row['ok'] is False and row['error']['type']==CONTROLS[name] and row['mutation']==expected_mutation
                    for name,row in report['refusals'].items()),'offset public refusals are incomplete')
    case = report['offset_case']
    require(case['success'] is True,'offset public success evidence is incomplete')
    output_model = output/'front-120-offset-public.SLDPRT'
    require_save(dict(save=case['save'],file_size_bytes=output_model.stat().st_size))
    require(hashlib.sha256(output_model.read_bytes()).hexdigest()==case['file_sha256'],'offset saved model hash differs')
    verify_native_read_only(case['reopen'])
    for metrics in (case['creation']['metrics'],case['measured'],case['reopened_metrics']):
        verify_sector_metrics(metrics,reference_metrics())
    require(verify_offset_public_trace(output/'daemon.log')==report['native_creation_requests'],
            'offset supervisor and worker traces differ')


def verify_120_terminal(output, expected_head, plane):
    report = json.loads((output/'revolve-public.json').read_text(encoding='utf-8'))
    run = json.loads((output/'runtime-sets.json').read_text(encoding='utf-8'))
    proof = json.loads((output/'source-proof.json').read_text(encoding='utf-8'))
    parent = json.loads((output/'source-proof-parent.json').read_text(encoding='utf-8'))
    require(proof==parent and proof['profile']==report['profile']==profile_120(plane)
            and proof['source_commit']==report['source_commit']==expected_head and proof['plane']==plane,
            '120-degree worker provenance or profile differs')
    require(report['success'] is True and report['public_acceptance'] is True
            and run['success'] is True and run['completed'] is True
            and not report['cleanup_errors'] and not run['cleanup_errors'],
            '120-degree worker exited zero without complete public acceptance')
    owned, = run['sets']
    require(owned['host']==report['host']==report['host_after']
            and type(owned['server_exit_code']) is int and owned['server_exit_code']==0
            and all(owned[stage]['verified'] is True and owned[stage]['native_process_ids']==[]
                    for stage in ('before_start','after_stop')),
            '120-degree public acceptance lacks intact daemon identity or owned host exit')
    require(report['planned_refusals']==STANDARD_120_NEGATIVES and report['refusals'].keys()==STANDARD_120_NEGATIVES.keys()
            and all(result['ok'] is False and result['error']['type']==STANDARD_120_NEGATIVES[name]
                    and ('mutation' not in result if name in ('foreign-document','lease','stamp')
                         else result.get('mutation')==dict(attempted=False,creation_returned=False,may_have_changed=False))
                    for name,result in report['refusals'].items()),
            '120-degree public acceptance did not preserve every refusal')
    case, = report['revolve_cases']
    require(case['success'] is True and case['plane']==plane and case['angle_deg']==STANDARD_PLANE_REVOLVE_ANGLE,
            '120-degree public acceptance lacks the exact positive case')
    verify_creation(case['creation'],list(PARTIAL_REVOLVE_BOUNDS_MM),
                    STANDARD_REVOLVE_FRAMES[plane],STANDARD_PLANE_REVOLVE_ANGLE)
    expected = reference_metrics_120(plane)
    for measurement in (case['creation']['metrics'],case['measured'],case['reopened_metrics']):
        verify_sector_metrics(measurement,expected)
    for saved in (case['save'],report['read_only_fixture_save']):
        require(saved.get('save_attempted') is True and saved.get('api_saved') is True
                and all(type(saved.get(key)) is int and saved[key]==0 for key in ('save_errors','save_warnings')),
                '120-degree acceptance lacks a clean native SaveAs3 receipt')
    verify_native_read_only(case['reopen'])
    verify_native_read_only(report['read_only_fixture_reopen'])
    for filename, digest in ((f'{plane}-120-public.SLDPRT',case['file_sha256']),
                             (f'{plane}120-read-only-profile.SLDPRT',report['read_only_fixture_sha256'])):
        require(hashlib.sha256((output/filename).read_bytes()).hexdigest()==digest,
                f'120-degree public file differs from the read-only hash: {filename}')
    require(verify_120_trace(output/'daemon.log',plane)==report['native_creation_requests'],
            '120-degree public supervisor and worker trace differ')


def worker(output, *, partial_plane=None, plane_120=None, source_commit=None, offset_fixtures=None):
    runtime=load('_revolve_public_runtime','verify-runtime-sets.py')
    endpoint = '127.0.0.1:18597'
    if partial_plane is not None or plane_120 or offset_fixtures is not None:
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            endpoint = f'127.0.0.1:{listener.getsockname()[1]}'
    args=SimpleNamespace(output_dir=output,host_output_dir=str(output),endpoint=endpoint,suite='core',
                         mode='hidden',request_timeout=600,startup_timeout=120,set_timeout=1800,
                         cli_command=None,daemon_log=output/'daemon.log')
    runner=runtime.Runner(args)
    profile = 'bounded-revolve-public' if partial_plane is None else 'discrete-partial-revolve-public'
    if plane_120:
        profile = profile_120(plane_120)
    if offset_fixtures is not None:
        from gate_support.revolve_offset_fixtures import PUBLIC_PROFILE
        profile = PUBLIC_PROFILE
    item=dict(name=profile)
    runner.record.update(expected_sets=[profile],coverage_scope=profile,sets=[item])
    gate=None
    os.environ['SWCLI_TRACE_NATIVE_CALLS']='1'
    try:
        runner.start(item)
        gate=modeling.ModelingSmoke(directory=output,host_directory=str(output),endpoint=args.endpoint,
                                     request_timeout_seconds=600,depth_request_timeout_seconds=600)
        gate.record_path=output/'revolve-public.json'
        gate.record_path.write_text('{}\n')
        if offset_fixtures is not None:
            run_public_offset(gate,offset_fixtures,source_commit)
            gate.record['native_creation_requests'] = verify_offset_public_trace(args.daemon_log)
        elif plane_120:
            run(gate,plane_120=plane_120,source_commit=source_commit)
            gate.record['native_creation_requests'] = verify_120_trace(args.daemon_log,plane_120)
        elif partial_plane is None:
            run(gate)
        else:
            run(gate,partial_plane=partial_plane,source_commit=source_commit)
            gate.record['native_creation_requests'] = verify_partial_trace(args.daemon_log)
        runner.record.update(success=True,completed=True)
    except BaseException as exc:
        runner.record.update(success=False,error=dict(type=type(exc).__name__,message=str(exc)))
        if gate is not None:
            gate.record.update(success=False,state='failed',error=dict(type=type(exc).__name__,message=str(exc)))
        raise
    finally:
        if gate is not None:
            gate.cleanup()
            if gate.record['cleanup_errors']:
                gate.record.update(success=False,state='failed')
            gate.checkpoint('revolve-public-final')
        primary=sys.exc_info()[1]
        try:
            runner.stop(item)
        except BaseException as exc:
            runner.record.update(success=False,shutdown_error=dict(type=type(exc).__name__,message=str(exc)))
            if primary is None:
                raise
        finally:
            runner.checkpoint()
    require(gate.record['success'] and runner.record['success'] and not gate.record['cleanup_errors']
            and gate.checkpoint_error is None,'public revolve acceptance was incomplete')
    gate.record['public_acceptance']=True
    gate.checkpoint('revolve-public-completed')
    if gate.checkpoint_error is not None:
        raise gate.checkpoint_error


def verified_plane_control(folder, head, wheel_sha256, plane, installation):
    from gate_support.revolve_plane_observation import verify_observation_artifacts

    report_path = folder/'report.json'
    report = json.loads(report_path.read_text(encoding='utf-8'))
    child = json.loads((folder/'source-proof.json').read_text(encoding='utf-8'))
    parent = json.loads((folder/'source-proof-parent.json').read_text(encoding='utf-8'))
    require(child==parent and child['source_commit']==report['source_commit']==head
            and child['wheel_sha256']==wheel_sha256 and child['installation']==installation
            and report['success'] is True
            and child['plane']==report['plane']==plane
            and report['owned_cleanup_completed'] is True and report['public_acceptance'] is False
            and report['host']['revision']=='33.5.0' and report['host']['owned'] is True
            and not report['host']['prior_pids'] and not report['cleanup_errors'] and not report['evidence_errors'],
            'coincident-plane control is not a completed run from the same installation')
    verify_observation_artifacts(folder,report,plane)
    return {'plane': plane, 'report_sha256': hashlib.sha256(report_path.read_bytes()).hexdigest(),
            'trace_sha256': hashlib.sha256((folder/'stderr.log').read_bytes()).hexdigest(),
            'owned_host_exit': True}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir',type=Path,required=True)
    routes = parser.add_mutually_exclusive_group()
    routes.add_argument('--partial-plane',choices=('front','top','right'),
                        help='verify the four evidenced partial angles on one local Windows plane')
    routes.add_argument('--angle-120-plane',dest='plane_120',choices=tuple(STANDARD_REVOLVE_FRAMES),
                        help='verify one 120-degree standard-plane route on local Windows')
    routes.add_argument('--front-120',dest='plane_120',action='store_const',const='front',help=argparse.SUPPRESS)
    routes.add_argument('--front-offset-120', action='store_true', help='verify one public front 120-degree offset route on local Windows')
    parser.add_argument('--offset-fixture-dir',type=Path,help='completed exact-wheel offset scratch inputs')
    parser.add_argument('--expected-head')
    parser.add_argument('--wheel',type=Path)
    parser.add_argument('--wheel-sha256')
    parser.add_argument('--plane-control-dir',type=Path,
                        help='completed same-wheel coincident-plane control evidence for --angle-120-plane')
    parser.add_argument('--worker',action='store_true',help=argparse.SUPPRESS)
    args=parser.parse_args(argv)
    output=args.output_dir.resolve()
    local_args = []
    if (args.plane_120 is not None) != (args.plane_control_dir is not None):
        parser.error('--angle-120-plane and --plane-control-dir must be supplied together')
    if args.front_offset_120 != (args.offset_fixture_dir is not None):
        parser.error('--front-offset-120 and --offset-fixture-dir must be supplied together')
    local = args.partial_plane is not None or args.plane_120 is not None or args.front_offset_120
    if local:
        if (args.wheel is None or re.fullmatch(r'[0-9a-f]{40}',args.expected_head or '') is None
                or re.fullmatch(r'[0-9a-fA-F]{64}',args.wheel_sha256 or '') is None):
            parser.error('a local partial route requires --expected-head, --wheel and --wheel-sha256')
        entry = load('_revolve_local_source','verify-revolve-partial-next.py')
        args.wheel = args.wheel.resolve()
        args.wheel_sha256 = args.wheel_sha256.lower()
        source_options = {'local_ref': STANDARD_120_PUBLIC_REF} if args.plane_120 else {}
        if args.front_offset_120:
            from gate_support.revolve_offset_fixtures import REF
            source_options['local_ref'] = REF
        proof = entry.exact_source(args.expected_head,local_wheel=args.wheel,wheel_sha256=args.wheel_sha256,
                                   **source_options)
        proof.update(installation=entry.require_local_installation(None,None))
        if args.front_offset_120:
            from gate_support.revolve_offset_fixtures import PUBLIC_PROFILE, verified_fixtures
            args.offset_fixture_dir = args.offset_fixture_dir.resolve()
            fixture_proof = verified_fixtures(args.offset_fixture_dir,args.expected_head,args.wheel_sha256,proof['installation'])
            proof.update(profile=PUBLIC_PROFILE,offset_fixture_proof=fixture_proof)
        elif args.plane_120:
            args.plane_control_dir = args.plane_control_dir.resolve()
            proof.update(profile=profile_120(args.plane_120),plane=args.plane_120,coincident_plane_control=verified_plane_control(
                args.plane_control_dir,args.expected_head,args.wheel_sha256,args.plane_120,proof['installation']))
        else:
            proof.update(partial_plane=args.partial_plane)
        if args.worker:
            require(proof == json.loads((output/'source-proof-parent.json').read_text(encoding='utf-8')),
                    'worker provenance differs from supervisor preflight')
            entry.durable(output/'source-proof.json',proof)
            options = {'offset_fixtures': args.offset_fixture_dir} if args.front_offset_120 else {}
            return worker(output,partial_plane=args.partial_plane,plane_120=args.plane_120,source_commit=args.expected_head,**options)
        if args.front_offset_120:
            local_args = ['--front-offset-120','--offset-fixture-dir',str(args.offset_fixture_dir)]
        elif args.plane_120:
            local_args = ['--angle-120-plane',args.plane_120,'--plane-control-dir',str(args.plane_control_dir)]
        else:
            local_args = ['--partial-plane',args.partial_plane]
        local_args.extend(['--expected-head',args.expected_head,'--wheel',str(args.wheel),'--wheel-sha256',args.wheel_sha256])
    elif any((args.expected_head,args.wheel,args.wheel_sha256)):
        parser.error('source and wheel arguments require a local revolve route')
    elif args.worker:
        return worker(output)
    output.mkdir()
    if local:
        entry.durable(output/'source-proof-parent.json',proof)
        with (output/'verify-installed.log').open('wb') as receipt:
            subprocess.run([sys.executable,'-I',str(Path(__file__).with_name('verify-installed.py'))],
                           check=True,stdout=receipt,stderr=subprocess.STDOUT)
    with (output/'driver-stdout.log').open('w') as stdout,(output/'driver-stderr.log').open('w') as stderr:
        child=subprocess.Popen([sys.executable,'-I',str(Path(__file__).resolve()),'--worker','--output-dir',str(output),*local_args],
                               stdout=stdout,stderr=stderr)
        try:
            code = child.wait(timeout=1800)
            if code == 0 and args.front_offset_120:
                verify_offset_terminal(output,args.expected_head,args.offset_fixture_dir,args.wheel_sha256)
            elif code == 0 and args.plane_120:
                verify_120_terminal(output,args.expected_head,args.plane_120)
            return code
        except subprocess.TimeoutExpired:
            child.kill();child.wait()
            timeout = dict(seconds=1800)
            if local:
                # The public runner cannot safely stop an unidentified process
                # after the worker is killed. Preserve observed PIDs for coordination.
                from gate_support.host_processes import solidworks_process_ids
                try:
                    timeout['solidworks_process_ids'] = solidworks_process_ids(timeout=10)
                except Exception as exc:
                    timeout['inventory_error'] = str(exc)
            (output/'group-timeout.json').write_text(json.dumps(timeout))
            return 124


if __name__=='__main__':
    raise SystemExit(main())
