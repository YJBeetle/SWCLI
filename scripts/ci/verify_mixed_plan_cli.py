"""Exercise the public CLI with a three-point arc and unequal off-axis bores.

Use two empty supervised hosts. SDK handles document lifecycle and measurements.
Run the same CLI batch once with a stale stamp and once under a valid lease.
"""
import argparse
import json
import math
from pathlib import Path
import subprocess

from swcli.sdk import Client, check_batch, parse_batch_plan
from verify_hub_sdk import require, run_part_stage
from verify_hub_pitch_sdk import read
from verify_scan_transports import prefix

DEPTH = 5.5
BORES = ((7, 5, 2), (22, 14, 3))


def plan():
    contour = dict(plane="front", profile="mixed", start_mm=dict(x=0, y=0), segments=[
        dict(kind="line", end_mm=dict(x=30, y=0)),
        dict(kind="arc3", through_mm=dict(x=40, y=10), end_mm=dict(x=30, y=20)),
        dict(kind="line", end_mm=dict(x=0, y=20)),
        dict(kind="line", end_mm=dict(x=0, y=0)),
    ], holes=[dict(center_mm=dict(x=x, y=y), radius_mm=r) for x, y, r in BORES])
    return [dict(operation="sketch.contour", parameters=contour),
            dict(operation="feature.extrude", parameters=dict(
                sketch_id={"$ref": dict(step=1, field="sketch.sketch_id")}, depth_mm=DEPTH))]


def nominal():
    # Independent rectangle + semicircle - complete bore disks, in mm.
    pi = math.pi
    area = 600 + 37*pi
    x = (600*15 + 50*pi*(30 + 40/(3*pi)) - pi*(4*7 + 9*22))/area
    y = (600*10 + 50*pi*10 - pi*(4*5 + 9*14))/area
    return dict(section_area_mm2=area, volume_mm3=area*DEPTH, surface_area_mm2=2*area + DEPTH*(80 + 20*pi),
                centroid_mm=dict(x=x, y=y, z=DEPTH/2))


def verify_geometry(metrics, faces):
    expected = nominal()
    require(metrics["solid_body_count"] == 1
            and all(math.isclose(metrics[key], expected[key], rel_tol=1e-7)
                    for key in ("volume_mm3", "surface_area_mm2"))
            and math.dist([metrics["centroid_mm"][a] for a in "xyz"],
                          [expected["centroid_mm"][a] for a in "xyz"]) < 1e-5, "unexpected mass properties")
    cylinders = {(30, 10, 10): math.pi*10*DEPTH}
    cylinders.update({(x, y, r): math.tau*r*DEPTH for x, y, r in BORES})
    planes = {(2, 0, -1): expected["section_area_mm2"], (2, DEPTH, 1): expected["section_area_mm2"],
              (0, 0, -1): 20*DEPTH, (1, 0, -1): 30*DEPTH, (1, 20, 1): 30*DEPTH}
    for face in faces:
        shape = face["surface_geometry"]
        kind = face["surface_kind"]
        if kind == "plane":
            normal, point = shape[kind]["outward_normal"], shape[kind]["point_mm"]
            matches = [k for k in planes if abs(normal[k[0]] - k[2]) < 1e-9 and abs(point[k[0]] - k[1]) < 1e-6]
            require(len(matches) == 1, "unexpected or duplicated plane")
            area = planes.pop(matches[0])
        else:
            require(kind == "cylinder", "unexpected surface")
            c = shape[kind]
            require(abs(abs(c["axis_direction"][2]) - 1) < 1e-9, "tilted axis")
            matches = [k for k in cylinders if math.dist([*c["axis_point_mm"][:2], c["radius_mm"]], k) < 1e-6]
            require(len(matches) == 1, "wrong axis, radius or duplicate face")
            area = cylinders.pop(matches[0])
        require(abs(face["area_mm2"] - area) < 1e-4, "surface area changed")
    require(not planes and not cylinders, "missing faces")


def invoke(client, record, ctx=None):
    args = prefix() + ["--endpoint", client.endpoint, "--session", client.session_id]
    if ctx is None:
        args += ["batch-check", "-", "--json"]
    else:
        args += ["batch", "-", "--document", ctx["document_id"], "--lease", ctx["lease_id"],
                 "--if-update-stamp", str(ctx["expected_update_stamp"]), "--json"]
    result = subprocess.run(args, input=json.dumps(plan()).encode(), capture_output=True, timeout=660)
    if record:
        record(cli=dict(check=ctx is None, exit=result.returncode, stdout=result.stdout.decode("utf8", "replace"),
                        stderr=result.stderr.decode("utf8", "replace")))
    return result.returncode, json.loads(result.stdout)


def build(client, ctx, receive, record):
    before = read(ctx, receive, client.document.inspect)["document"]
    current = ctx["expected_update_stamp"]
    code, refusal = invoke(client, record, dict(ctx, expected_update_stamp=max(0, current-1) if current else 1))
    require(code == 1 and refusal["ok"] is False and refusal["error"]["type"] == "DocumentUpdateConflict"
            and [r["status"] for r in refusal["receipts"]] == ["failed", "not_executed"]
            and "response" not in refusal["receipts"][1], "stale plan was not rejected before extrusion")
    require(read(ctx, receive, client.document.inspect)["document"] == before, "document changed after refusal")
    code, batch = invoke(client, record, ctx)
    rows = batch["receipts"]
    require(code == 0 and batch["ok"] is True and [r["status"] for r in rows] == ["succeeded"]*2
            and len({r["request_id"] for r in rows}) == 2, "mixed CLI plan stopped")
    for r, step in zip(rows, plan()):
        raw = r["response"]
        item = raw["result"]
        require(raw["success"] and raw["request_id"] == r["request_id"] and not raw.get("replayed")
                and r["operation"] == step["operation"] == item["action"]
                and item["session_id"] == client.session_id and item["document"]["document_id"] == ctx["document_id"]
                and item["document"]["active"] and item["document"]["modified"], "unexpected batch response")
    sketch, boss = [r["response"]["result"] for r in rows]
    require(sketch["sketch"]["sketch_id"] == boss["sketch_id"] and boss["rebuilt"]
            and boss["geometry_verification"]["solid_body_count"] == 1
            and boss["document"]["update_stamp"] != sketch["document"]["update_stamp"], "boss binding")
    ctx["expected_update_stamp"] = boss["document"]["update_stamp"]


def verify(client, ctx, receive):
    metrics = read(ctx, receive, client.document.measure)["metrics"]
    faces = read(ctx, receive, client.entity.list, kind="face")["entities"]
    verify_geometry(metrics, faces)
    points = [[x, y, z] for x, y, _ in BORES for z in (.25, DEPTH/2, DEPTH-.25)]
    samples = read(ctx, receive, client.entity.closest_points, points_mm=points)["samples"]
    require([s["input_mm"] for s in samples] == points and all(
        abs(s["distance_mm"] - BORES[i//3][2]) < 1e-6 for i, s in enumerate(samples)), "wrong bore wall")


def run_stage(client, path, expected_digest=None, record=None):
    if expected_digest is None:
        code, checked = invoke(client, record)
        require(code == 0 and checked == check_batch(parse_batch_plan(plan())), "CLI and SDK preflight differ")
        if record:
            record(plan=plan(), nominal=nominal())
    return run_part_stage(client, path, expected_digest, record,
                          lambda c, ctx, receive: build(c, ctx, receive, record), verify)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--record", type=Path, required=True)
    parser.add_argument("path", type=Path)
    stage = parser.add_mutually_exclusive_group(required=True)
    stage.add_argument("--create", action="store_true")
    stage.add_argument("--read-sha256")
    args = parser.parse_args()
    require(args.path.resolve() != args.record.resolve(), "log and part need different paths")
    with args.record.open("x", encoding="utf-8") as log:
        def record(**data):
            print(json.dumps(data, ensure_ascii=False), file=log, flush=True)
        print(run_stage(Client(endpoint=args.endpoint), args.path, args.read_sha256, record))
