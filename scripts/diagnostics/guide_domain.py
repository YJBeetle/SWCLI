"""Private one-shot STA experiments on disposable ring copies. Never save."""
import hashlib
import math
from pathlib import Path

from swcli.hosts.windows import _com_value as read, _dispatch
from swcli.hosts.windows_equation_guides import _bind_ends, _circle
from swcli.hosts.windows_feature_inspection import _same
from swcli.hosts.windows_parametric import _numbers, _outputs, spline_parameters, state
from swcli.hosts.windows_parametric_edits import (
    _curve, _enabled, _free_endpoints, _row, _tree_layout, _write_curve,
    diagnose_active_windows_document, native_call, require,
)
from swcli.hosts.windows_sketch_inspection import _feature_id, inspect_sketch_windows

RING = "2cf089d092cbcfb68aa6362f49ade83df4dc5ebe11a158d8496656d0a72766b6"
QUARTIC_SOURCE = "a4b9d680750210ff6a2ba7e88a63d1c74512c28b4dce2d35165a376ea1b7a4ff"
XYZ = ['2.7+"bulge"*t*(1-t)', '30*t', '0*t']
POLYNOMIAL_XYZ = ['2.7+"bulge"*t*(1-t)*(1-t*(1-t))', '30*t', '0*t']
TWELFTH_XYZ = ['2.7+"bulge"*t*(1-t)*(1-0.03*(4*t*(1-t))^5)', '30*t', '0*t']


def _twelfth(t):
    # The highest term is -61.44 t^12 in mm. Evaluate the binomial independently.
    # Allow only floating point noise in t recovered from native Y.
    require(math.isfinite(t) and -1e-12 <= t <= 1 + 1e-12, "outside degree-12 domain")
    power = math.fsum((-1)**k * math.comb(6, k) * t**(6+k) for k in range(7))
    return [(2.7 + 2*t - 2*t*t - 61.44*power)/1000, .03*t, 0.]


def _polynomial(t):
    # Evaluate the expanded polynomial independently of the setter text.
    return [(2.7 + 2*(t - 2*t**2 + 2*t**3 - t**4))/1000, .03*t, 0.]


def _point(t):
    return [(2.7 + 2*t*(1-t))/1000, .03*t, 0.]


def _samples(evaluate, lo, hi, start, expected=_point):
    """Native spline u need not equal equation t. Invert the linear Y coordinate."""
    _numbers([lo, hi], 2)
    require(lo < hi, "invalid native domain")

    interior_limit = 5e-7 if expected is _twelfth else 1e-9  # 1/20 of the face budget for degree 12

    def at(u):
        p = _numbers(evaluate(u, 0)[:3], 3)
        t = p[1] / .03
        limit = 1e-9
        if expected is _twelfth:
            # Y is evaluated on a fitted spline. Check the two endpoints
            # against the exact section locations below, independently of t.
            if u == lo or u == hi:
                t = start if u == lo else 1.
            else:
                limit = interior_limit
        require(math.dist(p, expected(t)) <= limit,
                f"guide profile changed at u={u}, t={t}: observed={p}, expected={expected(t)}")
        return t, p

    first, last = at(lo), at(hi)
    require(math.dist(first[1], expected(start)) <= 1e-9 and math.dist(last[1], expected(1)) <= 1e-9,
            "guide limits differ")
    rows = []
    stations = 8 if expected is _twelfth else 4
    for i in range(stations + 1):
        target = i / stations
        a, b = lo, hi
        left, right = first, last
        for _ in range(54):
            if abs(left[0]-target) <= 1e-10 or abs(right[0]-target) <= 1e-10:
                break
            u = (a+b)/2
            mid = at(u)
            require(left[0] < mid[0] < right[0], "non-increasing guide sample")
            if mid[0] < target:
                a, left = u, mid
            else:
                b, right = u, mid
        u, (t, point) = min(((a, left), (b, right)), key=lambda item: abs(item[1][0]-target))
        require(abs(t-target) <= 1e-10 and math.dist(point, expected(target)) <= interior_limit,
                "missing guide station")
        rows.append(dict(target=target, u=u, t=t, point_m=point))
    require(start == 0 or lo < rows[0]["u"] < hi, "missing interior intersection")
    return rows


def _observe(app, doc, frame, data, edited):
    guide, cut, _, pattern = frame["features"][-4:]
    require([f["kind"] for f in frame["features"][-4:]] ==
            ["3DProfileFeature", "BlendCut", "3DProfileFeature", "CirPattern"]
            and all(not f["suppressed"] and not f["rolled_back"] for f in (guide, cut, pattern))
            and guide["name"] == data["sketch"], "unexpected ring tree")
    curve = _curve(frame, data, edited=edited)
    row = _row(frame["equations"], "bulge")
    twelfth = data.get("xyz") == TWELFTH_XYZ
    if twelfth and edited:
        expected_xyz, expected = TWELFTH_XYZ, _twelfth
    elif twelfth or (edited and data.get("xyz") == POLYNOMIAL_XYZ):
        expected_xyz, expected = POLYNOMIAL_XYZ, _polynomial
    else:
        expected_xyz, expected = XYZ, _point
    if twelfth:
        _enabled(read(doc, "GetEquationMgr"))
        require(len(frame["equations"]) == 1 and row["expression"] == '"bulge"= 2'
                and sum(len(f.get("equation_curves", [])) for f in frame["features"]) == 1
                and not frame["features"][-2]["suppressed"] and not frame["features"][-2]["rolled_back"],
                "unexpected quartic source dependencies")
    require(curve["xyz"] == expected_xyz and row["configuration_option"] == 2 and row["value"] == 2
            and curve["length_m"] > 0, f"unexpected ring guide: {curve['xyz']}, bulge={row['value']}")
    feature = doc.FeatureByName(guide["name"])
    loft = doc.FeatureByName(cut["name"])
    parents = [_dispatch(p) for p in read(loft, "GetParents")]
    parent, = [p for p in parents if read(p, "GetTypeName2") == "3DProfileFeature"]
    require(_same(app, parent, feature) and _same(app, feature, parent), "wrong loft guide")
    profiles = [p for p in parents if read(p, "GetTypeName2") == "ProfileFeature"]
    require(len(profiles) == 2, "expected two profiles")
    circles = {_feature_id(p): _circle(inspect_sketch_windows(
        app=app, document=doc, sketch_feature=p, max_segments=1),
        {"name": cut["name"], "type": "BlendCut"}) for p in profiles}
    sketch = read(feature, "GetSpecificFeature2")
    if twelfth:
        _free_endpoints(sketch, curve)
    obj, = read(sketch, "GetSketchSegments")
    segment = _dispatch(obj)
    require(spline_parameters(segment) == curve, "guide changed during observation")
    native = read(segment, "GetCurve")
    ok, lo, hi, closed, periodic = _outputs(native._oleobj_, 44, (5, 5, 11, 11), "GetEndParams")
    require(ok is True and closed is False and periodic is False, "expected open guide")
    rows = _samples(native.Evaluate2, lo, hi, curve["parameter_range"][0], expected)
    sections = _bind_ends([rows[0]["point_m"], rows[-1]["point_m"]], circles)
    binding = dict(guide=_feature_id(feature), loft=_feature_id(loft),
                   pattern=_feature_id(doc.FeatureByName(pattern["name"])), sections=sections, circles=circles)
    if twelfth:
        require(len(curve["endpoints_m"]) == 2 and all(
            math.dist(a, b) <= 1e-9 for a, b in zip(curve["endpoints_m"], (_point(0), _point(1)))),
            "guide moved away from its original section endpoints")
        binding["axis"] = _feature_id(doc.FeatureByName(frame["features"][-2]["name"]))
        require(len(set([binding[k] for k in ("guide", "loft", "axis", "pattern")] + list(sections))) == 6,
                "duplicate feature IDs")
        require(all(math.dist(circles[key], (2.5, y, 0., .2)) <= 1e-6 for key, y in zip(sections, (0., 30.))),
                "wrong ring sections")
    return dict(curve=curve, samples=rows, native_domain=[lo, hi], binding=binding)


def run(context, *, source, copy, pid, configuration, sketch, segment_id):
    """Call once inside the supervised, leased, single-document CAD worker."""
    return _run(context, source, copy, pid, configuration, sketch, segment_id, degree=2)


def run_polynomial(context, *, source, copy, pid, configuration, sketch, segment_id):
    """Replace only the guide's X polynomial. Keep the original [0,1] domain."""
    return _run(context, source, copy, pid, configuration, sketch, segment_id, degree=4)


def run_twelfth(context, *, source, copy, pid, configuration, sketch, segment_id):
    """From the stored quartic0531 guide only. No parameter or variable changes."""
    return _run(context, source, copy, pid, configuration, sketch, segment_id, degree=12)


def _run(context, source, copy, pid, configuration, sketch, segment_id, *, degree):
    polynomial = degree in (4, 12)
    twelfth = degree == 12
    result = dict(ok=False, native_acceptance=False, attempted=False, may_have_changed=False,
                  completed=[], cleanup_errors=[], stage="preflight")
    try:
        source, copy = (Path(p).resolve(strict=True) for p in (source, copy))
        require(not source.samefile(copy) and copy.suffix.lower() == ".sldprt", "need a separate part")
        app, registry, entry = context.app, context.documents, context.entry
        doc = entry.document
        data = dict(sketch=sketch, segment_id=segment_id, expected_xyz=POLYNOMIAL_XYZ if twelfth else XYZ,
                    xyz={2: XYZ, 4: POLYNOMIAL_XYZ, 12: TWELFTH_XYZ}[degree], expected_range=[0., 1.],
                    parameter_range=[0., 1.] if polynomial else [-.01, 1.])

        def guard(stamp, idle=True):
            require(type(pid) is int and pid > 0 and read(app, "GetProcessID") == pid
                    and read(app, "Visible") is False and read(app, "GetDocumentCount") == 1
                    and registry.resolve(context.document_id, session_id=context.session_id) is entry
                    and registry.is_active(entry) and registry.require_lease(
                        entry, session_id=context.session_id, lease_id=context.lease_id) is not None,
                    "ownership or lease changed")
            require(Path(read(doc, "GetPathName")).resolve(strict=True) == copy and read(doc, "GetType") == 1
                    and read(doc, "IsOpenedReadOnly") is False and read(doc, "IsOpenedViewOnly") is False,
                    "wrong writable copy")
            if idle:
                require(read(read(doc, "SketchManager"), "ActiveSketch") is None
                        and read(doc, "SelectionManager").GetSelectedObjectCount2(-1) == 0, "not idle")
            require(type(stamp) is int and state(doc)[:2] == (configuration, stamp), "stale target")

        def inspect(stamp, edited):
            guard(stamp)
            reply = diagnose_active_windows_document(app=app, document=doc, parametric=True)
            result["diagnostics_after" if edited else "diagnostics_before"] = reply.get("diagnostics")
            require(reply["ok"] and reply["diagnostics"]["healthy"] and not reply["diagnostics"]["truncated"]
                    and reply["needs_rebuild"] == 0, "incomplete or unhealthy diagnostics")
            frame = reply["parametric"]
            require(frame["scope"] == "tree_end" and frame["update_stamp"] == stamp, "wrong tree state")
            if twelfth:
                require(frame["configuration"] == configuration, "guide configuration changed")
                result["curve_after" if edited else "curve_before"] = _curve(frame, data, edited=edited)
            observation = _observe(app, doc, frame, data, edited)
            guard(stamp)
            result["after" if edited else "before"] = dict(stamp=stamp, **observation)
            return frame

        def files():
            key = QUARTIC_SOURCE if twelfth else RING
            require(all(hashlib.sha256(p.read_bytes()).hexdigest() == key for p in (source, copy)),
                    "unexpected source or copy digest")

        files()
        before = inspect(context.expected_update_stamp, False)
        require(state(doc)[2] is False, "dirty copy")
        if polynomial:
            result["stage"] = "baseline"
            result["baseline_samples"] = []
            _pattern_samples(doc, result["baseline_samples"], baseline=True, twelfth=twelfth)
            guard(before["update_stamp"])
            require(state(doc)[2] is False, "baseline inspection changed the copy")
            files()
        result["stage"] = "edit"
        _write_curve(doc, data, before, result["before"]["curve"], guard, result, app=app)
        result["stage"] = "rebuild"
        guard(state(doc)[1])
        require(native_call("write", "ForceRebuild3", lambda: doc.ForceRebuild3(False)) is True,
                "forced rebuild failed")
        result["completed"].append("ForceRebuild3")
        result["stage"] = "verify"
        after = inspect(state(doc)[1], True)
        require(_tree_layout(before) == _tree_layout(after) and before["equations"] == after["equations"]
                and result["before"]["binding"] == result["after"]["binding"]
                and before["update_stamp"] != after["update_stamp"] and state(doc)[2] is True,
                "unexpected post-edit state")
        old, new = result["before"]["curve"], result["after"]["curve"]
        if polynomial:
            require(len(old["endpoints_m"]) == len(new["endpoints_m"]) == 2
                    and (new["length_m"] > old["length_m"] if twelfth else new["length_m"] < old["length_m"])
                    and all(
                        math.dist(a, b) <= 1e-9 for a, b in zip(old["endpoints_m"], new["endpoints_m"])),
                    "unexpected guide length change or endpoint motion")
            result["after"]["baseline_m"] = [[p["closest_m"] for p in row["points"]]
                                               for row in result["baseline_samples"]]
            result["after"]["equations"] = after["equations"]
        else:
            require(old["length_m"] < new["length_m"], "expected a longer guide")
        files()
        guard(after["update_stamp"])
        result.update(ok=True, stage="complete")
    except Exception as exc:
        result["error"] = dict(type=type(exc).__name__, message=str(exc))
        if result["attempted"]:
            try:
                configuration_now, stamp, dirty = state(doc)
                guard(stamp)
                result["failure_state"] = dict(configuration=configuration_now, stamp=stamp, dirty=dirty)
                files()
            except Exception as cleanup:
                result["cleanup_errors"].append(str(cleanup))
    return result


def _check_reference(reference, observed):
    """Compare writer observations, allowing JSON string keys and tuple conversion."""
    before, now = reference["binding"], observed["binding"]
    fields = ("guide", "loft", "pattern", "axis") if "axis" in now else ("guide", "loft", "pattern")
    for field in fields:
        require(before[field] == now[field], f"{field} feature ID changed")
    require(list(before["sections"]) == list(now["sections"]), "profile assignment changed")
    circles = {str(k): v for k, v in before["circles"].items()}
    require(len(circles) == len(before["circles"]) == len(now["circles"]) == 2,
            "ambiguous profile IDs")
    for key, circle in now["circles"].items():
        require(math.dist(_numbers(circles[str(key)], 4), circle) <= 1e-6,
                "profile geometry changed")
    old_curve, curve = reference["curve"], observed["curve"]
    for field in ("segment_id", "xyz", "locked", "parameter_range", "rotation_and_offsets", "angle_range"):
        require(old_curve[field] == curve[field], f"guide {field} changed")
    require(abs(old_curve["length_m"] - curve["length_m"]) <= 1e-9, "guide length changed")


def _nearest(faces, point):
    best = None
    for index, face in enumerate(faces):
        raw = native_call("guide-domain", "IFace2.GetClosestPointOn", lambda: face.GetClosestPointOn(*point))
        xyz = _numbers(raw, 5)[:3]
        distance = math.dist(xyz, point) * 1000
        require(math.isfinite(distance), "nonfinite closest distance")
        if best is None or distance < best[0]:
            best = distance, index, xyz
    distance, index, closest = best
    return [distance, index], dict(query_m=point, closest_m=closest)


def _pattern_samples(doc, rows, *, baseline=False, baseline_m=None, twelfth=False):
    body, = doc.GetBodies2(0, False)
    body = _dispatch(body)
    faces = [_dispatch(face) for face in read(body, "GetFaces")]
    require(len(faces) == read(body, "GetFaceCount") == 23, "unexpected ring face census")
    assignment = None
    if baseline_m is not None:
        require(len(baseline_m) == 3 and all(len(points) == 20 for points in baseline_m),
                "incomplete ring baseline")
    for station, t in enumerate((.25, .5, .75)):
        row = dict(t=t, bulge=2, count=len(faces), hits=[], control=[], points=[], control_points=[])
        rows.append(row)
        original, updated = (_polynomial(t)[0], _twelfth(t)[0]) if twelfth else (_point(t)[0], _polynomial(t)[0])
        old_name, new_name = ("quartic", "twelfth") if twelfth else ("original", "quartic")
        if baseline:
            row.update(profile=old_name, control_profile=new_name)
        elif baseline_m is not None:
            row.update(profile=new_name, control_profile=old_name + "-measured",
                       expected_shift_mm=(updated-original)*1000, drift_mm=[])
        for index in range(20):
            angle = index * math.pi / 10

            def radial(radius):
                return [radius*math.cos(angle), .03*t, radius*math.sin(angle)]

            target = radial(updated if baseline_m is not None else original)
            if baseline_m is not None:
                control = _numbers(baseline_m[station][index], 3)
                require(math.dist(control, radial(original)) < .00001, "invalid measured baseline")
            elif baseline:
                control = radial(updated)
            else:
                control = radial(.001 * (2.7 + t*(1-t)))
            for point, hits, points in ((target, "hits", "points"), (control, "control", "control_points")):
                hit, pair = _nearest(faces, point)
                row[hits].append(hit)
                row[points].append(pair)
            if baseline_m is not None:
                closest = row["points"][-1]["closest_m"]
                shift = math.hypot(closest[0], closest[2]) - math.hypot(control[0], control[2])
                row["drift_mm"].append(shift * 1000)
        indices = [i for _, i in row["hits"]]
        require(len(set(indices)) == 20 and (assignment is None or assignment == indices),
                "duplicated or inconsistent ring face assignment")
        require(max(e for e, _ in row["hits"]) < .01, "cut face outside 0.01 mm")
        label = row.get("control_profile", "bulge=1")
        require(min(e for e, _ in row["control"]) > .05, f"{label} control within 0.05 mm")
        if baseline_m is not None:
            require(all(abs(v - row["expected_shift_mm"]) < .02 for v in row["drift_mm"]),
                    "unexpected sampled radial shift")
        assignment = indices


def verify_extended(app, doc, *, pid, copy, configuration, sketch, reference, reopened):
    """Read only. Supply the original run()['after'] for either phase, never a fresh reference."""
    return _verify(app, doc, pid, copy, configuration, sketch, reference, reopened, degree=2)


def verify_polynomial(app, doc, *, pid, copy, configuration, sketch, reference, reopened):
    """Measure the quartic against the writer's original surface points. No writes."""
    return _verify(app, doc, pid, copy, configuration, sketch, reference, reopened, degree=4)


def verify_twelfth(app, doc, *, pid, copy, configuration, sketch, reference, reopened):
    """Read the degree-12 guide against run_twelfth()['after'], before save or after reopen."""
    return _verify(app, doc, pid, copy, configuration, sketch, reference, reopened, degree=12)


def _verify(app, doc, pid, copy, configuration, sketch, reference, reopened, *, degree):
    polynomial = degree in (4, 12)
    twelfth = degree == 12
    result = dict(ok=False, native_acceptance=False, reopened=reopened, stage="preflight",
                  cleanup_errors=[], samples=[])

    def guard():
        require(type(pid) is int and pid > 0 and read(app, "GetProcessID") == pid
                and read(app, "Visible") is False and read(app, "GetDocumentCount") == 1,
                "expected one hidden owned document")
        require(Path(read(doc, "GetPathName")).resolve(strict=True) == path
                and Path(read(read(app, "ActiveDoc"), "GetPathName")).resolve(strict=True) == path
                and read(doc, "GetType") == 1 and read(doc, "IsOpenedReadOnly") is reopened
                and read(doc, "IsOpenedViewOnly") is False, "unexpected document or open mode")
        require(read(read(doc, "SketchManager"), "ActiveSketch") is None
                and read(doc, "SelectionManager").GetSelectedObjectCount2(-1) == 0, "not idle")
        return state(doc)

    try:
        path = Path(copy).resolve(strict=True)
        require(type(reopened) is bool and path.suffix.lower() == ".sldprt", "invalid phase or copy")
        initial = result["state_before"] = guard()
        require(initial[0] == configuration and type(initial[1]) is int and initial[2] is (not reopened)
                and (reopened or initial[1] == reference["stamp"]), "unexpected phase state")
        result["stage"] = "diagnose"
        reply = diagnose_active_windows_document(app=app, document=doc, parametric=True)
        result["diagnostics"] = reply.get("diagnostics")
        require(reply["ok"] and reply["diagnostics"]["healthy"] and not reply["diagnostics"]["truncated"]
                and reply["needs_rebuild"] == 0, "unhealthy or incomplete ring")
        frame = reply["parametric"]
        require(frame["scope"] == "tree_end" and frame["update_stamp"] == initial[1]
                and frame["configuration"] == configuration, "unexpected tree state")
        result["stage"] = "guide"
        data = dict(sketch=sketch, segment_id=reference["curve"]["segment_id"], parameter_range=[-.01, 1.])
        if polynomial:
            data.update(xyz=TWELFTH_XYZ if twelfth else POLYNOMIAL_XYZ, parameter_range=[0., 1.])
            require(frame["equations"] == reference["equations"], "ring equations changed")
        result["observation"] = _observe(app, doc, frame, data, True)
        _check_reference(reference, result["observation"])
        require(guard() == initial, "state changed during guide observation")
        result["stage"] = "pattern"
        if polynomial:
            require(isinstance(reference["baseline_m"], list), "missing measured baseline")
            _pattern_samples(doc, result["samples"], baseline_m=reference["baseline_m"], twelfth=twelfth)
        else:
            _pattern_samples(doc, result["samples"])
        result["stage"] = "final-state"
    except Exception as exc:
        result["error"] = dict(type=type(exc).__name__, message=str(exc))
    if "state_before" in result:
        try:
            result["state_after"] = guard()
            require(result["state_after"] == result["state_before"], "document changed during inspection")
        except Exception as exc:
            result["cleanup_errors"].append(str(exc))
            result.setdefault("error", dict(type=type(exc).__name__, message=str(exc)))
    if "error" not in result:
        result.update(ok=True, stage="complete")
    return result
