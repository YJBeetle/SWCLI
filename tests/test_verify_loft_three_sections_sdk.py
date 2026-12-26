"""Offline tests for the isolated SDK three-section verifier."""
import copy
import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

PATH = Path(__file__).resolve().parents[1] / "scripts/ci/verify_loft_three_sections_sdk.py"
SPEC = importlib.util.spec_from_file_location("verify_loft_three_sections_sdk", PATH)
gate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gate)


def layout():
    def item(x):
        return dict(type={"code": 0}, face_count=1, edge_count=1,
                    approximate_bounding_box=dict(unit="meter", coordinate_system="model",
                        minimum=dict(x=(x-2)/1000), maximum=dict(x=(x+2)/1000)))

    def body(x):
        return dict(faces=[{}], edges=[dict(curve_kind="line", parameter_data=dict(
            start_point_mm=[x-2, 0, 0], end_point_mm=[x+2, 0, 0]))])

    return dict(bodies=dict(count=2, items=[item(30), item(0)])), [body(30), body(0)]


def proof(wrong, index, before, frame, diag, needs):
    after = before + 2
    scope = dict(released=True, explicit=True, auto_select=False, body_count=1, solid_count=2,
                 feature_index=4, feature_name="Cut",
                 target_body_index=index, identity_verified=not wrong, matches_rollback_body=not wrong,
                 matches_tree_end_body=not wrong, stamp_before=before, stamp_during=before+1,
                 stamp_after=after, diagnostics_before=diag, needs_rebuild_before=needs)
    if not wrong:
        scope.update(profiles=["P1", "P2", "P3"], guide="G")
        scope["guide_intersections"] = [
            dict(profile=name, center_mm=[x, y, 0.], radius_mm=.7, point_mm=[x+.7, y, 0.], parameter=y/30)
            for name, x, y in (("P1", 2., 0.), ("P2", 2.2, 15.), ("P3", 2., 30.))]
    result = dict(ok=not wrong, attempted=True, may_have_changed=True,
                  completed=["AccessSelections", "ReleaseSelectionAccess"], cleanup_errors=[],
                  loft_scope=scope, parametric=dict(frame, update_stamp=after),
                  diagnostics=diag, needs_rebuild=needs)
    if wrong:
        result["error"] = dict(message="loft scope body differs")
    return result


class Reply:
    counter = 0

    def __init__(self, result, ok=True):
        Reply.counter += 1
        self.request_id = str(Reply.counter)
        self.replayed = False
        self.result = result
        self.ok = ok
        self.raw = dict(result=result, success=ok, request_id=self.request_id)

    def require_result(self):
        if not self.ok:
            raise ValueError("unexpected failure")
        return self.result


class FakeClient:
    def __init__(self, path):
        self.document = self
        self.entity = self
        self.lease = self
        self.path = path
        self.stamp = 12
        self.opened = False
        self.calls = []
        self.structure, self.bodies = layout()
        self.frame = dict(scope="tree_end", update_stamp=12, configuration="Default", features=[
            dict(name="P1", kind="ProfileFeature"), dict(name="P2", kind="ProfileFeature"),
            dict(name="P3", kind="ProfileFeature"), dict(name="G", kind="3DProfileFeature",
                equation_curves=[{}]), dict(name="Cut", index=4, kind="BlendCut", rolled_back=False, suppressed=False)])
        self.diag = dict(healthy=True, truncated=False)

    def descriptor(self):
        return dict(document_id="d-abc234", active=True, type=1, update_stamp=self.stamp,
                    modified=False, path=str(self.path))

    def list(self):
        return Reply(dict(count=int(self.opened)))

    def open(self, **kwargs):
        assert kwargs == dict(path=str(self.path), mode="resolved", read_only=True)
        self.opened = True
        return Reply(dict(document=self.descriptor(), open_mode=dict(actual="resolved", actual_read_only=True,
                                                                   view_only=False)))

    def acquire(self, **kwargs):
        return Reply(dict(lease=dict(document_id="d-abc234", lease_id="l-abc234abc234")))

    def diagnose(self, **kwargs):
        return Reply(dict(document=self.descriptor(), parametric=self.frame, diagnostics=self.diag, needs_rebuild=0))

    def inspect(self, **kwargs):
        return Reply(dict(document=self.descriptor(), structure=self.structure))

    def reference_snapshot(self, **kwargs):
        return Reply(dict(document=self.descriptor(), captured_update_stamp=self.stamp,
                          observation=dict(unchanged=True), bodies=self.bodies, reference=str(self.stamp)))

    def verify_loft_scope(self, **kwargs):
        if kwargs["target_reference"] != str(self.stamp):
            raise ValueError("stale loft target snapshot")
        index = kwargs["target_body_index"]
        wrong = index == 0
        self.calls.append((index, self.stamp))
        result = proof(wrong, index, self.stamp, self.frame, self.diag, 0)
        self.stamp += 2
        result["document"] = self.descriptor()
        return Reply(result, not wrong)

    def reference_compare(self, **kwargs):
        return Reply(dict(document=self.descriptor(), bodies=self.bodies, native_status=0,
                          observation=dict(unchanged=True),
                          correspondence=[dict(body=i, faces=[0], edges=[0]) for i in range(2)]))

    def close(self, **kwargs):
        self.opened = False
        return Reply(dict(closed=True))


class ThreeSectionVerifierTests(unittest.TestCase):
    def test_geometry_checks_mapped_members(self):
        _, original = layout()
        current = list(reversed(copy.deepcopy(original)))
        mapping = [dict(body=i, faces=[0], edges=[0]) for i in (1, 0)]
        gate.verify_geometry(original, current, mapping)
        current[0]["edges"][0]["parameter_data"]["start_point_mm"][0] += 1
        with self.assertRaisesRegex(ValueError, "edges geometry changed"):
            gate.verify_geometry(original, current, mapping)
        self.assertFalse(gate.same_geometry(True, 1))
        self.assertFalse(gate.same_geometry(float("nan"), float("nan")))

    def test_roles_do_not_follow_native_order(self):
        structure, bodies = layout()
        self.assertEqual(gate.roles(structure, bodies), (1, 0))
        bad = copy.deepcopy(bodies)
        bad[0]["edges"][0]["parameter_data"]["start_point_mm"][0] = 0
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            gate.roles(structure, bad)

    def test_proof_rejects_missing_middle_or_unreleased_access(self):
        frame = dict(features=[dict(name=n, kind="ProfileFeature") for n in ("P1", "P2", "P3")]
                     + [dict(name="G", kind="3DProfileFeature", equation_curves=[{}]),
                        dict(name="Cut", index=4, kind="BlendCut")])
        diag = dict(healthy=True)
        good = proof(False, 1, 12, frame, diag, 0)
        self.assertEqual(gate.verify_proof(good, wrong=False, index=1, before=12, frame=frame,
                                           diagnostics=diag, needs_rebuild=0), 14)
        wrong_point = copy.deepcopy(good["loft_scope"]["guide_intersections"])
        wrong_point[1]["point_mm"][0] = 1.5
        for key, value in (("profiles", ["P1", "P3"]), ("released", False),
                           ("guide_intersections", wrong_point),
                           ("matches_tree_end_body", False), ("auto_select", True)):
            bad = copy.deepcopy(good)
            bad["loft_scope"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                gate.verify_proof(bad, wrong=False, index=1, before=12, frame=frame,
                                  diagnostics=diag, needs_rebuild=0)

    def test_drift_after_wrong_target_stops_before_second_access(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "three.SLDPRT"
            path.write_bytes(b"fixture")
            client = FakeClient(path)
            compare = client.reference_compare

            def drift(**kwargs):
                reply = compare(**kwargs)
                reply.result["bodies"] = copy.deepcopy(client.bodies)
                reply.result["bodies"][1]["edges"][0]["parameter_data"]["start_point_mm"][1] += 1
                return reply

            client.reference_compare = drift
            with patch.object(gate, "validate_operation_result"), self.assertRaisesRegex(
                    ValueError, "edges geometry changed"):
                gate.run_stage(client, path, gate.digest(path), lambda **event: None)
            self.assertEqual(client.calls, [(0, 12)])

    def test_complete_readonly_flow_and_stale_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "three.SLDPRT"
            path.write_bytes(b"fixture")
            sha = hashlib.sha256(path.read_bytes()).hexdigest()
            client = FakeClient(path)
            events = []
            with patch.object(gate, "validate_operation_result"):
                self.assertEqual(gate.run_stage(client, path, sha, lambda **event: events.append(event)), sha)
            self.assertEqual(client.calls, [(0, 12), (1, 14)])
            self.assertFalse(client.opened)
            self.assertEqual(path.read_bytes(), b"fixture")
            self.assertIn(dict(client_rejection="stale loft target snapshot"), events)

    def test_four_section_intersections_must_bind_each_guide_in_order(self):
        frame = copy.deepcopy(FakeClient(None).frame)
        frame["features"].extend([dict(name="Extra", kind="ProfileFeature"),
                                  dict(name="G2", kind="3DProfileFeature", equation_curves=[{}])])
        diag = dict(healthy=True)
        good = proof(False, 1, 12, frame, diag, 0)
        scope = good["loft_scope"]
        scope["profiles"].insert(1, "Extra")
        hits = scope["guide_intersections"]
        hits.insert(1, dict(profile="Extra", center_mm=[2.168, 9., 0.], point_mm=[2.868, 9., 0.],
                            radius_mm=.7, parameter=.3))
        ctx = dict(wrong=False, index=1, before=12, frame=frame, diagnostics=diag, needs_rebuild=0)
        self.assertEqual(gate.verify_proof(good, section_count=4, **ctx), 14)
        with self.assertRaises(ValueError):
            gate.verify_proof(good, **ctx)
        other = copy.deepcopy(hits)
        for hit in other:
            hit["point_mm"][0] = hit["center_mm"][0] - .7
        scope["guides"] = [dict(name=scope.pop("guide"), intersections=scope.pop("guide_intersections")),
                           dict(name="G2", intersections=other)]
        ctx.update(section_count=4, dual_guides=True)
        self.assertEqual(gate.verify_proof(good, **ctx), 14)
        for mutate in (lambda g: g.reverse(), lambda g: g[1]["intersections"].pop(1),
                       lambda g: g[1].update(name="G"), lambda g: g[0]["intersections"].reverse(),
                       lambda g: g[1]["intersections"][1].update(point_mm=[2.868, 9., 0.])):
            bad = copy.deepcopy(good)
            mutate(bad["loft_scope"]["guides"])
            with self.assertRaises(ValueError):
                gate.verify_proof(bad, **ctx)

    def test_extended_dual_guide_proof_checks_every_profile_including_last_added_plane(self):
        for count in (2, 9, True, 8., "8"):
            with self.assertRaises(ValueError):
                gate.section_layout(count, True)
        for count in range(5, 9):
            frame = copy.deepcopy(FakeClient(None).frame)
            names = ["P" + str(i+1) for i in range(count)]
            frame["features"].extend(dict(name=n, kind="ProfileFeature") for n in names[3:])
            frame["features"].append(dict(name="G2", kind="3DProfileFeature", equation_curves=[{}]))
            diag = dict(healthy=True)
            ctx = dict(wrong=False, index=1, before=12, frame=frame, diagnostics=diag, needs_rebuild=0,
                       section_count=count, dual_guides=True)
            result = proof(False, 1, 12, frame, diag, 0)
            scope = result["loft_scope"]
            scope.pop("guide")
            scope.pop("guide_intersections")
            scope.update(profiles=names, guides=[])
            stations = sorted([(0., 2.), (15., 2.2), (30., 2.), (9., 2.168), (21., 2.168),
                               (3., 2.072), (27., 2.072), (12., 2.192)][:count])
            for guide, offset in (("G", .7), ("G2", -.7)):
                hits = [dict(profile=n, center_mm=[x, y, 0.], point_mm=[x+offset, y, 0.],
                             radius_mm=.7, parameter=y/30.) for n, (y, x) in zip(names, stations)]
                scope["guides"].append(dict(name=guide, intersections=hits))
            self.assertEqual(gate.verify_proof(result, **ctx), 14)
            for i in range(count):
                bad = copy.deepcopy(result)
                bad["loft_scope"]["guides"][1]["intersections"][i]["point_mm"][1] += .001
                with self.assertRaisesRegex(ValueError, "intersection differs"):
                    gate.verify_proof(bad, **ctx)

    def test_wrong_digest_never_contacts_client(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "three.SLDPRT"
            path.write_bytes(b"fixture")
            with self.assertRaisesRegex(ValueError, "wrong isolated copy"):
                gate.run_stage(None, path, "0"*64, lambda **event: None)


if __name__ == "__main__":
    unittest.main()
