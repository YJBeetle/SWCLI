"""Create one synthetic sketch or inspect its saved bytes on a fresh SDK host.

The supervisor owns both empty hosts. Never repeat a write or discard an
uncertain result. Give the reader the writer's SHA-256 and loops_saved event.
"""
import argparse
import json
import math
from pathlib import Path

from swcli.sdk import Client, ProtocolError, TransportError

from verify_hub_sdk import digest, require

OUTLINES = (((0, 0), (30, 0), (30, 20), (0, 20)),
            ((55, 4), (73, 4), (73, 16), (55, 16)))
HOLES = ((7, 5, 2), (22, 14, 3))
FRONT = (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)
EPS = 1e-6


def loops():
    result = []
    for vertices in OUTLINES:
        result.append(dict(start_mm=dict(zip("xy", vertices[0])), segments=[
            dict(kind="line", end_mm=dict(x=x, y=y)) for x, y in vertices[1:] + vertices[:1]]))
    result[0]["segments"][1].update(kind="arc3", through_mm=dict(x=40, y=10))
    result[0]["holes"] = [dict(center_mm=dict(x=x, y=y), radius_mm=r) for x, y, r in HOLES]
    return result


def xy(point):
    if isinstance(point, dict):  # sketch.inspect includes local Z, unlike the creation proof.
        require(abs(point["z"]) < EPS, "nonplanar sketch point")
        return point["x"], point["y"]
    return point


def identify(row):
    """Match geometry, never COM enumeration order. Return the fixture slot and edge sense."""
    if "start_mm" not in row:
        x, y = xy(row["center_mm"])
        matches = [8+i for i, hole in enumerate(HOLES) if math.dist((x, y, row["radius_mm"]), hole) < EPS]
        require(len(matches) == 1, "wrong hole center or radius")
        return matches[0], 0
    start, end = xy(row["start_mm"]), xy(row["end_mm"])
    for j, vertices in enumerate(OUTLINES):
        for i, (a, b) in enumerate(zip(vertices, vertices[1:] + vertices[:1])):
            for sense, p, q in ((1, a, b), (-1, b, a)):
                if math.dist(p, start) < EPS and math.dist(q, end) < EPS:
                    slot = 4*j + i
                    require(("center_mm" in row) == (slot == 1), "line/arc mismatch")
                    if slot == 1:
                        require(math.dist(xy(row["center_mm"]), (30, 10)) < EPS and
                                abs(row["radius_mm"] - 10) < EPS, "wrong D arc")
                    return slot, sense
    raise ValueError("unexpected sketch endpoints")


def check_creation(result):
    dims, proof = result["dimensions"], result["geometry_verification"]
    require(dims["unit"] == "millimeter" and dims["loops"] == loops()
            and abs(dims["area_mm2"] - (816 + 37*math.pi)) < EPS
            and abs(dims["perimeter_mm"] - (140 + 20*math.pi)) < EPS, "wrong loop dimensions")
    require(result["coordinate_system"] == "sketch-local" and not result["sketch"]["dimensions_created"]
            and math.dist(result["model_to_sketch_transform"], FRONT) < 1e-9
            and proof["absolute_tolerance_mm"] == EPS, "wrong creation frame or tolerance")
    edges, circles = proof["segments"], proof["holes"]
    require(len(edges) == 8 and len(circles) == 2 and len(proof["loops"]) == 2, "wrong primitive count")
    for group, mapping in enumerate(proof["loops"]):
        slots = []
        for i in mapping["segment_indices"]:
            require(type(i) is int and 0 <= i < len(edges), "bad edge index")
            edge = edges[i]
            slot, sense = identify(edge)
            require(edge["kind"] == int(slot == 1), "wrong primitive kind")
            if slot == 1:
                require(edge["rotation"] == sense and abs(edge["length_mm"] - 10*math.pi) < EPS,
                        "wrong semicircle sweep")
            slots.append(slot)
        ids = mapping["hole_indices"]
        require(all(type(i) is int and 0 <= i < len(circles) for i in ids)
                and [identify(circles[i])[0] for i in ids] == ([8, 9] if not group else [])
                and slots == list(range(4*group, 4*group+4)), "wrong loop membership")


def references(info, sketch):
    """Inspection has arc endpoints/center/radius, but no sweep or rotation."""
    rows = info["segments"]
    require(info["sketch"] == sketch and not info["editing"] and info["geometry_complete"]
            and info["coordinate_system"] == "sketch-local" and info["unit"] == "millimeter"
            and math.dist(info["model_to_sketch_transform"], FRONT) < 1e-9
            and info["profile_segment_count"] == info["segment_count"] == len(rows) == 10, "incomplete sketch")
    ordered = [None]*10
    for row in rows:
        geometry = row["geometry"]
        slot, _ = identify(geometry)
        arc = slot == 1 or slot >= 8
        require(ordered[slot] is None and not row["construction"]
                and row["type_code"] == int(arc) and geometry["kind"] == ("arc" if arc else "line")
                and (not arc or geometry["complete_circle"] is (slot >= 8)), "duplicate or invalid primitive")
        ordered[slot] = row["references"]
    check_references(ordered)
    return ordered


def check_references(ordered):
    require(len(ordered) == 10, "wrong reference count")
    for i, row in enumerate(ordered):
        fields = {"segment", "contour"}
        if i < 8:
            fields.update(("start", "end"))
        if i == 1 or i >= 8:
            fields.add("center")
        require(set(row) == fields, "invalid reference roles")
    # Two disjoint outer cycles and two singleton circle contours.
    contours = [r["contour"] for r in ordered]
    require(len(set(contours)) == 4 and len(set(contours[:4])) == len(set(contours[4:8])) == 1,
            "wrong native contour membership")
    require(len(tokens(ordered)) == 33, "aliased segment, endpoint, center or contour")


def tokens(refs):
    return {token for row in refs for token in row.values()}


def probes(refs):
    return [refs[1]["segment"], refs[1]["start"], refs[1]["end"], refs[8]["center"], refs[4]["contour"]]


def run_stage(client, path, expected_digest=None, record=None, *, previous=None):
    """Return the file digest. Pass record(loops_saved=...) as previous in the reader."""
    path = Path(path)
    reader = expected_digest is not None
    require(path.is_absolute() and path.suffix.lower() == ".sldprt", "absolute SLDPRT path required")
    if reader:
        require(previous and previous["sha256"] == expected_digest == digest(path),
                "missing or inconsistent writer evidence")
        check_references(previous["references"])
    else:
        require(previous is None and path.parent.is_dir() and not path.exists(), "new output required")

    def call(method, *, refuse=None, **params):
        try:
            response = method(**params)
        except (TransportError, ProtocolError) as exc:
            if record:
                record(sdk_input=params, sdk_error=dict(operation=exc.operation, request_id=exc.request_id,
                       message=str(exc), outcome_unknown=exc.outcome_unknown, raw=getattr(exc, "raw", None)))
            raise
        if record:
            # A stale-element error need not echo the token it rejected.
            record(sdk_input=params, expected_error=refuse, sdk=response.raw)
        require(not response.replayed, "unexpected replay")
        if refuse:
            detail = response.result
            require(not response.success and response.error and response.error.code == refuse
                    and (detail is None or (detail.get("ok") is False and detail["error"]["type"] == refuse
                                            and "matched_element_id" not in detail)), "expected "+refuse)
            return
        return response.require_result()

    doc = client.document
    require(call(doc.list)["count"] == 0, "host must be empty")
    if reader:
        opened = call(doc.open, path=str(path), mode="resolved", read_only=True, configuration="")
        desc, mode = opened["document"], opened["open_mode"]
        require(mode["actual_read_only"] and mode["actual"] == "resolved" and not mode["view_only"]
                and not desc["modified"] and Path(desc["path"]) == path, "unexpected open mode")
    else:
        desc = call(doc.create, type="part")["document"]
    require(desc["active"] and desc["type"] == 1, "expected active part")
    ctx = dict(document_id=desc["document_id"], expected_update_stamp=desc["update_stamp"])
    lease = {}
    if not reader:
        held = call(doc.lease.acquire, document_id=ctx["document_id"], ttl_seconds=240)["lease"]
        require(held["session_id"] == client.session_id and held["document_id"] == ctx["document_id"]
                and held["expires_in_seconds"] > 0, "wrong or expired lease")
        lease["lease_id"] = held["lease_id"]
        result = call(client.sketch.loops, plane="front", loops=loops(), **ctx, **lease)
        desc, proof = result["document"], result["geometry_verification"]
        require(result["action"] == "sketch.loops" and result["session_id"] == client.session_id
                and desc["document_id"] == ctx["document_id"] and desc["active"] and desc["modified"]
                and not result["editing"] and result["plane"] == "front" and result["dimensions"]["loops"] == loops()
                and proof["passed"] and proof["native_closed"] and not result.get("warnings"), "unverified creation")
        # An unconsumed sketch need not advance the stamp. Save the exact
        # verified request before the independent evidence and reference checks.
        ctx["expected_update_stamp"] = desc["update_stamp"]
        require(not path.exists(), "output appeared during creation")
        saved = call(doc.save_as, output=str(path), **ctx, **lease)
        desc = saved["document"]
        require(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
                and desc["document_id"] == ctx["document_id"] and desc["active"] and not desc["modified"]
                and Path(desc["path"]) == path and path.stat().st_size > 0, "save verification failed")
        ctx["expected_update_stamp"] = desc["update_stamp"]
        expected_digest = digest(path)
        if record:
            record(loops_file=dict(sha256=expected_digest, sketch_id=result["sketch"]["sketch_id"]))
        check_creation(result)

    def read(method, **params):
        reply = call(method, **ctx, **params)
        state = reply["document"]
        require(state["document_id"] == ctx["document_id"] and state["active"] and not state["modified"]
                and state["update_stamp"] == ctx["expected_update_stamp"] and Path(state["path"]) == path,
                "read changed the saved part")
        return reply

    catalog = read(client.sketch.list)
    require(catalog["count"] == len(catalog["sketches"]) == 1, "expected one sketch")
    sketch, = catalog["sketches"]
    sid = sketch["sketch_id"]
    origin = previous if reader else result["sketch"]
    require(sketch["name"] == origin["name"] and sketch["type"] == "ProfileFeature"
            and not sketch["absorbed"] and sketch["owner"] is None and sketch["constraint_status"] in (2, 3)
            and (sid != origin["sketch_id"] if reader else sid == origin["sketch_id"]), "wrong saved sketch")
    inspect = client.sketch.inspect
    refs = references(read(inspect, sketch_id=sid, references=True), sketch)
    if reader:
        old = previous["references"]
        require(tokens(refs).isdisjoint(tokens(old)), "reused writer element ID")
        call(inspect, sketch_id=previous["sketch_id"], references=True, refuse="SketchNotFound", **ctx)
        for stale, fresh in zip(probes(old), probes(refs)):
            call(inspect, sketch_id=sid, references=True, element_id=stale, refuse="SketchElementStale", **ctx)
            matched = read(inspect, sketch_id=sid, references=True, element_id=fresh)
            require(matched["matched_element_id"] == fresh and references(matched, sketch) == refs,
                    "unstable live sketch reference")
    require(call(doc.close, **ctx, **lease)["closed"], "not closed")
    require(call(doc.list)["count"] == 0 and digest(path) == expected_digest, "final state differs")
    if record and not reader:
        record(loops_saved=dict(sha256=expected_digest, sketch_id=sid, name=sketch["name"], references=refs))
    return expected_digest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--record", type=Path, required=True)
    parser.add_argument("--writer-log", type=Path)
    parser.add_argument("path", type=Path)
    stage = parser.add_mutually_exclusive_group(required=True)
    stage.add_argument("--create", action="store_true")
    stage.add_argument("--read-sha256")
    args = parser.parse_args()
    require(bool(args.writer_log) == bool(args.read_sha256), "reader needs --writer-log")
    previous = None
    if args.writer_log:
        events = (json.loads(line) for line in args.writer_log.read_text(encoding="utf-8-sig").splitlines())
        previous, = [row["loops_saved"] for row in events if "loops_saved" in row]
    require(args.path.resolve() != args.record.resolve(), "log and part need different paths")
    with args.record.open("x", encoding="utf-8") as output:
        def record(**data):
            print(json.dumps(data, ensure_ascii=False), file=output, flush=True)

        print(run_stage(Client(endpoint=args.endpoint), args.path, args.read_sha256, record, previous=previous))
