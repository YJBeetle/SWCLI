"""Portable simulation of both hosts at the daemon transport boundary."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swcli.sdk import Client, ProtocolError, RemoteError, TransportError
from swcli.sketch_loops import validate_sketch_loops
from test_sdk import document, envelope

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_loops_sdk as gate


def sketch(reader):
    return dict(name="草图1", type="ProfileFeature", constraint_status=2, absorbed=False, owner=None,
                sketch_id="s-rrr123" if reader else "s-www123")


def geometry():
    expected = validate_sketch_loops(gate.loops())
    edges, circles = [], []
    for loop in expected.loops:
        for edge in loop.segments:
            # Reverse both orientation and enumeration relative to the input.
            row = dict(kind=int(edge.center is not None), start_mm=list(edge.end),
                       end_mm=list(edge.start), length_mm=edge.length)
            if edge.center is not None:
                row.update(radius_mm=edge.radius, center_mm=list(edge.center), rotation=-1)
            edges.append(row)
        circles.extend(dict(center_mm=list(c), radius_mm=r) for c, r in loop.holes)
    return expected, edges, circles


def created():
    expected, edges, circles = geometry()
    proof = dict(passed=True, native_closed=True, absolute_tolerance_mm=1e-6,
                 segments=edges[::-1], holes=circles[::-1],
                 loops=[dict(segment_indices=[7, 6, 5, 4], hole_indices=[1, 0]),
                        dict(segment_indices=[3, 2, 1, 0], hole_indices=[])])
    desc = sketch(False)
    return dict(plane="front", coordinate_system="sketch-local", editing=False,
                model_to_sketch_transform=list(gate.FRONT), geometry_verification=proof,
                dimensions=dict(unit="millimeter", loops=gate.loops(),
                                area_mm2=expected.area_mm2, perimeter_mm=expected.perimeter_mm),
                sketch=dict(sketch_id=desc["sketch_id"], name=desc["name"], type="ProfileFeature",
                            constraint_status=2, dimensions_created=False))


def inspection(reader, reverse=False):
    def token(n):
        return f"se-{(1000 if reader else 0)+n:032x}"

    _, edges, holes = geometry()
    rows = []
    for i, edge in enumerate(edges+holes):
        arc = "center_mm" in edge
        contour = (0 if i < 4 else 1) if i < 8 else i-6
        g = dict(kind="arc" if arc else "line")
        refs = dict(segment=token(10+i), contour=token(contour))
        for j, role in enumerate(("start", "end", "center")):
            if role+"_mm" in edge:
                x, y = edge[role+"_mm"]
                g[role+"_mm"] = dict(x=x, y=y, z=0)
                refs[role] = token(20+i*3+j)
        if arc:
            g.update(complete_circle=i >= 8, radius_mm=edge["radius_mm"])
        rows.append(dict(type_code=int(arc), construction=False, geometry=g, references=refs))
    order = [0, 4, 8, 9, 1, 5, 6, 7, 3, 2]
    if reverse:
        order.reverse()
    return dict(sketch=sketch(reader), editing=False, geometry_complete=True, segment_count=10,
                coordinate_system="sketch-local", model_to_sketch_transform=list(gate.FRONT),
                unit="millimeter", profile_segment_count=10,
                segments=[dict(rows[i], index=index) for index, i in enumerate(order)])


class LoopsTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"test.SLDPRT"
        self.events, self.calls = [], []
        self.fault = None
        self.data = b"synthetic"*64

    def record(self, **event):
        self.events.append(json.loads(json.dumps(event, allow_nan=False)))

    def run_host(self, previous=None, sha=None):
        self.reader = previous is not None
        self.saved = self.reader
        self.stamp = 140 if not self.reader else 300
        self.sid = sketch(self.reader)["sketch_id"]
        self.docid = "d-rrr123" if self.reader else "d-www123"
        client = Client(session_id="reader" if self.reader else "writer")
        with patch("swcli.sdk.client.call_daemon", side_effect=self.send):
            return gate.run_stage(client, self.path, sha, self.record, previous=previous)

    def write(self):
        sha = self.run_host()
        prior, = [r["loops_saved"] for r in self.events if "loops_saved" in r]
        self.assertEqual(prior["sha256"], sha)
        return prior

    def send(self, op, p, *, request_id, session_id, document_id, expected_update_stamp, lease_id, **kwargs):
        self.calls.append(op)
        if expected_update_stamp is not None:
            self.assertEqual(expected_update_stamp, self.stamp)
            self.assertEqual(document_id, self.docid)
        if self.reader or op.startswith("sketch.") and op != "sketch.loops":
            self.assertIsNone(lease_id)
        if op in ("sketch.loops", "document.save-as"):
            self.assertEqual(lease_id, "l-ab12cd345678")
        doc = dict(document(self.stamp), document_id=self.docid, path=str(self.path) if self.saved else "")
        data = dict(action=op, ok=True, session_id=session_id, document=doc)

        def refuse(code):
            return envelope(success=False, request_id=request_id, error=dict(code=code, message="refusal"))

        if op == "document.list":
            data.pop("document")
            data.update(count=0, documents=[], current_document_id=None)
        elif op == "document.create":
            self.assertEqual(p, dict(type="part"))
            data.update(created=True, template=dict(ok=True, path="template.prtdot", source="fixture"))
        elif op == "document.lease.acquire":
            data.update(lease=dict(lease_id="l-ab12cd345678", document_id=self.docid,
                                   session_id=session_id, expires_in_seconds=240))
            if self.fault == "wrong lease":
                data["lease"]["session_id"] = "another"
        elif op == "sketch.loops":
            self.assertEqual(p, dict(plane="front", loops=gate.loops()))
            if self.fault == "timeout":
                raise TimeoutError("reply lost")
            doc.update(modified=True)  # A newly closed sketch can leave GetUpdateStamp unchanged.
            data.update(**created())
            if self.fault == "wrong proof":
                data["geometry_verification"]["loops"][0]["hole_indices"].reverse()
            if self.fault == "partial":
                raw = refuse("SketchVerificationFailed")
                raw["result"] = dict(ok=False, action=op, session_id=session_id, document=doc,
                                     error=dict(type="SketchVerificationFailed", message="refusal"),
                                     sketch=dict(sketch_id=self.sid))
                return raw
        elif op == "document.save-as":
            self.assertEqual(p, dict(output=str(self.path)))
            self.assertFalse(self.path.exists())
            self.path.write_bytes(self.data)
            self.saved = True
            self.stamp += 2
            data.update(output=str(self.path), document_before=dict(doc, modified=True), api_saved=True,
                        save_errors=0, save_error_names=[], save_warnings=int(self.fault == "save warning"),
                        file_verification=dict(non_empty=True, minimum_size_valid=True),
                        artifact=dict(kind="native-document", path=str(self.path),
                                      format="SLDPRT", size_bytes=len(self.data)))
            doc.update(path=str(self.path), update_stamp=self.stamp)
        elif op == "document.open":
            self.assertEqual(p, dict(path=str(self.path), mode="resolved", read_only=True, configuration=""))
            data.update(path=str(self.path), read_only=True, configuration="", api_errors=0, api_warnings=0,
                        open_mode=dict(options={}, requested="resolved", actual="resolved", matches_request=True,
                                       actual_read_only=self.fault != "writable", view_only=False))
        elif op == "sketch.list":
            self.assertTrue(self.saved)
            data.update(count=1, sketches=[sketch(self.reader)])
        elif op == "sketch.inspect":
            self.assertTrue(self.saved)
            self.assertIs(p["references"], True)
            if p["sketch_id"] != self.sid:
                self.assertEqual(p["sketch_id"], sketch(False)["sketch_id"])
                return refuse("SketchNotFound")
            fresh = self.reader and self.fault != "reused"
            data.update(inspection(fresh, reverse="element_id" in p))
            if self.fault == "reused":
                data["sketch"] = sketch(True)
            if self.fault == "membership":
                data["segments"][0]["references"]["contour"] = data["segments"][1]["references"]["contour"]
            if self.fault == "dirty":
                doc.update(modified=True)
            if "element_id" in p:
                if int(p["element_id"][3:], 16) < 1000:
                    raw = refuse("Other" if self.fault == "wrong error" else "SketchElementStale")
                    raw["result"] = dict(ok=False, action=op, document=doc, session_id=session_id,
                                         error=dict(type="SketchElementStale", message="refusal"))
                    if self.fault == "matched old":
                        raw["result"]["matched_element_id"] = p["element_id"]
                    return raw
                data.update(matched_element_id=p["element_id"])
        elif op == "document.close":
            self.assertFalse(p.get("discard"))
            data.update(discard=False, closed=True)
            if self.fault == "changed":
                self.path.write_bytes(b"changed")
        else:
            self.fail(op)
        return envelope(data, request_id=request_id)

    def test_write_once_then_new_session_read_only_and_retire_handles(self):
        prior = self.write()
        self.assertEqual(prior["sha256"], hashlib.sha256(self.data).hexdigest())
        self.assertEqual(len(gate.tokens(prior["references"])), 33)
        self.assertEqual(self.calls, ["document.list", "document.create", "document.lease.acquire",
                                     "sketch.loops", "document.save-as", "sketch.list", "sketch.inspect",
                                     "document.close", "document.list"])
        self.calls.clear()
        self.assertEqual(self.run_host(prior, prior["sha256"]), prior["sha256"])
        self.assertEqual(self.calls, ["document.list", "document.open", "sketch.list"] +
                         ["sketch.inspect"]*12 + ["document.close", "document.list"])
        errors = [x["sdk"]["error"]["code"] for x in self.events if "error" in x.get("sdk", {})]
        self.assertEqual(errors, ["SketchNotFound"] + ["SketchElementStale"]*5)
        refusals = [e for e in self.events if e.get("expected_error")]
        self.assertEqual(refusals[0]["sdk_input"]["sketch_id"], prior["sketch_id"])
        self.assertEqual([e["sdk_input"]["element_id"] for e in refusals[1:]], gate.probes(prior["references"]))
        self.assertEqual(self.path.read_bytes(), self.data)

    def test_creation_mapping_and_semicircle(self):
        gate.check_creation(created())
        for key, value in (("length_mm", 3), ("rotation", 1)):
            data = created()
            data["geometry_verification"]["segments"][6][key] = value
            with self.assertRaisesRegex(ValueError, "sweep"):
                gate.check_creation(data)
        data = created()
        data["geometry_verification"]["loops"][0]["hole_indices"].reverse()
        with self.assertRaisesRegex(ValueError, "membership"):
            gate.check_creation(data)

    def test_reordered_geometry_and_invalid_references(self):
        refs = gate.references(inspection(False), sketch(False))
        self.assertEqual(refs, gate.references(inspection(False, reverse=True), sketch(False)))
        for mutate in (lambda r: r[0]["references"].pop("end"),
                       lambda r: r[2]["geometry"].update(radius_mm=3),
                       lambda r: r[0]["geometry"]["start_mm"].update(z=.01),
                       lambda r: r[1]["references"].update(segment=r[0]["references"]["segment"]),
                       lambda r: r[4]["geometry"]["center_mm"].update(x=31),
                       lambda r: r[3]["references"].update(contour=r[2]["references"]["contour"])):
            data = inspection(False)
            mutate(data["segments"])
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                gate.references(data, sketch(False))

    def test_failure_evidence_blocks_save_and_retry(self):
        for fault, error in (("wrong proof", ProtocolError), ("partial", RemoteError), ("timeout", TransportError)):
            self.fault = fault
            self.calls.clear()
            with self.subTest(fault=fault), self.assertRaises(error):
                self.run_host()
            self.assertEqual(self.calls.count("sketch.loops"), 1)
            self.assertEqual(self.calls[-1], "sketch.loops")
            self.assertFalse(self.path.exists())
            event = self.events[-1]
            if fault == "partial":
                self.assertEqual(event["sdk"]["result"]["sketch"]["sketch_id"], self.sid)
            else:
                self.assertEqual(event["sdk_error"]["operation"], "sketch.loops")
                self.assertTrue(event["sdk_error"]["outcome_unknown"])
                if fault == "wrong proof":
                    self.assertTrue(event["sdk_error"]["raw"]["success"])

    def test_foreign_lease_never_reaches_the_sketch(self):
        self.fault = "wrong lease"
        with self.assertRaisesRegex(ValueError, "lease"):
            self.run_host()
        self.assertEqual(self.calls[-1], "document.lease.acquire")
        self.assertFalse(self.path.exists())

    def test_post_save_membership_failure_preserves_file(self):
        self.fault = "membership"
        with self.assertRaisesRegex(ValueError, "membership"):
            self.run_host()
        self.assertEqual(self.calls[-1], "sketch.inspect")
        self.assertEqual(self.calls.count("document.save-as"), 1)
        self.assertEqual(self.path.read_bytes(), self.data)
        self.assertTrue(any("loops_file" in e for e in self.events))
        self.assertFalse(any("loops_saved" in e for e in self.events))

    def test_bad_save_never_retries_or_discards(self):
        self.fault = "save warning"
        with self.assertRaisesRegex(ValueError, "save verification"):
            self.run_host()
        self.assertEqual(self.calls[-1], "document.save-as")
        self.assertEqual(self.calls.count("document.save-as"), 1)

    def test_reader_requires_bound_evidence_before_opening(self):
        prior = self.write()
        self.calls.clear()
        wrong = deepcopy(prior)
        wrong["sha256"] = "0"*64
        with self.assertRaisesRegex(ValueError, "writer evidence"):
            self.run_host(wrong, prior["sha256"])
        wrong = deepcopy(prior)
        wrong["references"][1].pop("start")
        with self.assertRaisesRegex(ValueError, "reference roles"):
            self.run_host(wrong, prior["sha256"])
        self.path.write_bytes(b"modified")
        with self.assertRaisesRegex(ValueError, "writer evidence"):
            self.run_host(prior, prior["sha256"])
        with self.assertRaisesRegex(ValueError, "new output"):
            self.run_host()
        self.assertEqual(self.calls, [])

    def test_reader_does_not_accept_reused_ids_or_changed_document(self):
        prior = self.write()
        for fault, message in (("writable", "open mode"), ("dirty", "changed"), ("reused", "reused"),
                               ("wrong error", "SketchElementStale"), ("matched old", "SketchElementStale"),
                               ("changed", "final state")):
            self.fault = fault
            self.calls.clear()
            with self.subTest(fault=fault), self.assertRaisesRegex(ValueError, message):
                self.run_host(prior, prior["sha256"])
            self.assertFalse({"document.save-as", "sketch.loops", "document.lease.acquire"} & set(self.calls))
