"""SDK-only stage. Never create the daemon here. See docs/verification/constraints-130.md."""
import hashlib
import math
from pathlib import Path

from swcli.sdk import Client


def need(test, reason):
    if not test:
        raise RuntimeError(reason)


def digest(path):
    need(path.is_file() and not path.is_symlink() and path.stat().st_size, "invalid part")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sheet(x, low, high, holes):
    def xy(a, b):
        return dict(x=a, y=b)

    loop = dict(start_mm=xy(x, low),
                segments=[dict(kind="line", end_mm=xy(a, b))
                          for a, b in ((x+22, low), (x+22, high), (x, high), (x, low))],
                holes=[dict(center_mm=xy(*p), radius_mm=1.) for p in holes])
    if not holes:
        del loop["holes"]
    return loop


def xy(data):
    return data["x"], data["y"]


def identify(rows, role, expected):
    def matches(g):
        if role == "center":
            return g.get("complete_circle") and math.dist(xy(g["center_mm"]), expected) < 1e-6
        return g["kind"] == "line" and all(abs(g[k]["x"]-expected) < 1e-6 for k in ("start_mm", "end_mm"))
    token, = [r["references"][role] for r in rows if matches(r["geometry"])]
    return token


def geometry(rows, segmented, moved=None):
    """Verify all segments in either direction, including unrelated holes and trimmed lines."""
    if segmented:
        edges = [((x, -5), (x, 6)) for x in (-4, 0, 5)]
        holes = [(-4, 1), (4, 1)]
    else:
        guide = len(rows) == 4
        x, lo, hi = (3, -5, 5) if guide else (-1, -4, 10)
        corners = [(x, lo), (x+22, lo), (x+22, hi), (x, hi)]
        edges = list(zip(corners, corners[1:]+corners[:1]))
        holes = [] if guide else [(3, 0), (10, 3), (17, 6)]
        if moved is not None:
            a, b, other = sorted(xy(row["geometry"]["center_mm"]) for row in rows
                                 if row["geometry"].get("complete_circle"))
            j = 1-moved
            need(math.dist(other, holes[2]) < 1e-6 and
                 abs((b[moved]-a[moved]) - (8 if moved == 0 else 4)) < 1e-6 and
                 all(abs(v[j]-w[j]) < 1e-6 for v, w in zip((a, b), holes))
                 and -1.000001 <= a[moved]-holes[0][moved] <= .000001
                 and -.000001 <= b[moved]-holes[1][moved] <= 1.000001, "wrong center motion")
            holes = [a, b, other]
    for row in rows:
        g = row["geometry"]
        if g["kind"] == "line":
            a, b = xy(g["start_mm"]), xy(g["end_mm"])
            pair, = [pair for pair in edges if any(math.dist(a, first) < 1e-6 and math.dist(b, last) < 1e-6
                                                    for first, last in (pair, pair[::-1]))]
            need(row["construction"] is segmented, "line role changed")
            edges.remove(pair)
        else:
            center, = [pos for pos in holes if math.dist(xy(g["center_mm"]), pos) < 1e-6]
            need(g["complete_circle"] and abs(g["radius_mm"]-1) < 1e-6 and not row["construction"],
                 "circle changed")
            holes.remove(center)
    need(not edges and not holes, "missing sketch geometry")


def seed_state(created, ctx, action, plane):
    # Sketch creation can leave GetUpdateStamp unchanged. Preserve the returned
    # stamp and require an independent, bound geometry read before any further write.
    state = created["document"]
    need(created["action"] == action and action in ("sketch.loops", "sketch.circle")
         and created["plane"] == plane and not created["editing"] and not created.get("warnings")
         and state["document_id"] == ctx["document_id"] and state["active"] and state["modified"]
         and state["type"] == 1 and not state["path"] and type(state["update_stamp"]) is int
         and state["update_stamp"] >= ctx["expected_update_stamp"], "wrong seed state")
    if action == "sketch.loops":
        check = created["geometry_verification"]
        need(check["passed"] and check["native_closed"], "unverified seed loops")
    return created["sketch"]["sketch_id"], state["update_stamp"]


def check_seed(data, ctx, sid, plane, circle):
    state = data["document"]
    rows = data["segments"]
    count = 1 if circle else (4 if plane == "top" else 7)
    need(state["document_id"] == ctx["document_id"] and state["active"] and state["modified"]
         and state["type"] == 1 and not state["path"] and state["update_stamp"] == ctx["expected_update_stamp"]
         and data["geometry_complete"] and not data["editing"] and data["sketch"]["sketch_id"] == sid
         and len(rows) == data["segment_count"] == count, "wrong seed readback")
    if circle:
        g = rows[0]["geometry"]
        need(not rows[0]["construction"] and g["complete_circle"] and abs(g["radius_mm"]-1.) < 1e-6
             and math.dist(xy(g["center_mm"]), (-4., 1.)) < 1e-6, "wrong seed circle")
    else:
        geometry(rows, False)


def run(mode, endpoint, base, record):
    stage, _, label = mode.partition("-")
    setting = label in ("set-x", "set-y")
    identifier = label or "horizontal-distance"
    label = {"set-x": "horizontal-distance", "set-y": "vertical-distance"}.get(identifier, identifier)
    need(stage in ("write", "read") and label in ("horizontal-distance", "vertical-distance",
         "pierce", "coincident", "symmetric", "tangent"), "unknown constraints stage")
    reader = stage == "read"
    segmented = label in ("coincident", "symmetric", "tangent")
    path = base/("constraint-" + identifier + ".SLDPRT")
    axis = int(label == "vertical-distance")
    moved = setting and reader
    need(base.is_absolute() and not path.is_symlink() and reader == path.exists(), "unexpected target")
    before = digest(path) if reader else None
    c = Client(endpoint=endpoint, timeout_seconds=150)
    doc, sketch = c.document, c.sketch

    seq = 0

    def call(method, reject=None, **kwargs):
        nonlocal seq
        seq += 1
        kwargs["request_id"] = f"constraints-{mode}-{seq}"
        record(begin=method.__qualname__, sdk_input=kwargs, negative=reject)
        try:
            reply = method(**kwargs)
        except Exception as exc:
            record(sdk_error=str(exc), raw=getattr(exc, "raw", None),
                   outcome_unknown=getattr(exc, "outcome_unknown", None))
            raise
        record(sdk=reply.raw, negative=reject)
        need(not reply.replayed and reply.raw["request_id"] == kwargs["request_id"], "unexpected replay or ID")
        if reject:
            r = reply.raw["result"]
            proof = r.get("point_distance", r)
            need(not reply.ok and r["ok"] is False and reject in r["error"]["message"]
                 and not proof["attempted"] and not proof["may_have_changed"] and not r.get("cleanup_errors"),
                 "unsafe or unexpected rejection")
            return r
        return reply.require_result()

    runtime = call(c.daemon.runtime_status)
    need(runtime["daemon_sw_owned"] and not runtime["other_sw_running"]
         and call(doc.list)["count"] == 0, "exclusive host required")
    if reader:
        target = path
        opened = call(doc.open, path=str(target), mode="resolved", read_only=reader)
        part, actual = opened["document"], opened["open_mode"]
        need(actual["actual"] == "resolved" and actual["actual_read_only"] is reader
             and not actual["view_only"] and not part["modified"] and Path(part["path"]) == target,
             "wrong input state")
    else:
        part = call(doc.create, type="part")["document"]
        need(not part["path"], "expected unnamed part")
    need(part["active"] and part["type"] == 1, "wrong document")
    did = part["document_id"]
    ctx = dict(document_id=did, expected_update_stamp=part["update_stamp"])
    lease = call(doc.lease.acquire, document_id=did, ttl_seconds=420)["lease"]
    need(lease["document_id"] == did and lease["session_id"] == c.session_id, "wrong lease")
    token = lease["lease_id"]

    def seed(plane, **params):
        method = sketch.circle if segmented else sketch.loops
        created = call(method, plane=plane, **params, **ctx, lease_id=token)
        sid, stamp = seed_state(created, ctx, "sketch.circle" if segmented else "sketch.loops", plane)
        ctx["expected_update_stamp"] = stamp
        refs = {"segment_references": True} if segmented else {"references": True}
        observed = call(sketch.inspect, sketch_id=sid, **refs, **ctx)
        check_seed(observed, ctx, sid, plane, segmented)
        return sid

    def edit(method, **kwargs):
        r = call(method, **ctx, lease_id=token, **kwargs)
        state = r["document"]
        need(state["document_id"] == did and state["active"] and state["modified"]
             and state["update_stamp"] != ctx["expected_update_stamp"], "wrong mutation state")
        ctx["expected_update_stamp"] = state["update_stamp"]
        return r

    if segmented and not reader:
        sid = seed("front", center_x_mm=-4, center_y_mm=1, radius_mm=1.)
        edit(sketch.edit_segment, sketch_id=sid, mode="add-circle", center_mm=[4, 1], radius_mm=1.)
        for x in (-4., 0., 5.):
            added = edit(sketch.edit_segment, sketch_id=sid, mode="add-line",
                         start_mm=[x, -5.], end_mm=[x, 6.], construction=True)
            need(added["construction"] and not added["cleanup_errors"], "construction line not verified")
    elif not reader:
        if label == "pierce":
            seed("top", loops=[sheet(3, -5, 5, [])])
        seed("front", loops=[sheet(-1, -4, 10, [(3, 0), (10, 3), (17, 6)])])

    def profiles():
        table = call(sketch.list, **ctx)
        need(len(table["sketches"]) == table["count"] == 1 + (label == "pierce"), "wrong sketches")
        groups = {}
        for row in table["sketches"]:
            sid = row["sketch_id"]
            refs = {"segment_references": True} if segmented else {"references": True}
            data = call(sketch.inspect, sketch_id=sid, **refs, **ctx)
            need(data["geometry_complete"] and not data["editing"] and data["sketch"]["sketch_id"] == sid
                 and data["document"]["update_stamp"] == ctx["expected_update_stamp"], "incomplete inspection")
            geometry(data["segments"], segmented, axis if moved else None)
            groups[data["segment_count"]] = (sid, data["segments"])
        return groups

    def inputs():
        groups = profiles()
        sid, rows = groups[5 if segmented else 7]
        params = dict(sketch_id=sid, relation=label)
        if segmented:
            params["segment_references"] = True
            left, right = [identify(rows, "center", (x, 1)) for x in (-4, 4)]
            if label == "coincident":
                ids = [left, identify(rows, "segment", -4)]
            elif label == "tangent":
                ids = [identify(rows, "segment", 5), next(r["references"]["segment"] for r in rows
                       if r["references"].get("center") == right)]
            else:
                ids = [left, right, identify(rows, "segment", 0)]
        else:
            centers = sorted(xy(row["geometry"]["center_mm"]) for row in rows
                             if row["geometry"].get("complete_circle"))
            record(measured_centers_mm=centers)
            left, right, other = [identify(rows, "center", p) for p in centers]
            need(len({left, right, other}) == 3, "ambiguous centers")
            if label == "pierce":
                params["guide_sketch_id"], guide = groups[4]
                ids = [left, identify(guide, "segment", 3)]
            else:
                params["distance_mm"] = (7 if label == "horizontal-distance" else 3) + int(moved)
                ids = [left, right]
        return dict(params, element_ids=ids)

    def reject(values, reason):
        live, = call(doc.list)["documents"]
        call(sketch.constrain, reject=reason, **values, mode="add", lease_id=token, **ctx)
        need(call(doc.list)["documents"] == [live] and not path.exists(), "rejection changed state")

    if not reader:
        initial = inputs()
        if "distance_mm" in initial:
            reject(dict(initial, distance_mm=initial["distance_mm"]+.2), "dimension differs")
        created = edit(sketch.constrain, mode="add", **initial, **({"bind_driver": True} if setting else {}))
        reject(initial, "stale or foreign")
        reject(inputs(), "duplicate or over-defining")
        if setting:
            bound = created["dimension_id"]
            old = initial["distance_mm"]
            live, = call(doc.list)["documents"]
            for wrong, target, message in ((old+.5, old+1, "expected fresh bound driver"),
                                            (old, old+20, "clearance")):
                call(c.dimension.set, dimension_id=bound, from_distance_mm=wrong, value_mm=target,
                     reject=message, lease_id=token, **ctx)
                need(call(doc.list)["documents"] == [live] and not path.exists(), "negative check changed state")
            changed = edit(c.dimension.set, dimension_id=bound, from_distance_mm=old, value_mm=old+1)
            proof = changed["point_distance"]
            need(proof["axis"] == "xy"[axis] and proof["verified_others"] == 5
                 and proof["driver_name"] == created["driver_name"] and not path.exists(), "wrong edited driver")
            moved = True
        if "distance_mm" not in initial:
            edit(sketch.constrain, mode="remove", **inputs())
            edit(sketch.constrain, mode="add", **inputs())
    verification = call(sketch.constrain, mode="verify", **inputs(), **ctx, lease_id=token)
    need(verification["geometry_unchanged"] and not verification["may_have_changed"]
         and verification["document"]["modified"] is not reader, "verification drift")
    if not reader:
        need(not path.exists() and not path.is_symlink(), "file collision")
        saved = call(doc.save_as, output=str(path), **ctx, lease_id=token)
        part = saved["document"]
        need(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
             and not part["modified"] and Path(part["path"]) == path and part["document_id"] == did, "save")
        ctx["expected_update_stamp"] = part["update_stamp"]
    key = digest(path)
    need(call(doc.close, discard=False, lease_id=token, **ctx)["closed"]
         and call(doc.list)["count"] == 0 and digest(path) == key
         and (not reader or key == before),
         "close or disk drift")
    record(proof=True, stage=mode, sha256=key, input_sha256=before,
           relation=label, driver=verification.get("driver_name"))
