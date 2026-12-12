"""Exercise the offline reader with the existing mock native sketch objects."""
from copy import deepcopy
import hashlib
import importlib
import json
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from swcli.hosts.windows_sketch_inspection import _segment
import test_plate_sizes as sizes

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/dev"), *sys.path]):
    audit = importlib.import_module("audit_plate_circle_spacing")


def profile(route="sdk", reverse=False):
    native = sizes.native_data(sizes.trial.cases()[route])["profile"]()
    rows = native.GetSketchSegments
    if reverse:
        rows.reverse()
    return dict(segments=[_segment(row, i) for i, row in enumerate(rows)],
                geometry_complete=True, editing=False, segment_count=6, profile_segment_count=6,
                unit="millimeter", coordinate_system="sketch-local")


class PlateCircleSpacingTests(unittest.TestCase):
    def test_rediscovery_after_native_reenumeration(self):
        for route, distance, diameters in (("cli", 24, [6, 6]), ("sdk", math.sqrt(697), [9, 5]),
                                           ("mcp", 24, [10, 8])):
            with self.subTest(route=route):
                a = audit.measure(profile(route))
                b = audit.measure(profile(route, reverse=True))
                self.assertAlmostEqual(a["spacing_mm"], distance)
                self.assertEqual([c["diameter_mm"] for c in a["circles"]], diameters)
                self.assertEqual(a, b)
                audit.compare(a, b)

    def test_match_wall_centers_and_diameters_independently_of_order(self):
        params = sizes.trial.cases()["sdk"]
        faces = sizes.native_data(params)["faces"]()
        faces.reverse()
        observed = audit.measure(profile())
        audit.verify_walls(observed, dict(entities=faces))
        faces[0]["surface_geometry"]["cylinder"]["radius_mm"] += .01
        with self.assertRaisesRegex(RuntimeError, "solid holes differ"):
            audit.verify_walls(observed, dict(entities=faces))

    def test_reject_third_circle_even_when_two_match(self):
        data = profile()
        extra = deepcopy(data["segments"][0])
        extra["geometry"]["center_mm"]["x"] = 0
        extra["index"] = 1
        data["segments"][1] = extra
        with self.assertRaisesRegex(RuntimeError, "exactly one"):
            audit.measure(data)

    def test_reject_coincident_partial_nonfinite_or_construction(self):
        for field, value in (("center_mm", dict(x=15, y=6, z=0)),
                             ("center_mm", dict(x=-9, y=-5, z=1)),
                             ("radius_mm", True), ("radius_mm", math.nan), ("radius_mm", 0),
                             ("complete_circle", False), ("complete_circle", 1)):
            data = profile()
            data["segments"][0]["geometry"][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(RuntimeError):
                audit.measure(data)
        data = profile()
        data["segments"][0]["construction"] = True
        with self.assertRaises(RuntimeError):
            audit.measure(data)

    def test_reject_partial_observation(self):
        for key, value in (("unit", "meter"), ("coordinate_system", "model"),
                           ("editing", True), ("geometry_complete", False), ("profile_segment_count", 5)):
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                audit.measure(dict(profile(), **{key: value}))

    def test_equal_spacing_does_not_prove_identity(self):
        first = audit.measure(profile())
        for field in ("translated", "radius-swap", "duplicate"):
            data = profile()
            a, b = (data["segments"][i]["geometry"] for i in (0, 3))
            if field == "translated":
                a["center_mm"]["x"] += 1
                b["center_mm"]["x"] += 1
            elif field == "radius-swap":
                a["radius_mm"], b["radius_mm"] = b["radius_mm"], a["radius_mm"]
            second = audit.measure(data)
            if field == "duplicate":
                second["circles"][1] = deepcopy(second["circles"][0])
            self.assertEqual(first["spacing_mm"], second["spacing_mm"])
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                audit.compare(first, second)

    def test_spacing_tolerance_is_checked_separately(self):
        writer = audit.measure(profile("cli"))
        data = profile("cli")
        for i in (0, 3):
            point = data["segments"][i]["geometry"]["center_mm"]
            point["x"] += math.copysign(0.75e-6, point["x"])
        with self.assertRaisesRegex(RuntimeError, "spacing changed"):
            audit.compare(writer, audit.measure(data))

    def test_reopen_chain_and_ambiguity_controls(self):
        params = sizes.trial.cases()["cli"]
        part = b"x" * 512
        item = dict(route="cli", sha256=hashlib.sha256(part).hexdigest())
        report = dict(session="test")
        rows = {}

        def emit(label, action, **details):
            rows[label] = dict(action=action, session_id="test", ok=True, **details)

        def raw(name):
            if name == "plate-cli-part.SLDPRT":
                return part
            if name.endswith(".exit.json"):
                return b"0"
            return json.dumps(rows[name[len("plate-cli-"):-5]]).encode()

        def run():
            return audit.audit_case(raw, report, item, params)

        writer = dict(document_id="d1", modified=True)
        saved = dict(writer, modified=False, path="plate-cli-part.SLDPRT")
        reader = dict(saved, document_id="d2")
        emit("create-plate", "feature.two-hole-plate", dimensions=params, document=writer,
             feature_id="writer-boss", sketch_id="writer-profile")
        emit("save", "document.save-as", api_saved=True, save_errors=0, save_warnings=0,
             document=saved, artifact=dict(size_bytes=len(part)))
        emit("open", "document.open", api_errors=0, api_warnings=0, document=reader,
             open_mode=dict(actual="resolved", actual_read_only=True, view_only=False, matches_request=True))
        emit("after", "document.inspect", document=reader)
        for phase, doc, close in (("writer", writer, "close"), ("reader", reader, "finish")):
            owner = dict(name="boss", type="Extrusion")
            sketch = dict(owner=owner, sketch_id=phase + "-profile", absorbed=True, type="ProfileFeature")
            boss = dict(owner, kind="boss-extrude", feature_id=phase + "-boss")
            emit(phase + "-profiles", "sketch.list", document=doc, sketches=[sketch], count=1)
            emit(phase + "-bosses", "feature.list", document=doc, features=[boss], count=1)
            emit(phase + "-inspect", "sketch.inspect", document=doc, sketch=sketch,
                 **profile("cli", reverse=phase == "reader"))
            emit(phase + "-faces", "entity.list", document=doc, face_count=8,
                 entities=sizes.native_data(params)["faces"]())
            emit(close, "document.close", document=doc, closed=True)
            emit(close + "-empty", "document.list", count=0)
        self.assertEqual(run()["reader"]["spacing_mm"], 24)
        for target, change in (
                (rows["open"]["open_mode"], dict(actual_read_only=False)),
                (rows["reader-inspect"]["sketch"], dict(sketch_id="writer-profile")),
                (rows["reader-bosses"]["features"][0], dict(feature_id="writer-boss")),
                (rows["reader-profiles"], dict(count=2, sketches=[sketch, sketch])),
                (rows["reader-faces"], dict(document=writer)),
                (rows["finish-empty"], dict(count=1)),
                (item, dict(sha256="0" * 64))):
            with self.subTest(change=change), patch.dict(target, change), self.assertRaises(RuntimeError):
                run()

    def test_archive_digest_precedes_parsing(self):
        with self.assertRaisesRegex(RuntimeError, "archive digest mismatch"):
            audit.audit(Path(__file__), "0" * 64, "public-plate-sizes")
