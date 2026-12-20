"""Private one-shot STA experiment on a disposable ring02 copy. Never save."""
import hashlib
import math
from pathlib import Path

from swcli.hosts.windows import _com_value as read, _dispatch
from swcli.hosts.windows_equation_guides import _bind_ends, _circle
from swcli.hosts.windows_feature_inspection import _same
from swcli.hosts.windows_parametric import _numbers, _outputs, spline_parameters, state
from swcli.hosts.windows_parametric_edits import (
    _curve, _row, _tree_layout, _write_curve, diagnose_active_windows_document, native_call, require,
)
from swcli.hosts.windows_sketch_inspection import _feature_id, inspect_sketch_windows

RING = "2cf089d092cbcfb68aa6362f49ade83df4dc5ebe11a158d8496656d0a72766b6"
XYZ = ['2.7+"bulge"*t*(1-t)', '30*t', '0*t']


def _point(t):
    return [(2.7 + 2*t*(1-t))/1000, .03*t, 0.]


def _samples(evaluate, lo, hi, start):
    """Native spline u need not equal equation t. Invert the linear Y coordinate."""
    _numbers([lo, hi], 2)
    require(lo < hi, "invalid native domain")

    def at(u):
        p = _numbers(evaluate(u, 0)[:3], 3)
        t = p[1] / .03
        require(math.dist(p, _point(t)) <= 1e-9, "guide profile changed")
        return t, p

    first, last = at(lo), at(hi)
    require(math.dist(first[1], _point(start)) <= 1e-9 and math.dist(last[1], _point(1)) <= 1e-9,
            "guide limits differ")
    rows = []
    for target in (0., .25, .5, .75, 1.):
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
        require(math.dist(point, _point(target)) <= 1e-9, "missing guide station")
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
    require(curve["xyz"] == XYZ and row["configuration_option"] == 2 and row["value"] == 2
            and curve["length_m"] > 0, "unexpected ring guide")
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
    obj, = read(read(feature, "GetSpecificFeature2"), "GetSketchSegments")
    segment = _dispatch(obj)
    require(spline_parameters(segment) == curve, "guide changed during observation")
    native = read(segment, "GetCurve")
    ok, lo, hi, closed, periodic = _outputs(native._oleobj_, 44, (5, 5, 11, 11), "GetEndParams")
    require(ok is True and closed is False and periodic is False, "expected open guide")
    rows = _samples(native.Evaluate2, lo, hi, curve["parameter_range"][0])
    sections = _bind_ends([rows[0]["point_m"], rows[-1]["point_m"]], circles)
    return dict(curve=curve, samples=rows, native_domain=[lo, hi],
                binding=dict(guide=_feature_id(feature), loft=_feature_id(loft),
                             pattern=_feature_id(doc.FeatureByName(pattern["name"])),
                             sections=sections, circles=circles))


def run(context, *, source, copy, pid, configuration, sketch, segment_id):
    """Call once inside the supervised, leased, single-document CAD worker."""
    result = dict(ok=False, native_acceptance=False, attempted=False, may_have_changed=False,
                  completed=[], cleanup_errors=[], stage="preflight")
    try:
        source, copy = (Path(p).resolve(strict=True) for p in (source, copy))
        require(not source.samefile(copy) and copy.suffix.lower() == ".sldprt", "need a separate part")
        app, registry, entry = context.app, context.documents, context.entry
        doc = entry.document
        data = dict(sketch=sketch, segment_id=segment_id, expected_xyz=XYZ, xyz=XYZ,
                    expected_range=[0., 1.], parameter_range=[-.01, 1.])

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
            observation = _observe(app, doc, frame, data, edited)
            guard(stamp)
            result["after" if edited else "before"] = dict(stamp=stamp, **observation)
            return frame

        def files():
            require(all(hashlib.sha256(p.read_bytes()).hexdigest() == RING for p in (source, copy)),
                    "unexpected ring02 bytes")

        files()
        before = inspect(context.expected_update_stamp, False)
        require(state(doc)[2] is False, "dirty copy")
        result["stage"] = "edit"
        _write_curve(doc, data, before, result["before"]["curve"], guard, result)
        result["stage"] = "rebuild"
        guard(state(doc)[1])
        require(native_call("write", "ForceRebuild3", lambda: doc.ForceRebuild3(False)) is True,
                "forced rebuild failed")
        result["completed"].append("ForceRebuild3")
        result["stage"] = "verify"
        after = inspect(state(doc)[1], True)
        require(_tree_layout(before) == _tree_layout(after) and before["equations"] == after["equations"]
                and result["before"]["binding"] == result["after"]["binding"]
                and result["before"]["curve"]["length_m"] < result["after"]["curve"]["length_m"]
                and before["update_stamp"] != after["update_stamp"] and state(doc)[2] is True,
                "unexpected post-edit state")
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
    for field in ("guide", "loft", "pattern"):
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


def _pattern_samples(doc, rows):
    body, = doc.GetBodies2(0, False)
    body = _dispatch(body)
    faces = [_dispatch(face) for face in read(body, "GetFaces")]
    require(len(faces) == read(body, "GetFaceCount") == 23, "unexpected ring face census")
    assignment = None
    for t in (.25, .5, .75):
        row = dict(t=t, bulge=2, count=len(faces), hits=[], control=[], points=[], control_points=[])
        rows.append(row)
        for index in range(20):
            angle = index * math.pi / 10
            for bulge, hits, points in ((2, "hits", "points"), (1, "control", "control_points")):
                radius = .001 * (2.7 + t*(1-t)*bulge)
                point = [radius*math.cos(angle), .03*t, radius*math.sin(angle)]
                hit, pair = _nearest(faces, point)
                row[hits].append(hit)
                row[points].append(pair)
        indices = [i for _, i in row["hits"]]
        require(len(set(indices)) == 20 and (assignment is None or assignment == indices),
                "duplicated or inconsistent ring face assignment")
        require(max(e for e, _ in row["hits"]) < .01, "cut face outside 0.01 mm")
        require(min(e for e, _ in row["control"]) > .05, "bulge=1 control within 0.05 mm")
        assignment = indices


def verify_extended(app, doc, *, pid, copy, configuration, sketch, reference, reopened):
    """Read only. Supply the original run()['after'] for either phase, never a fresh reference."""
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
                and reply["needs_rebuild"] == 0, "unhealthy or incomplete extended ring")
        frame = reply["parametric"]
        require(frame["scope"] == "tree_end" and frame["update_stamp"] == initial[1]
                and frame["configuration"] == configuration, "unexpected tree state")
        result["stage"] = "guide"
        data = dict(sketch=sketch, segment_id=reference["curve"]["segment_id"], parameter_range=[-.01, 1.])
        result["observation"] = _observe(app, doc, frame, data, True)
        _check_reference(reference, result["observation"])
        require(guard() == initial, "state changed during guide observation")
        result["stage"] = "pattern"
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
