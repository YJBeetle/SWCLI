"""Private S14 one-shot native experiment, never a public qualification or unlock.

The pinned supervisor owns a fresh, empty CAD process. Only the fixed unsaved
fixture from the previous observation is allowed. No retries or saved outputs.
"""
from __future__ import annotations

import importlib.util
import math
from pathlib import Path

from swcli.hosts.windows import _com_value as get, _dispatch
from swcli.hosts.windows_feature_inspection import _same, _state
from swcli.hosts.windows_feature_selections import _null_dispatch
from swcli.hosts.windows_sketch_inspection import _feature_id, _list_features
from swcli.hosts.windows_sweep_cuts import _healthy, _inventory
from swcli.hosts.windows_entity_geometry import _numbers
from swcli.sweep_cut import near, verify_volumes, SweepCutRejected

_spec = importlib.util.spec_from_file_location(
    "fixture", Path(__file__).with_name("probe-sweep-cut-definition.py"))
fixture = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fixture)
check, record = fixture.check, fixture.record

# Seven successfully read properties in the 6416d9bd run. Nothing is assigned.
DEFAULTS = dict(Direction=-1, TwistControlType=0, PathAlignmentType=0, FeatureScope=True,
                AutoSelect=True, CircularProfile=False, ThinFeature=False)
POST = ("IsBossFeature", "GetCutSweepOption", "GetGuideCurvesCount", *DEFAULTS)


def same(app, a, b):
    return a is not None and b is not None and _same(app, a, b) and _same(app, b, a)


def source(app, raw, original):
    check(raw is not None, "missing source")
    if isinstance(raw, (list, tuple)):
        check(len(raw) == 1 and raw[0] is not None, "ambiguous source")
        raw = _dispatch(raw[0])
    direct = [app.IsSame(raw, original), app.IsSame(original, raw)]
    check(all(type(v) is int for v in direct), "malformed source comparison")
    if direct == [1, 1]:
        return "feature"
    check(direct == [0, 0] and same(app, raw, get(original, "GetSpecificFeature2")),
          "unverified source")
    return "sketch"


def check_values(values):
    for name in POST:
        check(type(values[name]) is (bool if fixture.READS[name][2] == 11 else int), name + " type")
    check(values["IsBossFeature"] is False and values["GetCutSweepOption"] == 1
          and values["GetGuideCurvesCount"] == 0 and not values["CircularProfile"]
          and not values["ThinFeature"], "not an explicit single-profile cut")
    check(values["FeatureScope"] is True and values["Direction"] == DEFAULTS["Direction"]
          and values["TwistControlType"] == 0 and values["PathAlignmentType"] == 0,
          "scope, direction or alignment changed")


def scope(app, doc, data, body, evidence):
    count = evidence["scope_count"] = get(data, "GetFeatureScopeBodiesCount")
    check(type(count) is int and count == 1, "scope count is not one")
    array = get(data, "FeatureScopeBodies")
    check(isinstance(array, (tuple, list)) and len(array) == 1 and array[0] is not None,
          "scope array not unique")
    target = _dispatch(array[0])
    current, solid = _inventory(doc)
    for label, entity in (("original", body), ("all", current), ("solid", solid)):
        pair = [app.IsSame(target, entity), app.IsSame(entity, target)]
        evidence["scope_" + label] = pair
        check(all(type(v) is int and v == 1 for v in pair), "scope mismatch: " + label)


def read_created(app, doc, feature, body, profile, path, root, report):
    report["stage"] = "GetDefinition"
    data = get(feature, "GetDefinition")
    check(data is not None, "missing cut data")
    history = report["access"] = {"before": _state(app, doc)[0]}
    report["stage"] = "AccessSelections"
    check(data.AccessSelections(doc, _null_dispatch()) is True, "access denied")
    try:
        history["during"] = _state(app, doc)[0]
        values = fixture.read_values(data, POST, root, report, "created", "created.")
        report["stage"] = "definition-values"
        check_values(values)
        evidence = report["bindings"] = {}
        report["stage"] = "scope"
        scope(app, doc, data, body, evidence)
        for member, original in (("Profile", profile), ("Path", path)):
            report["stage"] = member
            evidence[member] = source(app, get(data, member), original)
    finally:
        try:
            get(data, "ReleaseSelectionAccess")
            history["released"] = True
        except Exception as exc:
            report["cleanup_errors"].append("release: " + repr(exc))
    report["stage"] = "restore"
    check(not report["cleanup_errors"], "release failed")
    after, edit, active = _state(app, doc)
    history["after"] = after
    check(edit is None and same(app, active, doc) and
          all(after[k] == v for k, v in history["before"].items() if k != "update_stamp")
          and get(doc, "SelectionManager").GetSelectedObjectCount2(-1) == 0, "rollback not restored")


def verify_rings(rings):
    # Native trimmed edge lengths, including possible split edges, at the
    # entry, tangent junction and exit. Do not infer a full ring from radius.
    total = [0., 0., 0.]
    for ring in rings:
        x, y, z, nx, ny, nz, radius = _numbers(ring["params"], 7, "circle")
        length = _numbers([ring["length"]], 1, "length")[0]
        check(length > 0 and near(radius * 1000, 3.), "radius or arc length")
        matches = [i for i, expected in enumerate(((0, 0, 0, 0, 1, 0), (0, 20, 0, 0, 1, 0),
                                                   (30, 50, 0, 1, 0, 0)))
                   if all(near(a, b) for a, b in zip(
                       (x * 1000, y * 1000, z * 1000, abs(nx), abs(ny), abs(nz)), expected))]
        check(len(matches) == 1, "circle at unexpected section")
        total[matches[0]] += length * 1000
    check(all(near(length, 6 * math.pi) for length in total), "missing or extra section edge")
    return total


def observe_geometry(app, doc, body, original, feature, root, report):
    report["stage"] = "rebuild"
    check(get(doc, "EditRebuild3") is True, "rebuild failed")
    _healthy(doc)
    report["stage"] = "feature-delta"
    final = {_feature_id(f): f for f in _list_features(app, doc)}
    key = _feature_id(feature)
    check(key not in original and set(final) == set(original) | {key} and same(app, final[key], feature)
          and all(same(app, obj, final[k]) for k, obj in original.items()), "unexpected tree change")
    report["stage"] = "body-identity"
    current, solid = _inventory(doc)
    check(same(app, body, current) and same(app, body, solid), "changed target")
    report["stage"] = "volume"
    raw = _numbers(current.GetMassProperties(1.), 12, "body mass properties")
    record(root, "body-after", raw)
    report["after_mm3"] = raw[3] * 1e9
    try:
        report["removed_mm3"] = verify_volumes(report["before_mm3"], report["after_mm3"])
    except SweepCutRejected as exc:
        if exc.code != "SweepCutVolumeMismatch":
            raise
        # Preserve the first error and sample the existing body without a second cut.
        try:
            observe_sections(current, report)
        except Exception as section:
            report["section_error"] = dict(type=type(section).__name__, message=str(section))
        raise
    report["stage"] = "section-circles"
    observe_sections(current, report)


def observe_sections(current, report):
    rings = report["rings"] = []
    for edge in get(current, "GetEdges") or ():
        curve = get(edge, "GetCurve")
        circle = get(curve, "IsCircle")
        check(type(circle) is bool, "unknown curve")
        if circle:
            params = get(edge, "GetCurveParams3")
            low, high = _numbers([get(params, "UMinValue"), get(params, "UMaxValue")], 2, "interval")
            check(high > low, "empty trim")
            rings.append(dict(params=_numbers(get(curve, "CircleParams"), 7, "circle"),
                              low=low, high=high, length=curve.GetLength3(low, high)))
    report["ring_lengths_mm"] = verify_rings(rings)


def commit_once(app, doc, data, before, body, profile, path, root, report):
    values = fixture.read_values(data, DEFAULTS, root, report, "defaults", "default.")
    report["stage"] = "precommit"
    check(values == DEFAULTS, "unsubmitted properties differ")
    original = {_feature_id(f): f for f in _list_features(app, doc)}
    check(not any(get(f, "GetTypeName2") == "SweepCut" for f in original.values()), "existing sweep cut")
    selection = get(doc, "SelectionManager")
    check(selection.GetSelectedObjectCount2(-1) == 2 and all(
        selection.GetSelectedObjectCount2(mark) == 1 and
        same(app, source_obj, selection.GetSelectedObject6(1, mark))
        for mark, source_obj in ((1, profile), (4, path))), "marked features changed")
    current, solid = _inventory(doc)
    check(same(app, body, current) and same(app, body, solid), "target changed")
    raw = _numbers(body.GetMassProperties(1.), 12, "mass properties")
    check(near(report["before_mm3"], raw[3] * 1e9), "stock volume changed")
    record(root, "body-before", raw)
    manager = get(doc, "FeatureManager")
    state, edit, active = _state(app, doc)
    check(state == before and edit is None and same(app, active, doc)
          and get(app, "GetDocumentCount") == 1 and get(doc, "GetPathName") == ""
          and get(doc, "GetConfigurationCount") == 1 and get(doc, "IsOpenedReadOnly") is False
          and get(doc, "IsOpenedViewOnly") is False, "state drift")
    report["stage"] = "CreateFeature"
    mutation = report["mutation"] = dict(attempted=True, may_have_changed=True, creation_returned=False)
    record(root, "create-intent", mutation)
    feature = manager.CreateFeature(data)
    mutation["creation_returned"] = feature is not None
    record(root, "create-return", mutation)
    check(feature is not None, "CreateFeature returned null")
    report["stage"] = "created-type"
    kind = report["native_type"] = get(feature, "GetTypeName2")
    check(kind == "SweepCut", "unexpected feature type")
    doc.ClearSelection2(True)
    check(selection.GetSelectedObjectCount2(-1) == 0, "selection remains")
    read_created(app, doc, feature, body, profile, path, root, report)
    observe_geometry(app, doc, body, original, feature, root, report)


def calibration(app, doc, profile, path, root, report):
    def observe(data, before, body):
        commit_once(app, doc, data, before, body, profile, path, root, report)

    fixture.with_definition(app, doc, profile, path, root, report, observe)
    check(not report["cleanup_errors"], "cleanup failure")


def run(app, root):
    return fixture.run_fixture(app, root, calibration)
