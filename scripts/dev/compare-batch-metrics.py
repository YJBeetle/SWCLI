"""Compare archived three-step boss batch measurements with offline estimates."""

import argparse
import hashlib
import json
import math
from pathlib import Path, PureWindowsPath
import re
import runpy
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from swcli.cli import _strict_json
from swcli.result_schemas import validate_operation_result

estimate = runpy.run_path(str(Path(__file__).with_name("estimate-batch.py")))["estimate"]
TOL = 1e-6  # absolute, in each reported unit


def require(condition, message):
    if not condition:
        raise ValueError(message)


def same(a, b):
    """Compare JSON values without equating bool with 0 or 1."""
    if type(b) in (float, int):
        return type(a) in (float, int) and a == b
    if type(a) is not type(b):
        return False
    if isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in b)
    if isinstance(b, list):
        return len(a) == len(b) and all(same(i, j) for i, j in zip(a, b))
    return a == b


def match(actual, /, **expected):
    for key, value in expected.items():
        require(same(actual[key], value), f"inconsistent {key}")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return _strict_json(path.read_text(encoding="utf-8-sig"))


def delta(actual, expected):
    def difference(value, target):
        require(type(value) in (float, int) and math.isfinite(value), "invalid measurement")
        return value - target

    require(actual["volume_mm3"] > 0 and actual["surface_area_mm2"] > 0, "nonpositive body measurement")
    require(type(actual["solid_body_count"]) is int and actual["solid_body_count"] == 1,
            "expected exactly one solid")
    changes = {k: difference(actual[k], expected[k]) for k in ("volume_mm3", "surface_area_mm2")}
    center = {k: difference(actual["centroid_mm"][k], expected["centroid_mm"][k]) for k in "xyz"}
    return dict(measured=actual, delta=dict(**changes, centroid_mm=center),
                matches=all(abs(v) <= TOL for v in (*changes.values(), *center.values())))


def wire_results(root, report, plan, intent, path, scad):
    business = report["business"]
    session = report["session"]
    sent = business["sent"]
    wire, batch = read(root / "wire.json"), read(root / "batch.json")
    match(wire, errors=[])
    match(batch, ok=True, action="batch")
    require(len(plan) == len(sent) == len(set(sent)) == len(wire["records"]) == len(batch["receipts"]) == 3,
            "expected exactly three distinct requests")
    doc, lease, stamp = intent[-6], intent[-4], int(intent[-2])
    require(re.fullmatch(r"d-[a-z0-9]{6}", doc) and re.fullmatch(r"l-[a-z0-9]{12}", lease)
            and stamp >= 0 and same(plan[0].get("expected_update_stamp", stamp), stamp), "invalid batch context")
    require({item.name for item in (root / "wire").iterdir() if item.is_dir()} == set(sent),
            "unmatched wire directories")
    results = []
    for step, rid, record, receipt in zip(plan, sent, wire["records"], batch["receipts"]):
        require(re.fullmatch(r"[A-Za-z0-9_-]+", rid), "invalid request ID")
        op = step["operation"]
        match(record, request_id=rid, operation=op, session_id=session, success=True, forward_attempts=1)
        match(read(root / "wire" / rid / "intent.json"), request_id=rid, operation=op, session_id=session,
              forward_attempts=0, request_sha256=record["request_sha256"])
        require(same(read(root / "wire" / rid / "receipt.json"), record), "wire receipt differs")

        def packet(kind):
            raw = (root / "wire" / rid / (kind + ".bin")).read_bytes()
            require(digest(raw) == record[kind + "_sha256"], f"{kind} digest differs")
            value = _strict_json(raw.decode("utf-8"))
            match(value, request_id=rid, api_version="swcli/v1")
            return value

        request, response = packet("request"), packet("response")
        params = dict(step.get("parameters", {}))
        if op == "feature.extrude":
            params["sketch_id"] = business["sketch_id"]  # binding checked by estimate()
        match(request, operation=op, parameters=params, session_id=session, document_id=doc,
              expected_update_stamp=stamp, lease_id=lease)
        if scad is not None:
            match(scad["requests"][len(results)], request_id=rid, operation=op, parameters=params,
                  request_sha256=record["request_sha256"], response_sha256=record["response_sha256"])
        match(receipt, operation=op, request_id=rid, status="succeeded", response=response)
        require(response["success"] is True and not response.get("replayed"), "failed or replayed response")
        result = response["result"]
        match(result, ok=True, action=op, session_id=session)
        validate_operation_result(op, result)
        match(result["document"], document_id=doc, path=path, type=1, modified=True)
        stamp = result["document"]["update_stamp"]
        results.append(result)
    return results


def compare(root):
    report = read(root / "report.json")
    session, business = report["session"], report["business"]
    require(isinstance(session, str) and session.strip(), "missing session")
    match(report, success=True, cleanup_errors=[], forced_cad=False, forced_daemon=False,
          cad_exit=0, daemon_exit=0, native_after=[])
    match(business, persisted=True)
    intent = read(root / "batch.intent.json")
    require(intent[-9] == "batch" and intent[-7::2] == ["--document", "--lease", "--if-update-stamp", "--json"]
            and intent[intent.index("--session") + 1] == session, "wrong batch intent")
    name = "scad-plan.json" if "scad_audit_sha256" in business else "plan.json"
    path = str(PureWindowsPath(intent[-8]).with_name("batch.SLDPRT"))
    require(PureWindowsPath(intent[-8]).name == name, "wrong executed plan")
    part = root / "batch.SLDPRT"
    require(part.stat().st_size >= 512 and digest(part.read_bytes()) == business["part_sha256"], "part digest differs")
    plan_path = root / name
    plan_hash = digest(plan_path.read_bytes())
    preview = estimate(plan_path)
    plan = read(plan_path)
    require(digest(plan_path.read_bytes()) == plan_hash and len(plan) == 3 and plan[-1]["operation"] == "document.save",
            "expected unchanged three-step save plan")
    scad = None
    if name == "scad-plan.json":
        audit = root / "scad-audit.json"
        require(digest(audit.read_bytes()) == business["scad_audit_sha256"], "SCAD audit digest differs")
        scad = read(audit)
        require(len(scad["requests"]) == 3, "wrong SCAD request count")
        match(scad, part_sha256=business["part_sha256"])
        match(scad["hashes"], plan=plan_hash)
    if plan[0]["operation"] == "sketch.contour" or (root / "check.json").exists():
        require(same(read(root / "check.json"), preview["batch_check"]), "preflight differs")
    require(same(read(root / "batch.exit.json"), 0), "batch exit")
    sketch, boss, save = wire_results(root, report, plan, intent, path, scad)
    match(sketch["sketch"], sketch_id=business["sketch_id"])
    match(sketch, plane="front", editing=False)
    match(sketch["geometry_verification"], passed=True)
    params = dict(plan[0]["parameters"])
    del params["plane"]
    if plan[0]["operation"] == "sketch.rectangle":
        params = dict(width=params["width_mm"], height=params["height_mm"], center_x=0, center_y=0)
    match(sketch["dimensions"], unit="millimeter", **params)
    depth = plan[1]["parameters"]["depth_mm"]
    match(boss, sketch_id=business["sketch_id"], depth_mm=depth, reverse=False, merge=True, rebuilt=True)
    match(boss["feature"], feature_id=business["feature_id"])
    match(boss["geometry_verification"], passed=True, solid_body_count=1, actual_depth_mm=depth,
          actual_reverse=False, actual_merge=True, both_directions=False, end_condition=0)
    match(boss["bodies"], count=1)
    require(len(boss["bodies"]["items"]) == 1 and boss["bodies"]["items"][0]["type"]["name"] == "solid",
            "expected one written solid")
    match(save, api_saved=True, save_errors=0, save_warnings=0, document=boss["document"])
    writer = dict(save["document_after"])
    writer.setdefault("document_id", intent[-6])
    match(writer, path=path, modified=False, type=1, document_id=intent[-6])

    ids = set(business["sent"])

    def receipt(label, action):
        row = read(root / (label + ".json"))
        require(same(read(root / (label + ".exit.json")), 0), label + " failed")
        match(row, action=action, ok=True, session_id=session)
        rid = row["request_id"]
        require(isinstance(rid, str) and rid.strip() and rid not in ids, label + " request identity")
        ids.add(rid)
        return row

    before = receipt("inspect", "document.inspect")
    match(before["document"], document_id=intent[-6], update_stamp=int(intent[-2]), modified=False, path=path)
    match(receipt("closed", "document.list"), count=0, documents=[])
    opened = receipt("reopen", "document.open")
    match(opened, path=path, read_only=True, api_errors=0)
    match(opened["open_mode"], actual="resolved", actual_read_only=True, view_only=False, matches_request=True)
    reader = opened["document"]
    match(reader, path=path, modified=False, type=1)
    require(re.fullmatch(r"d-[a-z0-9]{6}", reader["document_id"]) and reader["document_id"] != writer["document_id"],
            "invalid or reused document ID")
    profile = receipt("profile", "sketch.inspect")
    definition = receipt("definition", "feature.inspect")
    match(profile, document=reader, geometry_complete=True, editing=False, unit="millimeter",
          model_to_sketch_transform=sketch["model_to_sketch_transform"], segment_count=len(profile["segments"]))
    if "segments" in params:
        count = len(params["segments"]) + len(params.get("holes", ()))
    else:
        count = len(params["vertices_mm"]) if "vertices_mm" in params else 4
    match(profile, profile_segment_count=count)
    require(sum(edge["construction"] is False for edge in profile["segments"]) == count, "profile edge count")
    match(definition, document=reader)
    match(definition["feature"], kind="boss-extrude", native_type=boss["feature"]["type"])
    displayed = definition["feature"]["type"]
    require(displayed in ("ICE", boss["feature"]["type"]), "reopened boss display type changed")
    for key, result, observed, prefix in (("sketch", sketch, profile, "s"), ("feature", boss, definition, "f")):
        field = key + "_id"
        new = business["reopened_" + field]
        require(new != business[field] and re.fullmatch(prefix + "-[a-z0-9]{6}", new), "invalid reopened ID")
        match(observed[key], name=result[key]["name"], type=displayed if key == "feature" else result[key]["type"],
              **{field: new})
    match(profile["sketch"], absorbed=True, owner=dict(name=boss["feature"]["name"], type=displayed))
    match(definition["definition"], depth_mm=depth, both_directions=False, reverse_direction=False,
          end_condition=0, merge=True, thin=False, forward_draft=False, reverse_draft=False)

    expected = preview["estimate"]

    def measurement(label, document):
        row = receipt(label, "document.measure")
        match(row, coordinate_system="part-model", method="native-body-mass-properties", scope="sum-of-solid-bodies")
        command = read(root / (label + ".intent.json"))
        require(command[-5:] == ["document", "measure", "--document", document["document_id"], "--json"]
                and command[6:10] == ["--endpoint", report["endpoint"], "--session", session], "measurement intent")
        match(row["document"], **document)
        match(row["document"], active=True, current=True)
        require(len(row["bodies"]) == 1, "missing or extra body")
        metrics = row["metrics"]
        match(row["bodies"][0], index=0, **{k: metrics[k] for k in ("volume_mm3", "surface_area_mm2", "centroid_mm")})
        return delta(metrics, expected)

    reopened = measurement("metrics", reader)
    match(business, metrics=reopened["measured"])
    written = measurement("writer-metrics", writer) if (root / "writer-metrics.json").exists() else None
    status = "match" if written else "incomplete"
    if not reopened["matches"] or (written and not written["matches"]):
        status = "mismatch"
    return dict(offline=True, status=status, session=session, plan=name, plan_sha256=plan_hash,
                writer_document_id=writer["document_id"], reopened_document_id=reader["document_id"],
                part_sha256=business["part_sha256"], absolute_tolerance=TOL, estimate=expected,
                writer=written, reopened=reopened, missing=[] if written else ["writer-metrics.json"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="extracted batch receipt directory containing report.json")
    args = parser.parse_args(argv)
    try:
        result = compare(args.directory)
        print(json.dumps(result, allow_nan=False))
    except (OSError, ValueError, TypeError, KeyError, IndexError, OverflowError, RuntimeError, AttributeError) as exc:
        print(f"Invalid evidence: {exc}", file=sys.stderr)
        return 2
    return 0 if result["status"] == "match" else 1


if __name__ == "__main__":
    sys.exit(main())
