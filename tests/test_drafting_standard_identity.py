"""Portable identity contract tests; native evidence is collected separately."""
import unittest
from unittest import mock
from copy import deepcopy
from test_document_drafting_standard import DocumentDraftingStandardTests
from swcli.cli import build_parser, _typed_operation
from swcli.hosts import windows_document_drafting_standard as adapter
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import validate_operation_result, OperationResultInvalid

NAME = 'document.drafting-standard-identity'

class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.f=DocumentDraftingStandardTests(); self.f.setUp()
    def read(self):
        return adapter.read_document_drafting_standard_identity_windows(app=self.f.app,document=self.f.document)
    def test_native_name_is_raw_and_never_enables_write(self):
        expected=self.f.expected()
        self.f.extension.GetUserPreferenceString.side_effect=None
        self.f.extension.GetUserPreferenceString.return_value='SWCLI_UI_Seed'
        result=self.read()
        self.assertEqual(result,{'ok':True,'action':NAME,'native_value':7,'native_name':'SWCLI_UI_Seed'})
        self.assertFalse(self.f.read()['ok'])
        for target in ('gb','iso'):
            denied=self.f.edit(target,deepcopy(expected))
            self.assertFalse(denied['ok']);self.assertEqual(denied['mutation'],{'attempted':False,'may_have_changed':False})
        self.f.assert_no_mutation()
    def test_builtin_and_malformed_values(self):
        self.assertEqual(self.read()['native_name'],'GB')
        for raw in ('',None,3):
            self.f.extension.GetUserPreferenceString.side_effect=None
            self.f.extension.GetUserPreferenceString.return_value=raw
            self.assertFalse(self.read()['ok'])
        self.f.assert_no_mutation()
    def test_registered_strict_schema_and_cli(self):
        spec=OPERATION_CATALOG[NAME]
        self.assertTrue(spec.selected_document);self.assertFalse(spec.lease_guarded)
        validate_operation_request(NAME,{})
        self.assertEqual(_typed_operation(build_parser().parse_args(['document','drafting-standard-identity','--json'])),
                         (NAME,{},True,None,None,None))
        document={'title':'drawing','path':'','type':3,'modified':False,'update_stamp':1,'document_id':'d-ab12cd','current':False,'active':False}
        result={'ok':True,'action':NAME,'session_id':'session','document':document,'native_value':7,'native_name':'SWCLI_UI_Seed'}
        validate_operation_result(NAME,result)
        for field,value in (('native_name',''),('native_value',True),('native_value',7.0)):
            invalid={**result,field:value}
            with self.assertRaises(OperationResultInvalid):validate_operation_result(NAME,invalid)
    def test_sdk_method_targets_same_operation(self):
        from swcli.sdk._generated import DocumentOperations
        client=mock.Mock(); DocumentOperations(client).drafting_standard_identity(document_id='d-ab12cd')
        self.assertEqual(client._execute.call_args.args[:2],(NAME,{}))
