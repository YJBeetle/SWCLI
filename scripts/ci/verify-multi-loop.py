"""Private one-shot Windows check of one generated three-loop front sketch."""

import argparse
from dataclasses import asdict
import hashlib
import importlib.util
import json
import math
from pathlib import Path

from swcli.hosts.windows import _com_value as read, _dispatch
from swcli.hosts.windows_contours import _mm, _point
from swcli.hosts.windows_dimension_discovery import _state
from swcli.hosts.windows_documents import _diagnose_features, open_windows_document_with_handle
from swcli.hosts.windows_entity_observation import observe_part_faces_with_handles
from swcli.hosts.windows_feature_depth_profiles import _owned_profile, _profile_transform
from swcli.hosts.windows_feature_inspection import _same, _types
from swcli.hosts.windows_features import extrude_sketch_windows_with_handle
from swcli.hosts.windows_measurements import measure_part_windows
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_parts import create_part_windows_with_handle
from swcli.hosts.windows_shell_geometry import matches_faces
from swcli.hosts.windows_sketches import (
    _create_profile_sketch_windows_with_handle, _create_without_inference, _features,
)
from swcli.multi_loop_geometry import validate_rectangle_with_holes
from swcli.polygon_geometry import TOLERANCE_MM


spec = importlib.util.spec_from_file_location(
    "circle_position", Path(__file__).with_name("verify-circle-position.py"))
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)
checked = runner.checked
catalog = runner.load_helper("gate_support/contour_native.py")._check_catalog


def fixture():
    return dict(lower_left_mm=dict(x=-10, y=-5), upper_right_mm=dict(x=10, y=5),
                holes=[dict(center_mm=dict(x=4, y=2), radius_mm=1),
                       dict(center_mm=dict(x=-3, y=-1), radius_mm=2)])


def preflight():
    expected = validate_rectangle_with_holes(**fixture())
    rejected = {}
    for name, x, y in (("wall-tangent", 9, 2), ("hole-tangent", 0, -1),
                       ("overlap", -1, -1), ("nested", -3, -1)):
        invalid = fixture()
        invalid["holes"][0]["center_mm"] = dict(x=x, y=y)
        try:
            validate_rectangle_with_holes(**invalid)
        except ValueError as error:
            rejected[name] = str(error)
        else:
            raise RuntimeError("invalid fixture accepted: " + name)
    return dict(input=fixture(), analytic=asdict(expected), rejected=rejected)


def edges(expected):
    vertices = expected.outer.vertices_mm
    return list(zip(vertices, vertices[1:] + vertices[:1]))


def create_segments(manager, expected, call):
    created = []
    for index, (a, b) in enumerate(edges(expected)):
        segment = call(f"CreateLine[{index}]", lambda: manager.CreateLine(
            a[0] / 1000, a[1] / 1000, 0., b[0] / 1000, b[1] / 1000, 0.))
        checked(segment is not None, "failed to create outer line")
        created.append(segment)
    for index, hole in enumerate(expected.holes):
        x, y = hole.center_mm
        segment = call(f"CreateCircleByRadius[{index}]", lambda: manager.CreateCircleByRadius(
            x / 1000, y / 1000, 0., hole.radius_mm / 1000))
        checked(segment is not None, "failed to create inner circle")
        created.append(segment)
    return created


def observe_sketch(sketch, expected):
    checked(read(sketch, "Is3D") is False, "expected a 2D sketch")
    segments = tuple(read(sketch, "GetSketchSegments") or ())
    loops = tuple(read(sketch, "GetSketchContours") or ())
    checked(len(segments) == 6 and len(loops) == 3
            and all(read(_dispatch(loop), "IsClosed") is True for loop in loops),
            "expected six segments and three closed contours")
    lines, holes = edges(expected), list(expected.holes)
    rows = []
    for raw in segments:
        segment = _dispatch(raw)
        kind = read(segment, "GetType")
        checked(type(kind) is int and kind in (0, 1) and read(segment, "ConstructionGeometry") is False,
                "unexpected sketch segment")
        if kind == 0:
            a, b = (_point(segment, key) for key in ("GetStartPoint2", "GetEndPoint2"))
            matches = [(p, q) for p, q in lines if any(
                max(math.dist(a, x), math.dist(b, y)) <= TOLERANCE_MM
                for x, y in ((p, q), (q, p)))]
            checked(len(matches) == 1, "wrong or repeated frame edge")
            lines.remove(matches[0])
            rows.append(dict(start_mm=a, end_mm=b))
        else:
            circle = read(segment, "IsCircle")
            center = _point(segment, "GetCenterPoint2")
            radius = _mm(read(segment, "GetRadius"))
            matches = [h for h in holes if math.dist(center, h.center_mm) <= TOLERANCE_MM
                       and abs(radius - h.radius_mm) <= TOLERANCE_MM]
            checked(type(circle) in (bool, int) and circle == 1 and len(matches) == 1,
                    "wrong, partial or repeated circle")
            holes.remove(matches[0])
            rows.append(dict(center_mm=center, radius_mm=radius))
    checked(not lines and not holes, "incomplete three-loop profile")
    return dict(passed=True, closed_contours=len(loops), segments=rows)


def verify_solid(metrics, faces, expected):
    def near(actual, target):
        return type(actual) in (int, float) and math.isclose(actual, target, rel_tol=0, abs_tol=1e-5)

    area = expected.area_mm2
    checked(type(metrics["solid_body_count"]) is int and metrics["solid_body_count"] == 1
            and near(metrics["volume_mm3"], area * 10)
            and near(metrics["surface_area_mm2"], 2 * area + 10 * expected.perimeter_mm),
            "wrong body count, volume or surface area")
    checked(all(near(metrics["centroid_mm"][axis], value)
                for axis, value in zip("xyz", (*expected.centroid_mm, 5))), "wrong centroid")

    planes = [f for f in faces if f["surface_kind"] == "plane"]
    cylinders = [f for f in faces if f["surface_kind"] == "cylinder"]
    checked(len(faces) == 8 and len(cylinders) == 2 and matches_faces(planes, (
        (0, -1, -10, 100), (0, 1, 10, 100), (1, -1, -5, 200), (1, 1, 5, 200),
        (2, -1, 0, area), (2, 1, 10, area))), "unexpected planar boundaries")
    for face in planes:
        normal = face["surface_geometry"]["plane"]["outward_normal"]
        loops = face["loop_count"]
        checked(type(loops) is int and loops == (3 if abs(normal[2]) > .5 else 1),
                "expected two holes on each end face and none on the sides")
    for hole in expected.holes:
        def matches(face):
            cylinder = face["surface_geometry"]["cylinder"]
            axis = cylinder["axis_direction"]
            return (abs(axis[0]) <= 1e-8 and abs(axis[1]) <= 1e-8
                    and abs(abs(axis[2]) - 1) <= 1e-8
                    and math.dist(cylinder["axis_point_mm"][:2], hole.center_mm) <= TOLERANCE_MM
                    and abs(cylinder["radius_mm"] - hole.radius_mm) <= TOLERANCE_MM
                    and abs(face["area_mm2"] - math.tau * hole.radius_mm * 10) <= 1e-4)
        checked(sum(matches(f) for f in cylinders) == 1, "through-hole wall differs")


def verify_stage(app, document, expected, transform, constants, call, evidence, *, created=None):
    before = evidence["before"] = _state(document)[0]
    checked(not before["editing"], "active sketch after extrusion")
    bosses = [f for f in _features(document) if _types(f)[1] == "Extrusion"]
    checked(len(bosses) == 1, "expected a single boss")
    boss = bosses[0]
    profile, parents, sketch = _owned_profile(app, document, boss)
    if created is not None:
        checked(_same(app, profile, created[0]) and _same(app, boss, created[1]),
                "wrong absorbed sketch or boss")
    evidence.update(parent_ids=parents, transform=_profile_transform(sketch))
    checked(len(transform) == 16 and all(abs(a - b) <= 1e-9 for a, b in
            zip(transform, evidence["transform"])), "sketch transform changed")
    evidence["profile"] = call("read-profile", lambda: observe_sketch(sketch, expected))
    definition = read(boss, "GetDefinition")
    evidence.update(depth_mm=_mm(definition.GetDepth(True)), end_condition=definition.GetEndCondition(True),
                    reverse=read(definition, "ReverseDirection"), both=read(definition, "BothDirections"))
    checked(type(evidence["end_condition"]) is int and evidence["end_condition"] == constants["swEndCondBlind"]
            and abs(evidence["depth_mm"] - 10) <= TOLERANCE_MM
            and evidence["reverse"] is False and evidence["both"] is False, "wrong blind boss definition")
    measured = evidence["measurement"] = call("measure", lambda: measure_part_windows(document=document))
    checked(measured["ok"] and not measured.get("warnings"), "failed to measure part")
    observation, bindings = call("faces", lambda: observe_part_faces_with_handles(app, document))
    evidence["topology"] = observation
    checked(observation["ok"] and len(bindings) == 8, "failed to verify eight face identities")
    for row, binding in zip(observation["faces"], bindings):
        if row["surface_kind"] == "plane":
            row["loop_count"] = read(binding.face, "GetLoopCount")
    verify_solid(measured["metrics"], observation["faces"], expected)
    diagnostic = evidence["diagnostics"] = _diagnose_features(document, 500)
    evidence["needs_rebuild"] = read(document.Extension, "NeedsRebuild2")
    evidence["after"] = _state(document)[0]
    checked(diagnostic["healthy"] and not diagnostic["truncated"] and evidence["needs_rebuild"] == 0
            and evidence["after"] == before, "unhealthy or changed part")


def build(app, document, constants, expected, call, case):
    warnings = case["mode_warnings"] = []
    result, profile = call("profile", lambda: _create_profile_sketch_windows_with_handle(
        app=app, document=document, plane="front", action="private.multi-loop",
        dimensions=case["input"],
        create_segments=lambda manager: _create_without_inference(
            manager, lambda: create_segments(manager, expected, call), warnings,
            native_method="CreateLine/CreateCircleByRadius", shape="three-loop profile"),
        verify_sketch=lambda sketch: observe_sketch(sketch, expected)))
    case["profile"] = result
    checked(result["ok"] and profile is not None and not warnings and not result.get("warnings"),
            "sketch creation, verification or mode restoration failed")
    result, boss = call("boss", lambda: extrude_sketch_windows_with_handle(
        app=app, document=document, sketch_feature=profile, depth_mm=10, reverse=False))
    case["boss"] = result
    checked(result["ok"] and boss is not None and not result.get("warnings"), "failed to create boss")
    verify_stage(app, document, expected, case["profile"]["model_to_sketch_transform"], constants,
                 call, case.setdefault("initial", {}), created=(profile, boss))


def run_case(app, output, constants, plane, reverse, call, case, report, live, **kwargs):
    pid = report["host"]["process_id"]
    path = output / "MultiLoop.SLDPRT"
    checked(plane == "front" and reverse is False and live["document"] is None
            and not path.exists(), "requires a fresh front-plane case")
    catalog(app, pid, None)
    case.update(success=False, **preflight())
    expected = validate_rectangle_with_holes(**case["input"])
    made, document = call("part", lambda: create_part_windows_with_handle(app=app))
    live["document"] = document
    case["part"] = made
    checked(made["ok"] and document is not None and not made.get("warnings"), "part creation failed")
    catalog(app, pid, document)
    checked(read(document, "IsOpenedReadOnly") is False and read(document, "IsOpenedViewOnly") is False
            and _same(app, document, read(app, "ActiveDoc")), "expected an active writable generated part")
    build(app, document, constants, expected, call, case)
    catalog(app, pid, document)
    saved = case["save"] = call("save", lambda: save_as_native_windows(str(path), document=document))
    checked(saved["ok"] and saved["api_saved"] is True and not saved.get("warnings")
            and saved["save_errors"] == saved["save_warnings"] == 0 and path.stat().st_size >= 512
            and path.samefile(read(document, "GetPathName")) and read(document, "GetSaveFlag") is False,
            "save failed or warned")
    digest = case["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()

    def close(role):
        nonlocal document
        catalog(app, pid, document)
        title = read(document, "GetTitle")
        checked(isinstance(title, str) and title.strip(), "missing close title")
        document = live["document"] = None
        call("close", lambda: app.CloseDoc(title))
        catalog(app, pid, None)
        actual = case[role + "_close_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        checked(actual == digest, "part bytes changed")

    close("writer")
    opened, document = call("reopen", lambda: open_windows_document_with_handle(
        str(path), app=app, read_only=True))
    live["document"] = document
    case["open"] = opened
    checked(opened["ok"] and opened["api_errors"] == 0 and document is not None,
            "read-only reopen failed")
    catalog(app, pid, document)
    state = case["reader"] = {key: read(document, key) for key in
                              ("GetPathName", "IsOpenedReadOnly", "IsOpenedViewOnly", "GetSaveFlag")}
    checked(path.samefile(state["GetPathName"]) and state["IsOpenedReadOnly"] is True
            and state["IsOpenedViewOnly"] is False and state["GetSaveFlag"] is False
            and _state(document)[0]["configuration"] == case["initial"]["before"]["configuration"],
            "incorrect reopened part state")
    verify_stage(app, document, expected, case["profile"]["model_to_sketch_transform"], constants,
                 call, case.setdefault("reopened", {}))
    checked(read(document, "GetSaveFlag") is False, "reader dirtied part")
    close("reader")
    case["success"] = True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-generated-part", action="store_true", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    image = Path(runner.owned.EXPECTED_CI_IMAGE)
    swconst = image.with_name("swconst.tlb")
    if not image.is_file() or not swconst.is_file():
        parser.error("expected the dedicated Windows CI installation")
    args.output_dir.mkdir()
    output = args.output_dir.resolve()
    (output / "preflight.json").write_text(json.dumps(preflight(), indent=2, allow_nan=False) + "\n",
                                             encoding="utf-8")
    return runner.run(output, swconst, image, scenario=run_case, label="multi-loop")


if __name__ == "__main__":
    raise SystemExit(main())
