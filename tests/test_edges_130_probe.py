"""Validate the native runner's public SDK calls and independent plate arithmetic offline."""

import math
from pathlib import Path
from runpy import run_path
import tempfile
import unittest
from unittest.mock import patch

from swcli.sdk import Client
from swcli.sdk.runtime import Response


run = run_path(str(Path(__file__).resolve().parents[1] / "scripts/ci/verify_edges_130.py"))["run"]


class EdgeStageTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name).resolve()
        self.path = self.base / "edges.SLDPRT"
        self.requests = []
        self.events = []
        self.pages = {}
        self.invalid_mesh = False
        self.desc = dict(document_id="d-ab1234", update_stamp=15, type=1, active=True, path="", modified=False)

    def _page(self, params, surface=False):
        offset, local = self.pages.pop(params["cursor"]) if "cursor" in params else (0, "face_id" in params)
        wall, cap = math.pi * .6, 288 - .36 * math.pi
        if surface:
            areas = [wall, cap, cap, 6., 6., 12., 12.]
            total = len(areas)
            page = areas[offset:offset+3]
            rows = [dict(face=dict(surface_kind="cylinder" if a == wall else "plane", area_mm2=a)) for a in page]
            self.assertTrue(params["tessellation"])
            self.assertEqual(params["small_face_mm2"], 2.)
            source = []
            for i, row in enumerate(rows, offset):
                row.update(body_index=0, face_index=i)
                triangle = [[3.6, -1., 0.], [3., -.4, 0.], [3.6, -1., .5]]
                if self.invalid_mesh:
                    triangle[1][1] = .4
                source.append(dict(body_index=0, face_index=i, status="complete", triangles_mm=[triangle]))
            mesh = dict(page_complete=True, omitted_face_count=0, triangle_count=len(rows), faces=source)
            result = dict(faces=rows, body_face_counts=[total], tessellation=mesh,
                          small_face_offsets=[i for i, a in enumerate(page) if a < 2])
        else:
            lengths = [24, 24, 12, 12, 2 * wall]
            if not local:
                lengths = lengths * 2 + [.5] * 4
            total = len(lengths)
            page = lengths[offset:offset+3]
            rows = []
            for length in page:
                if length == .5:
                    adjacent = [6., 12.]
                else:
                    adjacent = [length * .5, cap]
                rows.append(dict(length_mm=length, edge=dict(curve_kind="circle" if length == 2*wall else "line"),
                                 adjacent_areas_mm2=adjacent))
            result = dict(edges=rows, edge_counts=[total], short_edge_mm=.55, small_face_mm2=2.,
                          short_edge_offsets=[i for i, v in enumerate(page) if v < .55],
                          small_face_offsets=[i for i, v in enumerate(page) if v == 2 * wall])
            if local:
                result["face_id"] = "e-abcdef"
        result.update(offset=offset, page_size=3, visited_count=len(page), has_more=offset+3 < total)
        if result["has_more"]:
            token = ("sfpg-" if surface else "edpg-") + f"{offset+3:032x}"
            self.pages[token] = (offset+3, local)
            result["next_cursor"] = token
        return result

    def dispatch(self, envelope):
        self.requests.append(envelope)
        op, params = envelope["operation"], envelope["parameters"]
        raw = dict(request_id=envelope["request_id"], success=True)
        if op == "entity.edge-page" and envelope["expected_update_stamp"] == 16:
            return Response(dict(raw, success=False, error=dict(code="DocumentUpdateConflict")))
        if op == "document.save-as":
            with self.path.open("xb") as out:
                out.write(b"offline")
        if op in ("document.open", "document.save-as"):
            self.desc.update(path=str(self.path))
        result = dict(document=dict(self.desc))
        if op == "document.list":
            result["count"] = 0
        elif op == "document.open":
            result["open_mode"] = dict(actual_read_only=True, actual="resolved", view_only=False)
        elif op == "document.lease.acquire":
            result["lease"] = dict(lease_id="l-123456789abc")
        elif op.startswith("sketch."):
            result["sketch"] = dict(sketch_id="s-123abc")
        elif op.startswith("feature."):
            result.update(rebuilt=True, diagnostics=dict(healthy=True))
        elif op == "document.save-as":
            result.update(api_saved=True, save_errors=0, save_warnings=0)
        elif op == "entity.counts":
            result.update(face_count=7, edge_count=14, bodies=[dict(face_count=7, edge_count=14)])
        elif op in ("entity.edge-page", "entity.surface-page"):
            result.update(self._page(params, op == "entity.surface-page"))
        elif op == "entity.list":
            result["entities"] = [dict(surface_kind="plane", entity_id="e-abcdef",
                                       surface_geometry=dict(plane=dict(outward_normal=[0, 0, 1])))]
        elif op == "document.close":
            result["closed"] = True
        return Response(dict(raw, result=result))

    def stage(self, mode):
        with patch.object(Client, "_dispatch", side_effect=self.dispatch):
            return run(mode, "127.0.0.1:1234", self.base, lambda **kw: self.events.append(kw))

    def test_independent_stages_and_saved_input(self):
        self.assertEqual(self.stage("write"), self.stage("read"))
        recorded = [row["request"] for row in self.events if "request" in row]
        self.assertEqual([(r["request_id"], r["operation"]) for r in self.requests],
                         [(r["request_id"], r["operation"]) for r in recorded])
        self.assertEqual(len({r["session_id"] for r in recorded}), 2)
        self.path.write_bytes(b"different")
        with self.assertRaisesRegex(ValueError, "saved copy"):
            self.stage("read")

    def test_misplaced_cylinder_mesh_stops_without_any_new_mutation(self):
        self.invalid_mesh = True
        with self.assertRaisesRegex(ValueError, "vertex misses"):
            self.stage("write")
        self.assertEqual(self.requests[-1]["operation"], "entity.surface-page")
        self.assertEqual(sum(r["operation"] == "document.save-as" for r in self.requests), 1)
        self.assertFalse((self.base / "edges.sha256").exists())

    def test_never_overwrite(self):
        self.path.write_bytes(b"original")
        with self.assertRaisesRegex(ValueError, "existing"):
            self.stage("write")
        self.assertEqual(self.requests, [])
