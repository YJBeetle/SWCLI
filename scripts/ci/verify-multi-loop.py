"""Private one-shot Windows check of one generated three-loop front sketch."""

import argparse
from dataclasses import asdict
import hashlib
import importlib.util
import json
from pathlib import Path

from swcli.hosts.windows import _com_value as read
from swcli.hosts.windows_contours import _mm
from swcli.hosts.windows_dimension_discovery import _state
from swcli.hosts.windows_documents import _diagnose_features, open_windows_document_with_handle
from swcli.hosts.windows_entity_observation import observe_part_faces_with_handles
from swcli.hosts.windows_feature_depth_profiles import _owned_profile, _profile_transform
from swcli.hosts.windows_feature_inspection import _same, _types
from swcli.hosts.windows_features import extrude_sketch_windows_with_handle
from swcli.hosts.windows_measurements import measure_part_windows
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_parts import create_part_windows_with_handle
from swcli.hosts.windows_two_hole_plate import create_segments, observe_sketch, verify_solid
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
    verify_solid(measured["metrics"], observation["faces"], expected, depth_mm=10)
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
