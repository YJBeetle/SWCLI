import importlib.util
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from swcli.cli import _typed_operation, build_parser
from swcli.revolve_geometry import STANDARD_REVOLVE_FRAMES
from swcli.sketch_loops import validate_sketch_loops

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts" / "ci"
spec = importlib.util.spec_from_file_location("wire_loops", SCRIPTS / "verify_loops_transports.py")
gate = importlib.util.module_from_spec(spec)
with patch.object(sys, "path", [str(SCRIPTS), *sys.path]):
    spec.loader.exec_module(gate)


class LoopTransportTests(unittest.TestCase):
    def test_top_right(self):
        for key in ("cli", "mcp"):
            params, sizes, nominal = gate.sample(key)
            expected = validate_sketch_loops(params["loops"])
            self.assertEqual(sum(sizes), expected.segment_count)
            self.assertAlmostEqual(expected.area_mm2, nominal)
            ctx = dict(document_id="d-abc234", expected_update_stamp=4, lease_id="l-abc234abc234")
            self.assertEqual(_typed_operation(build_parser().parse_args(gate.arguments(params, ctx))),
                             ("sketch.loops", params, True, "d-abc234", 4, "l-abc234abc234"))

    def test_membership(self):
        params, sizes, _ = gate.sample("cli")
        ctx = dict(document_id="d-abc234", expected_update_stamp=4)
        info = dict(document=dict(document_id="d-abc234", update_stamp=4, active=True, modified=True),
                    sketch=dict(sketch_id="s-abc234"), geometry_complete=True, editing=False,
                    model_to_sketch_transform=STANDARD_REVOLVE_FRAMES["top"],
                    profile_segment_count=8, segment_count=8,
                    segments=[dict(construction=False, references=dict(contour=key))
                              for key, size in zip("abc", sizes) for i in range(size)])
        args = ("s-abc234", ctx, params["plane"], sizes)
        self.assertEqual(gate.check_inspection(info, *args), set("abc"))
        for field, value in (("geometry_complete", False), ("segment_count", 7),
                             ("model_to_sketch_transform", STANDARD_REVOLVE_FRAMES["right"])):
            with self.assertRaises(ValueError):
                gate.check_inspection(dict(info, **{field: value}), *args)
        wrong = deepcopy(info)
        wrong["segments"][0]["references"]["contour"] = "b"
        with self.assertRaises(ValueError):
            gate.check_inspection(wrong, *args)

    def test_failed_mcp_no_lease_in_report(self):
        from types import SimpleNamespace
        ctx = dict(document_id="d-abc234", expected_update_stamp=4, lease_id="l-abc234abc234")
        client = SimpleNamespace(endpoint="127.0.0.1:1234", session_id="test")
        events = []

        def failed(self, method, params, ident):
            if ident == 1:
                return {"serverInfo": {"name": "swcli"}}
            self.event["messages"] = [{"sent": {"params": params}}]
            return {"isError": True, "structuredContent": {"success": False}}

        with patch.object(gate.Stdio, "__enter__", lambda x: x), patch.object(gate.Stdio, "__exit__", lambda *a: None), \
                patch.object(gate.Stdio, "send", lambda *a: None), patch.object(gate.Stdio, "request", failed):
            with self.assertRaisesRegex(ValueError, "MCP failed"):
                gate._create(client, "mcp", gate.sample("mcp")[0], ctx, lambda **e: events.append(e))
        self.assertEqual(len(events), 2)
        self.assertNotIn(ctx["lease_id"], repr(events))
        self.assertIn("<lease>", repr(events))
