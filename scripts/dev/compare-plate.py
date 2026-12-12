"""Compare a two-hole plate plan with archived create, measure and reopen receipts."""
import argparse
import hashlib
import importlib
import io
import json
import math
from pathlib import Path
import runpy
import sys
from zipfile import BadZipFile, ZipFile

DEV = Path(__file__).resolve().parent
sys.path.insert(0, str(DEV))
if __name__ == "__main__":
    sys.path.insert(0, str(DEV.parents[1] / "src"))

import audit_plate_circle_spacing as spacing
from gate_support.public_contour import require
from swcli.cli import _strict_json
from swcli.two_hole_plate import validate

preview = runpy.run_path(str(DEV / "preview-plate.py"))
checked_plan = preview["checked_plan"]
compile_plate = runpy.run_path(str(DEV / "scad-plate.py"))["compile_plate"]
ROOTS = ("public-plate-depths", "scad-plate")
TOL = 1e-6


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(data):
    return _strict_json(data.decode("utf-8-sig"))


def check(actual, expected, label):
    require(spacing.finite(actual) and math.isclose(actual, expected, rel_tol=0, abs_tol=TOL),
            f"{label}: observed {actual!r}, expected {expected!r}")


def metrics(values, estimate):
    require(type(values["solid_body_count"]) is int and values["solid_body_count"] == 1,
            "expected one solid")
    for field in ("volume_mm3", "surface_area_mm2"):
        check(values[field], estimate[field], field)
    for axis in "xyz":
        check(values["centroid_mm"][axis], estimate["centroid_mm"][axis], "centroid_mm." + axis)
    return {key: values[key] for key in ("volume_mm3", "surface_area_mm2", "centroid_mm")}


def measurement(receipt, summary, estimate):
    require(receipt["scope"] == "sum-of-solid-bodies"
            and receipt["method"] == "native-body-mass-properties"
            and receipt["coordinate_system"] == "part-model", "wrong measurement scope")
    body, = receipt["bodies"]
    require(type(body["index"]) is int and body["index"] == 0, "wrong body index")
    actual = metrics(receipt["metrics"], estimate)
    require(metrics(summary, estimate) == actual
            and metrics(dict(body, solid_body_count=1), estimate) == actual,
            "native body, aggregate and report differ")
    return actual


def clearances(profile, measured, plan):
    # The caller has already checked the four individual edges and both cylindrical walls.
    lines = [seg["geometry"] for seg in profile["segments"] if seg["geometry"]["kind"] == "line"]
    points = [line[key] for line in lines for key in ("start_mm", "end_mm")]
    require(len(points) == 8 and all(spacing.finite(p[k]) for p in points for k in "xyz"),
            "incomplete frame")
    xs, ys = ([p[k] for p in points] for k in "xy")
    estimate = plan["estimate"]
    circles = measured["circles"]
    gap = measured["spacing_mm"] - sum(c["diameter_mm"] / 2 for c in circles)
    check(measured["spacing_mm"], estimate["hole_center_distance_mm"], "center distance")
    check(gap, estimate["hole_wall_gap_mm"], "wall gap")
    edges = []
    for i, hole in enumerate(plan["parameters"]["holes"]):
        center = [hole["center_mm"][k] for k in "xy"]
        circle, = [c for c in circles if math.dist(center, c["center_mm"]) <= TOL]
        x, y = circle["center_mm"]
        check(circle["diameter_mm"], 2 * hole["radius_mm"], "hole diameter")
        radius = circle["diameter_mm"] / 2
        row = dict(left=x - min(xs) - radius, right=max(xs) - x - radius,
                   bottom=y - min(ys) - radius, top=max(ys) - y - radius)
        for side, value in row.items():
            check(value, estimate["hole_edge_clearances_mm"][i][side], f"hole {i} {side}")
        edges.append(row)
    return dict(hole_wall_gap_mm=gap, hole_edge_clearances_mm=edges)


def scad_plan(raw, business, case):
    audit = read(raw("scad-audit.json"))
    require(digest(raw("scad-audit.json")) == business["scad_audit_sha256"]
            and audit["part_sha256"] == case["sha256"], "wrong SCAD audit")
    for key, name in (("source", "plate.scad"), ("scad", "scad-output.json"), ("plan", "scad-plan.json")):
        require(digest(raw(name)) == audit["hashes"][key], "wrong " + name)
    plan = checked_plan(raw("scad-plan.json"))
    require(compile_plate(raw("plate.scad"), unit="mm") == read(raw("scad-output.json")) == plan["parameters"],
            "SCAD and archived plan differ")
    request, = [r for r in audit["requests"] if r["label"] == "plate-cli-create-plate"]
    intent = raw("plate-cli-create-plate.intent.json")
    args = read(intent)
    require(request["request_id"] == business["native_edits"]["requests"]["plate-cli-create-plate"]
            and type(request["exit_code"]) is int and request["exit_code"] == 0
            and digest(intent) == request["intent_sha256"]
            and digest(raw("plate-cli-create-plate.json")) == request["receipt_sha256"]
            and args[args.index("feature"):args.index("--document")] == plan["cli_args"],
            "SCAD plan and executed CLI arguments differ")
    return plan


def phase_report(raw, base, session, plan, summary, circles):
    profile = read(raw(base + "inspect.json"))

    def bound(label, action):
        record = read(raw(base + label + ".json"))
        status = read(raw(base + label + ".exit.json"))
        require(type(status) is int and status == 0 and record["ok"] is True
                and record["action"] == action and record["session_id"] == session
                and record["document"] == profile["document"], base + "unbound " + label)
        return record

    boss, = bound("bosses", "feature.list")["features"]
    feature = bound("definition", "feature.inspect")
    definition = feature["definition"]
    require(feature["feature"] == boss and type(definition["end_condition"]) is int
            and definition["end_condition"] == 0 and all(definition[k] is False for k in (
                "both_directions", "reverse_direction", "forward_draft", "reverse_draft", "thin")),
            "expected the observed single blind boss")
    depth = definition["depth_mm"]
    check(depth, plan["parameters"]["depth_mm"], "depth_mm")
    estimate = plan["estimate"]
    actual = measurement(bound("metrics", "document.measure"), summary, estimate)
    section = actual["volume_mm3"] / depth
    check(section, estimate["section_area_mm2"], "section area")
    return dict(depth_mm=depth, measured=actual, volume_over_depth_mm2=section,
                derived_from_sketch=clearances(profile, circles, plan))


def compare_case(raw, root, report, case, expected, supplied):
    route = case["route"]
    validate(**case["dimensions"])
    require(case["dimensions"] == expected, "unexpected fixture")
    recorded = root == "scad-plate" and route == "cli"
    plan = (scad_plan(raw, report["business"], case) if recorded
            else checked_plan(json.dumps(expected).encode()))
    params, estimate = plan["parameters"], plan["estimate"]
    require(params == expected and (supplied is None or supplied["parameters"] == params),
            "plan parameters differ from fixture")
    observed = spacing.audit_case(raw, report, case, params)
    prefix = "plate-" + route + "-"
    wire = read(raw(prefix + "create-plate.json"))
    made = wire if route == "cli" else wire["result"]
    validate(**made["dimensions"])
    require(made["topology_verified"] is True and made["rebuilt"] is True
            and wire["request_id"] == report["business"]["native_edits"]["requests"][prefix + "create-plate"]
            and made["session_id"] == report["session"], "wrong creation request")
    observed.update(plan_source="archived-scad" if recorded else "reconstructed",
                    supplied_plan_checked=supplied is not None, parameters=params, estimate=estimate,
                    created=metrics(made["metrics"], estimate), mass_kg=None, mass_status="not-observed")
    for phase, summary in (("writer", "initial"), ("reader", "reopened")):
        base = prefix + phase + "-"
        row = observed[phase]
        row.update(phase_report(raw, base, report["session"], plan, case[summary], row))
    return observed


def compare(path, sha256, root, route=None, supplied=None):
    data = path.read_bytes()
    require(digest(data) == sha256, "archive digest mismatch")
    require(root in ROOTS and (route in spacing.ROUTES or route is None and supplied is None),
            "select a route for an external plan")
    expected = importlib.import_module("verify-public-plate-depths").cases()
    with ZipFile(io.BytesIO(data)) as archive:
        names = {s.replace("\\", "/"): s for s in archive.namelist()}
        require(len(names) == len(archive.namelist()), "duplicate ZIP member")

        def raw(name):
            return archive.read(names[root + "/" + name])

        report = read(raw("report.json"))
        require(report["success"] is True and report["cleanup_errors"] == [] and report["native_after"] == []
                and all(report["forced_" + key] is False and type(report[key + "_exit"]) is int
                        and report[key + "_exit"] == 0 for key in ("daemon", "cad")), "host failed")
        cases = report["business"]["cases"]
        require([item["route"] for item in cases] == list(spacing.ROUTES)
                and len({item["sha256"] for item in cases}) == 3, "wrong case set")
        results = [compare_case(raw, root, report, item, expected[item["route"]], supplied)
                   for item in cases if route is None or route == item["route"]]
    return dict(offline=True, archive_sha256=sha256, root=root, absolute_tolerance=TOL, cases=results)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--root", choices=ROOTS, required=True)
    parser.add_argument("--route", choices=spacing.ROUTES)
    parser.add_argument("--plan", type=Path, help="optional independent parameters or plan JSON, requires --route")
    args = parser.parse_args(argv)
    try:
        plan = None
        if args.plan:
            with args.plan.open("rb") as stream:
                plan = checked_plan(stream.read(preview["MAX_BYTES"] + 1))
        result = compare(args.archive, args.sha256, args.root, args.route, plan)
        output = json.dumps(result, indent=2, allow_nan=False)
    except (ValueError, TypeError, KeyError, IndexError, RuntimeError, OSError, BadZipFile,
            OverflowError, RecursionError) as exc:
        parser.error(str(exc))
    print(output)


if __name__ == "__main__":
    main()
