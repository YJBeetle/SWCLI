"""Private one-shot experiment. Requires an externally owned STA and a disposable copy."""
import hashlib
import math
from pathlib import Path

from swcli import guide_twelfth as profile
from swcli.hosts import windows_parametric_edits as host
from swcli.hosts.windows import _com_value as read, _dispatch
from swcli.hosts.windows_parametric import _numbers
from swcli.hosts.windows_parametric_edits import require
from swcli.hosts.windows_quartic_guide import _nearest

SOURCE = "03394437c5dd659e28ab3a8f7f5006802cd811ce8e8098ef231949331e540464"
CHANGE = dict(name="bulge", expected='"bulge"= 2', value=1.5)


def _point(t, value):
    x, y, z = profile.point_m(t, edited=True)
    return [.0027 + (x-.0027)*value/2, y, z]


def _stations(native, value, rows):
    ok, lo, hi, closed, periodic = host._outputs(native._oleobj_, 44, (5, 5, 11, 11), "GetEndParams")
    lo, hi = _numbers([lo, hi], 2)
    require(ok is True and closed is False and periodic is False and lo < hi, "invalid guide domain")

    def at(u):
        p = _numbers(host.native_call("guide", "ICurve.Evaluate2", lambda: native.Evaluate2(u, 0))[:3], 3)
        t = 0. if u == lo else 1. if u == hi else p[1]/.03
        tol = profile.END_M if u in (lo, hi) else profile.INTERIOR_M
        require(math.dist(p, _point(t, value)) <= tol, f"guide mismatch at {u}: {p}")
        return u, t, p

    start, end = at(lo), at(hi)
    for index in range(9):
        target = index/8
        left, right = start, end
        for _ in range(54):
            if min(abs(target-left[1]), abs(target-right[1])) <= 1e-10:
                break
            mid = at((left[0]+right[0])/2)
            require(left[1] < mid[1] < right[1], "non-monotone guide")
            if mid[1] < target:
                left = mid
            else:
                right = mid
        u, t, p = min((left, right), key=lambda row: abs(row[1]-target))
        rows.append(dict(target=target, t=t, u=u, point_m=p))
        require(abs(t-target) <= 1e-10 and math.dist(p, _point(target, value)) <= profile.INTERIOR_M,
                "missing guide station")


def _pattern(doc, rows, baseline=None):
    body, = map(_dispatch, doc.GetBodies2(0, False))
    faces = list(map(_dispatch, read(body, "GetFaces")))
    require(len(faces) == read(body, "GetFaceCount") == 23, "wrong ring face count")
    if baseline is not None:
        require(len(baseline) == 60, "missing baseline")
    mapping = {}
    for t in (.25, .5, .75):
        old, new = (_point(t, v)[0] for v in (2, 1.5))
        for i in range(20):
            angle = math.pi*i/10

            def radial(r):
                return [r*math.cos(angle), .03*t, r*math.sin(angle)]

            query, control = radial(old), radial(new)
            if baseline is not None:
                control = _numbers(baseline[len(rows)], 3)
                require(math.dist(control, query) < 1e-5, "wrong measured baseline")
                query = radial(new)
            d, face, p = _nearest(faces, query)
            neg, other, q = _nearest(faces, control)
            row = dict(t=t, index=i, query_m=query, closest_m=p, face=face, distance_mm=d*1000,
                       control_m=control, control_closest_m=q, control_face=other, control_mm=neg*1000)
            rows.append(row)
            require(mapping.setdefault(i, face) == face and len(set(mapping.values())) == len(mapping),
                    "inconsistent twenty-face assignment")
            require(d < 1e-5 and neg > 5e-5, "target or control distance mismatch")
            if baseline is not None:
                shift = math.hypot(p[0], p[2])-math.hypot(control[0], control[2])
                row.update(shift_mm=shift*1000, expected_shift_mm=(new-old)*1000)
                require(abs(shift-(new-old)) < 2e-5, "radial shift mismatch")


def _same_document(app, previous, current):
    if previous is current:
        return True
    # Registry sync can refresh a wrapper without changing the native document.
    pair = (app.IsSame(previous, current), app.IsSame(current, previous))
    return all(type(v) is int and v == 1 for v in pair)


def _guard(app, doc, pid, path, configuration, context=None):
    require(type(pid) is int and pid > 0 and read(app, "GetProcessID") == pid
            and read(app, "Visible") is False and read(app, "GetDocumentCount") == 1,
            "expected one owned hidden CAD")
    require(Path(read(doc, "GetPathName")).resolve(strict=True) == path
            and Path(read(read(app, "ActiveDoc"), "GetPathName")).resolve(strict=True) == path
            and path.suffix.lower() == ".sldprt" and read(doc, "GetType") == 1
            and read(doc, "IsOpenedReadOnly") is (context is None)
            and read(doc, "IsOpenedViewOnly") is False, "wrong document or open mode")
    require(read(read(doc, "SketchManager"), "ActiveSketch") is None
            and read(doc, "SelectionManager").GetSelectedObjectCount2(-1) == 0, "not idle")
    if context is not None:
        registry, entry = context.documents, context.entry
        require(registry.resolve(context.document_id, session_id=context.session_id) is entry
                and _same_document(app, doc, entry.document) and registry.is_active(entry) and registry.require_lease(
                    entry, session_id=context.session_id, lease_id=context.lease_id) is not None,
                "document identity or lease changed")
    state = host.state(doc)
    require(state[0] == configuration and type(state[1]) is int and type(state[2]) is bool, "invalid state")
    return state


def _observe(app, doc, guard, sketch, out, baseline=None):
    state = out["state"] = guard()
    value = 2 if baseline is None else 1.5
    reply = host.diagnose_active_windows_document(app=app, document=doc, parametric=True)
    out["diagnostics"] = reply.get("diagnostics")
    require(reply["ok"] and reply["diagnostics"]["healthy"] and not reply["diagnostics"]["truncated"]
            and reply["needs_rebuild"] == 0, "unhealthy ring")
    frame = reply["parametric"]
    require(frame["scope"] == "tree_end" and (frame["configuration"], frame["update_stamp"]) == state[:2],
            "wrong tree state")
    tail = frame["features"][-4:]
    require([f["kind"] for f in tail] == ["3DProfileFeature", "BlendCut", "3DProfileFeature", "CirPattern"]
            and all(not f["rolled_back"] and not f["suppressed"] for f in tail)
            and tail[0]["name"] == sketch and sum(len(f.get("equation_curves", [])) for f in frame["features"]) == 1,
            "unexpected guide or dependencies")
    out["tree"] = [list(row) for row in host._tree_layout(frame)]
    curve = out["curve"] = host._curve(frame, dict(sketch=sketch, segment_id=[1, 2]))
    out["equations"] = frame["equations"]
    row, = frame["equations"]
    host._enabled(read(doc, "GetEquationMgr"))
    require(row["index"] == 0 and row["global_variable"] is True and row["value"] == value, "unexpected variable")
    if baseline is None:
        profile.verify_curve(curve, frame["equations"], [1, 2], edited=True)
    else:
        host._verify(frame["equations"], CHANGE)
    require(curve["xyz"] == list(profile.AFTER) and math.isfinite(curve["length_m"]) and curve["length_m"] > 0
            and curve["angle_range"] is False and all(v is False for v in curve["locked"]), "wrong expression")
    a, b, c = curve["domain_quartiles_m"]
    require(0 < a[1] < b[1] < c[1] < .03 and all(
        math.dist(p, _point(p[1]/.03, value)) <= profile.INTERIOR_M for p in (a, b, c)), "quartiles differ")
    require(len(curve["endpoints_m"]) == 2 and all(
        math.dist(p, _point(i, value)) <= profile.END_M for i, p in enumerate(curve["endpoints_m"])), "endpoints")
    links = host.bindings(app, doc, frame, set(), sketch, scale_variable="bulge", twelfth=True)
    ids = [host._feature_id(doc.FeatureByName(f["name"])) for f in tail]
    require(set(links) == {(ids[1], ids[0])}, "wrong loft parent")
    sections, circles = links[ids[1], ids[0]]
    out["ids"] = ids + list(sections)
    out["circles"] = [list(circles[key]) for key in sections]
    require(len(set(out["ids"])) == 6 and all(math.dist(p, (2.5, y, 0., .2)) <= 1e-6
            for p, y in zip(out["circles"], (0., 30.))), "wrong sections")
    guide = read(doc.FeatureByName(sketch), "GetSpecificFeature2")
    host._free_endpoints(guide, curve)
    segment, = map(_dispatch, read(guide, "GetSketchSegments"))
    require(host.spline_parameters(segment) == curve, "guide changed")
    _stations(read(segment, "GetCurve"), value, out.setdefault("samples", []))
    require(guard() == state, "curve observation changed state")
    _pattern(doc, out.setdefault("pattern", []), baseline)
    require(guard() == state, "pattern observation changed state")


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _report(pid):
    return dict(pid=pid, ok=False, native_acceptance=False, stage="preflight", attempted=False,
                may_have_changed=False, completed=[], cleanup_errors=[])


def _failure(result, exc):
    result["error"] = dict(type=type(exc).__name__, message=str(exc))


def run(context, *, source, copy, pid, configuration, sketch, segment_id):
    result = _report(pid)
    try:
        src, path = (Path(p).resolve(strict=True) for p in (source, copy))
        require(not src.samefile(path) and segment_id == [1, 2] and type(context.expected_update_stamp) is int,
                "expected disposable copy of 0571 and original segment")
        app, doc = context.app, context.entry.document

        def guard():
            return _guard(app, doc, pid, path, configuration, context)

        def clean():
            require(_sha(src) == _sha(path) == SOURCE, "wrong source or copy")
            require(guard() == (configuration, context.expected_update_stamp, False), "stale or dirty")

        clean()
        result["source_sha256"] = SOURCE
        result["stage"] = "baseline"
        before = result["before"] = {}
        _observe(app, doc, guard, sketch, before)
        baseline = [row["closest_m"] for row in before["pattern"]]
        manager = read(doc, "GetEquationMgr")
        host._enabled(manager)
        require(host.equations(manager) == before["equations"], "equations changed before write")
        clean()
        result["stage"] = "equation"
        host._mark(result)
        host.native_call("write", "Equation", lambda: manager._oleobj_.InvokeTypes(
            8, 0, 4, (24, 0), ((3, 1), (8, 1)), 0, '"bulge" = 1.5'))
        host._verify(host.equations(manager), CHANGE)
        result["completed"].append("bulge")
        result["stage"] = "rebuild"
        guard()
        require(host.native_call("write", "ForceRebuild3", lambda: doc.ForceRebuild3(False)) is True,
                "forced rebuild failed")
        result["completed"].append("ForceRebuild3")
        result["stage"] = "verify"
        after = result["after"] = {}
        _observe(app, doc, guard, sketch, after, baseline)
        require(all(math.dist(a, b) <= profile.END_M for a, b in zip(
            before["curve"]["endpoints_m"], after["curve"]["endpoints_m"])), "section endpoint changed")
        require(after["state"][2] is True and after["state"][1] != before["state"][1]
                and after["curve"]["length_m"] < before["curve"]["length_m"]
                and all(before[k] == after[k] for k in ("tree", "ids", "circles")), "transition differs")
        require(_sha(src) == _sha(path) == SOURCE and guard() == after["state"], "unexpected disk or state change")
        result.update(ok=True, stage="complete", reference=dict(
            pid=pid, source_sha256=SOURCE, configuration=configuration, sketch=sketch, baseline_m=baseline, **{k: after[k] for k in
                ("tree", "ids", "circles", "equations", "curve")}))
    except Exception as exc:
        _failure(result, exc)
        if result["attempted"]:
            try:
                result["failure_state"] = guard()
            except Exception as cleanup:
                result["cleanup_errors"].append(str(cleanup))
    return result


def _saved_equations(rows):
    row, = rows
    require(row["expression"] in ('"bulge" = 1.5', '"bulge"= 1.5'), "unexpected saved expression")
    return dict(row, expression='"bulge"= 1.5')


def verify(app, doc, *, pid, copy, configuration, sketch, reference, saved_sha256):
    result = _report(pid)
    try:
        path = Path(copy).resolve(strict=True)
        require(reference["configuration"] == configuration and reference["sketch"] == sketch
                and reference["source_sha256"] == SOURCE and type(reference["pid"]) is int
                and reference["pid"] > 0 and reference["pid"] != pid and _sha(path) == saved_sha256 != SOURCE,
                "wrong reference, reader PID or saved file")
        result["saved_sha256"] = saved_sha256

        def guard():
            return _guard(app, doc, pid, path, configuration)

        state = result["state_before"] = guard()
        require(state[2] is False, "dirty reader")
        result["stage"] = "reopen"
        after = result["after"] = {}
        _observe(app, doc, guard, sketch, after, reference["baseline_m"])
        require(all(reference[k] == after[k] for k in ("tree", "ids", "circles"))
                and _saved_equations(reference["equations"]) == _saved_equations(after["equations"])
                and all(reference["curve"][k] == after["curve"][k] for k in
                        ("xyz", "parameter_range", "locked", "segment_id", "angle_range", "rotation_and_offsets"))
                and abs(reference["curve"]["length_m"]-after["curve"]["length_m"]) <= 1e-9,
                "reopened ring differs")
    except Exception as exc:
        _failure(result, exc)
    if "state_before" in result:
        try:
            result["state_after"] = guard()
            result["final_sha256"] = _sha(path)
            require(state == result["state_after"] and result["final_sha256"] == saved_sha256,
                    "reader changed state or file")
        except Exception as cleanup:
            result["cleanup_errors"].append(str(cleanup))
            if "error" not in result:
                _failure(result, cleanup)
    if "error" not in result:
        result.update(ok=True, stage="complete")
    return result
