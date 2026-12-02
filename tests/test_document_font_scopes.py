"""Portable guard evidence only; mocks cannot prove native font behavior."""
from copy import deepcopy
from contextlib import nullcontext, redirect_stderr
import json
import os
import sys
from io import StringIO
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from swcli.cli import build_parser, _typed_operation
from swcli.daemon.documents import DocumentRegistry, DocumentLeaseConflict
from swcli.daemon import operations
from swcli.document_font_scopes import (
    FONT_SCOPES, GENERAL_TABLE_FONT_SCOPE, GENERAL_TABLE_RELATED_PREFERENCES, LINEAR_DIMENSION_TEXT_PARTS, LINEAR_FONT_SCOPE,
    font_scopes_schema, validate_font_scopes,
)
from swcli.font_snapshot import FONT_MEMBERS, font_snapshot
from swcli.hosts import windows_document_font_scopes as adapter
from swcli.hosts.native_trace import trace_native_request
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import validate_operation_result, OperationResultInvalid


class Format:
    def __init__(self, native, changed=None):
        self.__dict__.update(native=deepcopy(native), changed=changed, writes=[])

    def __getattr__(self, name):
        if name == "IsHeightSpecifiedInPts":
            return lambda: self.native[name]
        return self.native[name]

    def __setattr__(self, name, value):
        self.writes.append((name, value))
        self.native[name] = value
        if name == "CharHeight":
            self.native.update(IsHeightSpecifiedInPts=False, CharHeightInPts=round(value * 72 / 0.0254))
        elif name == "CharHeightInPts":
            self.native.update(IsHeightSpecifiedInPts=True, CharHeight=value * 0.0254 / 72)
        if self.changed:
            self.changed(self)


class FontScopeTests(unittest.TestCase):
    def setUp(self):
        # Synthetic IDs deliberately differ from SOLIDWORKS; they prove the
        # adapter uses resolved symbols including the nonzero dimension option.
        self.constants = {name: i + 100 for i, name in enumerate(sorted({n for pair in FONT_SCOPES.values() for n in pair}))}
        self.pairs = {tuple(self.constants[name] for name in pair): scope for scope, pair in FONT_SCOPES.items()}
        base = dict(TypeFaceName="Arial", CharHeight=0.003, CharHeightInPts=8, IsHeightSpecifiedInPts=False,
                    Bold=False, Italic=False, Underline=False, Strikeout=False, BackWards=False,
                    UpsideDown=False, Vertical=False, WidthFactor=1.0, CharSpacingFactor=1.0,
                    Escapement=0.0, LineSpacing=1.0, LineLength=0.0, ObliqueAngle=0.0)
        self.native = {scope: deepcopy(base) for scope in FONT_SCOPES}
        self.objects, self.live = [], False
        self.modified, self.stamp = False, 7
        self.configuration = SimpleNamespace(Name="Default")
        self.extension = SimpleNamespace(GetUserPreferenceTextFormat=Mock(side_effect=self.get_font),
                                         SetUserPreferenceTextFormat=Mock(side_effect=self.commit))
        self.document = SimpleNamespace(GetType=lambda: 1, GetSaveFlag=lambda: self.modified,
            GetUpdateStamp=lambda: self.stamp, ConfigurationManager=SimpleNamespace(ActiveConfiguration=self.configuration),
            GetTitle=lambda: "Background", GetPathName=lambda: "", IsOpenedReadOnly=lambda: False,
            IsOpenedViewOnly=lambda: False, SketchManager=SimpleNamespace(ActiveSketch=None),
            Extension=self.extension, SetSaveFlag=Mock(side_effect=lambda: setattr(self, "modified", True)))
        self.front = SimpleNamespace(GetType=lambda: 1, GetSaveFlag=lambda: False, GetUpdateStamp=lambda: 1,
                                     GetTitle=lambda: "Foreground", GetPathName=lambda: "",
                                     ConfigurationManager=SimpleNamespace(ActiveConfiguration=SimpleNamespace(Name="ForegroundDefault")),
                                     SketchManager=SimpleNamespace(ActiveSketch=None),
                                     IsOpenedReadOnly=lambda: False, IsOpenedViewOnly=lambda: False)
        self.app = SimpleNamespace(ActiveDoc=self.front, GetDocuments=lambda: (self.document, self.front),
                                   IsSame=lambda a, b: int(a is b), ActivateDoc3=Mock())
        self.registry = DocumentRegistry(self.app)
        self.entry = self.registry.register(self.document)
        self.registry.set_current(self.registry.register(self.front), session_id="writer")
        self.lease = self.registry.acquire_lease(self.entry, session_id="writer", ttl_seconds=60)
        self.constant_patch = patch.object(adapter, "_installed_constants", lambda: self.constants)
        self.constant_patch.start()
        self.addCleanup(self.constant_patch.stop)

    def get_font(self, preference, option):
        scope = self.pairs[preference, option]
        def changed(font):
            if self.live:
                self.native[scope].update(font.native)
                self.modified = True
                self.stamp += 1
        font = Format(self.native[scope], changed)
        self.objects.append(font)
        return font

    def commit(self, preference, option, font):
        self.native[self.pairs[preference, option]].update(font.native)
        return True

    def fonts(self):
        return {scope: font_snapshot(native) for scope, native in self.native.items()}

    def operation(self, name, parameters=None, *, internal=False, stamp=None, session="writer", token=True):
        with patch.object(operations, "set_document_font_scope_windows", adapter._calibrate_set_document_font_scope) if internal else nullcontext():
            return operations.execute_operation(self.app, name, parameters or {}, documents=self.registry,
                document_id=self.entry.document_id, session_id=session,
                expected_update_stamp=self.stamp if stamp is None and name.endswith("-set") else stamp,
                lease_id=self.lease["lease_id"] if name.endswith("-set") and token else None)

    def edit(self, *, scope="notes", field="bold", value=True, expected=None, **kwargs):
        return self.operation("document.font-scope-set", dict(scope=scope, field=field, value=value,
            expected_fonts=self.fonts() if expected is None else expected), **kwargs)

    def assert_no_mutation(self):
        self.assertFalse(any(font.writes for font in self.objects))
        self.extension.SetUserPreferenceTextFormat.assert_not_called()
        self.document.SetSaveFlag.assert_not_called()
        self.app.ActivateDoc3.assert_not_called()

    def test_all_scopes_complete_snapshots_and_symbolic_option_routing(self):
        result = self.operation("document.font-scopes")
        validate_operation_result("document.font-scopes", result)
        self.assertTrue(result["ok"])
        self.assertEqual(result["fonts"], self.fonts())
        self.assertEqual([call.args for call in self.extension.GetUserPreferenceTextFormat.call_args_list], list(self.pairs))
        self.assertTrue(all(len(font) == 17 for font in result["fonts"].values()))
        self.assertFalse(result["document"]["active"])
        self.assert_no_mutation()

    def prepare_linear_drawing(self, path="fixture.SLDDRW"):
        self.document.GetType = lambda: 3
        self.document.GetPathName = lambda: path
        sheet = SimpleNamespace(GetName=lambda: "Sheet1", GetTemplateSketch=lambda: None)
        view = SimpleNamespace(GetName2=lambda: "Sheet1", GetSketch=lambda: None, GetReferencedModelName=lambda: "")
        self.document.GetCurrentSheet = lambda: sheet
        self.document.GetFirstView = lambda: view
        self.document.GetEditSheet = lambda: True
        self.document.ActiveDrawingView = None
        self.app.RevisionNumber = lambda: "33.5.0"
        self.entry = self.registry.register(self.document)
        self.constants["swDetailingLinearDimension"] = 999
        linear_binding = (self.constants["swDetailingDimensionTextFormat"], 999)
        self.pairs[linear_binding] = "linear"
        self.native["linear"] = {**self.native["dimensions"], "TypeFaceName": "Century Gothic"}
        return linear_binding

    def test_explicit_linear_read_uses_separate_option_and_preserves_old_cas(self):
        linear_binding = self.prepare_linear_drawing()
        with patch.object(adapter, "_native_windows_runtime", return_value=True), \
                patch.object(adapter, "_installed_constants", return_value=self.constants) as constants:
            plain = self.operation("document.font-scopes", stamp=7)
            constants.assert_called_once_with()
            old_keys = set(plain)
            self.assertNotIn("linear", plain)
            self.assertEqual(set(plain["fonts"]), set(FONT_SCOPES))
            self.assertNotIn(linear_binding, [call.args for call in self.extension.GetUserPreferenceTextFormat.call_args_list])
            self.extension.GetUserPreferenceTextFormat.reset_mock()
            explicit = self.operation("document.font-scopes", {"include_linear": True}, stamp=7)
            constants.assert_called_with(include_linear=True)
        validate_operation_result("document.font-scopes", explicit)
        self.assertEqual(set(explicit), old_keys | {"linear"})
        self.assertEqual(explicit["fonts"], plain["fonts"])
        self.assertEqual(explicit["linear"], font_snapshot(self.native["linear"]))
        self.assertEqual([call.args for call in self.extension.GetUserPreferenceTextFormat.call_args_list], list(self.pairs))
        self.assertFalse(explicit["document"]["active"])
        invalid = deepcopy(explicit)
        del invalid["linear"]["vertical"]
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result("document.font-scopes", invalid)
        with self.assertRaisesRegex(ValueError, "expected_linear"):
            validate_operation_request("document.font-scope-set", dict(
                scope="linear", field="typeface", value="Arial", expected_fonts=plain["fonts"]))
        with self.assertRaisesRegex(ValueError, "complete scope snapshots"):
            validate_font_scopes({**plain["fonts"], "linear": explicit["linear"]})
        self.assert_no_mutation()

    def prepare_general_drawing(self, path="fixture.SLDDRW"):
        self.prepare_linear_drawing(path)
        self.document.IsOpenedReadOnly = lambda: True
        self.document.IsDetailingMode = lambda: False
        self.constants["swDetailingGeneralTableTextFormat"] = 998
        binding = (998, self.constants["swDetailingNoOptionSpecified"])
        self.pairs[binding] = "general_table"
        self.native["general_table"] = {**self.native["tables"], "TypeFaceName": "Courier New"}
        return binding

    def test_general_table_is_independent_opt_in_and_retains_four_scope_cas(self):
        binding = self.prepare_general_drawing()
        with patch.object(adapter, "_native_windows_runtime", return_value=True), \
                patch.object(adapter, "_installed_constants", return_value=self.constants) as constants:
            plain = self.operation("document.font-scopes", {"include_general_table": False}, stamp=7)
            constants.assert_called_once_with()
            self.assertNotIn(binding, [item.args for item in self.extension.GetUserPreferenceTextFormat.call_args_list])
            self.extension.GetUserPreferenceTextFormat.reset_mock()
            general = self.operation("document.font-scopes", {"include_general_table": True}, stamp=7)
            constants.assert_called_with(include_general_table=True)
            self.assertEqual(binding, self.extension.GetUserPreferenceTextFormat.call_args.args)
            combined = self.operation("document.font-scopes", {"include_general_table": True, "include_linear": True}, stamp=7)
            constants.assert_called_with(include_general_table=True, include_linear=True)
        for row in (plain, general, combined):
            validate_operation_result("document.font-scopes", row)
            self.assertTrue(row["ok"], row)
            self.assertEqual(row["fonts"], plain["fonts"])
            self.assertEqual(row["document"], plain["document"])
        self.assertEqual(set(general), set(plain) | {"general_table"})
        self.assertEqual(set(combined), set(plain) | {"linear", "general_table"})
        self.assertEqual(general["general_table"], font_snapshot(self.native["general_table"]))
        self.assertNotEqual(general["general_table"], general["fonts"]["tables"])
        malformed = deepcopy(general)
        del malformed["general_table"]["vertical"]
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result("document.font-scopes", malformed)
        with self.assertRaisesRegex(ValueError, "expected_general_table"):
            validate_operation_request("document.font-scope-set", dict(
                scope="general_table", field="typeface", value="Arial", expected_fonts=plain["fonts"]))
        with self.assertRaises(ValueError):
            validate_operation_request("document.font-scope-set", dict(scope="notes", field="bold", value=True,
                expected_fonts={**plain["fonts"], "general_table": general["general_table"]}))
        self.assertEqual(set(OPERATION_CATALOG["document.font-scope-set"].parameters["x-swcli-font-write-profiles"]), {"notes", "general_table", "linear"})
        self.assert_no_mutation()


    def prepare_general_write(self, path="fixture.SLDDRW"):
        self.prepare_general_drawing(path)
        self.document.IsOpenedReadOnly = lambda: False
        self.document.GetSheetCount = lambda: 1
        sheet = self.document.GetCurrentSheet()
        view = self.document.GetFirstView()
        sketch = object()
        view.GetSketch = lambda: sketch
        view.GetNextView = lambda: None
        self.document.SketchManager.ActiveSketch = sketch
        sheet.GetTemplateSketch = lambda: None
        self.app.ActiveDoc = self.document
        self.registry.set_current(self.entry, session_id="writer")
        self.lease = self.registry.acquire_lease(self.entry, session_id="writer", ttl_seconds=60)
        self.constants.update(swDetailingGeneralTableTextFormat=7, swDetailingNoOptionSpecified=0,
                              swTableAnnotation_General=0)
        bindings = {**FONT_SCOPES, "general_table": GENERAL_TABLE_FONT_SCOPE}
        for preference, code in zip(GENERAL_TABLE_RELATED_PREFERENCES, (11, 12, 13, 20)):
            self.constants[preference] = code
            self.native[preference] = dict(self.native["tables"])
            bindings[preference] = (preference, "swDetailingNoOptionSpecified")
        self.pairs = {tuple(self.constants[n] for n in pair): scope for scope, pair in bindings.items()}
        self.native["general_table"] = dict(self.native["tables"], TypeFaceName="Century Gothic",
                                          CharHeight=0.0035, CharHeightInPts=13, LineSpacing=0.0)
        self.local = dict(self.native["general_table"], TypeFaceName="Courier New", CharHeightInPts=20,
                          CharHeight=0.004323594835069444, IsHeightSpecifiedInPts=True)
        self.table_format = dict(self.native["general_table"])
        self.left_format = dict(self.native["general_table"])
        self.table = SimpleNamespace(
            GetNext=lambda: None, Type=0, RowCount=1, ColumnCount=2,
            GetAnnotation=lambda: SimpleNamespace(GetName=lambda: "User table"),
            GetUseDocTextFormat=lambda: True, GetTextFormat=lambda: Format(self.table_format),
            GetCellUseDocTextFormat=lambda row, col: col == 0,
            GetCellTextFormat=lambda row, col: Format(self.left_format if col == 0 else self.local),
            _oleobj_=SimpleNamespace(GetIDsOfNames=lambda name: 102,
                                    Invoke=lambda member, lcid, flag, result, row, col, formatted: f"Cell {col}"),
        )
        view.GetFirstTableAnnotation2 = lambda: self.table
        self.addCleanup(setattr, self.app, "ActiveDoc", self.front)
        for control in (patch.object(adapter, "_native_windows_runtime", return_value=True),
                        patch.object(adapter, "_installed_constants", return_value=self.constants),
                        patch.dict(sys.modules, {"pythoncom": SimpleNamespace(DISPATCH_PROPERTYGET=2)})):
            control.start()
            self.addCleanup(control.stop)
        original_get = self.get_font

        def buffered(preference, option):
            obj = original_get(preference, option)
            if (preference, option) == (7, 0):
                obj.__dict__["changed"] = lambda value: value.native.update(CharHeightInPts=14)
            return obj

        self.extension.GetUserPreferenceTextFormat.side_effect = buffered
        self.extension.SetUserPreferenceTextFormat.side_effect = self.commit_general
        return {key: font_snapshot(self.native[key]) for key in FONT_SCOPES}

    def commit_general(self, preference, option, obj):
        self.assertEqual((preference, option), (7, 0))
        self.native["general_table"] = dict(obj.native)
        self.table_format = dict(obj.native)
        self.left_format = dict(obj.native)
        return True

    def general_request(self, before, **overrides):
        return dict(dict(scope="general_table", field="typeface", value="Arial", expected_fonts=before,
                         expected_general_table=font_snapshot(self.native["general_table"])), **overrides)

    def prepare_linear_write(self, *, height_edit=False, point_edit=False, style_edit=False):
        height_edit = height_edit or point_edit or style_edit
        before = self.prepare_general_write("fixture@draw.SLDDRW")
        self.constants.update(swDetailingDimensionTextFormat=1, swDetailingDimension=200,
                              swDetailingLinearDimension=206, swDisplayDimension=4, swHorLinearDimension=11)
        self.pairs = {tuple(self.constants[n] for n in pair): scope
                      for scope, pair in {**FONT_SCOPES, "linear": LINEAR_FONT_SCOPE,
                                          "general_table": GENERAL_TABLE_FONT_SCOPE}.items()}
        self.native["linear"] = deepcopy(self.native["general_table"])
        self.extension.NeedsRebuild2 = 0
        self.inherited = deepcopy(self.native["linear"])
        self.inherited_display = SimpleNamespace(face="Century Gothic", height=0.0035, text=" 1.57 ")
        self.local_display = SimpleNamespace(face="Courier New", height=0.005291666666666666, text="2.17")
        if height_edit:
            self.constants.update(LINEAR_DIMENSION_TEXT_PARTS)
            self.pairs.update({(self.constants[name], 0): name for name in GENERAL_TABLE_RELATED_PREFERENCES})
            self.document.GetUnits = lambda: (3, 1, 8, 2, 0)
        annotations = []
        for name, role in (("Horizontal A", True), ("Horizontal B", False)):
            text = self.inherited_display if role else self.local_display
            annotation = SimpleNamespace(
                GetType=lambda: 4, GetName=lambda name=name: name, GetTextFormatCount=lambda: 1,
                GetUseDocTextFormat=lambda slot, role=role: role,
                GetTextFormat=lambda slot, role=role: Format(self.inherited if role else self.local),
                GetNext3=lambda: None,
            )
            parameter = SimpleNamespace(FullName=name + "@UserSketch@fixture@draw.Drawing", GetType=lambda: 0,
                                        GetSystemValue2=Mock(return_value=0.04000000000000001 if role else 0.05500000000000001))
            display = SimpleNamespace(
                Type2=11, GetAnnotation=lambda annotation=annotation: annotation,
                GetDimension2=lambda slot, parameter=parameter: parameter,
                GetDisplayData=lambda text=text: SimpleNamespace(
                    GetTextCount=lambda: 1, GetTextAtIndex=lambda slot: text.text if height_edit else " 5.0 ",
                    GetTextFontAtIndex=lambda slot: text.face, GetTextHeightAtIndex=lambda slot: text.height),
                GetOverride=lambda: False, GetText=lambda part: "", GetUnits=lambda: -1, GetUseDocUnits=lambda: True,
                GetPrimaryPrecision2=lambda: -2, GetAlternatePrecision2=lambda: -2,
                GetPrimaryTolPrecision2=lambda: -2, GetAlternateTolPrecision2=lambda: -2,
            )
            annotation.GetSpecificAnnotation = lambda display=display: display
            annotations.append(annotation)
        self.inheriting_annotation, self.local_annotation = annotations
        self.inheriting_annotation.GetNext3 = lambda: self.local_annotation
        self.document.GetFirstView().GetFirstAnnotation3 = lambda: self.inheriting_annotation

        def buffered(preference, option):
            obj = self.get_font(preference, option)
            if (preference, option) == (1, 206):
                if point_edit:
                    obj.__dict__["changed"] = lambda value: value.native.update(CharHeight=0.005820833333333333)
                elif not style_edit:
                    obj.__dict__["changed"] = lambda value: value.native.update(CharHeightInPts=17 if height_edit else 14)
            return obj

        def commit(preference, option, obj):
            self.assertEqual((preference, option), (1, 206))
            self.native["linear"] = dict(obj.native)
            self.inherited = dict(obj.native)
            self.inherited_display.face = obj.native["TypeFaceName"]
            if height_edit and not style_edit:
                self.inherited_display.height = 0.005820833333333332 if point_edit else obj.native["CharHeight"]
                self.inherited_display.text = "1.57"
            return True

        self.extension.GetUserPreferenceTextFormat.side_effect = buffered
        self.extension.SetUserPreferenceTextFormat.side_effect = commit
        return dict(scope="linear", field="typeface", value="Arial", expected_fonts=before,
                    expected_linear=font_snapshot(self.native["linear"]))

    def test_linear_switch_single_setter_and_result_contract(self):
        params = self.prepare_linear_write()
        args = build_parser().parse_args([
            "document", "font-scope-set", "linear", "typeface", '"Arial"',
            "--if-fonts", json.dumps(params["expected_fonts"]), "--if-linear", json.dumps(params["expected_linear"]),
            "--document", self.entry.document_id, "--if-update-stamp", "7", "--lease", self.lease["lease_id"], "--json",
        ])
        self.assertEqual(_typed_operation(args)[1], params)
        no_op = self.operation("document.font-scope-set", dict(params, value="Century Gothic"))
        self.assertTrue(no_op["ok"], no_op)
        validate_operation_result("document.font-scope-set", no_op)
        self.assertFalse(no_op["changed"])
        self.assert_no_mutation()
        result = self.operation("document.font-scope-set", params)
        self.assertTrue(result["ok"], result)
        validate_operation_result("document.font-scope-set", result)
        self.assertEqual(result["before"], result["fonts"])
        self.assertEqual(result["linear"], {**params["expected_linear"], "typeface": "Arial", "height_points": 14})
        self.assertEqual(result["linear"], result["observed_linear"])
        self.assertEqual(result["document"]["update_stamp"], 7)
        self.assertTrue(result["document"]["modified"])
        self.document.SetSaveFlag.assert_called_once()
        self.extension.SetUserPreferenceTextFormat.assert_called_once()
        self.app.ActivateDoc3.assert_not_called()
        for invalid in (dict(no_op, observed_linear=no_op["linear"]), dict(no_op, observed_fonts=no_op["fonts"]),
                        dict(result, document={**result["document"], "type": 1}),
                        dict(result, general_table=result["linear"]),
                        dict(result, linear={**result["linear"], "height_points": 15}),
                        dict(result, observed_linear=result["before_linear"])):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result("document.font-scope-set", invalid)

    def test_linear_height_mm_supported_direction_and_zero_write_endpoints(self):
        params = dict(self.prepare_linear_write(height_edit=True), field="height_mm", value=4.5)
        args = build_parser().parse_args([
            "document", "font-scope-set", "linear", "height_mm", "4.5",
            "--if-fonts", json.dumps(params["expected_fonts"]), "--if-linear", json.dumps(params["expected_linear"]),
            "--document", self.entry.document_id, "--if-update-stamp", "7", "--lease", self.lease["lease_id"], "--json",
        ])
        self.assertEqual(_typed_operation(args)[1], params)
        same = self.operation("document.font-scope-set", dict(params, value=3.5))
        self.assertTrue(same["ok"], same)
        self.assertFalse(same["changed"])
        validate_operation_result("document.font-scope-set", same)
        self.assert_no_mutation()
        result = self.operation("document.font-scope-set", params)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["before"], result["fonts"])
        self.assertEqual(result["linear"], {**params["expected_linear"], "height_mm": 4.5, "height_points": 17})
        validate_operation_result("document.font-scope-set", result)
        self.assertEqual([write for obj in self.objects for write in obj.writes], [("CharHeight", 0.0045)])
        self.inheriting_annotation.GetSpecificAnnotation().GetDimension2(0).GetSystemValue2.assert_called_with("")
        params["expected_linear"] = result["linear"]
        same = self.operation("document.font-scope-set", params)
        self.assertTrue(same["ok"], same)
        self.assertFalse(same["changed"])
        validate_operation_result("document.font-scope-set", same)
        self.modified = False
        refused = self.operation("document.font-scope-set", dict(params, value=3.5))
        self.assertEqual(refused["error"]["type"], "DocumentFontScopeNotCalibrated")
        self.extension.SetUserPreferenceTextFormat.assert_called_once()
        self.document.SetSaveFlag.assert_called_once()
        newer = dict(result["linear"], height_points=18)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result("document.font-scope-set", dict(result, linear=newer, observed_linear=newer))

    def test_linear_height_mm_unmeasured_persistent_inputs_fail_before_assignment(self):
        params = dict(self.prepare_linear_write(height_edit=True), field="height_mm", value=4.5)
        display = self.inheriting_annotation.GetSpecificAnnotation()
        for target, name, value in (
            (display.GetDimension2(0), "GetSystemValue2", lambda config: 0.04),
            (self.document, "GetUnits", lambda: (3, 1, 8, 3, 0)),
            (display, "GetText", lambda part: " mm"),
            (display, "GetOverride", lambda: True),
            (display, "GetPrimaryPrecision2", lambda: 3),
            (self.inherited_display, "text", "\t1.57 "),
        ):
            with self.subTest(name=name), patch.object(target, name, value):
                result = self.operation("document.font-scope-set", params)
                self.assertEqual(result["error"]["type"], "DocumentFontScopeNotCalibrated")
                self.assertEqual(result["mutation"], dict(attempted=False, may_have_changed=False))
        self.assert_no_mutation()

    def test_linear_height_mm_rejects_post_setter_display_and_logical_drift(self):
        for drift in ("display", "logical"):
            with self.subTest(drift=drift):
                params = dict(self.prepare_linear_write(height_edit=True), field="height_mm", value=4.5)
                display = self.inheriting_annotation.GetSpecificAnnotation()
                native_setter = self.extension.SetUserPreferenceTextFormat.side_effect

                def commit(*args):
                    native_setter(*args)
                    if drift == "display":
                        self.inherited_display.text = "1.57 "
                    else:
                        display.GetText = lambda part: "logical drift"
                    return True

                self.extension.SetUserPreferenceTextFormat.side_effect = commit
                result = self.operation("document.font-scope-set", params)
                self.assertFalse(result["ok"], result)
                self.assertIn("persistent dimension" if drift == "logical" else "display text",
                              result["error"]["message"])
                self.assertEqual(result["mutation"], dict(attempted=True, may_have_changed=True))
                self.document.SetSaveFlag.assert_not_called()
                validate_operation_result("document.font-scope-set", result)

    def test_linear_point_height_changes_mode_and_keeps_display_independent(self):
        params = dict(self.prepare_linear_write(point_edit=True), field="height_points", value=22)
        args = build_parser().parse_args([
            "document", "font-scope-set", "linear", "height_points", "22",
            "--if-fonts", json.dumps(params["expected_fonts"]), "--if-linear", json.dumps(params["expected_linear"]),
            "--document", self.entry.document_id, "--if-update-stamp", "7", "--lease", self.lease["lease_id"], "--json",
        ])
        self.assertEqual(_typed_operation(args)[1], params)
        context = dict(document_id=self.entry.document_id, expected_update_stamp=7, lease_id=self.lease["lease_id"])
        for invalid in (21, 23, 22.0, True):
            with self.assertRaises(ValueError):
                validate_operation_request("document.font-scope-set", dict(params, value=invalid), **context)
        result = self.operation("document.font-scope-set", params)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["changed"])
        self.assertEqual(result["before"], result["fonts"])
        self.assertEqual([write for obj in self.objects for write in obj.writes], [("CharHeightInPts", 22)])
        self.assertEqual(self.extension.SetUserPreferenceTextFormat.call_args.args[:2], (1, 206))
        self.assertEqual((self.inherited["CharHeight"], self.inherited_display.height, self.inherited_display.text),
                         (0.005820833333333333, 0.005820833333333332, "1.57"))
        self.assertEqual(result["linear"], {**params["expected_linear"], "height_mode": "points",
                                            "height_mm": 0.005820833333333333 * 1000, "height_points": 22})
        validate_operation_result("document.font-scope-set", result)
        params["expected_linear"] = result["linear"]
        same = self.operation("document.font-scope-set", params)
        self.assertTrue(same["ok"], same)
        self.assertFalse(same["changed"])
        validate_operation_result("document.font-scope-set", same)
        for field, value in (("height_mm", 3.5), ("height_mm", 4.5), ("typeface", "Arial")):
            refused = self.operation("document.font-scope-set", dict(params, field=field, value=value))
            self.assertEqual(refused["error"]["type"], "DocumentFontScopeNotCalibrated")
            self.assertEqual(refused["mutation"], {"attempted": False, "may_have_changed": False})
        self.extension.SetUserPreferenceTextFormat.assert_called_once()
        self.document.SetSaveFlag.assert_called_once()
        for drift in ({"height_points": 13}, {"height_mode": "millimeters"}, {"height_mm": 5.82}):
            forged = {**result["linear"], **drift}
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result("document.font-scope-set", dict(result, linear=forged, observed_linear=forged))

    def test_linear_point_height_other_start_profiles_and_cas_fail_before_mutation(self):
        params = dict(self.prepare_linear_write(point_edit=True), field="height_points", value=22)
        for unmeasured in (dict(CharHeight=0.0045, CharHeightInPts=17), dict(CharHeightInPts=22),
                           dict(CharHeight=0.0058, CharHeightInPts=22, IsHeightSpecifiedInPts=True)):
            with self.subTest(unmeasured=unmeasured), patch.dict(self.native["linear"], unmeasured), \
                    patch.dict(self.inherited, unmeasured):
                case = dict(params, expected_linear=font_snapshot(self.native["linear"]))
                refused = self.operation("document.font-scope-set", case)
                self.assertEqual(refused["error"]["type"], "DocumentFontScopeNotCalibrated")
                self.assertEqual(refused["mutation"], {"attempted": False, "may_have_changed": False})
        legacy = deepcopy(params["expected_fonts"])
        legacy["dimensions"]["bold"] = not legacy["dimensions"]["bold"]
        for bad in (dict(params, expected_fonts=legacy),
                    dict(params, expected_linear={**params["expected_linear"], "bold": True})):
            refused = self.operation("document.font-scope-set", bad)
            self.assertEqual(refused["error"]["type"], "DocumentFontScopeConflict")
            self.assertEqual(refused["mutation"], {"attempted": False, "may_have_changed": False})
        self.assert_no_mutation()

    def test_linear_point_height_rejects_drift_in_each_native_witness(self):
        for drift in ("default", "annotation", "display_height", "display_text", "logical", "local", "neighbor"):
            with self.subTest(drift=drift):
                params = dict(self.prepare_linear_write(point_edit=True), field="height_points", value=22)
                native_setter = self.extension.SetUserPreferenceTextFormat.side_effect

                def commit(*args):
                    native_setter(*args)
                    if drift == "default":
                        self.native["linear"]["CharHeight"] = 0.005820833333333332
                    elif drift == "annotation":
                        self.inherited["CharHeight"] = 0.005820833333333332
                    elif drift == "display_height":
                        self.inherited_display.height = 0.005820833333333333
                    elif drift == "display_text":
                        self.inherited_display.text = "1.57 "
                    elif drift == "logical":
                        self.inheriting_annotation.GetSpecificAnnotation().GetText = lambda member: " mm"
                    elif drift == "local":
                        self.local["Italic"] = True
                    else:
                        self.native["general_table"]["Italic"] = True
                    return True

                self.extension.SetUserPreferenceTextFormat.side_effect = commit
                refused = self.operation("document.font-scope-set", params)
                self.assertFalse(refused["ok"], refused)
                self.assertEqual(refused["mutation"], {"attempted": True, "may_have_changed": True})
                self.document.SetSaveFlag.assert_not_called()
                validate_operation_result("document.font-scope-set", refused)

    def test_linear_bold_via_cli_preserves_exact_display_and_supports_same_values(self):
        request = dict(self.prepare_linear_write(style_edit=True), field="bold", value=True)
        args = build_parser().parse_args([
            "document", "font-scope-set", "linear", "bold", "true",
            "--if-fonts", json.dumps(request["expected_fonts"]), "--if-linear", json.dumps(request["expected_linear"]),
            "--document", self.entry.document_id, "--if-update-stamp", "7", "--lease", self.lease["lease_id"], "--json",
        ])
        self.assertEqual(_typed_operation(args)[1], request)
        context = dict(document_id=self.entry.document_id, expected_update_stamp=7, lease_id=self.lease["lease_id"])
        for invalid in (1, 0, "true"):
            with self.assertRaises(ValueError):
                validate_operation_request("document.font-scope-set", dict(request, value=invalid), **context)
        initial = self.operation("document.font-scope-set", dict(request, value=False))
        self.assertTrue(initial["ok"], initial)
        self.assertFalse(initial["changed"])
        validate_operation_result("document.font-scope-set", initial)
        self.assert_no_mutation()

        local = deepcopy(self.local)
        result = self.operation("document.font-scope-set", request)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["changed"])
        final = dict(request["expected_linear"], bold=True)
        self.assertEqual(result["linear"], final)
        self.assertEqual(result["before"], result["fonts"])
        self.assertEqual(self.local, local)
        self.assertEqual((self.inherited_display.text, self.inherited_display.height), (" 1.57 ", 0.0035))
        self.assertEqual([write for obj in self.objects for write in obj.writes], [("Bold", True)])
        self.assertEqual(self.extension.SetUserPreferenceTextFormat.call_args.args[:2], (1, 206))
        validate_operation_result("document.font-scope-set", result)
        matching = self.operation("document.font-scope-set", dict(request, expected_linear=final))
        self.assertTrue(matching["ok"], matching)
        self.assertFalse(matching["changed"])
        validate_operation_result("document.font-scope-set", matching)
        self.modified = False
        for field, value in (("bold", False), ("height_mm", 4.5), ("height_points", 22), ("typeface", "Arial")):
            refused = self.operation("document.font-scope-set", dict(request, field=field, value=value, expected_linear=final))
            self.assertEqual(refused["error"]["type"], "DocumentFontScopeNotCalibrated")
            self.assertEqual(refused["mutation"], {"attempted": False, "may_have_changed": False})
        self.extension.SetUserPreferenceTextFormat.assert_called_once()
        self.document.SetSaveFlag.assert_called_once()
        for drift in ({"height_points": 14}, {"height_mode": "points"}, {"italic": True}):
            invalid = dict(final, **drift)
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result("document.font-scope-set", dict(result, linear=invalid, observed_linear=invalid))

    def test_linear_bold_requires_separate_cas_and_measured_persistent_profile(self):
        request = dict(self.prepare_linear_write(style_edit=True), field="bold", value=True)
        changed = deepcopy(request["expected_fonts"])
        changed["dimensions"]["bold"] = not changed["dimensions"]["bold"]
        for invalid in (dict(request, expected_fonts=changed),
                        dict(request, expected_linear={**request["expected_linear"], "bold": True})):
            refused = self.operation("document.font-scope-set", invalid)
            self.assertEqual(refused["error"]["type"], "DocumentFontScopeConflict")
            self.assertEqual(refused["mutation"], {"attempted": False, "may_have_changed": False})
        display = self.inheriting_annotation.GetSpecificAnnotation()
        for obj, key, value in ((display.GetDimension2(0), "GetSystemValue2", lambda configuration: 0.04),
                                (display, "GetPrimaryPrecision2", lambda: 3),
                                (display, "GetText", lambda member: "mm"),
                                (self.inherited_display, "text", "1.57")):
            with self.subTest(key=key), patch.object(obj, key, value):
                refused = self.operation("document.font-scope-set", request)
                self.assertEqual(refused["error"]["type"], "DocumentFontScopeNotCalibrated")
                self.assertEqual(refused["mutation"], {"attempted": False, "may_have_changed": False})
        self.assert_no_mutation()

    def test_linear_bold_rejects_raw_height_text_and_persistent_drift_after_setter(self):
        for drift in ("inactive", "fragment", "logical", "precision", "local", "neighbor"):
            with self.subTest(drift=drift):
                request = dict(self.prepare_linear_write(style_edit=True), field="bold", value=True)
                native_setter = self.extension.SetUserPreferenceTextFormat.side_effect

                def commit(*args):
                    native_setter(*args)
                    display = self.inheriting_annotation.GetSpecificAnnotation()
                    if drift == "inactive":
                        self.native["linear"]["CharHeightInPts"] = 14
                    elif drift == "fragment":
                        self.inherited_display.text = "1.57"
                    elif drift == "logical":
                        display.GetText = lambda member: " mm"
                    elif drift == "precision":
                        display.GetPrimaryPrecision2 = lambda: 3
                    elif drift == "local":
                        self.local["Italic"] = True
                    else:
                        self.native["general_table"]["Italic"] = True
                    return True

                self.extension.SetUserPreferenceTextFormat.side_effect = commit
                refused = self.operation("document.font-scope-set", request)
                self.assertFalse(refused["ok"], refused)
                self.assertEqual(refused["mutation"], {"attempted": True, "may_have_changed": True})
                self.document.SetSaveFlag.assert_not_called()
                validate_operation_result("document.font-scope-set", refused)

    def test_linear_italic_via_cli_preserves_exact_display_and_supports_same_values(self):
        request = dict(self.prepare_linear_write(style_edit=True), field="italic", value=True)
        args = build_parser().parse_args([
            "document", "font-scope-set", "linear", "italic", "true",
            "--if-fonts", json.dumps(request["expected_fonts"]), "--if-linear", json.dumps(request["expected_linear"]),
            "--document", self.entry.document_id, "--if-update-stamp", "7", "--lease", self.lease["lease_id"], "--json",
        ])
        self.assertEqual(_typed_operation(args)[1], request)
        context = dict(document_id=self.entry.document_id, expected_update_stamp=7, lease_id=self.lease["lease_id"])
        for invalid in (1, 0, "true"):
            with self.assertRaises(ValueError):
                validate_operation_request("document.font-scope-set", dict(request, value=invalid), **context)
        initial = self.operation("document.font-scope-set", dict(request, value=False))
        self.assertTrue(initial["ok"], initial)
        self.assertFalse(initial["changed"])
        validate_operation_result("document.font-scope-set", initial)
        self.assert_no_mutation()

        local = deepcopy(self.local)
        result = self.operation("document.font-scope-set", request)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["changed"])
        final = dict(request["expected_linear"], italic=True)
        self.assertEqual(result["linear"], final)
        self.assertEqual(result["before"], result["fonts"])
        self.assertEqual(self.local, local)
        self.assertEqual((self.inherited_display.text, self.inherited_display.height), (" 1.57 ", 0.0035))
        self.assertEqual([write for obj in self.objects for write in obj.writes], [("Italic", True)])
        self.assertEqual(self.extension.SetUserPreferenceTextFormat.call_args.args[:2], (1, 206))
        validate_operation_result("document.font-scope-set", result)
        matching = self.operation("document.font-scope-set", dict(request, expected_linear=final))
        self.assertTrue(matching["ok"], matching)
        self.assertFalse(matching["changed"])
        validate_operation_result("document.font-scope-set", matching)
        self.modified = False
        for field, value in (("italic", False), ("height_mm", 4.5), ("height_points", 22), ("typeface", "Arial")):
            refused = self.operation("document.font-scope-set", dict(request, field=field, value=value, expected_linear=final))
            self.assertEqual(refused["error"]["type"], "DocumentFontScopeNotCalibrated")
            self.assertEqual(refused["mutation"], {"attempted": False, "may_have_changed": False})
        self.extension.SetUserPreferenceTextFormat.assert_called_once()
        self.document.SetSaveFlag.assert_called_once()
        for drift in ({"height_points": 14}, {"height_mode": "points"}, {"bold": True}):
            invalid = dict(final, **drift)
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result("document.font-scope-set", dict(result, linear=invalid, observed_linear=invalid))

    def test_linear_decorations_preserve_display_and_allow_only_single_enable(self):
        for field, member in (("underline", "Underline"), ("strikeout", "Strikeout")):
            with self.subTest(field=field):
                self.modified = False
                self.objects.clear()
                self.document.SetSaveFlag.reset_mock()
                self.extension.SetUserPreferenceTextFormat.reset_mock()
                request = dict(self.prepare_linear_write(style_edit=True), field=field, value=True)
                args = build_parser().parse_args([
                    "document", "font-scope-set", "linear", field, "true",
                    "--if-fonts", json.dumps(request["expected_fonts"]), "--if-linear", json.dumps(request["expected_linear"]),
                    "--document", self.entry.document_id, "--if-update-stamp", "7", "--lease", self.lease["lease_id"], "--json",
                ])
                self.assertEqual(_typed_operation(args)[1], request)
                context = dict(document_id=self.entry.document_id, expected_update_stamp=7, lease_id=self.lease["lease_id"])
                for invalid in (1, 0, "true"):
                    with self.assertRaises(ValueError):
                        validate_operation_request("document.font-scope-set", dict(request, value=invalid), **context)
                initial = self.operation("document.font-scope-set", dict(request, value=False))
                self.assertTrue(initial["ok"], initial)
                self.assertFalse(initial["changed"])
                validate_operation_result("document.font-scope-set", initial)
                self.assert_no_mutation()

                local = deepcopy(self.local)
                result = self.operation("document.font-scope-set", request)
                self.assertTrue(result["ok"], result)
                self.assertTrue(result["changed"])
                final = dict(request["expected_linear"], **{field: True})
                self.assertEqual(result["linear"], final)
                self.assertEqual(result["before"], result["fonts"])
                self.assertEqual(self.local, local)
                self.assertEqual((self.inherited_display.text, self.inherited_display.height), (" 1.57 ", 0.0035))
                self.assertEqual([write for obj in self.objects for write in obj.writes], [(member, True)])
                self.assertEqual(self.extension.SetUserPreferenceTextFormat.call_args.args[:2], (1, 206))
                validate_operation_result("document.font-scope-set", result)
                matching = self.operation("document.font-scope-set", dict(request, expected_linear=final))
                self.assertTrue(matching["ok"], matching)
                self.assertFalse(matching["changed"])
                validate_operation_result("document.font-scope-set", matching)
                self.modified = False
                for rejected_field, value in ((field, False), ("height_mm", 4.5), ("height_points", 22), ("typeface", "Arial")):
                    refused = self.operation("document.font-scope-set", dict(request, field=rejected_field, value=value, expected_linear=final))
                    self.assertEqual(refused["error"]["type"], "DocumentFontScopeNotCalibrated")
                    self.assertEqual(refused["mutation"], {"attempted": False, "may_have_changed": False})
                self.extension.SetUserPreferenceTextFormat.assert_called_once()
                self.document.SetSaveFlag.assert_called_once()
                for drift in ({"height_points": 14}, {"height_mode": "points"}, {"bold": True}):
                    invalid = dict(final, **drift)
                    with self.assertRaises(OperationResultInvalid):
                        validate_operation_result("document.font-scope-set", dict(result, linear=invalid, observed_linear=invalid))

    def test_linear_italic_requires_separate_cas_and_measured_persistent_profile(self):
        request = dict(self.prepare_linear_write(style_edit=True), field="italic", value=True)
        changed = deepcopy(request["expected_fonts"])
        changed["dimensions"]["italic"] = not changed["dimensions"]["italic"]
        for invalid in (dict(request, expected_fonts=changed),
                        dict(request, expected_linear={**request["expected_linear"], "italic": True})):
            refused = self.operation("document.font-scope-set", invalid)
            self.assertEqual(refused["error"]["type"], "DocumentFontScopeConflict")
            self.assertEqual(refused["mutation"], {"attempted": False, "may_have_changed": False})
        display = self.inheriting_annotation.GetSpecificAnnotation()
        for obj, key, value in ((display.GetDimension2(0), "GetSystemValue2", lambda configuration: 0.04),
                                (display, "GetPrimaryPrecision2", lambda: 3),
                                (display, "GetText", lambda member: "mm"),
                                (self.inherited_display, "text", "1.57")):
            with self.subTest(key=key), patch.object(obj, key, value):
                refused = self.operation("document.font-scope-set", request)
                self.assertEqual(refused["error"]["type"], "DocumentFontScopeNotCalibrated")
                self.assertEqual(refused["mutation"], {"attempted": False, "may_have_changed": False})
        self.assert_no_mutation()

    def test_linear_italic_rejects_raw_height_text_and_persistent_drift_after_setter(self):
        for drift in ("inactive", "fragment", "logical", "precision", "local", "neighbor"):
            with self.subTest(drift=drift):
                request = dict(self.prepare_linear_write(style_edit=True), field="italic", value=True)
                native_setter = self.extension.SetUserPreferenceTextFormat.side_effect

                def commit(*args):
                    native_setter(*args)
                    display = self.inheriting_annotation.GetSpecificAnnotation()
                    if drift == "inactive":
                        self.native["linear"]["CharHeightInPts"] = 14
                    elif drift == "fragment":
                        self.inherited_display.text = "1.57"
                    elif drift == "logical":
                        display.GetText = lambda member: " mm"
                    elif drift == "precision":
                        display.GetPrimaryPrecision2 = lambda: 3
                    elif drift == "local":
                        self.local["Bold"] = True
                    else:
                        self.native["general_table"]["Bold"] = True
                    return True

                self.extension.SetUserPreferenceTextFormat.side_effect = commit
                refused = self.operation("document.font-scope-set", request)
                self.assertFalse(refused["ok"], refused)
                self.assertEqual(refused["mutation"], {"attempted": True, "may_have_changed": True})
                self.document.SetSaveFlag.assert_not_called()
                validate_operation_result("document.font-scope-set", refused)

    def test_linear_refusals_before_any_assignment(self):
        params = self.prepare_linear_write()
        changed = deepcopy(params["expected_fonts"])
        changed["dimensions"]["bold"] = True
        for invalid in (dict(params, expected_fonts=changed),
                        dict(params, expected_linear={**params["expected_linear"], "bold": True})):
            result = self.operation("document.font-scope-set", invalid)
            self.assertEqual(result["error"]["type"], "DocumentFontScopeConflict", result)
            validate_operation_result("document.font-scope-set", result)
        for target, member, value in (
            (self.document, "IsOpenedReadOnly", lambda: True),
            (self.document, "IsDetailingMode", lambda: True),
            (self.app, "ActiveDoc", self.front),
            (self.inheriting_annotation.GetSpecificAnnotation(), "Type2", 12),
            (self.local_annotation, "GetUseDocTextFormat", lambda slot: True),
            (self.local_annotation.GetSpecificAnnotation(), "GetAnnotation", lambda: self.inheriting_annotation),
            (self.extension, "NeedsRebuild2", 1),
            (self.inherited_display, "height", 0.004),
            (self, "modified", True),
        ):
            with self.subTest(member=member), patch.object(target, member, value):
                result = self.operation("document.font-scope-set", params)
                self.assertFalse(result["ok"], result)
                self.assertEqual(result["mutation"], dict(attempted=False, may_have_changed=False))
        self.assert_no_mutation()

    def test_linear_rejects_boolean_native_counts_and_dimension_type(self):
        params = self.prepare_linear_write()
        annotation = self.inheriting_annotation
        display = annotation.GetSpecificAnnotation()
        for target, member, value in (
            (self.document, "GetSheetCount", lambda: True),
            (annotation, "GetTextFormatCount", lambda: True),
            (display, "GetDisplayData", lambda: SimpleNamespace(GetTextCount=lambda: True)),
            (display, "GetDimension2", lambda slot: SimpleNamespace(GetType=lambda: False)),
        ):
            with self.subTest(member=member), patch.object(target, member, value):
                result = self.operation("document.font-scope-set", params)
                self.assertFalse(result["ok"], result)
                self.assertEqual(result["error"]["type"], "DocumentFontScopeNotCalibrated")
                self.assertEqual(result["mutation"], dict(attempted=False, may_have_changed=False))
        self.assert_no_mutation()

    def test_linear_first_error_survives_post_setter_display_and_local_drift(self):
        params = self.prepare_linear_write()
        native_setter = self.extension.SetUserPreferenceTextFormat.side_effect

        def commit(*args):
            native_setter(*args)
            self.local["CharHeight"] += 1e-7
            return True

        self.extension.SetUserPreferenceTextFormat.side_effect = commit
        result = self.operation("document.font-scope-set", params)
        self.assertFalse(result["ok"], result)
        self.assertIn("local dimension override", result["error"]["message"])
        self.assertEqual(result["mutation"], dict(attempted=True, may_have_changed=True))
        self.assertEqual(result["observed_linear"]["typeface"], "Arial")
        self.document.SetSaveFlag.assert_not_called()
        validate_operation_result("document.font-scope-set", result)

    def test_linear_rebuild_requested_by_setter_is_a_partial_failure(self):
        params = self.prepare_linear_write()
        native_setter = self.extension.SetUserPreferenceTextFormat.side_effect

        def commit(*args):
            native_setter(*args)
            self.extension.NeedsRebuild2 = 1
            return True

        self.extension.SetUserPreferenceTextFormat.side_effect = commit
        result = self.operation("document.font-scope-set", params)
        self.assertFalse(result["ok"], result)
        self.assertIn("pending rebuild", result["error"]["message"])
        self.assertEqual(result["mutation"], dict(attempted=True, may_have_changed=True))
        self.document.SetSaveFlag.assert_not_called()
        validate_operation_result("document.font-scope-set", result)

    def test_linear_sdk_and_mcp_forward_only_the_linear_cas(self):
        from swcli.mcp import DaemonBridge
        from swcli.sdk import Client

        params = self.prepare_linear_write()
        context = dict(document_id=self.entry.document_id, expected_update_stamp=7, lease_id=self.lease["lease_id"])
        for invalid in (dict(params, expected_general_table=params["expected_linear"]),
                        dict(params, scope="notes"), dict(params, field="height_points", value=21)):
            with self.assertRaises(ValueError):
                validate_operation_request("document.font-scope-set", invalid, **context)

        def wire(operation, parameters, **kwargs):
            return dict(api_version="swcli/v1", duration_ms=0.0, result={"ok": True}, success=True,
                        request_id=kwargs["request_id"])

        with patch("swcli.sdk.client.call_daemon", side_effect=wire) as transport, \
                patch("swcli.sdk.client.validate_operation_result"):
            Client(session_id="writer").document.font_scope_set(**params, **context)
            self.assertEqual(transport.call_args.args, ("document.font-scope-set", params))
        with patch("swcli.mcp.call_daemon", side_effect=wire) as transport:
            reply = DaemonBridge(endpoint="127.0.0.1:18495").call("execute", dict(
                operation="document.font-scope-set", parameters=params, session_id="writer", **context))
            self.assertTrue(reply["success"], reply)
            self.assertEqual(transport.call_args.args, ("document.font-scope-set", params))

    def prepare_general_height_edit(self, *, point_mode=False):
        before = self.prepare_general_write()
        self.constants.update(swDetailingDimensionTextFormat=1, swDetailingLinearDimension=206)
        # Keep the legacy dimensions preference mapped to the real symbolic ID.
        self.pairs = {pair: scope for pair, scope in self.pairs.items() if scope != "dimensions"}
        self.pairs[1, self.constants["swDetailingDimension"]] = "dimensions"
        self.pairs[1, 206] = "linear"
        self.native["linear"] = deepcopy(self.native["dimensions"])
        self.extension.NeedsRebuild2 = 0
        get_font = self.extension.GetUserPreferenceTextFormat.side_effect

        def buffered(preference, option):
            obj = get_font(preference, option)
            if (preference, option) == (7, 0):
                obj.__dict__["changed"] = (lambda value: value.native.update(CharHeight=0.005820833333333333)
                                           if point_mode else value.native.update(CharHeightInPts=17))
            return obj

        self.extension.GetUserPreferenceTextFormat.side_effect = buffered
        return before

    def test_general_height_mm_via_real_parser_keeps_four_fonts_and_local_unchanged(self):
        before = self.prepare_general_height_edit()
        params = self.general_request(before, field="height_mm", value=4.5)
        args = build_parser().parse_args([
            "document", "font-scope-set", "general_table", "height_mm", "4.5",
            "--if-fonts", json.dumps(before), "--if-general-table", json.dumps(params["expected_general_table"]),
            "--document", self.entry.document_id, "--if-update-stamp", "7", "--lease", self.lease["lease_id"], "--json",
        ])
        self.assertEqual(_typed_operation(args)[1], params)
        local, linear = deepcopy(self.local), deepcopy(self.native["linear"])
        same = self.operation("document.font-scope-set", dict(params, value=3.5))
        self.assertTrue(same["ok"], same)
        self.assertFalse(same["changed"])
        validate_operation_result("document.font-scope-set", same)
        self.assert_no_mutation()
        written = self.operation("document.font-scope-set", params)
        self.assertTrue(written["ok"], written)
        self.assertTrue(written["document"]["modified"])
        validate_operation_result("document.font-scope-set", written)
        self.assertEqual(written["before"], written["fonts"])
        final = written["general_table"]
        self.assertEqual((final["typeface"], final["height_mm"], final["height_points"], final["height_mode"]),
                         ("Century Gothic", 4.5, 17, "millimeters"))
        self.assertEqual(self.local, local)
        self.assertEqual(self.native["linear"], linear)
        self.assertEqual([write for obj in self.objects for write in obj.writes], [("CharHeight", 0.0045)])
        self.assertEqual(self.extension.SetUserPreferenceTextFormat.call_args.args[:2], (7, 0))
        post = self.operation("document.font-scope-set", self.general_request(before, field="height_mm", value=4.5))
        self.assertTrue(post["ok"], post)
        self.assertFalse(post["changed"])
        validate_operation_result("document.font-scope-set", post)
        self.modified = False
        reverse = self.operation("document.font-scope-set", self.general_request(before, field="height_mm", value=3.5))
        self.assertEqual(reverse["error"]["type"], "DocumentFontScopeNotCalibrated")
        self.extension.SetUserPreferenceTextFormat.assert_called_once()
        self.document.SetSaveFlag.assert_called_once()
        for variant in (dict(final, height_points=16), dict(final, height_mode="points"), dict(final, typeface="Arial")):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result("document.font-scope-set", dict(
                    written, general_table=variant, observed_general_table=variant))

    def test_general_height_mm_preflight_rejects_dirty_unsupported_and_stale_inputs(self):
        before = self.prepare_general_height_edit()
        params = self.general_request(before, field="height_mm", value=4.5)
        context = dict(document_id=self.entry.document_id, expected_update_stamp=7, lease_id=self.lease["lease_id"])
        for variant in (dict(params, value=4.0), dict(params, value=True),
                        dict(params, field="height_points", value=21), dict(params, field="underline", value=1)):
            with self.assertRaises(ValueError):
                validate_operation_request("document.font-scope-set", variant, **context)
        wrong_legacy = deepcopy(before)
        wrong_legacy["tables"]["bold"] = True
        wrong_general = dict(params["expected_general_table"], bold=True)
        for variant in (dict(params, expected_fonts=wrong_legacy), dict(params, expected_general_table=wrong_general)):
            refused = self.operation("document.font-scope-set", variant)
            self.assertEqual(refused["error"]["type"], "DocumentFontScopeConflict")
            self.assertEqual(refused["mutation"], dict(attempted=False, may_have_changed=False))
        for obj, member, value in ((self.document, "IsOpenedReadOnly", lambda: True),
                                   (self, "modified", True), (self.extension, "NeedsRebuild2", 1)):
            with self.subTest(member=member), patch.object(obj, member, value):
                refused = self.operation("document.font-scope-set", params)
                self.assertFalse(refused["ok"], refused)
                self.assertEqual(refused["mutation"], dict(attempted=False, may_have_changed=False))
        self.assert_no_mutation()

    def test_general_point_height_via_parser_and_same_target(self):
        before = self.prepare_general_height_edit(point_mode=True)
        params = self.general_request(before, field="height_points", value=22)
        args = build_parser().parse_args([
            "document", "font-scope-set", "general_table", "height_points", "22",
            "--if-fonts", json.dumps(before), "--if-general-table", json.dumps(params["expected_general_table"]),
            "--document", self.entry.document_id, "--if-update-stamp", "7", "--lease", self.lease["lease_id"], "--json",
        ])
        self.assertEqual(_typed_operation(args)[1], params)
        local, linear = deepcopy(self.local), deepcopy(self.native["linear"])
        written = self.operation("document.font-scope-set", params)
        self.assertTrue(written["ok"], written)
        self.assertTrue(written["changed"])
        final = written["general_table"]
        self.assertEqual((final["height_mode"], final["height_points"], final["height_mm"]),
                         ("points", 22, 0.005820833333333333 * 1000))
        self.assertEqual(written["before"], written["fonts"])
        self.assertEqual((self.local, self.native["linear"]), (local, linear))
        self.assertEqual([w for obj in self.objects for w in obj.writes], [("CharHeightInPts", 22)])
        self.assertEqual(self.extension.SetUserPreferenceTextFormat.call_args.args[:2], (7, 0))
        validate_operation_result("document.font-scope-set", written)

        same = self.operation("document.font-scope-set", self.general_request(before, field="height_points", value=22))
        self.assertTrue(same["ok"], same)
        self.assertFalse(same["changed"])
        validate_operation_result("document.font-scope-set", same)
        for request in (self.general_request(before, field="height_mm", value=3.5),
                        self.general_request(before, field="typeface", value="Arial")):
            refused = self.operation("document.font-scope-set", request)
            self.assertEqual(refused["error"]["type"], "DocumentFontScopeNotCalibrated")
            self.assertEqual(refused["mutation"], {"attempted": False, "may_have_changed": False})
        self.extension.SetUserPreferenceTextFormat.assert_called_once()
        self.document.SetSaveFlag.assert_called_once()

        for forged in (dict(final, height_mode="millimeters"), dict(final, height_mm=5.8),
                       dict(final, height_points=23), dict(final, typeface="Arial")):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result("document.font-scope-set", dict(
                    written, general_table=forged, observed_general_table=forged))
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result("document.font-scope-set", dict(
                same, before_general_table=params["expected_general_table"], general_table=params["expected_general_table"]))

    def test_general_point_edit_rejects_other_native_profiles_before_assignment(self):
        before = self.prepare_general_height_edit(point_mode=True)
        for overrides in (dict(CharHeight=0.0045, CharHeightInPts=17),
                          dict(CharHeightInPts=22), dict(TypeFaceName="Arial"),
                          dict(CharHeight=0.0058, CharHeightInPts=22, IsHeightSpecifiedInPts=True)):
            with self.subTest(overrides=overrides), patch.dict(self.native["general_table"], overrides):
                params = self.general_request(before, field="height_points", value=22)
                refused = self.operation("document.font-scope-set", params)
                self.assertEqual(refused["error"]["type"], "DocumentFontScopeNotCalibrated")
                self.assertEqual(refused["mutation"], {"attempted": False, "may_have_changed": False})
        self.assert_no_mutation()

    def test_general_height_mm_partial_receipt_if_linear_neighbor_changes(self):
        before = self.prepare_general_height_edit()

        def changed_neighbor(*args):
            self.commit_general(*args)
            self.native["linear"]["Bold"] = True
            return True

        self.extension.SetUserPreferenceTextFormat.side_effect = changed_neighbor
        result = self.operation("document.font-scope-set", self.general_request(before, field="height_mm", value=4.5))
        self.assertFalse(result["ok"], result)
        self.assertIn("another document font default", result["error"]["message"])
        self.assertEqual(result["mutation"], dict(attempted=True, may_have_changed=True))
        validate_operation_result("document.font-scope-set", result)
        self.document.SetSaveFlag.assert_not_called()

    def test_general_bold_via_cli_single_setter_and_both_same_value_guards(self):
        before = self.prepare_general_height_edit()
        self.extension.GetUserPreferenceTextFormat.side_effect = self.get_font
        request = self.general_request(before, field="bold", value=True)
        args = build_parser().parse_args([
            "document", "font-scope-set", "general_table", "bold", "true",
            "--if-fonts", json.dumps(before), "--if-general-table", json.dumps(request["expected_general_table"]),
            "--document", self.entry.document_id, "--if-update-stamp", "7", "--lease", self.lease["lease_id"], "--json",
        ])
        self.assertEqual(_typed_operation(args)[1], request)
        context = dict(document_id=self.entry.document_id, expected_update_stamp=7, lease_id=self.lease["lease_id"])
        for invalid in (1, 0, "true"):
            with self.assertRaises(ValueError):
                validate_operation_request("document.font-scope-set", dict(request, value=invalid), **context)
        initial = self.operation("document.font-scope-set", dict(request, value=False))
        self.assertTrue(initial["ok"], initial)
        self.assertFalse(initial["changed"])
        validate_operation_result("document.font-scope-set", initial)
        self.assert_no_mutation()

        local, linear = deepcopy(self.local), deepcopy(self.native["linear"])
        result = self.operation("document.font-scope-set", request)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["changed"])
        validate_operation_result("document.font-scope-set", result)
        final = {**request["expected_general_table"], "bold": True}
        self.assertEqual(result["general_table"], final)
        self.assertEqual(result["before"], result["fonts"])
        self.assertEqual((self.local, self.native["linear"]), (local, linear))
        self.assertEqual([write for obj in self.objects for write in obj.writes], [("Bold", True)])
        self.assertEqual(self.extension.SetUserPreferenceTextFormat.call_args.args[:2], (7, 0))

        target = self.operation("document.font-scope-set", dict(request, expected_general_table=final))
        self.assertTrue(target["ok"], target)
        self.assertFalse(target["changed"])
        validate_operation_result("document.font-scope-set", target)
        self.modified = False
        reverse = self.operation("document.font-scope-set", dict(request, expected_general_table=final, value=False))
        self.assertEqual(reverse["error"]["type"], "DocumentFontScopeNotCalibrated")
        self.assertEqual(reverse["mutation"], {"attempted": False, "may_have_changed": False})
        self.extension.SetUserPreferenceTextFormat.assert_called_once()
        self.document.SetSaveFlag.assert_called_once()

        for edit in (dict(height_points=14), dict(height_mode="points"), dict(italic=True)):
            modified = {**final, **edit}
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result("document.font-scope-set", dict(
                    result, general_table=modified, observed_general_table=modified))
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result("document.font-scope-set", dict(
                result, before_general_table=final, general_table=request["expected_general_table"],
                observed_general_table=request["expected_general_table"]))

    def test_general_bold_native_cas_and_unmeasured_profiles_stop_before_write(self):
        before = self.prepare_general_height_edit()
        self.extension.GetUserPreferenceTextFormat.side_effect = self.get_font
        request = self.general_request(before, field="bold", value=True)
        changed = deepcopy(before)
        changed["tables"]["bold"] = not before["tables"]["bold"]
        for edit in (dict(expected_fonts=changed),
                     dict(expected_general_table={**request["expected_general_table"], "bold": True})):
            refused = self.operation("document.font-scope-set", dict(request, **edit))
            self.assertEqual(refused["error"]["type"], "DocumentFontScopeConflict")
            self.assertEqual(refused["mutation"], {"attempted": False, "may_have_changed": False})

        for overrides in (dict(TypeFaceName="Arial", CharHeightInPts=14),
                          dict(CharHeight=0.0045, CharHeightInPts=17),
                          dict(CharHeightInPts=22, IsHeightSpecifiedInPts=True),
                          dict(Italic=True)):
            with self.subTest(overrides=overrides), patch.dict(self.native["general_table"], overrides), \
                    patch.dict(self.table_format, overrides), patch.dict(self.left_format, overrides):
                invalid = self.general_request(before, field="bold", value=True)
                refused = self.operation("document.font-scope-set", invalid)
                self.assertEqual(refused["error"]["type"], "DocumentFontScopeNotCalibrated")
                self.assertEqual(refused["mutation"], {"attempted": False, "may_have_changed": False})
        self.assert_no_mutation()

    def test_general_bold_rejects_inactive_height_and_protected_native_drift(self):
        for changed in ("inactive_points", "linear", "local"):
            with self.subTest(changed=changed):
                before = self.prepare_general_height_edit()
                self.extension.GetUserPreferenceTextFormat.side_effect = self.get_font

                def commit(*args):
                    self.commit_general(*args)
                    if changed == "inactive_points":
                        for font in (self.native["general_table"], self.table_format, self.left_format):
                            font["CharHeightInPts"] = 14
                    elif changed == "linear":
                        self.native["linear"]["Italic"] = True
                    else:
                        self.local["Italic"] = True
                    return True

                self.extension.SetUserPreferenceTextFormat.side_effect = commit
                result = self.operation("document.font-scope-set", self.general_request(before, field="bold", value=True))
                self.assertFalse(result["ok"], result)
                self.assertEqual(result["mutation"], {"attempted": True, "may_have_changed": True})
                self.document.SetSaveFlag.assert_not_called()
                validate_operation_result("document.font-scope-set", result)

    def test_general_italic_via_cli_single_setter_and_both_same_value_guards(self):
        before = self.prepare_general_height_edit()
        self.extension.GetUserPreferenceTextFormat.side_effect = self.get_font
        request = self.general_request(before, field="italic", value=True)
        args = build_parser().parse_args([
            "document", "font-scope-set", "general_table", "italic", "true",
            "--if-fonts", json.dumps(before), "--if-general-table", json.dumps(request["expected_general_table"]),
            "--document", self.entry.document_id, "--if-update-stamp", "7", "--lease", self.lease["lease_id"], "--json",
        ])
        self.assertEqual(_typed_operation(args)[1], request)
        context = dict(document_id=self.entry.document_id, expected_update_stamp=7, lease_id=self.lease["lease_id"])
        for invalid in (1, 0, "true"):
            with self.assertRaises(ValueError):
                validate_operation_request("document.font-scope-set", dict(request, value=invalid), **context)
        initial = self.operation("document.font-scope-set", dict(request, value=False))
        self.assertTrue(initial["ok"], initial)
        self.assertFalse(initial["changed"])
        validate_operation_result("document.font-scope-set", initial)
        self.assert_no_mutation()

        local, linear = deepcopy(self.local), deepcopy(self.native["linear"])
        result = self.operation("document.font-scope-set", request)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["changed"])
        validate_operation_result("document.font-scope-set", result)
        final = {**request["expected_general_table"], "italic": True}
        self.assertEqual(result["general_table"], final)
        self.assertEqual(result["before"], result["fonts"])
        self.assertEqual((self.local, self.native["linear"]), (local, linear))
        self.assertEqual([write for obj in self.objects for write in obj.writes], [("Italic", True)])
        self.assertEqual(self.extension.SetUserPreferenceTextFormat.call_args.args[:2], (7, 0))

        target = self.operation("document.font-scope-set", dict(request, expected_general_table=final))
        self.assertTrue(target["ok"], target)
        self.assertFalse(target["changed"])
        validate_operation_result("document.font-scope-set", target)
        self.modified = False
        reverse = self.operation("document.font-scope-set", dict(request, expected_general_table=final, value=False))
        self.assertEqual(reverse["error"]["type"], "DocumentFontScopeNotCalibrated")
        self.assertEqual(reverse["mutation"], {"attempted": False, "may_have_changed": False})
        self.extension.SetUserPreferenceTextFormat.assert_called_once()
        self.document.SetSaveFlag.assert_called_once()

        for edit in (dict(height_points=14), dict(height_mode="points"), dict(bold=True)):
            modified = {**final, **edit}
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result("document.font-scope-set", dict(
                    result, general_table=modified, observed_general_table=modified))
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result("document.font-scope-set", dict(
                result, before_general_table=final, general_table=request["expected_general_table"],
                observed_general_table=request["expected_general_table"]))

    def test_general_decorations_are_independent_single_member_writes(self):
        for field, member in (("underline", "Underline"), ("strikeout", "Strikeout")):
            with self.subTest(field=field):
                self.modified = False
                before = self.prepare_general_height_edit()
                self.extension.GetUserPreferenceTextFormat.side_effect = self.get_font
                self.extension.SetUserPreferenceTextFormat.reset_mock()
                start = len(self.objects)
                request = self.general_request(before, field=field, value=True)
                source = request["expected_general_table"]
                unchanged = self.operation("document.font-scope-set", dict(request, value=False))
                self.assertTrue(unchanged["ok"], unchanged)
                self.assertFalse(unchanged["changed"])
                self.extension.SetUserPreferenceTextFormat.assert_not_called()
                result = self.operation("document.font-scope-set", request)
                self.assertTrue(result["ok"], result)
                validate_operation_result("document.font-scope-set", result)
                self.assertEqual(result["general_table"], {**source, field: True})
                self.assertEqual([write for obj in self.objects[start:] for write in obj.writes], [(member, True)])
                self.extension.SetUserPreferenceTextFormat.assert_called_once()

    def test_general_italic_native_cas_and_unmeasured_profiles_stop_before_write(self):
        before = self.prepare_general_height_edit()
        self.extension.GetUserPreferenceTextFormat.side_effect = self.get_font
        request = self.general_request(before, field="italic", value=True)
        changed = deepcopy(before)
        changed["tables"]["italic"] = not before["tables"]["italic"]
        for edit in (dict(expected_fonts=changed),
                     dict(expected_general_table={**request["expected_general_table"], "italic": True})):
            refused = self.operation("document.font-scope-set", dict(request, **edit))
            self.assertEqual(refused["error"]["type"], "DocumentFontScopeConflict")
            self.assertEqual(refused["mutation"], {"attempted": False, "may_have_changed": False})

        for overrides in (dict(TypeFaceName="Arial", CharHeightInPts=14),
                          dict(CharHeight=0.0045, CharHeightInPts=17),
                          dict(CharHeightInPts=22, IsHeightSpecifiedInPts=True),
                          dict(Bold=True)):
            with self.subTest(overrides=overrides), patch.dict(self.native["general_table"], overrides), \
                    patch.dict(self.table_format, overrides), patch.dict(self.left_format, overrides):
                invalid = self.general_request(before, field="italic", value=True)
                refused = self.operation("document.font-scope-set", invalid)
                self.assertEqual(refused["error"]["type"], "DocumentFontScopeNotCalibrated")
                self.assertEqual(refused["mutation"], {"attempted": False, "may_have_changed": False})
        self.assert_no_mutation()

    def test_general_italic_rejects_inactive_height_and_protected_native_drift(self):
        for changed in ("inactive_points", "linear", "local"):
            with self.subTest(changed=changed):
                before = self.prepare_general_height_edit()
                self.extension.GetUserPreferenceTextFormat.side_effect = self.get_font

                def commit(*args):
                    self.commit_general(*args)
                    if changed == "inactive_points":
                        for font in (self.native["general_table"], self.table_format, self.left_format):
                            font["CharHeightInPts"] = 14
                    elif changed == "linear":
                        self.native["linear"]["Bold"] = True
                    else:
                        self.local["Bold"] = True
                    return True

                self.extension.SetUserPreferenceTextFormat.side_effect = commit
                result = self.operation("document.font-scope-set", self.general_request(before, field="italic", value=True))
                self.assertFalse(result["ok"], result)
                self.assertEqual(result["mutation"], {"attempted": True, "may_have_changed": True})
                self.document.SetSaveFlag.assert_not_called()
                validate_operation_result("document.font-scope-set", result)

    def test_general_write_via_dispatcher_and_cli_keeps_legacy_receipt_separate(self):
        before = self.prepare_general_write()
        original_local = deepcopy(self.local)
        params = self.general_request(before)
        args = build_parser().parse_args([
            "document", "font-scope-set", "general_table", "typeface", '"Arial"',
            "--if-fonts", json.dumps(before), "--if-general-table", json.dumps(params["expected_general_table"]),
            "--document", self.entry.document_id, "--if-update-stamp", "7", "--lease", self.lease["lease_id"], "--json",
        ])
        self.assertEqual(_typed_operation(args)[1], params)
        noop = self.operation("document.font-scope-set", dict(params, value="Century Gothic"))
        self.assertTrue(noop["ok"], noop)
        self.assertFalse(noop["changed"])
        validate_operation_result("document.font-scope-set", noop)
        for invalid in (dict(noop, document={**noop["document"], "type": 1}),
                        dict(noop, observed_fonts=noop["fonts"]),
                        dict(noop, observed_general_table=noop["general_table"])):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result("document.font-scope-set", invalid)
        for profile in ({"height_points": 14}, {"height_mm": 4.0}, {"underline": True}):
            invented_font = {**noop["general_table"], **profile}
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result("document.font-scope-set", dict(
                    noop, before_general_table=invented_font, general_table=invented_font))
        self.assert_no_mutation()
        result = self.operation("document.font-scope-set", params)
        self.assertTrue(result["ok"], result)
        validate_operation_result("document.font-scope-set", result)
        self.assertEqual(result["fonts"], result["before"])
        self.assertEqual(result["general_table"]["typeface"], "Arial")
        self.assertEqual(result["general_table"]["height_points"], 14)
        self.assertEqual(self.local, original_local)
        self.assertTrue(result["changed"] and result["document"]["modified"])
        self.assertEqual(result["document"]["update_stamp"], 7)
        self.extension.SetUserPreferenceTextFormat.assert_called_once()
        self.document.SetSaveFlag.assert_called_once()
        self.app.ActivateDoc3.assert_not_called()
        forged = deepcopy(result)
        forged["general_table"]["height_points"] = forged["observed_general_table"]["height_points"] = 15
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result("document.font-scope-set", forged)

    def test_general_independent_cas_refusals_do_not_assign_or_set(self):
        before = self.prepare_general_write()
        changed = deepcopy(before)
        changed["tables"]["bold"] = True
        general = font_snapshot(self.native["general_table"])
        for params in (self.general_request(changed),
                       self.general_request(before, expected_general_table=dict(general, bold=True))):
            with self.subTest(params=params.keys()):
                result = self.operation("document.font-scope-set", params)
                self.assertEqual(result["error"]["type"], "DocumentFontScopeConflict", result)
                self.assertEqual(result["mutation"], dict(attempted=False, may_have_changed=False))
                validate_operation_result("document.font-scope-set", result)
                self.assert_no_mutation()

    def test_general_rejects_bad_context_geometry_and_unsupported_profile_early(self):
        before = self.prepare_general_write()
        params = self.general_request(before)
        for target, name, unavailable in (
            (self.app, "ActiveDoc", self.front), (self.document, "IsOpenedReadOnly", lambda: True),
            (self.document, "IsDetailingMode", lambda: True), (self.document, "GetSheetCount", lambda: 2),
            (self.table, "ColumnCount", 3),
        ):
            with self.subTest(name=name), patch.object(target, name, unavailable):
                result = self.operation("document.font-scope-set", params)
                self.assertFalse(result["ok"], result)
                self.assertEqual(result["mutation"], dict(attempted=False, may_have_changed=False))
        ctx = dict(document_id=self.entry.document_id, expected_update_stamp=7, lease_id=self.lease["lease_id"])
        for invalid in (dict(params, field="underline", value=1), dict(params, value="Courier New"),
                        dict(params, scope="notes")):
            with self.assertRaises(ValueError):
                validate_operation_request("document.font-scope-set", invalid, **ctx)
        with self.assertRaisesRegex(ValueError, "explicit"):
            validate_operation_request("document.font-scope-set", params, **dict(ctx, document_id="active"))
        self.assert_no_mutation()


    def test_general_write_sdk_and_mcp_forward_distinct_cas(self):
        from swcli.mcp import DaemonBridge
        from swcli.sdk import Client

        before = self.prepare_general_write()
        params = self.general_request(before)
        context = dict(document_id=self.entry.document_id, expected_update_stamp=7, lease_id=self.lease["lease_id"])
        wire_reply = dict(api_version="swcli/v1", duration_ms=0.0, result={"ok": True}, success=True)
        def wire(operation, parameters, **kwargs):
            return dict(wire_reply, request_id=kwargs["request_id"])
        with patch("swcli.sdk.client.call_daemon", side_effect=wire) as transport,                 patch("swcli.sdk.client.validate_operation_result"):
            Client(session_id="writer").document.font_scope_set(**params, **context)
            self.assertEqual(transport.call_args.args, ("document.font-scope-set", params))
            notes = dict(scope="notes", field="bold", value=True, expected_fonts=before)
            Client(session_id="writer").document.font_scope_set(**notes, **context)
            self.assertEqual(transport.call_args.args, ("document.font-scope-set", notes))
        with patch("swcli.mcp.call_daemon", side_effect=wire) as transport:
            bridge = DaemonBridge(endpoint="127.0.0.1:18495")
            reply = bridge.call("execute", dict(operation="document.font-scope-set", parameters=params,
                                                session_id="writer", **context))
            self.assertTrue(reply["success"], reply)
            self.assertEqual(transport.call_args.args, ("document.font-scope-set", params))

    def test_general_partial_mutation_preserves_native_first_error(self):
        before = self.prepare_general_write()
        self.extension.SetUserPreferenceTextFormat.side_effect = RuntimeError("setter first failure")
        result = self.operation("document.font-scope-set", self.general_request(before))
        self.assertFalse(result["ok"], result)
        self.assertEqual(result["error"]["message"], "setter first failure")
        self.assertEqual(result["mutation"], dict(attempted=True, may_have_changed=True))
        self.document.SetSaveFlag.assert_not_called()
        validate_operation_result("document.font-scope-set", result)


    def test_general_post_write_override_drift_keeps_first_error_if_descriptor_fails(self):
        before = self.prepare_general_write()
        original_describe = self.registry.describe

        def commit(*args):
            self.commit_general(*args)
            self.local["Bold"] = True
            return True

        def describe(*args, **kwargs):
            if self.extension.SetUserPreferenceTextFormat.called:
                raise RuntimeError("late descriptor failure")
            return original_describe(*args, **kwargs)

        self.extension.SetUserPreferenceTextFormat.side_effect = commit
        with patch.object(self.registry, "describe", side_effect=describe):
            result = self.operation("document.font-scope-set", self.general_request(before))
        self.assertFalse(result["ok"], result)
        self.assertIn("local font", result["error"]["message"])
        self.assertEqual(result["observed_general_table"]["typeface"], "Arial")
        self.assertEqual(result["mutation"], dict(attempted=True, may_have_changed=True))
        self.assertEqual(result["warnings"][0]["message"], "late descriptor failure")
        self.document.SetSaveFlag.assert_not_called()
        validate_operation_result("document.font-scope-set", result)

    def test_general_table_rejects_invalid_access_and_nonqualified_host(self):
        for attribute, value, native in (("IsOpenedViewOnly", True, True), ("IsDetailingMode", True, True),
                                         ("IsDetailingMode", 0, True), ("IsOpenedReadOnly", None, True),
                                         ("GetType", 1, True), ("RevisionNumber", "34.0.0", True),
                                         ("IsDetailingMode", False, False)):
            with self.subTest(attribute=attribute, value=value, native=native):
                self.prepare_general_drawing()
                target = self.app if attribute == "RevisionNumber" else self.document
                old = getattr(target, attribute)
                setattr(target, attribute, lambda: value)
                try:
                    with patch.object(adapter, "_native_windows_runtime", return_value=native):
                        denied = self.operation("document.font-scopes", {"include_general_table": True})
                    self.assertFalse(denied["ok"])
                    self.assertEqual(denied["error"]["type"], "DocumentFontScopeNotCalibrated")
                    self.extension.GetUserPreferenceTextFormat.assert_not_called()
                finally:
                    setattr(target, attribute, old)
        self.assert_no_mutation()

    def test_general_table_rejects_access_drift_during_getter(self):
        self.prepare_general_drawing()
        def changed(preference, option):
            self.document.IsOpenedReadOnly = lambda: False
            return self.get_font(preference, option)
        self.extension.GetUserPreferenceTextFormat.side_effect = changed
        with patch.object(adapter, "_native_windows_runtime", return_value=True), \
                patch.object(adapter, "_installed_constants", return_value=self.constants):
            result = self.operation("document.font-scopes", {"include_general_table": True})
        self.assertFalse(result["ok"])
        self.assertIn("access changed", result["error"]["message"])
        self.assertNotIn("general_table", result)
        self.assert_no_mutation()

    def test_general_table_cli_requires_explicit_opt_in(self):
        parser = build_parser()
        command = ["document", "font-scopes", "--document", self.entry.document_id, "--json"]
        args = parser.parse_args(command + ["--include-general-table", "--include-linear"])
        self.assertEqual(_typed_operation(args)[1], {"include_linear": True, "include_general_table": True})
        with self.assertRaises(ValueError):
            validate_operation_request("document.font-scopes", {"include_general_table": "true"})

    def test_candidate_diagnostic_uses_real_dispatcher_and_lease_guards(self):
        self.prepare_linear_drawing()
        self.app.ActiveDoc = self.document
        source = Path(__file__).resolve().parents[1] / "scripts/ci/gate_support/font_linear_route.py"
        spec = spec_from_file_location("font_linear_route", source)
        diagnostic = module_from_spec(spec)
        spec.loader.exec_module(diagnostic)
        path = Path("fixture.SLDDRW")
        with patch.object(adapter, "_native_windows_runtime", return_value=True), \
                patch.object(adapter, "_installed_constants", return_value=self.constants):
            case = diagnostic.LinearRoute(self.app, self.document, path, read_only=False)
            plain = case.read(7, include_linear=False)
            explicit = case.read(7, include_linear=True)
            controls = case.negative_controls(7, plain["fonts"])
            case.guard_write(self.document, path, 7)
            with self.assertRaisesRegex(RuntimeError, "update stamp"):
                case.guard_write(self.document, path, 8)
        self.assertEqual(explicit["linear"]["typeface"], "Century Gothic")
        self.assertEqual(explicit["fonts"], plain["fonts"])
        self.assertEqual(controls, {
            "stale_stamp": "DocumentUpdateConflict", "wrong_session": "DocumentLeaseConflict",
            "missing_lease": "DocumentLeaseConflict", "linear_public_write": "ValueError",
            "total_public_write": {"attempted": False, "may_have_changed": False},
        })
        self.assert_no_mutation()

    def test_linear_read_fails_closed_for_part_and_does_not_affect_legacy_read(self):
        self.app.RevisionNumber = lambda: "33.5.0"
        with patch.object(adapter, "_native_windows_runtime", return_value=True):
            denied = self.operation("document.font-scopes", {"include_linear": True})
            self.assertFalse(denied["ok"])
            self.assertEqual(denied["error"]["type"], "DocumentFontScopeNotCalibrated")
            self.extension.GetUserPreferenceTextFormat.assert_not_called()
        plain = self.operation("document.font-scopes", {"include_linear": False})
        self.assertTrue(plain["ok"])
        self.assertNotIn("linear", plain)
        self.assert_no_mutation()

    def test_linear_cli_is_opt_in(self):
        parser = build_parser()
        command = ["document", "font-scopes", "--document", self.entry.document_id, "--json"]
        self.assertEqual(_typed_operation(parser.parse_args(command))[1], {})
        self.assertEqual(_typed_operation(parser.parse_args(command + ["--include-linear"]))[1],
                         {"include_linear": True})

    def test_public_setter_cannot_be_enabled_by_protocol(self):
        result = self.edit()
        validate_operation_result("document.font-scope-set", result)
        self.assertEqual(result["error"]["type"], "DocumentFontScopeNotCalibrated")
        self.assertEqual(result["mutation"], dict(attempted=False, may_have_changed=False))
        self.extension.GetUserPreferenceTextFormat.assert_not_called()
        self.assert_no_mutation()
        with self.assertRaises(ValueError):
            validate_operation_request("document.font-scope-set", dict(scope="notes", field="bold", value=True,
                expected_fonts=self.fonts(), calibration=True))

    def test_catalog_requires_explicit_document_stamp_lease_without_activation(self):
        spec = OPERATION_CATALOG["document.font-scope-set"]
        self.assertTrue(spec.lease_guarded)
        self.assertFalse(spec.temporary_activation)
        self.assertEqual(set(spec.parameters["required"]), {"scope", "field", "value", "expected_fonts"})
        self.assertEqual(spec.parameters["x-swcli-context"], dict(document_id="required", expected_update_stamp="required", lease_id="required"))

    def test_native_runtime_probe_closes_wine_and_unknown_loader_failures(self):
        with patch.object(adapter.sys, "platform", "win32"):
            with patch.object(adapter.ctypes, "WinDLL", create=True, return_value=SimpleNamespace()):
                self.assertTrue(adapter._native_windows_runtime())
            with patch.object(adapter.ctypes, "WinDLL", create=True, return_value=SimpleNamespace(wine_get_version=object())):
                self.assertFalse(adapter._native_windows_runtime())
            with patch.object(adapter.ctypes, "WinDLL", create=True, side_effect=OSError("unknown runtime")):
                self.assertFalse(adapter._native_windows_runtime())

    def test_post_write_descriptor_failure_preserves_mutation_and_first_error(self):
        original = self.registry.describe
        count = [0]
        def describe(*args, **kwargs):
            count[0] += 1
            if count[0] == 2:
                raise RuntimeError("final descriptor failed")
            return original(*args, **kwargs)
        self.app.RevisionNumber = lambda: "33.5.0"
        with patch.object(adapter, "_native_windows_runtime", return_value=True), \
                patch.object(self.registry, "describe", side_effect=describe):
            result = self.edit()
        self.assertFalse(result["ok"])
        self.assertEqual(result["mutation"], dict(attempted=True, may_have_changed=True))
        self.assertEqual(result["error"]["message"], "final descriptor failed")
        self.assertTrue(self.native["notes"]["Bold"])
        self.assertTrue(self.modified)
        self.extension.SetUserPreferenceTextFormat.assert_called_once()
        validate_operation_result("document.font-scope-set", result)
        # A later metadata problem must preserve an earlier native rejection.
        self.setUp()
        self.extension.SetUserPreferenceTextFormat.side_effect = RuntimeError("first native failure")
        original = self.registry.describe
        count[0] = 0
        def fail_again(*args, **kwargs):
            count[0] += 1
            if count[0] == 2:
                raise RuntimeError("secondary metadata failure")
            return original(*args, **kwargs)
        with patch.object(self.registry, "describe", side_effect=fail_again):
            result = self.edit(internal=True)
        self.assertEqual(result["error"]["message"], "first native failure")
        self.assertEqual(result["warnings"][0]["message"], "secondary metadata failure")
        self.assertTrue(result["mutation"]["may_have_changed"])

    def test_other_foreground_state_and_identity_changes_reject_success_without_rollback(self):
        changes = (("GetSaveFlag", lambda: True), ("GetTitle", lambda: "Changed foreground"),
                   ("GetUpdateStamp", lambda: 99), ("GetPathName", lambda: "changed.SLDPRT"),
                   ("ConfigurationManager", SimpleNamespace(ActiveConfiguration=SimpleNamespace(Name="Other"))),
                   ("IsOpenedReadOnly", lambda: True))
        for name, changed in changes:
            with self.subTest(name=name):
                self.setUp()
                original = self.commit
                def commit(*args):
                    returned = original(*args)
                    setattr(self.front, name, changed)
                    return returned
                self.extension.SetUserPreferenceTextFormat.side_effect = commit
                result = self.edit(internal=True)
                self.assertFalse(result["ok"], result)
                self.assertTrue(result["mutation"]["may_have_changed"])
                self.assertTrue(self.native["notes"]["Bold"])
                self.assertEqual(getattr(self.front, name)() if callable(changed) else getattr(self.front, name),
                                 changed() if callable(changed) else changed)
                self.app.ActivateDoc3.assert_not_called()
                self.extension.SetUserPreferenceTextFormat.assert_called_once()

    def test_foreground_change_during_read_or_noop_is_not_silent_success(self):
        original = self.get_font
        def getter(*args):
            font = original(*args)
            self.front.GetSaveFlag = lambda: True
            return font
        self.extension.GetUserPreferenceTextFormat.side_effect = getter
        result = self.operation("document.font-scopes")
        self.assertFalse(result["ok"])
        self.assert_no_mutation()
        self.front.GetSaveFlag = lambda: False
        result = self.edit(value=False, internal=True)
        self.assertFalse(result["ok"])
        self.assertFalse(result["mutation"]["attempted"])
        self.assert_no_mutation()

    def test_active_target_is_allowed_to_change_its_own_dirty_flag(self):
        self.app.ActiveDoc = self.document
        result = self.edit(internal=True)
        self.assertTrue(result["ok"], result)
        self.assertTrue(self.modified)

    def test_public_notes_profile_uses_the_guarded_native_implementation(self):
        self.app.RevisionNumber = lambda: "33.5.0"
        with patch.object(adapter, "_native_windows_runtime", return_value=True):
            result = self.edit()
        self.assertTrue(result["ok"], result)
        validate_operation_result("document.font-scope-set", result)
        self.extension.SetUserPreferenceTextFormat.assert_called_once()
        profiles = OPERATION_CATALOG["document.font-scope-set"].parameters["x-swcli-font-write-profiles"]
        self.assertEqual(set(profiles), {"notes", "general_table", "linear"})
        self.assertEqual(profiles["notes"]["solidworks_revision"], "33.5.0")
        self.assertEqual(profiles["notes"]["document_types"], [1, 2, 3])

    def test_unproved_scopes_revisions_and_runtimes_remain_closed(self):
        for scope, revision, native in (("dimensions", "33.5.0", True), ("tables", "33.5.0", True),
                                        ("notes", "33.4.0", True), ("notes", "34.0.0", True),
                                        ("notes", "33.5.0", False)):
            self.app.RevisionNumber = lambda: revision
            with patch.object(adapter, "_native_windows_runtime", return_value=native):
                result = self.edit(scope=scope)
            self.assertEqual(result["error"]["type"], "DocumentFontScopeNotCalibrated")
            self.assertEqual(result["mutation"], dict(attempted=False, may_have_changed=False))
        self.extension.GetUserPreferenceTextFormat.assert_not_called()
        self.assert_no_mutation()

    def test_capability_profile_schema_rejects_wider_scope_revision_or_unknown_fields(self):
        from jsonschema import Draft202012Validator, ValidationError
        from swcli.protocol import load_schema
        schema = load_schema('capabilities')['properties']['operation_schemas']['additionalProperties']
        validator = Draft202012Validator(schema)
        original = deepcopy(OPERATION_CATALOG['document.font-scope-set'].parameters)
        validator.validate(original)
        for mutate in (lambda profile: profile.update(tables=deepcopy(profile['notes'])),
                       lambda profile: profile['notes'].update(solidworks_revision='34.0.0'),
                       lambda profile: profile['notes'].update(arbitrary_com='SetAnything'),
                       lambda profile: profile['notes'].update(fields=['DeleteAllObjects'])):
            candidate = deepcopy(original)
            mutate(candidate['x-swcli-font-write-profiles'])
            with self.assertRaises(ValidationError):
                validator.validate(candidate)

    def test_internal_setters_target_each_scope_and_keep_other_native_snapshots(self):
        for scope in ("dimensions", "notes", "tables"):
            with self.subTest(scope=scope):
                before = deepcopy(self.native)
                result = self.edit(scope=scope, internal=True)
                validate_operation_result("document.font-scope-set", result)
                self.assertTrue(result["ok"], result)
                self.assertTrue(result["changed"])
                self.assertTrue(result["document"]["modified"])
                self.assertEqual(result["fonts"][scope]["bold"], True)
                self.assertEqual(self.extension.SetUserPreferenceTextFormat.call_args.args[:2],
                                 tuple(self.constants[name] for name in FONT_SCOPES[scope]))
                for other in FONT_SCOPES:
                    if other != scope:
                        self.assertEqual(self.native[other], before[other])
        self.app.ActivateDoc3.assert_not_called()

    def test_mm_and_integer_points_select_exactly_one_native_member_and_mode(self):
        for field, value, mode, member in (("height_points", 14, "points", "CharHeightInPts"),
                                           ("height_mm", 3.5, "millimeters", "CharHeight")):
            result = self.edit(field=field, value=value, internal=True)
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["fonts"]["notes"]["height_mode"], mode)
            self.assertEqual(self.extension.SetUserPreferenceTextFormat.call_args.args[2].writes,
                             [(member, value / 1000 if field == "height_mm" else value)])

    def test_live_assignment_records_mutation_before_error_and_never_retries(self):
        def fail(font):
            self.native["notes"].update(font.native)
            raise RuntimeError("native property assignment failed after mutation")
        original = self.get_font
        def get(*args):
            font = original(*args)
            if self.pairs[args] == "notes":
                font.__dict__["changed"] = fail
            return font
        self.extension.GetUserPreferenceTextFormat.side_effect = get
        result = self.edit(internal=True)
        self.assertFalse(result["ok"])
        self.assertEqual(result["mutation"], dict(attempted=True, may_have_changed=True))
        self.assertEqual(sum(len(font.writes) for font in self.objects), 1)
        self.extension.SetUserPreferenceTextFormat.assert_not_called()

    def test_full_cas_rejects_stale_readonly_or_other_scope_fields_before_assignment(self):
        for scope, field in (("notes", "width_factor"), ("annotations", "bold"), ("tables", "height_mode")):
            expected = self.fonts()
            expected[scope][field] = 2.0 if field == "width_factor" else True if field == "bold" else "points"
            result = self.edit(expected=expected, internal=True)
            self.assertEqual(result["error"]["type"], "DocumentFontScopeConflict")
            self.assert_no_mutation()

    def test_native_false_exception_or_wrong_value_is_partial_and_not_retried(self):
        for outcome in (False, RuntimeError("native error"), True):
            with self.subTest(outcome=outcome):
                self.extension.SetUserPreferenceTextFormat.reset_mock()
                self.extension.SetUserPreferenceTextFormat.side_effect = outcome if isinstance(outcome, Exception) else None
                self.extension.SetUserPreferenceTextFormat.return_value = outcome
                result = self.edit(internal=True)
                self.assertFalse(result["ok"])
                self.assertTrue(result["mutation"]["may_have_changed"])
                self.extension.SetUserPreferenceTextFormat.assert_called_once()

    def test_non_target_scope_drift_fails_with_observation(self):
        def commit(*args):
            result = self.commit(*args)
            self.native["annotations"]["Bold"] = True
            return result
        self.extension.SetUserPreferenceTextFormat.side_effect = commit
        result = self.edit(internal=True)
        self.assertFalse(result["ok"])
        self.assertTrue(result["observed_fonts"]["annotations"]["bold"])
        self.assertTrue(result["mutation"]["attempted"])
        self.extension.SetUserPreferenceTextFormat.assert_called_once()

    def test_noop_keeps_state_but_changed_unit_mode_is_not_noop(self):
        before = self.operation("document.font-scopes")
        result = self.edit(value=False, internal=True)
        self.assertTrue(result["ok"])
        self.assertFalse(result["changed"])
        self.assertEqual(result["document"], before["document"])
        self.assert_no_mutation()
        self.native["notes"]["IsHeightSpecifiedInPts"] = True
        result = self.edit(field="height_mm", value=3.0, internal=True)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["changed"])
        self.assertEqual(result["fonts"]["notes"]["height_mode"], "millimeters")

    def test_writable_flags_and_model_sketch_are_checked(self):
        for flag in ("IsOpenedReadOnly", "IsOpenedViewOnly"):
            with patch.object(self.document, flag, lambda: True):
                result = self.edit(internal=True)
                self.assertEqual(result["error"]["type"], "ValueError")
        self.document.SketchManager.ActiveSketch = object()
        result = self.edit(internal=True)
        self.assertEqual(result["error"]["type"], "ValueError")
        self.assert_no_mutation()

    def test_bad_field_scope_value_or_incomplete_cas_rejected_before_native(self):
        for args in (dict(scope="arbitrary_com"), dict(scope="annotations"), dict(field="width_factor"),
                     dict(value=1), dict(field="height_points", value=3.5), dict(field="typeface", value=" A "),
                     dict(field="height_mm", value=float("nan")), dict(expected={} )):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.edit(**args, internal=True)
        self.assert_no_mutation()

    def test_stamp_and_session_lease_refuse_before_adapter(self):
        with self.assertRaises(operations.DocumentUpdateConflict):
            self.edit(internal=True, stamp=8)
        with self.assertRaises(DocumentLeaseConflict):
            self.edit(internal=True, session="contender")
        with self.assertRaises(ValueError):
            self.edit(internal=True, token=False)
        self.extension.GetUserPreferenceTextFormat.assert_not_called()
        self.assert_no_mutation()

    def test_read_detects_dirty_foreground_or_document_identity_drift(self):
        for effect in (lambda: setattr(self, "modified", True),
                       lambda: setattr(self.app, "ActiveDoc", self.document),
                       lambda: setattr(self.document, "GetPathName", lambda: "changed.SLDPRT")):
            original = self.get_font
            def get(*args):
                value = original(*args)
                effect()
                return value
            self.extension.GetUserPreferenceTextFormat.side_effect = get
            result = self.operation("document.font-scopes")
            self.assertFalse(result["ok"])
            self.modified = False
            self.app.ActiveDoc = self.front
            self.document.GetPathName = lambda: ""
        self.assert_no_mutation()

    def test_invalid_native_member_fails_closed(self):
        self.native["tables"]["WidthFactor"] = float("inf")
        result = self.operation("document.font-scopes")
        self.assertFalse(result["ok"])
        self.assert_no_mutation()

    def test_result_schema_rejects_incomplete_and_nonfinite_snapshots(self):
        result = self.operation("document.font-scopes")
        del result["fonts"]["annotations"]["vertical"]
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result("document.font-scopes", result)
        result = self.operation("document.font-scopes")
        result["fonts"]["notes"]["width_factor"] = float("inf")
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result("document.font-scopes", result)

    def test_drawing_sheet_context_allows_only_the_normal_sheet(self):
        sheet_sketch, template_sketch = object(), object()
        self.document.GetType = lambda: 3
        self.document.GetCurrentSheet = lambda: SimpleNamespace(GetName=lambda: "Sheet1", GetTemplateSketch=lambda: template_sketch)
        view = SimpleNamespace(GetName2=lambda: "Sheet1", GetSketch=lambda: sheet_sketch, GetReferencedModelName=lambda: "")
        sheet = self.document.GetCurrentSheet()
        self.document.GetCurrentSheet = lambda: sheet
        self.document.GetFirstView = lambda: view
        self.document.GetEditSheet = lambda: True
        self.document.ActiveDrawingView = None
        self.document.SketchManager.ActiveSketch = sheet_sketch
        self.registry = DocumentRegistry(self.app)
        self.entry = self.registry.register(self.document)
        self.registry.set_current(self.registry.register(self.front), session_id="writer")
        self.lease = self.registry.acquire_lease(self.entry, session_id="writer", ttl_seconds=60)
        result = self.edit(internal=True)
        self.assertTrue(result["ok"], result)
        for mutate in (lambda: setattr(self.document, "GetEditSheet", lambda: False),
                       lambda: setattr(self.document, "ActiveDrawingView", object()),
                       lambda: setattr(self.document.SketchManager, "ActiveSketch", template_sketch)):
            self.extension.SetUserPreferenceTextFormat.reset_mock()
            self.document.GetEditSheet = lambda: True
            self.document.ActiveDrawingView = None
            self.document.SketchManager.ActiveSketch = sheet_sketch
            mutate()
            result = self.edit(value=False, internal=True)
            self.assertFalse(result["ok"])
            self.assertEqual(result["error"]["type"], "ValueError")
            self.assertFalse(result["mutation"]["attempted"])
            self.extension.SetUserPreferenceTextFormat.assert_not_called()

    def test_result_semantics_reject_forged_success_receipts(self):
        original = self.edit(internal=True)
        for mutate in (lambda row: row.update(changed=False),
                       lambda row: row["mutation"].update(attempted=False),
                       lambda row: row["fonts"]["annotations"].update(italic=True),
                       lambda row: row["fonts"]["notes"].update(width_factor=2.0),
                       lambda row: row["document"].update(modified=False)):
            result = deepcopy(original)
            mutate(result)
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result("document.font-scope-set", result)

    def test_native_trace_captures_exactly_one_property_and_document_setter(self):
        stream = StringIO()
        with patch.dict(os.environ, {"SWCLI_TRACE_NATIVE_CALLS": "1"}), redirect_stderr(stream):
            with trace_native_request("font-scopes-portable-proof", "document.font-scope-set"):
                result = self.edit(internal=True)
        self.assertTrue(result["ok"], result)
        records = [json.loads(line) for line in stream.getvalue().splitlines()]
        calls = [row["call"] for row in records if row["phase"] == "begin" and row["stage"] == "document-font-scopes"]
        self.assertEqual(calls.count("ITextFormat.Bold.set"), 1)
        self.assertEqual(calls.count("IModelDocExtension.SetUserPreferenceTextFormat"), 1)
        self.assertEqual(calls.count("IModelDocExtension.GetUserPreferenceTextFormat"), 12)
        self.assertFalse(any("arguments" in row or "result" in row for row in records))

    def test_cli_maps_json_scalars_and_complete_cas(self):
        args = build_parser().parse_args(["document", "font-scope-set", "notes", "bold", "true", "--if-fonts",
            json.dumps(self.fonts()), "--document", self.entry.document_id, "--if-update-stamp", "7", "--lease", self.lease["lease_id"], "--json"])
        name, params, as_json, document, stamp, lease = _typed_operation(args)
        self.assertEqual(name, "document.font-scope-set")
        self.assertIs(params["value"], True)
        self.assertEqual(params["expected_fonts"], self.fonts())
        self.assertEqual(stamp, 7)


if __name__ == "__main__":
    unittest.main()
