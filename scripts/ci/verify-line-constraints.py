"""Private generated front sketch only. Never accepts a user document or an entity ID."""

import argparse
import hashlib
import importlib.util
import json
import math
from pathlib import Path

from swcli.hosts.windows import _com_value as read, _dispatch
from swcli.hosts.windows_dimension_discovery import _state
from swcli.hosts.windows_dimensions import _same, _variant
from swcli.hosts.windows_documents import _diagnose_features, open_windows_document_with_handle
from swcli.hosts.windows_feature_depth_profiles import _profile_transform
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_parts import create_part_windows_with_handle
from swcli.hosts.windows_rectangle_center import _collection, _integer, _line
from swcli.hosts.windows_sketches import (
    _create_profile_sketch_windows_with_handle, _create_without_inference, _features,
)

spec = importlib.util.spec_from_file_location(
    "circle_position", Path(__file__).with_name("verify-circle-position.py"))
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)
checked = runner.checked
catalog = runner.load_helper("gate_support/contour_native.py")._check_catalog

# Disjoint neighborhoods identify geometry after reopening without treating sketch-local IDs
# as persistent. Both lines start off axis, so a fake successful no-op cannot pass.
SEEDS = {"horizontal": ((2., 3., 0.), (12., 4., 0.)),
         "vertical": ((22., 13., 0.), (23., 24., 0.))}
KINDS = {"horizontal": 4, "vertical": 5}
FILTERS = {"swAll": 0, "swDangling": 1, "swOverDefining": 2, "swExternal": 3}
TOL = 1e-6


def check_enums():
    import pythoncom
    library = pythoncom.LoadTypeLib(str(Path(runner.owned.EXPECTED_CI_IMAGE).with_name("swconst.tlb")))
    expected = {**FILTERS, "swUnderConstrained": 2,
                **{"swConstraintType_" + role.upper(): kind for role, kind in KINDS.items()}}
    observed = {}
    for index in range(library.GetTypeInfoCount()):
        info = library.GetTypeInfo(index)
        attr = info.GetTypeAttr()
        if attr.typekind == pythoncom.TKIND_ENUM:
            for offset in range(attr.cVars):
                item = info.GetVarDesc(offset)
                name = info.GetDocumentation(item[0])[0]
                if name in expected:
                    checked(name not in observed and type(item.value) is int, "ambiguous constraint enum")
                    observed[name] = item.value
    checked(observed == expected, f"unexpected installed constraint enums: {observed}")
    return observed


def points_match(points, reference, tolerance):
    return any(all(math.dist(a, b) <= tolerance for a, b in zip(points, order))
               for order in (reference, reference[::-1]))


def classify(points, solved):
    checked(len(points) == 2 and all(len(p) == 3 and all(math.isfinite(x) for x in p)
                                     and abs(p[2]) <= TOL for p in points)
            and math.dist(*points) > TOL, "degenerate or invalid line")
    roles = [role for role, seed in SEEDS.items()
             if points_match(points, seed, 2. if role in solved else TOL)]
    checked(len(roles) == 1, "unexpected endpoint displacement")
    role = roles[0]
    if role in solved:
        axis = 1 if role == "horizontal" else 0
        checked(abs(points[0][axis] - points[1][axis]) <= TOL, "relation did not solve")
    return role


def relation_role(app, sketch, relation, lines):
    checked(_integer(relation, "GetEntitiesCount") == 1
            and read(relation, "Suppressed") is False, "suppressed or non-unary relation")
    types = _collection(relation, "GetEntitiesType")
    checked(types == (3,) and type(types[0]) is int, "expected line relation")
    kind = _integer(relation, "GetRelationType")
    roles = [role for role, code in KINDS.items() if code == kind]
    checked(len(roles) == 1, "unexpected relation type")
    role = roles[0]
    for member in ("GetEntities", "GetDefinitionEntities2"):
        group = _collection(relation, member)
        checked(len(group) == 1 and _line(app, sketch, _dispatch(group[0])) == lines[role],
                "relation attached to wrong entity")
    return role


def observe(app, sketch, solved, evidence, *, original=None, reference=None):
    checked(read(sketch, "Is3D") is False, "not planar")
    status = evidence["constraint_status"] = _integer(sketch, "GetConstrainedStatus")
    checked(status == 2, "expected underconstrained, autosolved sketch")
    manager = read(sketch, "RelationManager")
    counts = evidence["counts"] = {key: manager.GetRelationsCount(value)
                                    for key, value in FILTERS.items()}
    checked(all(type(n) is int for n in counts.values())
            and counts == dict(swAll=len(solved), swExternal=0, swDangling=0, swOverDefining=0),
            "duplicate, missing, external, dangling or overdefining relation")
    lines, rows = {}, {}
    evidence["lines"] = rows
    for raw in _collection(sketch, "GetSketchSegments"):
        line = _line(app, sketch, _dispatch(raw))
        key, construction, ends = line
        points = [p for _, p in ends]
        role = classify(points, solved)
        checked(not construction and role not in lines, "unexpected or duplicate line")
        if original is not None:
            checked(key == original[role][0] and [k for k, _ in ends] ==
                    [k for k, _ in original[role][2]], "entity identity changed in edit")
        if reference is not None:
            checked(points_match(points, reference[role]["points_mm"], TOL), "solved geometry drift")
        rows[role] = dict(line_id=key, point_ids=[k for k, _ in ends], points_mm=points)
        lines[role] = line
    checked(set(lines) == set(KINDS) and len({line[0] for line in lines.values()}) == 2
            and len({k for _, _, ends in lines.values() for k, _ in ends}) == 4,
            "expected two independent lines and four distinct endpoints")
    relations = manager.GetRelations(FILTERS["swAll"])
    if relations is None and not solved:
        relations = ()
    checked(isinstance(relations, (tuple, list)) and len(relations) == len(solved)
            and all(r is not None for r in relations), "relation count mismatch")
    evidence["relations"] = [relation_role(app, sketch, _dispatch(r), lines) for r in relations]
    checked(sorted(evidence["relations"]) == sorted(solved), "wrong or duplicate direction")
    evidence["passed"] = True
    return lines


def create(app, manager, call, case):
    sketch = read(manager, "ActiveSketch")
    warnings = case["warnings"] = []

    def draw():
        segments = {}
        for role, seed in SEEDS.items():
            coords = tuple(value / 1000 for point in seed for value in point)
            line = call("CreateLine-" + role, lambda: manager.CreateLine(*coords))
            checked(line is not None, f"no {role} line returned")
            segments[role] = line
        return segments

    checked(read(manager, "AddToDB") is False, "unexpected direct creation mode")
    segments = _create_without_inference(manager, draw, warnings,
                                         native_method="CreateLine", shape="independent lines")
    checked(not warnings, "direct creation mode was not restored")
    original = {role: _line(app, sketch, line) for role, line in segments.items()}
    solved = []
    for role, line in segments.items():
        checked(_same(app, sketch, read(manager, "ActiveSketch")), "lost sketch edit")
        observe(app, sketch, solved, case.setdefault("before_" + role, {}), original=original)
        relations = read(sketch, "RelationManager")
        entities = _variant("dispatch-array", (line,))
        relation = call("AddRelation-" + role, lambda: relations.AddRelation(entities, KINDS[role]))
        checked(relation is not None and _same(app, sketch, read(manager, "ActiveSketch")),
                "missing relation or lost edit")
        solved.append(role)
        current = observe(app, sketch, solved, case.setdefault("after_" + role, {}), original=original)
        checked(relation_role(app, sketch, relation, current) == role, "wrong returned relation")
    return list(segments.values())


def build(app, document, call, case):
    def verify(sketch):
        evidence = {}
        observe(app, sketch, KINDS, evidence, reference=case["after_vertical"]["lines"])
        return evidence

    result, profile = call("profile", lambda: _create_profile_sketch_windows_with_handle(
        app=app, document=document, plane="front", action="private.line-constraints",
        dimensions=SEEDS, create_segments=lambda manager: create(app, manager, call, case),
        verify_sketch=verify))
    case["profile"] = result
    checked(result["ok"] and profile is not None and not result.get("warnings"),
            f"line constraint creation failed: {result.get('error')}")
    check_stage(app, document, case, "initial", profile)


def check_stage(app, document, case, name, created=None):
    stage = case[name] = {"before": _state(document)[0]}
    profiles = [f for f in _features(document) if read(f, "GetTypeName2") == "ProfileFeature"]
    checked(not stage["before"]["editing"] and len(profiles) == 1
            and read(profiles[0], "GetOwnerFeature") is None
            and (created is None or _same(app, profiles[0], created)), "wrong free sketch")
    sketch = read(profiles[0], "GetSpecificFeature2")
    transform = stage["transform"] = _profile_transform(sketch)
    checked(math.dist(transform, case["profile"]["model_to_sketch_transform"]) <= 1e-9,
            "profile transform changed")
    observe(app, sketch, KINDS, stage, reference=case["profile"]["geometry_verification"]["lines"])
    health = stage["diagnostics"] = _diagnose_features(document, 500)
    stage["after"] = _state(document)[0]
    checked(health["healthy"] and not health["truncated"] and read(document.Extension, "NeedsRebuild2") == 0
            and stage["before"] == stage["after"], "part changed or unhealthy")


def run_case(app, output, constants, plane, reverse, call, case, report, live, **kwargs):
    pid = report["host"]["process_id"]
    path = output / "LineConstraints.SLDPRT"
    checked(plane == "front" and reverse is False and live["document"] is None
            and not path.exists() and not path.is_symlink(), "requires a fresh front-plane case")
    checked(report["host"].get("revision") == "33.5.0", "expected SOLIDWORKS 2025 SP5")
    catalog(app, pid, None)
    case.update(success=False, seeds_mm=SEEDS, enums=call("constraint-enums", check_enums))
    made, document = call("part", lambda: create_part_windows_with_handle(app=app))
    live["document"] = document
    case["part"] = made
    checked(made["ok"] and document is not None and not made.get("warnings"), "part creation failed")
    catalog(app, pid, document)
    checked(read(document, "IsOpenedReadOnly") is False and read(document, "IsOpenedViewOnly") is False
            and _same(app, document, read(app, "ActiveDoc")), "expected an active writable generated part")
    build(app, document, call, case)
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
    check_stage(app, document, case, "reopened")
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
    (output / "preflight.json").write_text(json.dumps(dict(seeds_mm=SEEDS), indent=2, allow_nan=False) + "\n",
                                             encoding="utf-8")
    return runner.run(output, swconst, image, scenario=run_case, label="line-constraints")


if __name__ == "__main__":
    raise SystemExit(main())
