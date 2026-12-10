"""Portable negative tests for the fixed private evidence auditor; no CAD."""
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('custom_uppercase_audit',ROOT/'scripts/ci/audit-custom-standard-uppercase-record.py')
audit=importlib.util.module_from_spec(spec);spec.loader.exec_module(audit)


def pair(name):
    return [{'call':name,'phase':'begin'},{'call':name,'phase':'end'}]


def fixture():
    files={'original':b'input','staged':b'input','export':b'export','drawing0':b'drawing1','drawing1':b'drawing2'}
    source=audit.sha256(files['original']);export=audit.sha256(files['export'])
    draws=(audit.sha256(files['drawing0']),audit.sha256(files['drawing1']))
    outer={'success':True,'full_acceptance_eligible':False,'cleanup_errors':[],'host':{'revision':'33.5.0'}}
    cases=[];reopens=[];child=[]
    for i,label in enumerate(('custom-input','custom-export-replay')):
        witness={label+'.'+stage:stage!='before' for stage in ('before','after','saved-profile','readonly-profile')}
        custom={'input':{'sha256':(source,export)[i]},'success':True,'name':audit.CUSTOM_NAME,
                'load_calls':1,'load_return':True,'mutation':{'attempted':True,'may_have_changed':True},
                'export_calls':1 if i==0 else 0,'uppercase_witness':witness,
                'after':{'standard':{'native_value':7}},'final':{'standard':{'native_value':7}},'saved_profile':{'standard':{'native_value':7}},
                'readonly_profile':{'standard':{'native_value':7}},
                'saved':{'path':r'C:\workspace\drawing'+str(i)+'.SLDDRW','sha256':draws[i],
                         'save':{'ok':True,'api_saved':True,'save_errors':0,'save_warnings':0}}}
        if i==0:
            custom.update(export_return=True,export={'sha256':export})
            custom['uppercase_witness'][label+'.after-export']=True
            custom[label+'.after-export']={'name':audit.CUSTOM_NAME}
            child+=pair(label+'.after-export.uppercase.GetUserPreferenceToggle')
        child+=pair(label+'.LoadDraftingStandard.once')
        if i==0:child+=pair(label+'.SaveDraftingStandard.once')
        for stage in ('before','after','saved-profile','readonly-profile'):
            key=label+'.'+stage;custom[key]={'name':'GB' if stage=='before' else audit.CUSTOM_NAME}
            child+=pair(key+'.uppercase.GetUserPreferenceToggle')
        cases.append({'kind':'drawing','success':True,'custom':custom})
        reopens.append({'identity':label+'-readonly','native_read_only':True,'native_view_only':False,
                        'native_modified':False,'native_type':3,'native_path':custom['saved']['path'],'open':{'ok':True}})
    report={'success':True,'stage':'standards-custom','full_acceptance_eligible':False,'cleanup_errors':[],
            'global_preference_setter_calls':0,'remaining_registered_test_documents':[],'cases':cases,'reopens':reopens}
    driver={'success':True,'child_exit_code':0,'child_cleanup_errors':[],'trace_error_records':0,
            'host_termination_attempted':False,'child_termination_attempted':False,'trace_complete_records':len(child)}
    return outer,report,driver,pair('ExitApp')+pair('WaitForOwnedProcess'),child,files,source,export,draws


class CustomUppercaseRecordAudit(unittest.TestCase):
    def setUp(self):
        self.outer,self.report,self.driver,self.outer_trace,self.child_trace,self.files,source,export,draws=fixture()
        self.patches=[patch.object(audit,'SOURCE_SHA256',source),patch.object(audit,'EXPORT_SHA256',export),patch.object(audit,'DRAWING_SHA256',draws)]
        for p in self.patches:p.start();self.addCleanup(p.stop)
    def run_audit(self):
        return audit.audit_records(self.outer,self.report,self.driver,self.outer_trace,self.child_trace,self.files)
    def test_original_and_export_replay_are_separate_and_scope_is_explicit(self):
        result=self.run_audit();self.assertEqual(len(result['cases']),2)
        self.assertFalse(result['full_acceptance_eligible']);self.assertFalse(result['host_numeric_exit_code_verified'])
        self.assertTrue(result['host_wait_completed']);self.assertNotEqual(result['cases'][0]['input_sha256'],result['cases'][1]['input_sha256'])
    def test_missing_persistence_witness_and_reopen_are_rejected(self):
        cases=self.report['cases'];cases[1]['custom']['uppercase_witness']['custom-export-replay.readonly-profile']=False
        with self.assertRaisesRegex(ValueError,'uppercase witness'):self.run_audit()
        cases[1]['custom']['uppercase_witness']['custom-export-replay.readonly-profile']=True
        self.report['reopens'][1]['native_read_only']=False
        with self.assertRaisesRegex(ValueError,'read-only reopen'):self.run_audit()
    def test_changed_saved_profile_is_rejected_even_with_witness(self):
        self.report['cases'][0]['custom']['readonly_profile']['standard']['native_value']=5
        with self.assertRaisesRegex(ValueError,'fixed profile did not persist'):self.run_audit()
    def test_saved_file_tamper_and_trace_failure_are_rejected(self):
        self.files['drawing0']=b'tampered'
        with self.assertRaisesRegex(ValueError,'saved drawing SHA'):self.run_audit()
        self.files['drawing0']=b'drawing1';self.child_trace[-1]['phase']='error'
        with self.assertRaisesRegex(ValueError,'trace call pair'):self.run_audit()
    def test_wrong_name_and_forced_termination_are_rejected(self):
        self.report['cases'][0]['custom']['custom-input.after']['name']='GB'
        with self.assertRaisesRegex(ValueError,'name differs'):self.run_audit()
        self.report['cases'][0]['custom']['custom-input.after']['name']=audit.CUSTOM_NAME
        self.driver['host_termination_attempted']=True
        with self.assertRaisesRegex(ValueError,'worker result or cleanup'):self.run_audit()
    def test_archive_replay_preserves_original_and_export_link(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'fixture.zip'
            members={audit.PREFIX+'report.json':json.dumps(self.outer),
                     audit.PREFIX+'custom/report.json':json.dumps(self.report),
                     audit.PREFIX+'custom-driver/driver.json':json.dumps(self.driver),
                     audit.PREFIX+'trace.jsonl':'\n'.join(map(json.dumps,self.outer_trace)),
                     audit.PREFIX+'custom/trace.jsonl':'\n'.join(map(json.dumps,self.child_trace)),
                     'SWCLI_UI_Seed.sldstd':self.files['original'],
                     audit.PREFIX+'custom/staged-input/SWCLI_UI_Seed.sldstd':self.files['staged'],
                     audit.PREFIX+'custom/exported-standard/SWCLI_UI_Seed.sldstd':self.files['export'],
                     audit.PREFIX+'custom/test-custom-input-changed.SLDDRW':self.files['drawing0'],
                     audit.PREFIX+'custom/test-custom-export-replay-changed.SLDDRW':self.files['drawing1']}
            with zipfile.ZipFile(path,'w') as z:
                for name,data in members.items():z.writestr(name.replace('/','\\'),data)
            original=path.read_bytes()
            # A subsequent path read returns unrelated bytes; the auditor must
            # use only the exact buffer whose digest it already verified.
            with patch.object(audit,'ARCHIVE_SHA256',audit.sha256(original)), \
                 patch.object(Path,'read_bytes',side_effect=[original,b'unrelated']) as reads:
                result=audit.audit_archive(path)
            self.assertEqual(reads.call_count,1)
            self.assertTrue(result['success'])
            self.assertEqual(result['cases'][1]['input_sha256'],audit.EXPORT_SHA256)
            self.assertFalse(result['host_numeric_exit_code_verified'])

    def test_unknown_archive_and_duplicate_normalized_member_are_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'fixture.zip'
            with zipfile.ZipFile(path,'w') as z:z.writestr('x/y',b'1');z.writestr('x\\y',b'2')
            with self.assertRaisesRegex(ValueError,'archive SHA'):audit.audit_archive(path)
            with patch.object(audit,'ARCHIVE_SHA256',audit.sha256(path.read_bytes())):
                with self.assertRaisesRegex(ValueError,'duplicate normalized'):audit.audit_archive(path)
