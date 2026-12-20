"""Synthetic operation receipts for scoped linked-diameter acceptance."""

import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_profile_diameters as case

from swcli.sketch_loops import validate_sketch_loops


def receipt(result):
    return SimpleNamespace(raw={"result": result}, replayed=False, success=result.get("ok", True),
                           result=result, require_result=lambda: result)


def observation(document, sketch, diameter, generation):
    values = (case._TARGET[0], case._TARGET[1], case._NEIGHBOR)
    ids = [f"{generation}-circle-{i}" for i in range(3)]
    rows = []
    for i, (x, y) in enumerate(values):
        rows.append(dict(construction=False, references=dict(contour=f"{generation}-hole-{i}", segment=ids[i]),
                         geometry=dict(complete_circle=True, center_mm=dict(x=x, y=y, z=0),
                                       radius_mm=(diameter if i < 2 else case._NEIGHBOR_DIAMETER) / 2)))
    for region, count in (("target", 4), ("neighbor", 3)):
        rows.extend(dict(construction=False, references=dict(contour=region), geometry={}) for _ in range(count))
    profiles = [dict(profile_id=f"{generation}-target", outer_contour_id="target",
                     hole_contour_ids=[f"{generation}-hole-{i}" for i in range(2)],
                     net_area_mm2=336 - math.pi * diameter**2 / 2, perimeter_mm=76 + 2 * math.pi * diameter),
                dict(profile_id=f"{generation}-neighbor", outer_contour_id="neighbor",
                     hole_contour_ids=[f"{generation}-hole-2"],
                     net_area_mm2=240 - math.pi * (4.5 / 2)**2,
                     perimeter_mm=24 + 2 * math.hypot(12, 20) + 4.5 * math.pi)]
    graph = [] if diameter == 3 else [
        dict(kind="diameter", segment=ids[0], driven_state=2, read_only=False, configuration="Default",
             native_name="D1", diameter_mm=diameter),
        dict(kind="equal_radius", first=ids[1], second=ids[0]),
    ]
    return dict(document=document, session_id="session", sketch=sketch, editing=False, geometry_complete=True,
                coordinate_system="sketch-local", unit="millimeter", model_to_sketch_transform=case.FRONT,
                segment_count=10, profile_segment_count=10, segments=rows, material_profiles=profiles,
                circle_relations=graph)


class ProfileDiameterProofTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "part.SLDPRT"

    def test_fixture_and_independent_relation_graph(self):
        expected = validate_sketch_loops(case.fixture())
        self.assertEqual([len(shape.holes) for shape in expected.loops], [2, 1])
        info = observation({}, {}, 5, "fresh")
        profile, other, ids, neighbor = case.check_sketch(info, 5, configuration="Default", driver_name="D1")
        self.assertEqual((profile["profile_id"], other["profile_id"]), ("fresh-target", "fresh-neighbor"))
        self.assertEqual(ids, ["fresh-circle-0", "fresh-circle-1"])
        self.assertEqual(neighbor, "fresh-circle-2")
        info["circle_relations"][1]["first"] = neighbor
        with self.assertRaisesRegex(ValueError, "equal-radius relation"):
            case.check_sketch(info, 5, configuration="Default", driver_name="D1")
        info["segments"][2]["geometry"]["radius_mm"] = 2.5
        with self.assertRaisesRegex(ValueError, "hole location or diameter"):
            case.check_sketch(info, 5, configuration="Default", driver_name="D1")

    def test_bracket_six_holes_across_quadrants(self):
        layout = case.BRACKET
        loops = validate_sketch_loops(case.fixture(layout)).loops
        self.assertEqual([len(shape.holes) for shape in loops], [6, 1])
        self.assertEqual(len({(x > 0, y > 0) for x, y in layout.holes}), 4)
        self.assertTrue(all(math.hypot(x, y) > 2.5 for x, y in layout.holes))
        ids = list("abcdef")
        order = [0, 3, 2, 1, 5, 4]
        result = dict(sketch_id="s", profile_id="p", segment_ids=[ids[i] for i in order],
                      centers_mm=[layout.holes[i] for i in order], diameters_mm=[5] * 6, mode="set",
                      from_mm=4, diameter_mm=5, attempted=True, may_have_changed=True, setter_attempted=True,
                      rebuilt=True, cleanup_errors=[], added_pairs=0)
        args = ("s", {"profile_id": "p"}, ids, "set", 4, 5, layout)
        case._check_link(result, *args)
        result["centers_mm"][1] = case._NEIGHBOR
        with self.assertRaisesRegex(ValueError, "wrong linked diameter"):
            case._check_link(result, *args)

    def writer(self, *, refused_may_write=False):
        client = Mock(session_id="session")
        doc = client.document
        initial = dict(document_id="part", active=True, type=1, title="零件1", path="", modified=False, update_stamp=140)
        states = {diameter: dict(initial, modified=True, update_stamp=139+diameter) for diameter in (3, 4, 5)}
        sketch = dict(sketch_id="sketch", name="Sketch", absorbed=False, dimensions_created=False)
        active = 3
        doc.list.return_value = receipt(dict(count=0))
        doc.create.return_value = receipt(dict(document=initial))
        doc.lease.acquire.return_value = receipt(dict(lease=dict(session_id="session", document_id="part",
                                                                 lease_id="lease", expires_in_seconds=240)))
        client.sketch.loops.return_value = receipt(dict(document=states[3], sketch=sketch, plane="front",
            editing=False, dimensions=dict(loops=case.fixture()), geometry_verification=dict(passed=True, native_closed=True)))

        def inspect(**params):
            info = observation(states[active], sketch, active, str(active))
            if info["circle_relations"]:
                info["circle_relations"][0]["native_name"] = "D1@Sketch@零件1.Part"
            return receipt(info)

        def link(**params):
            nonlocal active
            fail = (params["profile_id"] != f"{active}-target"
                    or params["segment_ids"] != [f"{active}-circle-0", f"{active}-circle-1"]
                    or params["diameter_mm"] == 9)
            if fail:
                code = "ProfileReferenceStale" if params["mode"] == "set" else "ValueError"
                return receipt(dict(ok=False, error=dict(type=code), document=states[active],
                    attempted=False, may_have_changed=refused_may_write, setter_attempted=False,
                    added_pairs=0, cleanup_errors=[]))
            active = params["diameter_mm"]
            values = {key: params[key] for key in ("sketch_id", "profile_id", "segment_ids", "mode", "from_mm", "diameter_mm")}
            return receipt(dict(ok=True, document=states[active], attempted=True, may_have_changed=True,
                setter_attempted=True, added_pairs=int(params["mode"] == "create"), cleanup_errors=[],
                rebuilt=True, native_name="D1@Sketch@零件1.Part", configuration="Default", centers_mm=case._TARGET,
                diameters_mm=[active, active], **values))

        client.sketch.inspect.side_effect = inspect
        client.sketch.link_diameter.side_effect = link
        profile = observation(states[5], sketch, 5, "5")["material_profiles"][0]
        solid = dict(states[5], update_stamp=148)
        geometry = dict(face_count=8, hole_count=2, volume_mm3=100, area_mm2=200)
        client.feature.extrude_profile.return_value = receipt(dict(document=solid, profile=profile, sketch_id="sketch",
            plane="front", reverse=False, depth_mm=case._DEPTH, rebuilt=True, feature=dict(name="Boss"),
            mutation=dict(attempted=True, creation_returned=True, may_have_changed=True),
            geometry_verification=dict(passed=True, solid_body_count=1, **geometry)))
        client.document.measure.return_value = receipt(dict(document=solid, session_id="session", metrics={}))
        client.entity.list.return_value = receipt(dict(document=solid, session_id="session"))

        def save(**params):
            self.path.write_bytes(b"fixture")
            return receipt(dict(api_saved=True, save_errors=0, save_warnings=0,
                                document=dict(solid, path=str(self.path), modified=False, update_stamp=149)))

        doc.save_as.side_effect = save
        doc.close.return_value = receipt(dict(closed=True))
        return client, geometry

    def test_only_accepts_known_document_qualifier_change(self):
        prior = dict(driver_name="D1@草图1@零件1.Part", sketch_name="草图1", created_title="零件1")
        self.assertEqual(case.saved_driver(prior, self.path, "part.SLDPRT"), "D1@草图1@part.Part")
        for change in (dict(driver_name="D2@草图1@零件1.Part"), dict(sketch_name="草图2"),
                       dict(created_title="零件2"), dict(driver_name="D1@草图1@part.Part")):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "original driver"):
                case.saved_driver(dict(prior, **change), self.path, "part")
        with self.assertRaisesRegex(ValueError, "saved title"):
            case.saved_driver(prior, self.path, "unrelated.SLDPRT")

    def test_writer_refreshes_references_and_reader_reuses_only_geometry_and_driver(self):
        writer, geometry = self.writer()
        with patch.object(case, "check_body", return_value=geometry):
            saved = case.run_stage(writer, self.path)
        requests = [call.kwargs for call in writer.sketch.link_diameter.call_args_list]
        self.assertEqual([item["profile_id"] for item in requests],
                         ["3-neighbor", "3-target", "3-target", "3-target", "3-target", "4-target"])
        self.assertEqual([item["diameter_mm"] for item in requests], [4, 4, 9, 4, 5, 5])
        self.assertEqual(requests[-2]["segment_ids"], requests[-1]["segment_ids"])
        self.assertEqual(requests[-2]["expected_update_stamp"], requests[-1]["expected_update_stamp"])
        self.assertEqual(writer.feature.extrude_profile.call_args.kwargs["profile_id"], "5-target")
        writer.document.save_as.assert_called_once()

        reader = Mock(session_id="session")
        state = dict(document_id="reopened", active=True, type=1, title=self.path.name,
                     path=str(self.path), modified=False, update_stamp=200)
        sketch = dict(name="Sketch", sketch_id="fresh-sketch", absorbed=True, owner={"name": "Boss"})
        reader.document.list.return_value = receipt(dict(count=0))
        reader.document.open.return_value = receipt(dict(document=state, open_mode=dict(
            actual_read_only=True, actual="resolved", view_only=False)))
        reader.sketch.list.return_value = receipt(dict(document=state, session_id="session", count=1, sketches=[sketch]))
        info = observation(state, sketch, 5, "reopened")
        info["circle_relations"][0]["native_name"] = "D1@Sketch@part.Part"
        reader.sketch.inspect.return_value = receipt(info)
        reader.document.measure.return_value = receipt(dict(document=state, session_id="session", metrics={}))
        reader.entity.list.return_value = receipt(dict(document=state, session_id="session"))
        reader.document.close.return_value = receipt(dict(closed=True))
        with patch.object(case, "check_body", return_value=geometry):
            reopened = case.run_stage(reader, self.path, saved["sha256"], previous=saved)
        self.assertEqual(reopened["sha256"], saved["sha256"])
        self.assertEqual(saved["driver_name"], "D1@Sketch@零件1.Part")
        self.assertEqual(reopened["driver_name"], "D1@Sketch@part.Part")
        reader.sketch.link_diameter.assert_not_called()
        reader.feature.extrude_profile.assert_not_called()
        reader.document.save_as.assert_not_called()
        reader.document.save.assert_not_called()

    def test_uncertain_refusal_stops_without_any_further_edit(self):
        writer, _ = self.writer(refused_may_write=True)
        with self.assertRaisesRegex(ValueError, "zero write"):
            case.run_stage(writer, self.path)
        writer.sketch.link_diameter.assert_called_once()
        writer.feature.extrude_profile.assert_not_called()
        writer.document.save_as.assert_not_called()

    def test_body_verifies_world_geometry_and_excludes_neighbor_hole(self):
        profile = observation({}, {}, 5, "fixture")["material_profiles"][0]
        area = 336 - 12.5 * math.pi
        faces = []

        def plane(axis, sign, position, size):
            normal, point = [0, 0, 0], [0, 0, 0]
            normal[axis], point[axis] = sign, position
            faces.append(dict(surface_kind="plane", area_mm2=size, surface_geometry=dict(
                available=True, coordinate_system="part-model", plane=dict(outward_normal=normal, point_mm=point))))

        for axis, lo, hi, size in ((0, 0, 24, 84), (1, 0, 14, 144), (2, 0, 6, area)):
            plane(axis, -1, lo, size)
            plane(axis, 1, hi, size)
        for x, y in ((4, 5), (16, 8)):
            faces.append(dict(surface_kind="cylinder", area_mm2=30*math.pi, surface_geometry=dict(
                available=True, coordinate_system="part-model", cylinder=dict(
                    axis_direction=[0, 0, 1], axis_point_mm=[x, y, 2], radius_mm=2.5))))
        metrics = dict(solid_body_count=1, volume_mm3=6*area, surface_area_mm2=2*area+6*(76+10*math.pi))
        observed = dict(body_count=1, face_count=8, entities=list(reversed(faces)))
        self.assertEqual(case.check_body(metrics, observed, profile)["hole_count"], 2)
        faces[-1]["surface_geometry"]["cylinder"]["axis_point_mm"][:2] = case._NEIGHBOR
        with self.assertRaisesRegex(ValueError, "wrong linked bore"):
            case.check_body(metrics, observed, profile)
