from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from swcli.cli import _typed_operation, build_parser
from swcli.daemon.server import _preserve_table_or_detail_receipt
from swcli.drawing_bom_cell_edit import CellWitness
from swcli.hosts import windows_drawing_bom_cell_edit as host
from swcli.mcp import DaemonBridge
from swcli.sdk import Client


class WindowsBomCellEditTests(unittest.TestCase):
    def setUp(self):
        self.raw = [["LOCAL NOTE", "QTY."], ["", "1"]]
        self.display = deepcopy(self.raw)
        self.target = Mock()
        self.write_error = None
        replacements = {
            "sys": SimpleNamespace(platform="win32"), "is_wine": lambda: False,
            "_get": lambda _, name: {"RevisionNumber": "33.5.0", "GetEditSheet": True,
                                     "GetSaveFlag": True}[name],
            "_active": Mock(), "_require_writable": Mock(), "_read": self.read,
            "_indexed": self.indexed, "_witness": self.witness,
        }
        patcher = patch.multiple(host, **replacements)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.puts = []

    def witness(self, _, row, column):
        return CellWitness(True, False, False, False, self.raw[row][column])

    def indexed(self, _, member, row, column, include_hidden, *, replacement=None):
        if replacement is not None:
            self.puts.append((row, column, replacement))
            self.raw[row][column] = replacement
            self.display[row][column] = replacement
            if self.write_error:
                raise self.write_error
        return (self.raw if member == "Text2" else self.display)[row][column]

    def read(self, _):
        table = dict(name="BOM", model="C:/fixture.sldasm", configuration="Default",
                     matching_views=["Front"], columns=[
            dict(index=0, title="LOCAL NOTE", native_type=0, custom_property=""),
            dict(index=1, title="QTY.", native_type=203, custom_property=""),
        ], rows=[dict(index=index, header=index == 0, components=[{
                          "name": "Part-1", "path": "C:/fixture.sldprt", "configuration": "Default",
                      }] if index else [],
                      cells=list(cells)) for index, cells in enumerate(self.display)])
        return "Sheet1", [table], object()

    def edit(self, **overrides):
        args = dict(app=None, document=None, table_name="BOM", row=1, column=0,
                    expected_text="", replacement="Note", check_target=self.target)
        return host.edit_drawing_bom_cell_windows(**(args | overrides))

    def test_write_once_and_same_value_is_noop(self):
        self.assertFalse(self.edit(replacement="")["changed"])
        self.assertEqual(self.puts, [])
        changed = self.edit()
        self.assertTrue(changed["ok"], changed)
        self.assertEqual(self.puts, [(1, 0, "Note")])
        self.assertTrue(changed["mutation"]["may_have_changed"])

    def test_raw_and_display_cas_and_protected_column_each_refuse(self):
        self.raw[1][0] = '$PRP:"Description"'
        self.assertFalse(self.edit()["mutation"]["attempted"])
        self.raw[1][0] = ""
        self.display[1][0] = "different"
        self.assertFalse(self.edit()["mutation"]["attempted"])
        self.assertFalse(self.edit(column=1, expected_text="1")["mutation"]["attempted"])
        self.display[1][0] = ""
        self.target.side_effect = RuntimeError("lease lost")
        self.assertFalse(self.edit()["mutation"]["attempted"])
        self.assertEqual(self.puts, [])

    def test_first_setter_fault_and_partial_observation_survive_worker_fault(self):
        self.write_error = RuntimeError("setter failed after applying")
        partial = self.edit()
        self.assertEqual(partial["tables"][0]["rows"][1]["cells"][0], "Note")
        self.assertTrue(partial["mutation"]["may_have_changed"])
        self.assertEqual(partial["error"]["message"], "setter failed after applying")
        retained = _preserve_table_or_detail_receipt({}, "drawing.bom.edit", partial, RuntimeError("late"))
        self.assertTrue(retained["result"]["mutation"]["attempted"])
        self.assertEqual(retained["result"]["error"]["message"], "setter failed after applying")
        self.assertEqual(retained["result"]["tables"], partial["tables"])


class PortableBomCellEditTests(unittest.TestCase):
    def test_cli_sdk_and_mcp_forward_empty_cas_and_context(self):
        args = build_parser().parse_args([
            "drawing", "bom", "edit", "--table-name", "BOM", "--row", "1", "--column", "4",
            "--expected-text=", "--replacement", "Local proof", "--document", "d-ab12cd",
            "--if-update-stamp", "4", "--lease", "l-ab12cd34ef56", "--json",
        ])
        operation, values, _, doc, stamp, lease = _typed_operation(args)
        self.assertEqual(operation, "drawing.bom.edit")
        self.assertEqual(values["expected_text"], "")
        context = dict(document_id=doc, expected_update_stamp=stamp, lease_id=lease)
        partial = {"success": False, "request_id": "req", "api_version": "swcli/v1",
                   "duration_ms": 0.0, "error": {"code": "RuntimeError", "message": "refused"}}
        with patch("swcli.sdk.client.call_daemon", return_value=partial) as wire:
            Client(session_id="test").drawing.bom.edit(request_id="req", **context, **values)
            self.assertEqual(wire.call_args.args, (operation, values))
            for key, expected in context.items():
                self.assertEqual(wire.call_args.kwargs[key], expected)
        with patch("swcli.mcp.call_daemon", return_value=partial) as wire:
            DaemonBridge(session_id="test").call("execute", dict(
                operation=operation, parameters=values, request_id="req", **context))
            self.assertEqual(wire.call_args.args, (operation, values))
            for key, expected in context.items():
                self.assertEqual(wire.call_args.kwargs[key], expected)
