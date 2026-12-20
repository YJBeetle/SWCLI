import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_profile_boss as case


def response(result, *, error=None):
    return SimpleNamespace(raw={"result": result}, replayed=False, success=error is None,
                           error=SimpleNamespace(code=error) if error else None,
                           result=result, require_result=lambda: result)


def model(choice):
    plate = choice == "plate"
    depth = 5.5 if plate else 3.25
    area = 600 + 37 * math.pi if plate else 216
    perimeter = 80 + 20 * math.pi if plate else 60
    rows = []

    def plane(axis, sign, position, size):
        point, normal = [0, 0, 0], [0, 0, 0]
        point[axis], normal[axis] = position, sign
        rows.append(dict(surface_kind="plane", area_mm2=size, surface_geometry=dict(
            available=True, coordinate_system="part-model", plane=dict(point_mm=point, outward_normal=normal))))

    plane(2, -1 if plate else 1, 0, area)
    plane(2, 1 if plate else -1, depth if plate else -depth, area)
    if plate:
        plane(0, -1, 0, 20*depth)
        plane(1, -1, 0, 30*depth)
        plane(1, 1, 20, 30*depth)
        for x, y, r, sweep in [(30, 10, 10, math.pi), (7, 5, 2, math.tau), (22, 14, 3, math.tau)]:
            rows.append(dict(surface_kind="cylinder", area_mm2=r*sweep*depth, surface_geometry=dict(
                available=True, coordinate_system="part-model", cylinder=dict(
                    axis_point_mm=[x, y, 1], axis_direction=[0, 0, 1], radius_mm=r))))
    else:
        for axis, sign, position, length in [(0, -1, 55, 12), (0, 1, 73, 12), (1, -1, 4, 18), (1, 1, 16, 18)]:
            plane(axis, sign, position, length*depth)
    metrics = dict(solid_body_count=1, volume_mm3=area*depth, surface_area_mm2=2*area + perimeter*depth)
    entities = dict(body_count=1, face_count=len(rows), entities=rows)
    return metrics, entities


class ProfileBossTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "private.SLDPRT"
        self.path.write_bytes(b"fixture")
        self.feature = dict(name="boss", feature_id="f-123456", type="Extrusion")

    def profiles(self, reader=False):
        offset = 30 if reader else 0
        return [dict(profile_id=f"sp-{index + offset:032x}", outer_contour_id=f"se-{index + 10:032x}",
                     hole_contour_ids=["a", "b"] if index == 1 else [],
                     net_area_mm2=600 + 37*math.pi if index == 1 else 216,
                     perimeter_mm=80 + 20*math.pi if index == 1 else 60) for index in (1, 2)]

    def client(self, choice, *, previous=None, stale_write=False):
        reader = previous is not None
        client = Mock(session_id="session")
        doc = client.document
        start = dict(document_id="d-123456", path=str(self.path), active=True, type=1,
                     modified=False, update_stamp=140)
        end = start if reader else dict(start, modified=True, update_stamp=142)
        doc.list.return_value = response(dict(count=0))
        doc.open.return_value = response(dict(document=start, open_mode=dict(actual="resolved",
                                               actual_read_only=reader, view_only=False)))
        doc.lease.acquire.return_value = response(dict(lease=dict(
            document_id=start["document_id"], session_id=client.session_id, expires_in_seconds=240,
            lease_id="lease")))
        sketch = dict(name="sketch", type="ProfileFeature", sketch_id="s-fresh" if reader else "s-old",
                      absorbed=reader, owner=dict(name="boss", type="ICE") if reader else None)
        client.sketch.list.return_value = response(dict(document=start, count=1, sketches=[sketch]))
        client.sketch.inspect.return_value = response(dict(document=start, session_id=client.session_id,
                                                           sketch=sketch))
        metrics, faces = model(choice)
        client.document.measure.return_value = response(dict(document=end, metrics=metrics))
        client.entity.list.return_value = response(dict(document=end, **faces))
        index, depth, reverse = case.CHOICES[choice]
        profile = self.profiles()[index]
        proof = dict(passed=True, solid_body_count=1, face_count=faces["face_count"],
                     hole_count=len(profile["hole_contour_ids"]), volume_mm3=metrics["volume_mm3"],
                     area_mm2=metrics["surface_area_mm2"])
        client.feature.extrude_profile.side_effect = [
            response(dict(ok=False, document=start, mutation={key: stale_write for key in case._MUTATION}),
                     error="ProfileReferenceStale"),
            response(dict(ok=True, document=end, profile=profile, sketch_id=sketch["sketch_id"], depth_mm=depth,
                          reverse=reverse, rebuilt=True, feature=self.feature,
                          mutation={key: True for key in case._MUTATION}, geometry_verification=proof)),
        ]

        def save(**params):
            self.path.write_bytes(b"extrusion")
            return response(dict(api_saved=True, save_errors=0, save_warnings=0, document=end,
                                 document_after=dict(path=str(self.path), modified=False, update_stamp=143)))

        doc.save.side_effect = save
        doc.close.return_value = response(dict(closed=True))
        return client

    def test_writer_selects_only_one_outline_and_reader_uses_new_profile_ids(self):
        for choice in case.CHOICES:
            with self.subTest(choice=choice):
                self.path.write_bytes(b"fixture")
                client = self.client(choice)
                with patch.object(case, "verify_groups", return_value=self.profiles()) as groups:
                    saved = case.run_stage(client, self.path, case.digest(self.path), None, choice=choice)
                    self.assertEqual(groups.call_args.args[1]["sketch_id"], "s-old")
                stale, good = [call.kwargs for call in client.feature.extrude_profile.call_args_list]
                self.assertNotEqual(stale["profile_id"], good["profile_id"])
                self.assertEqual(dict(stale, profile_id=good["profile_id"]), good)
                self.assertEqual(good["profile_id"], saved["profile_id"])
                self.assertEqual(good["reverse"], choice == "rectangle")
                client.document.save.assert_called_once()
                self.assertEqual(client.document.close.call_args.kwargs["expected_update_stamp"], 143)

                reader = self.client(choice, previous=saved)
                with patch.object(case, "verify_groups", return_value=self.profiles(reader=True)):
                    reopened = case.run_stage(reader, self.path, saved["sha256"], None, choice=choice, previous=saved)
                self.assertNotEqual(saved["profile_id"], reopened["profile_id"])
                self.assertEqual(saved["geometry"], reopened["geometry"])
                reader.document.save.assert_not_called()
                reader.feature.extrude_profile.assert_not_called()

    def test_fake_profile_mutation_prevents_real_request(self):
        client = self.client("plate", stale_write=True)
        with patch.object(case, "verify_groups", return_value=self.profiles()), self.assertRaisesRegex(
                ValueError, "without mutation"):
            case.run_stage(client, self.path, case.digest(self.path), None)
        client.feature.extrude_profile.assert_called_once()
        client.document.save.assert_not_called()

    def test_independent_geometry_rejects_wrong_bore_and_unselected_outline(self):
        plate, rectangle = self.profiles()
        measurement, faces = model("plate")
        faces["entities"][-1]["surface_geometry"]["cylinder"]["axis_point_mm"][0] += 1
        with self.assertRaisesRegex(ValueError, "curved side or bore"):
            case.check_geometry(measurement, faces, "plate", plate)
        measurement, faces = model("rectangle")
        faces["entities"][-1]["surface_geometry"]["plane"]["point_mm"][1] = 20
        with self.assertRaisesRegex(ValueError, "planar face"):
            case.check_geometry(measurement, faces, "rectangle", rectangle)

    def test_unique_creation_can_use_cli_or_mcp_in_sdk_session(self):
        for transport, choice in (("cli", "rectangle"), ("mcp", "plate")):
            with self.subTest(transport=transport, choice=choice):
                self.path.write_bytes(b"fixture")
                client = self.client(choice)
                extrude = client.feature.extrude_profile
                refused, created = list(extrude.side_effect)
                extrude.side_effect = [refused]
                record = Mock()
                with patch.object(case, "verify_groups", return_value=self.profiles()), patch.object(
                        case, "call_client", return_value=created.result) as transported:
                    saved = case.run_stage(client, self.path, case.digest(self.path), record, choice=choice,
                                           writer_transport=transport)

                extrude.assert_called_once()
                self.assertNotEqual(extrude.call_args.kwargs["profile_id"], saved["profile_id"])
                actual_client, actual_transport, operation, params, ctx, argv, sink = transported.call_args.args
                self.assertIs(actual_client, client)
                self.assertIs(sink, record)
                self.assertEqual((actual_transport, operation), (transport, "feature.extrude-profile"))
                index, depth, reverse = case.CHOICES[choice]
                self.assertEqual(params, dict(sketch_id="s-old", depth_mm=depth, reverse=reverse,
                                              profile_id=self.profiles()[index]["profile_id"]))
                self.assertEqual(ctx, dict(document_id="d-123456", expected_update_stamp=140, lease_id="lease"))
                self.assertEqual(argv, [
                    "feature", "extrude-profile", "s-old", "--profile-id", params["profile_id"],
                    "--depth-mm", str(depth), "--document", "d-123456", "--if-update-stamp", "140",
                    "--lease", "lease", "--json",
                ] + (["--reverse"] if reverse else []))
                client.document.save.assert_called_once()

    def test_failed_transport_or_wrong_creation_receipt_never_falls_back(self):
        for wrong_receipt in (False, True):
            with self.subTest(wrong_receipt=wrong_receipt):
                client = self.client("plate")
                extrude = client.feature.extrude_profile
                refused, created = list(extrude.side_effect)
                extrude.side_effect = [refused]
                dispatch = (dict(return_value=dict(created.result, depth_mm=99)) if wrong_receipt
                            else dict(side_effect=ValueError("transport failed")))
                with patch.object(case, "verify_groups", return_value=self.profiles()), patch.object(
                        case, "call_client", **dispatch) as transported, self.assertRaises(ValueError):
                    case.run_stage(client, self.path, case.digest(self.path), None, writer_transport="mcp")
                transported.assert_called_once()
                extrude.assert_called_once()
                client.document.save.assert_not_called()
