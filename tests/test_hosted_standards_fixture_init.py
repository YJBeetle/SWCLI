"""Portable checks for hosted standards-only fixture setup, no native evidence."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT=Path(__file__).resolve().parents[1]
def load(name,path):
    spec=importlib.util.spec_from_file_location(name,ROOT/path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module
selector=load('hosted_selector','scripts/ci/gate_support/document_property_templates.py')
fixture=load('hosted_preparer','scripts/ci/prepare-annotation-fixtures.py')

class HostedStandardsFixtureInit(unittest.TestCase):
    def test_only_exact_hosted_files_are_selected_and_missing_fails_closed(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);mbd=root/'program/SOLIDWORKS/SOLIDWORKS 2025/templates/MBD';mbd.mkdir(parents=True)
            install=root/'install/data/templates';install.mkdir(parents=True)
            for p in (mbd/'part 0001mm and smaller.prtdot',mbd/'assembly 0250mm and smaller.asmdot',install/'gb.drwdot'):p.write_bytes(b'test')
            selected=selector.hosted_mbd_standards_templates(root/'program',root/'install')
            self.assertEqual(Path(selected['part']).name,'part 0001mm and smaller.prtdot')
            self.assertEqual(Path(selected['assembly']).name,'assembly 0250mm and smaller.asmdot')
            self.assertEqual(Path(selected['drawing']).name,'gb.drwdot')
            (mbd/'part 0001mm and smaller.prtdot').unlink();(mbd/'other.prtdot').write_bytes(b'test')
            with self.assertRaisesRegex(RuntimeError,'no arbitrary fallback'):
                selector.hosted_mbd_standards_templates(root/'program',root/'install')
    def test_hosted_template_digest_failure_keeps_report_failed(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);mbd=root/'program/SOLIDWORKS/SOLIDWORKS 2025/templates/MBD';mbd.mkdir(parents=True)
            install=root/'install/data/templates';install.mkdir(parents=True)
            for path in (mbd/'part 0001mm and smaller.prtdot',mbd/'assembly 0250mm and smaller.asmdot',install/'gb.drwdot'):
                path.write_bytes(b'test')
            report=root/'selection.json'
            with patch.object(Path,'read_bytes',side_effect=PermissionError('template read denied')):
                with self.assertRaisesRegex(PermissionError,'template read denied'):
                    selector.main(['--program-data',str(root/'program'),'--installation',str(root/'install'),
                                   '--hosted-mbd-standards','--output',str(report)])
            evidence=json.loads(report.read_text())
            self.assertIs(evidence['success'],False)
            self.assertEqual(evidence['mode'],'hosted-mbd-standards')
            self.assertEqual(evidence['failure']['type'],'PermissionError')
            self.assertEqual(evidence['failure']['message'],'template read denied')
            self.assertEqual(Path(evidence['selected']['part']).name,'part 0001mm and smaller.prtdot')

    def make_doc(self,*,returns=True,after='GB'):
        state={'code':1,'name':'ANSI-MBD','dirty':False}
        def setter(pref,option,value):
            if returns is True:state.update(code=value,name=after)
            return returns
        ext=SimpleNamespace(GetUserPreferenceInteger=Mock(side_effect=lambda *args:state['code']),
                            GetUserPreferenceString=Mock(side_effect=lambda *args:state['name']),
                            SetUserPreferenceInteger=Mock(side_effect=setter))
        doc=SimpleNamespace(Extension=ext,GetSaveFlag=lambda:state["dirty"],
                            SetSaveFlag=Mock(side_effect=lambda:state.update(dirty=True)))
        return doc,state
    def test_models_initialize_once_and_record_before_after(self):
        for kind in (1,2):
            with self.subTest(kind=kind):
                doc,state=self.make_doc();case={};calls=[]
                fixture.initialize_standards_fixture(doc,kind,lambda label,fn:(calls.append(label),fn())[1],case)
                self.assertEqual(case['standard_initialization']['before'],{'native_value':1,'native_name':'ANSI-MBD'})
                self.assertEqual(case['standard_initialization']['after'],{'native_value':7,'native_name':'GB'})
                doc.Extension.SetUserPreferenceInteger.assert_called_once_with(13,0,7)
                self.assertEqual(calls,['standard-before-code','standard-before-name','fixture-set-standard-gb','standard-after-code','standard-after-name','fixture-mark-standard-dirty'])
                doc.SetSaveFlag.assert_called_once_with()
                self.assertEqual({k:case['standard_initialization'][k] for k in ('dirty_before_mark','mark_attempted','dirty_after_mark')},
                                 {'dirty_before_mark':False,'mark_attempted':True,'dirty_after_mark':True})
    def test_existing_dirty_flag_does_not_mark_again(self):
        doc,state=self.make_doc();state['dirty']=True;case={}
        fixture.initialize_standards_fixture(doc,1,lambda label,fn:fn(),case)
        doc.SetSaveFlag.assert_not_called()
        self.assertEqual(case['standard_initialization']['mark_attempted'],False)
        self.assertIs(case['standard_initialization']['dirty_after_mark'],True)
    def test_mark_that_does_not_set_dirty_fails(self):
        doc,state=self.make_doc();doc.SetSaveFlag=Mock();case={}
        with self.assertRaisesRegex(Exception,'not marked dirty'):
            fixture.initialize_standards_fixture(doc,1,lambda label,fn:fn(),case)
        self.assertTrue(case['standard_initialization']['mark_attempted'])
        self.assertIs(case['standard_initialization']['dirty_after_mark'],False)
    def test_false_setter_and_wrong_name_are_rejected_with_evidence(self):
        for returns,after in ((False,'GB'),(True,'GB-MODIFIED')):
            with self.subTest(returns=returns,after=after):
                doc,_=self.make_doc(returns=returns,after=after);case={}
                with self.assertRaises(Exception):fixture.initialize_standards_fixture(doc,1,lambda label,fn:fn(),case)
                self.assertTrue(case['standard_initialization']['setter_attempted'])
                self.assertIs(case['standard_initialization']['setter_return'],returns)
    def test_gb_drawing_checks_identity_without_setter(self):
        doc,state=self.make_doc();state.update(code=7,name='GB');case={}
        fixture.initialize_standards_fixture(doc,3,lambda label,fn:fn(),case)
        self.assertFalse(case['standard_initialization']['setter_attempted']);doc.Extension.SetUserPreferenceInteger.assert_not_called();doc.SetSaveFlag.assert_not_called()
    def test_opt_in_runs_after_geometry_and_before_save_only(self):
        source=(ROOT/'scripts/ci/prepare-annotation-fixtures.py').read_text()
        self.assertLess(source.index('case["geometry"] = part_geometry'),source.index('    if initialize_gb:\n        initialize_standards_fixture(document, kind, call, case)'))
        self.assertLess(source.index('    if initialize_gb:\n        initialize_standards_fixture(document, kind, call, case)'),source.index('case["save"] = call'))
        workflow=(ROOT/'.github/workflows/ci.yml').read_text()
        self.assertIn('--hosted-mbd-standards',workflow);self.assertIn('--initialize-gb-standards-fixtures',workflow)
