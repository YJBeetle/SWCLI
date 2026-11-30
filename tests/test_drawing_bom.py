"""BOM insertion boundaries and readback with a small native-shaped drawing."""

from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as Native
import unittest
from unittest.mock import Mock, patch

from swcli.cli import _typed_operation, build_parser
from swcli.daemon.server import _preserve_table_or_detail_receipt
from swcli.hosts import windows_drawing_bom as bom
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import validate_operation_result


class DrawingBomTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.template = Path(directory.name, "bom-standard.sldbomtbt")
        self.template.write_bytes(b"template")
        assembly = self.template.with_suffix(".sldasm")
        assembly.write_bytes(b"assembly")
        self.source = Native(GetType=2, GetPathName=str(assembly), GetSaveFlag=False, GetUpdateStamp=12,
                             Extension=Native(NeedsRebuild2=0), GetConfigurationByName=lambda _: object(),
                             ConfigurationManager=Native(ActiveConfiguration=Native(Name="Default")))
        self.component = Native(Name2="Part-1", GetPathName="C:/part.sldprt", ReferencedConfiguration="Default")
        self.table = Native(TotalRowCount=2, TotalColumnCount=1, GetHeaderStyle=1, GetHeaderCount=1,
                            TitleVisible=False, GetColumnTitle2=lambda *_: "DESCRIPTION",
                            GetColumnType2=lambda *_: 4, GetColumnCustomProperty=lambda _: "Description",
                            GetComponents2=Mock(return_value=(self.component,)))
        self.bom_feature = Native(TableType=1, Configuration="Default", GetReferencedModelName=str(assembly),
                                  GetTableAnnotations=(self.table,))
        self.feature = Native(GetTypeName2="BomFeat", GetSpecificFeature2=self.bom_feature,
                              GetNextFeature=None, Name="Bill of Materials1")
        self.bom_feature.GetFeature = self.feature
        sheet = Native(GetName="Sheet1", GetProperties2=(6, 0, 1, 1, False, .297, .21, True), GetTemplateName="")
        self.view = Native(GetName2="Drawing View1", ReferencedDocument=self.source,
                           GetReferencedModelName=str(assembly), ReferencedConfiguration="Default",
                           InsertBomTable4=Mock(side_effect=self.native_insert))
        self.document = Native(FirstFeature=None, GetType=3, GetCurrentSheet=sheet,
                               GetViews=((None, self.view),), GetEditSheet=True,
                               IsOpenedReadOnly=False, IsOpenedViewOnly=False)
        self.app = Native(ActiveDoc=self.document, IsSame=lambda a, b: int(a is b))
        self.check = Mock()
        self.table_dispatch = bom._table_dispatch
        for member in ("_dispatch", "_table_dispatch"):
            patcher = patch.object(bom, member, side_effect=lambda obj: obj)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.read = patch.object(bom, "_displayed_text", return_value=[["DESCRIPTION"], ["Fixture"]]).start()
        self.addCleanup(patch.stopall)

    def native_insert(self, *_):
        self.document.FirstFeature = self.feature
        self.table.BomFeature = self.bom_feature
        return self.table

    def insert(self, **values):
        parameters = dict(app=self.app, document=self.document, source_document=self.source,
                          view_name="Drawing View1", configuration="Default", template=str(self.template),
                          x_mm=150, y_mm=50, check_target=self.check)
        return bom.insert_drawing_bom_windows(**(parameters | values))

    def test_read_only_list_and_insert_bind_exact_view_rows_and_columns(self):
        self.assertEqual(bom.list_drawing_bom_windows(self.document)["tables"], [])
        result = self.insert()
        self.assertTrue(result["ok"], result)
        self.check.assert_called_once()
        self.view.InsertBomTable4.assert_called_once_with(
            False, .15, .05, 1, 1, "Default", str(self.template.resolve()), False, 0, False)
        table = result["tables"][0]
        self.assertEqual(table["columns"][0]["custom_property"], "Description")
        self.assertEqual(table["rows"][0]["components"], [])
        self.assertTrue(table["rows"][0]["header"])
        self.assertEqual(table["rows"][1]["components"][0]["name"], "Part-1")
        self.table.GetComponents2.assert_called_once_with(1, "")
        self.document.IsOpenedReadOnly = True
        observed = bom.list_drawing_bom_windows(self.document)
        self.assertTrue(observed["read_only"])
        self.assertEqual(observed["tables"], [table])

    def test_bom_table_query_uses_the_explicit_table_interface(self):
        queried = object()
        wrapper = object()
        raw = Native(QueryInterface=Mock(return_value=queried),
                     GetTypeInfo=Mock(side_effect=RuntimeError("invalid type-info index")))
        dispatch = Mock(return_value=wrapper)
        modules = {
            "pythoncom": Native(IID_IDispatch="IDispatch"),
            "pywintypes": Native(IID=str),
            "win32com.client.dynamic": Native(DumbDispatch=dispatch),
        }
        with patch.dict(sys.modules, modules):
            self.assertIs(self.table_dispatch(Native(_oleobj_=raw)), wrapper)
        raw.QueryInterface.assert_called_once_with("{C108723C-AC56-4C08-9591-7980B0A5AAB2}", "IDispatch")
        raw.GetTypeInfo.assert_not_called()
        dispatch.assert_called_once_with(queried)

    def test_preflight_refuses_configuration_template_source_and_cas(self):
        for values in ({"configuration": "Wrong"}, {"template": "relative.sldbomtbt"},
                       {"source_document": object()}, {"x_mm": 400}):
            with self.subTest(values=values):
                self.assertFalse(self.insert(**values)["mutation"]["attempted"])
        self.check.assert_not_called()
        self.check.side_effect = RuntimeError("lost CAS")
        self.assertFalse(self.insert()["mutation"]["attempted"])
        self.view.InsertBomTable4.assert_not_called()

    def test_partial_call_preserves_first_fault_and_reads_native_mutation(self):
        def partial(*args):
            self.native_insert(*args)
            raise RuntimeError("COM call fault after write")

        self.view.InsertBomTable4.side_effect = partial
        result = self.insert()
        self.assertFalse(result["ok"])
        self.assertEqual(result["mutation"], dict(attempted=True, may_have_changed=True,
                                                  annotation_returned=False))
        self.assertEqual(result["error"]["message"], "COM call fault after write")
        self.assertEqual(len(result["tables"]), 1)
        self.assertTrue(result["source_unchanged"])
        validate_operation_result("drawing.bom.insert", result)
        response = _preserve_table_or_detail_receipt({}, "drawing.bom.insert", result, RuntimeError("late worker fault"))
        self.assertEqual(response["result"]["mutation"], result["mutation"])
        self.assertEqual(response["result"]["error"]["message"], result["error"]["message"])
        self.view.InsertBomTable4.assert_called_once()

    def test_cli_and_contract_require_exact_document_stamp_and_lease(self):
        args = build_parser().parse_args(
            ["drawing", "bom", "insert", "d-aaaaaa", "--configuration", "Default",
             "--view-name", "Front", "--template", str(self.template), "--x-mm", "15", "--y-mm", "45",
             "--document", "d-bbbbbb", "--if-update-stamp", "12", "--lease", "l-abcdefghijkl"])
        operation, parameters, _, document, stamp, lease = _typed_operation(args)
        self.assertEqual(operation, "drawing.bom.insert")
        self.assertEqual(validate_operation_request(operation, parameters, document_id=document,
                                                    expected_update_stamp=stamp, lease_id=lease), parameters)
        for context in ({"document_id": "active", "expected_update_stamp": stamp, "lease_id": lease},
                        {"document_id": document, "lease_id": lease},
                        {"document_id": document, "expected_update_stamp": stamp}):
            with self.assertRaises(ValueError):
                validate_operation_request(operation, parameters, **context)


if __name__ == "__main__":
    unittest.main()
