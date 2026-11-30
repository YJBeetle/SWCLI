"""Opt-in units read/CAS calibration, never write-domain authorization.

One fresh host, first failure stops. Default is read-only.
--write-calibration selects the original private finite scalar/system diagnostics.
--drawing-mass-combinations selects a private drawing-only write candidate.
No retries, rollback or host replacement. Parent bounds call/group to 600/1800s.
"""
import argparse
from contextlib import ExitStack
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback
from unittest.mock import patch


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def durable(path, value):
    data = (json.dumps(value, ensure_ascii=True, allow_nan=False, indent=2)+'\n').encode()
    if path.exists() and path.read_bytes() == data:
        return
    with path.open('wb') as stream:
        stream.write(data); stream.flush(); os.fsync(stream.fileno())


def expired(now, started, begins):
    return now-started > 1800 or any(now-value > 600 for value in begins.values())


def require_closed_refusal(result):
    require(result.get('ok') is False
            and result.get('mutation')==dict(attempted=False,may_have_changed=False)
            and result.get('error',{}).get('type') in ('UnitProfileCalibrationRequired','ValueError'),
            'unproved write escaped closed domain or failed unexpectedly')


def record_geometry(measure,case,label,persist):
    result=measure()
    case[label+'_measurement']=result
    persist()
    require(result['ok'],'part measurement failed')
    metrics=result['metrics']
    case[label]=metrics
    persist()
    for key,value in (('volume_mm3',12000),('surface_area_mm2',3800)):
        require(math.isclose(metrics[key],value,rel_tol=1e-7,abs_tol=1e-5),'analytic box mismatch: '+key)
    require(metrics['solid_body_count']==1,'box body count differs')
    for axis,value in zip(('x','y','z'),(0,0,5)):
        require(math.isclose(metrics['centroid_mm'][axis],value,rel_tol=1e-7,abs_tol=1e-5),'analytic box centroid mismatch: '+axis)
    return metrics


# Explicit user approval: units route only; no relative tolerance or V/S allowance.
UNIT_CENTROID_ABSOLUTE_LIMIT_MM=1e-12


def require_unit_geometry_unchanged(before,after,message):
    fields={'solid_body_count','volume_mm3','surface_area_mm2','centroid_mm'}
    require(type(before) is dict and type(after) is dict and set(before)==fields and set(after)==fields,message+': incomplete metrics')
    require(type(before['solid_body_count']) is int and type(after['solid_body_count']) is int
            and before['solid_body_count']==after['solid_body_count'],message+': solid body count differs')
    for field in ('volume_mm3','surface_area_mm2'):
        left,right=before[field],after[field]
        require(type(left) in (int,float) and type(right) in (int,float)
                and math.isfinite(left) and math.isfinite(right) and left==right,
                message+': '+field+' differs')
    require(type(before['centroid_mm']) is dict and type(after['centroid_mm']) is dict
            and set(before['centroid_mm'])==set(after['centroid_mm'])==set('xyz'),message+': incomplete centroid')
    for axis in 'xyz':
        left,right=before['centroid_mm'][axis],after['centroid_mm'][axis]
        require(type(left) in (int,float) and type(right) in (int,float)
                and math.isfinite(left) and math.isfinite(right)
                and abs(right-left)<=UNIT_CENTROID_ABSOLUTE_LIMIT_MM,
                message+': centroid_mm.'+axis+' exceeds approved absolute bound')


def record_exact_geometry(before,after,case,label,persist,message):
    def scalars(metrics):
        return {**{k:metrics[k] for k in ('solid_body_count','volume_mm3','surface_area_mm2')},
                **{'centroid_mm.'+k:v for k,v in metrics['centroid_mm'].items()}}
    left,right=scalars(before),scalars(after)
    case[label]=dict(exact_equal=before==after,centroid_absolute_limit_mm=UNIT_CENTROID_ABSOLUTE_LIMIT_MM,accepted_under_units_centroid_bound=False,differences={
        k:dict(before=left[k],after=right[k],before_hex=float(left[k]).hex(),after_hex=float(right[k]).hex(),delta=right[k]-left[k])
        for k in left if left[k]!=right[k]})
    persist()
    # Raw exact non-equality stays visible; only the approved centroid axes
    # receive an absolute bound. Volume, area and count remain exact.
    require_unit_geometry_unchanged(before,after,message)
    case[label]['accepted_under_units_centroid_bound']=True
    persist()


def traced_calls(trace, persist, *, checkpoint_each_call=True):
    sequence=0
    def call(name,function):
        nonlocal sequence
        sequence+=1;current=sequence
        def event(phase,**extra):
            trace.write(json.dumps(dict(sequence=current,call=name,phase=phase,monotonic=time.monotonic(),**extra))+'\n')
            trace.flush();os.fsync(trace.fileno())
        event('begin')
        if checkpoint_each_call:persist()
        try:result=function()
        except BaseException as error:
            event('error',error_type=type(error).__name__,error=str(error));raise
        event('end');return result
    return call


def supervise(args):
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=False)
    command = [sys.executable, '-I', str(Path(__file__).resolve()), '--worker', '--output-dir', str(output), '--swconst', str(args.swconst.resolve()), '--drawing-template', str(args.drawing_template.resolve())]
    if args.write_calibration:command.append('--write-calibration')
    if args.drawing_mass_combinations:
        command.append('--drawing-mass-combinations')
    with (output/'worker.stdout').open('wb') as stdout, (output/'worker.stderr').open('wb') as stderr:
        child = subprocess.Popen(command, stdout=stdout, stderr=stderr)
        started=time.monotonic(); position=0; begins={}
        while child.poll() is None:
            trace=output/'trace.jsonl'
            if trace.exists():
                with trace.open(encoding='utf-8') as stream:
                    stream.seek(position)
                    while True:
                        line=stream.readline()
                        if not line or not line.endswith('\n'):break
                        event=json.loads(line);position=stream.tell()
                        if event['phase']=='begin':begins[event['sequence']]=event['monotonic']
                        else:begins.pop(event['sequence'],None)
            if expired(time.monotonic(),started,begins):
                durable(output/'watchdog.json',dict(success=False,reason='600s call or 1800s group budget exceeded',open_calls=begins))
                child.kill();child.wait();return 1
            time.sleep(1)
    return child.returncode


def worker(args):
    import pythoncom
    import win32com.client as client
    import win32api
    import win32con
    import win32event
    from swcli.host_processes import solidworks_process_ids
    from swcli.hosts.windows import _com_value
    from swcli.hosts.windows_parts import create_part_windows_with_handle
    from swcli.hosts.windows_assemblies import create_assembly_windows_with_handle
    from swcli.hosts.windows_drawings import create_drawing_windows_with_handle
    from swcli.hosts.windows_sketches import create_rectangle_sketch_windows_with_handle
    from swcli.hosts.windows_features import extrude_sketch_windows_with_handle
    from swcli.hosts.windows_measurements import measure_part_windows
    from swcli.hosts.windows_documents import open_windows_document_with_handle
    from swcli.hosts.windows_native_files import save_as_native_windows
    from swcli.hosts import windows_document_unit_profile as adapter
    from swcli.document_unit_profile import FIELDS, LINKAGE, CALIBRATED_UNIT_WRITES
    from swcli.daemon.documents import DocumentRegistry
    from swcli.daemon.operations import execute_operation
    from swcli.result_schemas import validate_operation_result
    output=args.output_dir
    started=time.monotonic()
    write_spec=importlib.util.spec_from_file_location('_unit_write_calibration',Path(__file__).parent/'gate_support/unit_profile_writes.py')
    write_module=importlib.util.module_from_spec(write_spec);write_spec.loader.exec_module(write_module)
    drawing_mass = args.drawing_mass_combinations
    writing = args.write_calibration or drawing_mass
    profile = 'units-write-calibration-v1' if writing else 'units-read-cas-v1'
    if drawing_mass:
        profile = 'units-drawing-mass-combinations-v1'
    report=dict(success=False,profile=profile,full_acceptance_eligible=False,write_acceptance_eligible=False,cases=[],cleanup_errors=[],source_commit=os.environ.get('GITHUB_SHA'),budgets=dict(native_seconds=600,group_seconds=1800))
    trace=(output/'trace.jsonl').open('a',encoding='utf-8')
    def persist():durable(output/'report.json',report)
    # Write diagnostics explicitly checkpoint every new observation and BEFORE
    # mutations. Re-encoding the growing report on tens of thousands of nested
    # getter boundaries consumed the group budget. The per-call fsync journal
    # remains identical; default read calibration keeps its original checkpoints.
    call=traced_calls(trace,persist,checkpoint_each_call=not writing)
    def geometry(document,case,label):
        return record_geometry(lambda:call('measure-part-mm',lambda:measure_part_windows(document=document)),case,label,persist)
    app=handle=None;owned=False
    pythoncom.CoInitialize()
    try:
        report['public_write_domain_count']=len(CALIBRATED_UNIT_WRITES)
        persist()
        report['operating_source_sha256']={name:hashlib.sha256(Path(path).read_bytes()).hexdigest() for name,path in (('calibration',__file__),('write_harness',write_module.__file__),('native_adapter',adapter.__file__),('catalog',sys.modules['swcli.document_unit_profile'].__file__))}
        if drawing_mass:
            from swcli import document_unit_write_domains
            report['operating_source_sha256']['admission'] = hashlib.sha256(
                Path(document_unit_write_domains.__file__).read_bytes()).hexdigest()
            report['drawing_template_sha256'] = hashlib.sha256(args.drawing_template.read_bytes()).hexdigest()
            persist()
            require(report['drawing_template_sha256'] == write_module.DRAWING_MASS_TEMPLATE_SHA256,
                    'use the exact previously audited English drawing template')
        report['swconst_sha256']=hashlib.sha256(args.swconst.read_bytes()).hexdigest();persist()
        library=call('LoadTypeLib',lambda:pythoncom.LoadTypeLib(str(args.swconst)))
        enums={}
        for index in range(call('ITypeLib.GetTypeInfoCount',library.GetTypeInfoCount)):
            info=call('ITypeLib.GetTypeInfo',lambda:library.GetTypeInfo(index))
            attr=call('ITypeInfo.GetTypeAttr',info.GetTypeAttr)
            if attr.typekind!=pythoncom.TKIND_ENUM:continue
            name=call('ITypeInfo.GetDocumentation.enum',lambda:info.GetDocumentation(-1))[0]
            if name not in ('swUserPreferenceIntegerValue_e','swUserPreferenceToggle_e','swUnitSystem_e','swLengthUnit_e','swAngleUnit_e','swUnitsMassPropMass_e','swUnitsMassPropVolume_e'):continue
            members={}
            for i in range(attr.cVars):
                description=call('ITypeInfo.GetVarDesc',lambda:info.GetVarDesc(i))
                symbol=call('ITypeInfo.GetDocumentation.member',lambda:info.GetDocumentation(description[0]))[0]
                members[symbol]=description.value
            enums[name]=members
        report['official_enums']=enums;persist()
        for spec in FIELDS.values():require(enums['swUserPreferenceIntegerValue_e'][spec['symbol']]==spec['id'],'primary preference id differs')
        for name,(family,value) in LINKAGE.items():
            require(enums['swUserPreferenceToggle_e' if family=='Toggle' else 'swUserPreferenceIntegerValue_e'][name]==value,'linkage id differs: '+name)
        if writing:write_module.validate_native_targets(enums)
        previous=call('inventory-processes-before',solidworks_process_ids);report['pids_before']=previous;persist()
        app=call('DispatchEx',lambda:client.DispatchEx('SldWorks.Application'))
        pid=call('GetProcessID',lambda:_com_value(app,'GetProcessID'))
        report['host_pid']=pid;persist()
        require(type(pid)is int and pid>0 and pid not in previous,'DispatchEx did not create a fresh host')
        require(call('GetDocumentCount.initial',lambda:_com_value(app,'GetDocumentCount'))==0,'fresh host is not empty')
        owned=True
        handle=call('OpenProcess.owned',lambda:win32api.OpenProcess(win32con.SYNCHRONIZE,False,pid))
        report['revision']=call('RevisionNumber',lambda:_com_value(app,'RevisionNumber'))
        # Every adapter native boundary is durable. Other helpers have their
        # operation boundary recorded as well; no argument/result credentials.
        with ExitStack() as stack:
            original_same=adapter._same
            stack.enter_context(patch.object(adapter,'_same',side_effect=lambda app,left,right:call('SldWorks.IsSame',lambda:original_same(app,left,right))))
            for name,module in list(sys.modules.items()):
                if not name.startswith('swcli.') or module is None:continue
                if hasattr(module,'native_call'):
                    stack.enter_context(patch.object(module,'native_call',side_effect=lambda stage,name,fn:call(stage+'.'+name,fn)))
                if hasattr(module,'_com_value'):
                    stack.enter_context(patch.object(module,'_com_value',side_effect=lambda obj,name:call(name,lambda:_com_value(obj,name))))
            fixtures = ((3, 'SLDDRW', create_drawing_windows_with_handle),)
            if not drawing_mass:
                fixtures = ((1, 'SLDPRT', create_part_windows_with_handle),
                            (2, 'SLDASM', create_assembly_windows_with_handle), *fixtures)
            for kind,suffix,creator in fixtures:
                case=dict(document_type=kind,success=False);report['cases'].append(case);persist()
                template=None
                if kind==3:
                    template=args.drawing_template
                    made,document=call('create-drawing',lambda:creator(app=app,template=str(template),projection='first-angle'))
                else:made,document=call('create-model',lambda:creator(app=app))
                case['creation']=made;persist();require(made['ok'] and document is not None,'fixture creation failed')
                template=Path(made['template']['path']);case['template_sha256']=hashlib.sha256(template.read_bytes()).hexdigest();persist()
                if drawing_mass:
                    require(case['template_sha256'] == write_module.DRAWING_MASS_TEMPLATE_SHA256,
                            'native creation used a different drawing template')
                if kind==1:
                    sketch_result,sketch=call('box-profile-mm',lambda:create_rectangle_sketch_windows_with_handle(app=app,document=document,plane='front',width_mm=40,height_mm=30))
                    case['sketch']=sketch_result;require(sketch_result['ok'] and sketch is not None and not sketch_result.get('warnings'),'box sketch failed')
                    boss,feature=call('box-extrusion-mm',lambda:extrude_sketch_windows_with_handle(app=app,document=document,sketch_feature=sketch,depth_mm=10))
                    case['boss']=boss;require(boss['ok'] and feature is not None and not boss.get('warnings'),'box extrusion failed')
                    case['geometry_before']=geometry(document,case,'geometry_before')
                # Save before observing so no read may hide preexisting dirtiness.
                path=output/('units.'+suffix)
                case['save']=call('save-own-fixture',lambda:save_as_native_windows(str(path),document=document));persist()
                require(case['save']['ok'] and case['save']['save_errors']==0 and case['save']['save_warnings'] == 0 and not _com_value(document,'GetSaveFlag'),'fixture save failed')
                digest=hashlib.sha256(path.read_bytes()).hexdigest();case['file_sha256']=digest;persist()
                front_result,front=call('create-foreground',lambda:create_part_windows_with_handle(app=app))
                require(front_result['ok'] and front is not None,'foreground creation failed')
                if writing:
                    diagnostic=write_module.Calibration(app=app,document=document,front=front,case=case,
                        output=output,suffix=suffix,call=call,persist=persist,geometry=geometry,compare=record_exact_geometry)
                    if drawing_mass:
                        diagnostic.run_drawing_mass(report['revision'])
                    else:
                        diagnostic.run()
                    require(hashlib.sha256(path.read_bytes()).hexdigest()==digest,'original fixture was modified')
                    case['success']=True;persist()
                    continue
                registry=DocumentRegistry(app);entry=registry.register(document);registry.register(front)
                lease=registry.acquire_lease(entry,session_id='unit-calibration',ttl_seconds=600)
                def operation(name,values=None,write=False):
                    result=execute_operation(app,name,values or {},documents=registry,session_id='unit-calibration',document_id=entry.document_id,expected_update_stamp=_com_value(document,'GetUpdateStamp'),lease_id=lease['lease_id'] if write else None)
                    validate_operation_result(name,result);return result
                read=case['read']=call('read-background-profile',lambda:operation('document.unit-profile'));persist()
                require(read['ok'] and not read['document']['active'] and not read['document']['modified'],'profile read failed or changed background state')
                before=read['unit_profile'];source=before['values']['linear.precision']['native_value'];value=0 if source!=0 else 8
                if 0<=source<=8:
                    noop=case['noop']=call('public-same-value',lambda:operation('document.unit-profile-set',dict(field='linear.precision',value=source,expected_snapshot=before),True));persist()
                    require(noop['ok'] and not noop['changed'] and noop['mutation']==dict(attempted=False,may_have_changed=False) and noop['document']==read['document'],'same-value write changed state')
                refused=case['refused']=call('public-unproved-write',lambda:operation('document.unit-profile-set',dict(field='linear.precision',value=value,expected_snapshot=before),True));persist()
                require_closed_refusal(refused)
                again=case['after_refusal']=call('read-after-refusal',lambda:operation('document.unit-profile'));persist()
                require(again['ok'] and again['unit_profile']==before and again['document']==read['document'],'refusal changed profile or state')
                if kind==1:
                    after_geometry=geometry(document,case,'geometry_after_refusal')
                    record_exact_geometry(case['geometry_before'],after_geometry,case,'comparison_after_refusal',persist,'unit observation changed geometry')
                for target in (front,document):
                    title=_com_value(target,'GetTitle');require(sum(_com_value(d,'GetTitle')==title for d in (_com_value(app,'GetDocuments') or ()))==1,'close title is not unique')
                    call('close-owned-unique-document',lambda:app.CloseDoc(title))
                require(_com_value(app,'GetDocumentCount')==0,'fixture catalog not empty')
                opened,reopened=call('reopen-readonly',lambda:open_windows_document_with_handle(str(path),app=app,read_only=True));case['reopen']=opened;persist()
                require(opened['ok'] and opened['api_errors']==opened['api_warnings']==0 and _com_value(reopened,'IsOpenedReadOnly') is True,'readonly reopen failed')
                result=case['reopened_profile']=call('read-reopened-profile',lambda:adapter.read_document_unit_profile_windows(app=app,document=reopened));persist()
                require(result['ok'] and result['unit_profile']==before,'saved profile did not persist exactly')
                ro_refusal=case['readonly_refusal']=call('readonly-write-refusal',lambda:adapter.set_document_unit_profile_windows(app=app,document=reopened,field='linear.precision',value=value,expected_snapshot=before));persist()
                require(not ro_refusal['ok'] and ro_refusal['mutation']==dict(attempted=False,may_have_changed=False),'readonly write was not refused')
                if kind==1:
                    reopened_geometry=geometry(reopened,case,'geometry_reopened')
                    record_exact_geometry(case['geometry_before'],reopened_geometry,case,'comparison_reopened',persist,'reopened geometry changed')
                require(not _com_value(reopened,'GetSaveFlag') and hashlib.sha256(path.read_bytes()).hexdigest()==digest,'readonly observation modified file/state')
                call('close-reopened-owned-document',lambda:app.CloseDoc(_com_value(reopened,'GetTitle')))
                require(_com_value(app,'GetDocumentCount')==0,'reopened fixture remains')
                case['success']=True;persist()
        report['success']=True
    except BaseException as error:
        report['failure']=dict(type=type(error).__name__,message=str(error),traceback=traceback.format_exc());persist()
    finally:
        if owned:
            try:
                call('ExitApp.owned-once',lambda:_com_value(app,'ExitApp'))
                require(call('wait-owned-process',lambda:win32event.WaitForSingleObject(handle,10000))==win32event.WAIT_OBJECT_0,'owned host exit timeout')
                report['owned_native_exit_confirmed']=True
                report['pids_after']=call('inventory-processes-after',solidworks_process_ids)
                require(sorted(report['pids_after'])==sorted(report['pids_before']),'owned calibration changed prior PID inventory')
            except BaseException as error:report['cleanup_errors'].append(str(error))
        if handle is not None:
            try:call('close-owned-process-handle',handle.Close)
            except BaseException as error:report['cleanup_errors'].append(str(error))
        pythoncom.CoUninitialize()
        report['duration_seconds']=time.monotonic()-started
        if report['duration_seconds']>1800:report['cleanup_errors'].append('group exceeded 1800s including shutdown')
        report['success']=report['success'] and not report['cleanup_errors'];persist();trace.close()
    return 0 if report['success'] else 1


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir',type=Path,required=True)
    parser.add_argument('--swconst',type=Path,required=True)
    parser.add_argument('--drawing-template',type=Path,required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--write-calibration', action='store_true',
                      help='Private finite scalar/system diagnostics; never enables public writes')
    mode.add_argument('--drawing-mass-combinations', action='store_true',
                      help='Private drawing-only Custom mass length/mass unit cycle')
    parser.add_argument('--worker',action='store_true',help=argparse.SUPPRESS)
    args=parser.parse_args()
    require(args.swconst.is_file() and args.drawing_template.is_file(),'explicit native inputs are required')
    return worker(args) if args.worker else supervise(args)

if __name__=='__main__':raise SystemExit(main())
