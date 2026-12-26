"""Private native evidence for a full circular cut pattern, not a public writer."""

import math

from swcli.hosts.windows import _com_value as get, _dispatch
from swcli.hosts.windows_circular_patterns import _settings
from swcli.hosts.windows_entity_observation import _geometry, _identical
from swcli.hosts.windows_entity_references import resolve_verified_reference
from swcli.hosts.windows_fillets import _null_dispatch


def require(condition, message):
    if not condition:
        raise ValueError(message)


def ring_centers(axis, seed, count, radius, outer_radius):
    """Expected centers on a circular blank. The seed occupies position zero."""
    require(type(count) is int and 2 <= count <= 60, "invalid total instance count")
    require(len(axis) == len(seed) == 2 and all(type(x) in (int, float) and math.isfinite(x)
            for x in (*axis, *seed, radius, outer_radius)), "invalid ring dimensions")
    x, y = axis
    dx, dy = seed[0] - x, seed[1] - y
    orbit = math.hypot(dx, dy)
    require(0 < radius < orbit * math.sin(math.pi / count) - 1e-5, "holes touch or overlap")
    require(orbit + radius < outer_radius - 1e-5, "hole crosses outer cylinder")
    return [(x + dx * math.cos(t) - dy * math.sin(t), y + dx * math.sin(t) + dy * math.cos(t))
            for t in (i * math.tau / count for i in range(count))]


def verify_centers(actual, expected):
    require(len(actual) == len(expected), "wrong hole count")
    remaining = list(actual)
    for center in expected:
        matches = [i for i, point in enumerate(remaining) if math.dist(center, point) <= 1e-5]
        require(len(matches) == 1, "missing or ambiguous hole")
        remaining.pop(matches[0])


def inspect_disk(document, axis, seed, count, radius, outer_radius, depth, record, *, before=False):
    expected = ring_centers(axis, seed, count, radius, outer_radius)
    if before:
        expected = expected[:1]
    body, = document.GetBodies2(0, False)
    faces = [_dispatch(f) for f in get(body, "GetFaces")]
    require(len(faces) == get(body, "GetFaceCount") == len(expected) + 3, "unexpected faces")
    centers, outer, planes = [], [], []
    for face in faces:
        row = _geometry(face)
        if row["surface_kind"] == "plane":
            planes.append(row["area_mm2"])
            continue
        cylinder = row["surface_geometry"]["cylinder"]
        r = cylinder["radius_mm"]
        xy = cylinder["axis_point_mm"][:2]
        dx, dy, dz = cylinder["axis_direction"]
        require(math.hypot(dx, dy) < 1e-8 and abs(abs(dz) - 1) < 1e-8, "nonaxial cylinder")
        require(abs(row["area_mm2"] - math.tau * r * depth) < 1e-4, "incomplete cylinder")
        if abs(r - outer_radius) < 1e-6:
            require(math.dist(xy, axis) < 1e-5, "wrong disk center")
            outer.append(face)
        else:
            require(abs(r - radius) < 1e-6, "wrong hole radius")
            centers.append(xy)
    volume = body.GetMassProperties(1.)[3] * 1e9
    record(centers=centers, volume=volume, planes=planes, faces=len(faces))
    area = math.pi * (outer_radius**2 - len(expected) * radius**2)
    require(len(planes) == 2 and all(abs(a - area) < 1e-4 for a in planes), "wrong end faces")
    require(abs(volume - area * depth) < 1e-4, "wrong disk volume")
    verify_centers(centers, expected)
    outside, = outer
    return outside


def full_settings(count):
    return dict(_settings(False, 360, count), EqualSpacing=True)


def _check_definition(app, document, data, seed, reference, count, record):
    expected = full_settings(count)
    actual = {k: get(data, k) for k in expected}
    counts = [get(data, name) for name in ("GetPatternFeatureCount", "GetPatternFaceCount",
                                           "GetPatternBodyCount", "GetSkippedItemCount")]
    original = resolve_verified_reference(get(document, "Extension"), reference)
    axis = get(data, "Axis")
    source, = get(data, "PatternFeatureArray")
    identities = [[_identical(app, a, b), _identical(app, b, a)]
                  for a, b in ((axis, original), (source, seed))]
    record(settings=actual, counts=counts, identities=identities)
    require(all(type(actual[k]) is type(v) and actual[k] == v for k, v in expected.items()),
            "pattern definition differs")
    require(all(type(v) is int for v in counts) and counts == [1, 0, 0, 0], "unexpected scope")
    require(identities == [[True, True], [True, True]], "axis or seed identity differs")


def verify_definition(app, document, feature, seed, reference, count, record):
    require(get(feature, "GetTypeName2") == "CirPattern", "wrong pattern type")
    data = get(feature, "GetDefinition")
    require(data.AccessSelections(document, _null_dispatch()) is True, "definition inaccessible")
    try:
        _check_definition(app, document, data, seed, reference, count, record)
    finally:
        data.ReleaseSelectionAccess()
        record(released=True)


def edit_count(app, document, feature, seed, reference, count, target, record, check_target):
    """One isolated edit. The caller checks disk clearance, rebuilds and re-reads."""
    require(all(type(n) is int and 2 <= n <= 60 for n in (count, target))
            and count != target, "invalid instance count change")
    require(get(feature, "GetTypeName2") == "CirPattern", "wrong pattern type")
    data = get(feature, "GetDefinition")
    null = _null_dispatch()
    require(data.AccessSelections(document, null) is True, "definition inaccessible")
    submitted = False
    try:
        _check_definition(app, document, data, seed, reference, count, record)
        check_target()
        record(setter_attempted=True, previous=count, target=target)
        data.TotalInstances = target
        staged = get(data, "TotalInstances")
        record(staged=staged)
        require(type(staged) is int and staged == target, "staged instance count differs")
        _check_definition(app, document, data, seed, reference, target, record)
        check_target()
        record(commit_attempted=True)
        submitted = True
        committed = feature.ModifyDefinition(data, document, null)
        record(committed=committed)
        require(committed is True, "pattern commit failed or unknown")
    finally:
        # A failed COM call can also have transferred ownership of selection access.
        if not submitted:
            data.ReleaseSelectionAccess()
            record(released=True)
