"""X24 connection-only Windows trial; Codex owns CAD startup/exit and evidence review.

Writer: one fresh generated pair and one pose write through CLI, SDK or MCP stdio.
Reader: a separately owned process reads the saved pair, without write authority.
Never start/attach/stop CAD, dispatch workflows, retry a write or clean up files.
A successful report is NOT native acceptance: retained process/trace/reference
proofs still require the orchestrator's independent review.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import sysconfig
import uuid
from zipfile import ZipFile

CI = Path(__file__).resolve().parent
sys.path.insert(0, str(CI))
from gate_support.assembly_target_public_plan import require

PROFILE = 'eccentric-x-v1'
FINAL = [1,0,0,0,0,1,0,-1,0,.001,.017,.023,1,0,0,0]
ANCHOR = [1,0,0,0,1,0,0,0,1,0,0,-.005,1,0,0,0]


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def record(path, value):
    with Path(path).open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, allow_nan=False, indent=2)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())


def runtime(args):
    require(sys.platform == 'win32' and sys.flags.isolated and sys.version_info[:2] == (3,14)
            and sysconfig.get_platform() == 'win-amd64', 'requires Windows x64 Python 3.14 -I')
    require(re.fullmatch(r'127\.0\.0\.1:[0-9]{1,5}', args.endpoint) and args.cad_pid > 0,
            'explicit local supervised endpoint and expected CAD PID required')
    root = CI.parents[1]
    def git(*flags):
        return subprocess.check_output(['git', '-C', str(root), *flags], text=True).strip()
    require(re.fullmatch('[0-9a-f]{40}', args.head) and git('rev-parse','HEAD') == args.head,
            'candidate SHA differs')
    require(not git('status','--porcelain','--untracked-files=all','--','src/swcli','scripts/ci'),
            'dirty trial or product source')
    require(re.fullmatch('[0-9a-f]{64}', args.wheel_sha256) and digest(args.wheel) == args.wheel_sha256,
            'wheel SHA differs')
    import swcli
    installed = Path(sysconfig.get_path('purelib')).resolve()
    require(Path(swcli.__file__).resolve() == installed/'swcli/__init__.py', 'installed wheel required')
    files = git('ls-files','src/swcli').splitlines()
    with ZipFile(args.wheel) as archive:
        names = sorted(n for n in archive.namelist() if n.startswith('swcli/'))
        require(names and names == sorted(n[4:] for n in files), 'wheel inventory differs')
        for name in names:
            require(archive.read(name) == (root/'src'/name).read_bytes() == (installed/name).read_bytes(),
                    'wheel/source/install differs: '+name)
    require({p.relative_to(installed).as_posix() for p in (installed/'swcli').rglob('*')
             if p.is_file() and '__pycache__' not in p.parts} == set(names), 'extra installed product files')
    return dict(head=args.head, wheel_sha256=args.wheel_sha256, python=sys.version,
                python_arch=sysconfig.get_platform(), adapter_sha256=digest(__file__))


def check_host(value, pid):
    host = value['host']
    require(value['host_connected'] is True and host['owned_by_daemon'] is True
            and host['shared_interactive'] is host['visible'] is False and host['platform'] == 'windows'
            and host['revision'] == '33.5.0' and type(host['process_id']) is int
            and host['process_id'] == pid, 'not the designated hidden isolated CAD')
    return host


def check_matrix(actual, expected):
    from swcli.assembly_pose_profiles import rigid
    rigid(actual)
    require(all(abs(a-b) <= 1e-10 for a,b in zip(actual,expected)), 'wrong observed pose')


def check_census(census):
    asm = census['assembly']
    require(asm['readonly'] is True and asm['modified'] is False and census['face_count'] == 6,
            'not clean readonly generated cylinders')
    anchor, moving = census['components']
    require(anchor['name'] == 'cylinder-1' and moving['name'] == 'cylinder-2'
            and anchor['fixed'] is True and moving['fixed'] is False
            and anchor['source_state'] == moving['source_state']
            and anchor['source_state']['readonly'] is True, 'instance/source state differs')
    check_matrix(anchor['transform'], ANCHOR)
    check_matrix(moving['transform'], FINAL)


class Trial:
    def __init__(self, args):
        from swcli.sdk import Client
        from gate_support.unit_public_transports import MCPStdio
        self.args = args
        self.session = 'x24-' + uuid.uuid4().hex
        self.client = Client(endpoint=args.endpoint, session_id=self.session, timeout_seconds=600)
        self.mcp = MCPStdio(args.endpoint, self.session, args.output)
        self.report = dict(phase=args.phase, transport=args.transport, profile=PROFILE,
                           success=False, native_acceptance_pass=False, first_error=None,
                           cleanup_errors=[], requests=[], cad_exit=None, daemon_exit=None,
                           process_exit_verified=False, prior_reference_resolution_verified=False)

    def call(self, label, operation, parameters=None, *, route='sdk', expected=True, expected_code=None, **context):
        from swcli.cli import _typed_payload
        from swcli.assembly_pose import validate_reply
        request = dict(api_version='swcli/v1', request_id=uuid.uuid4().hex, operation=operation,
                       parameters=parameters or {}, session_id=self.session, **context)
        directory = self.args.output/label
        directory.mkdir()
        record(directory/'request.json', request)
        self.report['requests'].append(dict(label=label, route=route, request_id=request['request_id']))
        if route == 'cli':
            p = request['parameters']
            argv = [sys.executable,'-IB','-m','swcli','--endpoint',self.args.endpoint,'--session',self.session,
                    '--request-id',request['request_id'],'assembly','pose',operation.split('.')[-1],
                    '--target',p['target'],'--profile',p['profile'],'--document',context['document_id'],
                    '--if-update-stamp',str(context['expected_update_stamp']),'--lease',context['lease_id'],'--json']
            if 'snapshot_id' in p:
                argv += ['--snapshot-id',p['snapshot_id']]
            record(directory/'argv.json', argv)
            # No retry on timeout or unknown result; retain bytes before parsing.
            with (directory/'stdout.bin').open('xb') as out, (directory/'stderr.bin').open('xb') as err:
                process = subprocess.run(argv,stdout=out,stderr=err,timeout=610)
            record(directory/'exit.json',process.returncode)
            value = json.loads((directory/'stdout.bin').read_bytes())
            require(process.returncode == (0 if expected else 1), 'unexpected CLI exit')
            require(value.get('request_id') == request['request_id'] and not value.get('outcome_unknown'),
                    'unbound or unknown CLI outcome')
        else:
            ctx = dict(context, request_id=request['request_id'])
            if route == 'mcp':
                raw, presentation = self.mcp.call('execute',dict(operation=operation,parameters=parameters,**ctx))
                record(directory/'presentation.json',presentation)
            elif operation.startswith('assembly.pose.'):
                raw = dict(getattr(self.client.assembly.pose, operation.split('.')[-1])(**parameters,**ctx).raw)
            else:
                raw = dict(self.client.execute(operation,parameters or {},**ctx).raw)
            record(directory/'response.json',raw)
            if operation.startswith('assembly.pose.'):
                validate_reply(operation,raw,request)
            require(raw.get('request_id') == request['request_id'] and raw['success'] is expected,
                    'unexpected transport outcome')
            value = _typed_payload(operation,raw)
        record(directory/'result.json',value)
        if operation == 'daemon.health':
            # This is a protocol response, not a typed modeling operation.
            require(route == 'sdk' and expected is True and value.get('worker_alive') is True
                    and value.get('recovery_required') is False and value.get('recovery_error') is None
                    and isinstance(value.get('protocol_versions'), list)
                    and 'swcli/v1' in value['protocol_versions'], 'unexpected daemon health')
            check_host(value, self.args.cad_pid)
            return value
        require(value.get('ok') is expected and value.get('action') == operation, 'unexpected typed result')
        if not expected:
            require(expected_code is not None and value['error']['type'] == expected_code,
                    'wrong refusal reason')
            require(not any(value.get('mutation',{}).values()) and not value.get('cleanup_errors'),
                    'negative control may have mutated')
            require('transform' not in value and 'snapshot_id' not in value, 'refusal returned verified pose')
        return value

    def empty(self, label):
        result = self.call(label,'document.list')
        require(result['documents'] == [] and result['count'] == 0, 'expected empty owned document catalog')

    def close_pair(self, doc, source):
        self.call('close-assembly','document.close',dict(discard=False),document_id=doc['document_id'])
        listing = self.call('after-assembly-close','document.list')['documents']
        if listing:
            require(len(listing) == 1 and listing[0]['document_id'] == source['document_id'], 'unrelated document')
            self.call('close-source','document.close',dict(discard=False),document_id=source['document_id'])
        self.empty('closed-catalog')

    def open(self, label, path, readonly, kind):
        result = self.call(label,'document.open',dict(path=str(path),read_only=readonly,mode='resolved',configuration=''))
        mode, doc = result['open_mode'], result['document']
        require(result['api_errors'] == 0 and result['read_only'] is readonly
                and mode['actual'] == 'resolved' and mode['actual_read_only'] is readonly
                and mode['view_only'] is doc['modified'] is False and doc['active'] is True
                and doc['type'] == kind and Path(doc['path']).resolve() == path.resolve(), 'unexpected open result')
        if kind == 2:
            require(mode['resolved_count'] == 2 and mode['lightweight_count'] == mode['suppressed_count'] == 0,
                    'unresolved assembly')
        return doc

    def save(self, label, doc, path, **context):
        require(not os.path.lexists(path), 'will not overwrite a model')
        value = self.call(label,'document.save-as',dict(output=str(path)),document_id=doc['document_id'],**context)
        require(value['api_saved'] is True and value['save_errors'] == value['save_warnings'] == 0
                and value['document']['modified'] is False and path.is_file(), 'native save failed')
        return value['document']

    def writer(self):
        part, baseline, moved = [self.args.output/n for n in ('cylinder.SLDPRT','before.SLDASM','moved.SLDASM')]
        doc = self.call('part','document.create',dict(type='part'))['document']
        sketch = self.call('circle','sketch.circle',dict(plane='front',radius_mm=4,center_x_mm=0,center_y_mm=0),
                           document_id=doc['document_id'])['sketch']['sketch_id']
        self.call('extrude','feature.extrude',dict(sketch_id=sketch,depth_mm=10,reverse=False,merge=True),document_id=doc['document_id'])
        self.save('part-save',doc,part)
        self.call('part-close','document.close',dict(discard=False),document_id=doc['document_id'])
        source = self.open('source',part,True,1)
        doc = self.call('assembly','document.create',dict(type='assembly'))['document']
        for i,z in enumerate((0,30)):
            component = self.call('insert-'+str(i),'assembly.add-component',dict(path=str(part),configuration='',x_mm=0,y_mm=0,z_mm=z),
                                  document_id=doc['document_id'])['component']
            require(component['name'] == 'cylinder-'+str(i+1), 'unexpected generated instance name')
        doc = self.save('baseline-save',doc,baseline)
        hashes = [digest(part),digest(baseline)]
        lease = self.call('lease','document.lease.acquire',dict(ttl_seconds=600),document_id=doc['document_id'])['lease']['lease_id']
        ctx = dict(document_id=doc['document_id'],expected_update_stamp=doc['update_stamp'],lease_id=lease)
        p = dict(target='cylinder-2',profile=PROFILE)
        self.call('fixed-refusal','assembly.pose.preview',dict(p,target='cylinder-1'),expected=False,
                  expected_code='AssemblyTargetsUnavailable',**ctx)
        preview = self.call('preview','assembly.pose.preview',p,route=self.args.transport,**ctx)
        check_matrix(preview['transform'],FINAL)
        move = dict(p,snapshot_id=preview['snapshot_id'])
        self.call('cross-profile-refusal','assembly.pose.move',dict(move,profile='axial-z-v1'),expected=False,
                  expected_code='AssemblyTargetStale',**ctx)
        self.call('stale-refusal','assembly.pose.move',move,expected=False,expected_code='DocumentUpdateConflict',
                  **dict(ctx,expected_update_stamp=ctx['expected_update_stamp']+1))
        changed = self.call('move','assembly.pose.move',move,route=self.args.transport,**ctx)
        check_matrix(changed['transform'],FINAL)
        require(all(changed['mutation'].values()) and changed['update_stamp'] > ctx['expected_update_stamp'], 'write not verified')
        ctx['expected_update_stamp'] = changed['update_stamp']
        self.call('replay-refusal','assembly.pose.move',move,expected=False,expected_code='AssemblyTargetStale',**ctx)
        self.save('moved-save',doc,moved,expected_update_stamp=ctx['expected_update_stamp'],lease_id=lease)
        require(hashes == [digest(part),digest(baseline)], 'source or baseline changed')
        self.call('release','document.lease.release',lease_id=lease)
        self.close_pair(doc,source)
        return dict(source=str(part),baseline=str(baseline),saved=str(moved),
                    source_sha256=hashes[0],baseline_sha256=hashes[1],saved_sha256=digest(moved))

    def reader(self):
        previous = json.loads(self.args.writer_report.read_bytes())
        require(previous['success'] is True and previous['phase'] == 'writer' and previous['profile'] == PROFILE
                and previous['runtime']['head'] == self.args.head
                and previous['runtime']['wheel_sha256'] == self.args.wheel_sha256
                and previous['host']['process_id'] != self.args.cad_pid, 'reader must use separate writer evidence and CAD')
        files = previous['files']
        directory = self.args.writer_report.resolve().parent
        for key, filename in (('source','cylinder.SLDPRT'), ('baseline','before.SLDASM'), ('saved','moved.SLDASM')):
            path = Path(files[key])
            require(path.is_absolute() and path.resolve() == directory/filename and not path.is_symlink(),
                    'reader only accepts the writer report directory artifacts')
            require(digest(path) == files[key+'_sha256'], 'writer artifact changed')
        source = self.open('source',Path(files['source']),True,1)
        doc = self.open('assembly',Path(files['saved']),True,2)
        ctx = dict(document_id=doc['document_id'],expected_update_stamp=doc['update_stamp'])
        census = self.call('targets','assembly.targets.list',dict(components=['cylinder-1','cylinder-2']),**ctx)['census']
        check_census(census)
        require(self.call('mates','assembly.mates.list',**ctx)['mates'] == [], 'unexpected mates')
        self.close_pair(doc,source)
        for key in ('source','baseline','saved'):
            require(digest(files[key]) == files[key+'_sha256'], 'readonly reader changed an artifact')
        return files

    def run(self, environment):
        self.report['runtime'] = environment
        try:
            self.report['host'] = check_host(self.call('health','daemon.health'),self.args.cad_pid)
            self.empty('empty-catalog')
            self.report['files'] = self.writer() if self.args.phase == 'writer' else self.reader()
            self.report['success'] = True
        except Exception as error:
            self.report['first_error'] = dict(type=type(error).__name__,message=str(error))
        finally:
            try:
                self.mcp.close()
            except Exception as error:
                self.report['cleanup_errors'].append(str(error))
            self.report['mcp'] = self.mcp.info
            self.report['success'] = self.report['success'] and not self.report['cleanup_errors']
            record(self.args.output/'report.json',self.report)
        return 0 if self.report['success'] else 1


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--phase',choices=('writer','reader'),required=True)
    p.add_argument('--transport',choices=('cli','sdk','mcp'),default='sdk')
    p.add_argument('--endpoint',required=True)
    p.add_argument('--cad-pid',type=int,required=True)
    p.add_argument('--head',required=True)
    p.add_argument('--wheel',type=Path,required=True)
    p.add_argument('--wheel-sha256',required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--writer-report',type=Path)
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    require((args.phase == 'reader') == (args.writer_report is not None), 'reader requires writer report only')
    environment = runtime(args)  # before connecting or creating output
    require(args.output.is_absolute() and args.output.resolve() == args.output
            and args.output.parent.is_dir() and not os.path.lexists(args.output), 'fresh absolute output required')
    args.output.mkdir()
    return Trial(args).run(environment)


if __name__ == '__main__':
    raise SystemExit(main())
