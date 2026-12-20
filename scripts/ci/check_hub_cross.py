"""Replay the concentric counterbores and opposed radial cuts on a synthetic hub."""
import math
from pathlib import Path
import sys

from check_parametric_diagnostics import records, require
from swcli.result_schemas import validate_operation_result


def check_faces(faces, sides):
    planes = []
    radii = []
    for face in faces:
        shape = face["surface_geometry"]
        if face["surface_kind"] == "plane":
            plane = shape["plane"]
            require(abs(abs(plane["outward_normal"][2]) - 1) < 1e-8, "tilted shoulder")
            planes.append(plane["point_mm"][2])
            continue
        c = shape["cylinder"]
        x, y, z = c["axis_point_mm"]
        radius = c["radius_mm"]
        radii.append(radius)
        if radius < 1:
            offset, axis = math.dist([x, z], [2, 5.5]), 1
        else:
            offset, axis = math.dist([x, y], [2, 1]), 2
        require(offset < 1e-6 and abs(abs(c["axis_direction"][axis]) - 1) < 1e-8, "hole axis")
    require(math.dist(sorted(planes), [0, 3, 8, 10]) < 1e-6, "shoulder depths")
    require(math.dist(sorted(radii), [.75] * sides + [1.5, 3, 3, 8]) < 1e-6, "hole radii")


def check_samples(samples):
    points = [[x, y, 5.5] for x in (2, 2.75) for y in (-5, -2, 4, 7)]
    require([s["input_mm"] for s in samples] == points, "missing radial sample")
    for sample, p in zip(samples, points):
        expected = .75 if p[0] == 2 else 0
        require(abs(sample["distance_mm"] - expected) < 1e-6 and
                abs(math.dist(sample["point_mm"], p) - expected) < 1e-6, "radial clearance")


def check_rims(edges, top):
    rings = []
    for row in edges:
        if row["curve_kind"] != "circle":
            continue
        c = row["curve_geometry"]["circle"]
        p = row["parameter_data"]
        x, y, z = c["center_mm"]
        require(math.dist([x, y], [2, 1]) < 1e-6 and abs(abs(c["axis_direction"][2]) - 1) < 1e-8
                and abs(p["u_max_native"] - p["u_min_native"] - math.tau) < 1e-8, "incomplete rim")
        rings.append((c["radius_mm"], z))
    expected = [(8, 0), (1.5, 8), (3, 8), (3, 10), (1.5, 3), (3, 3), (3, 0)] + top
    for target in expected:
        match, = [pair for pair in rings if math.dist(pair, target) < 1e-6]
        rings.remove(match)
    require(not rings, "unexpected circular edge")


def private_chamfer(folder):
    _, events = records(folder, "hubbevel0501",
        "07dbf57159d909509db917ad28673b21a743508d8138f132bbb03cb555c415b2", 0)
    require(events[-1] == {"complete": True} and
            [e.get("native") for e in events].count("InsertFeatureChamfer") == 1 and
            not any(e.get("op", "").startswith("document.save") for e in events), "probe scope")
    before, after = [e["edges"] for e in events if "edges" in e]
    require(before["ok"] and after["ok"], "edge enumeration")
    check_rims(before["edges"], [(8, 10)])
    check_rims(after["edges"], [(8, 8), (6, 10)])
    settings, = [e["settings"] for e in events if "settings" in e]
    require(settings == dict(distance_mm=2, second_distance_mm=2, tangent_propagation=False),
            "equal chamfer settings")
    delta, = [e["delta"] for e in events if "delta" in e]
    require(round(delta, 4) == round(4 * math.pi * (8 - 2 / 3), 4), "recorded chamfer volume")


def verify(folder):
    writer, events = records(folder, "hubcross0501",
        "0495797e30b49a336d655e7036e92367183b36338f58c3770bc753c4639abd2d", 0)
    reader, reopened = records(folder, "hubcrossread0501",
        "83a89e78806368dc8d5d7d9ac3f3234c809e51354de63eb5a21bd6e70d58d10e", 0)
    require(writer != reader and events[-1] == reopened[-1] == {"complete": True}, "lifecycle")
    for group in (events, reopened):
        for e in group:
            if "op" in e:
                validate_operation_result(e["op"], e["raw"])
                require(e["raw"]["ok"], e["op"])
    rejected = [e["refusal"] for e in events if "refusal" in e]
    require(len(rejected) == 2 and all(not r["ok"] and not any(r["mutation"].values())
                                      for r in rejected), "unsafe circle rejection")
    cuts = [e["raw"] for e in events if e.get("op") == "feature.cut-extrude"]
    sketches = [e["raw"] for e in events if e.get("op", "").startswith("sketch.")]
    require(len(cuts) == 5 and len(sketches) == 6, "feature sequence")
    for sketch, cut in zip(sketches[1:], cuts):
        token = sketch.get("sketch", sketch)["sketch_id"]
        require(cut["sketch_id"] == token and cut["rebuilt"] and cut["diagnostics"]["healthy"],
                "cut references or health")
    for i, reverse in enumerate((False, True)):
        sketch, cut = sketches[4+i], cuts[3+i]
        require(sketch["plane"] == "top" and sketch["dimensions"] == dict(
            unit="millimeter", radius=.75, center_x=2, center_y=-5.5), "cross profile")
        require(cut["reverse"] is reverse and cut["end_condition"] == "through-all", "cut direction")
    lists = [e["raw"]["entities"] for e in events if e.get("op") == "entity.list"]
    for sides, faces in enumerate(lists[-3:]):
        check_faces(faces, sides)
    save, = [e["raw"] for e in events if e.get("op") == "document.save-as"]
    require(save["api_saved"] and save["save_errors"] == save["save_warnings"] == 0
            and not save["document"]["modified"], "save")
    opened, faces, measure, closest = [e["raw"] for e in reopened if "op" in e]
    mode = opened["open_mode"]
    require(opened["path"] == save["output"] and mode["actual_read_only"] and not mode["view_only"]
            and mode["actual"] == "resolved" and {"unchanged": True} in reopened, "reopen")
    require(all(not r["document"]["modified"] and r["document"]["update_stamp"] ==
                opened["document"]["update_stamp"] for r in (opened, faces, measure, closest)), "reader state")
    check_faces(faces["entities"], 2)
    check_samples(closest["samples"])
    a, b = [e["volume"] for e in events if "volume" in e]
    require([e["mass"] for e in events if "mass" in e][-1] > a > b and
            measure["metrics"]["solid_body_count"] == 1 and
            abs(measure["metrics"]["volume_mm3"] - b) < 1e-5, "volume continuity")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
    private_chamfer(Path(sys.argv[1]))
