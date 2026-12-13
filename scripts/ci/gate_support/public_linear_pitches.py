"""Independent checks for generated blind-cut patterns, in mm."""
import json
import math

from .assembly_target_public_plan import digest, require

CASES = (("cli8", 8), ("cli10", 10), ("sdk8", 8), ("mcp8", 8))
OP = "feature.linear-pattern"


def near(a, b):
    return type(a) in (int, float) and math.isclose(a, b, rel_tol=0, abs_tol=1e-5)


def edges(items, y):
    def matches(item):
        if item["curve_kind"] != "line":
            return False
        data = item["parameter_data"]
        a, b = sorted((data["start_point_mm"], data["end_point_mm"]))
        return len(a) == len(b) == 3 and all(
            near(x, target) for x, target in zip((*a, *b), (-30, y, 0, 30, y, 0)))
    hits = [item["entity_id"] for item in items if matches(item)]
    require(len(hits) == 1, "ambiguous direction edge")
    return hits[0]


def verify_faces(row, centers):
    """Check every hole wall and blind floor independently of the total volume."""
    faces = row["entities"]
    n = len(centers)
    require(row["body_count"] == 1 and row["face_count"] == len(faces) == 6 + 2*n,
            "wrong body or face count")
    planes = [f for f in faces if f["surface_kind"] == "plane"]
    walls = [f for f in faces if f["surface_kind"] == "cylinder"]
    require(len(walls) == n and len(planes) == 6+n, "wrong plane/cylinder count")
    for axis, sign, offset, area in (
            (0, -1, -30, 300), (0, 1, 30, 300), (1, -1, -15, 600), (1, 1, 15, 600),
            (2, -1, 0, 1800 - n*4*math.pi), (2, 1, 10, 1800)):
        normal = [sign if axis == i else 0 for i in range(3)]
        hits = []
        for face in planes:
            p = face["surface_geometry"]["plane"]
            if (near(face["area_mm2"], area) and near(p["point_mm"][axis], offset)
                    and math.dist(normal, p["outward_normal"]) <= 1e-7):
                hits.append(face)
        require(len(hits) == 1, "plate bounds differ")
        planes.remove(hits[0])
    for floor in planes:
        p = floor["surface_geometry"]["plane"]
        require(near(p["point_mm"][2], 4) and near(floor["area_mm2"], 4*math.pi)
                and math.dist(p["outward_normal"], (0, 0, -1)) <= 1e-7, "wrong blind depth")
    xs = []
    for wall in walls:
        c = wall["surface_geometry"]["cylinder"]
        x, y, _ = c["axis_point_mm"]
        dx, dy, dz = c["axis_direction"]
        require(near(y, 0) and near(c["radius_mm"], 2) and near(wall["area_mm2"], 16*math.pi)
                and near(dx, 0) and near(dy, 0) and near(abs(dz), 1), "wrong blind cylinder")
        xs.append(x)
    require(all(near(x, expected) for x, expected in zip(sorted(xs), centers)), "wrong hole positions")
    return sorted(xs)


def verify_mass(row, centers):
    removed = 16*math.pi
    volume = 18000 - removed*len(centers)
    area = 5400 + removed*len(centers)
    centroid = (-removed*sum(centers)/volume, 0, (90000 - 2*len(centers)*removed)/volume)
    metrics = row["metrics"]
    require(metrics["solid_body_count"] == 1 and row["method"] == "native-body-mass-properties"
            and len(row["bodies"]) == 1 and row["bodies"][0]["index"] == 0, "expected one solid")
    for obj in (metrics, row["bodies"][0]):
        require(near(obj["volume_mm3"], volume) and near(obj["surface_area_mm2"], area)
                and all(near(obj["centroid_mm"][k], value) for k, value in zip("xyz", centroid)),
                "wrong volume, surface or centroid")
    return metrics


def snapshot(cli, label, target, document, seed, pattern=None, pitch=None):
    inspect = cli(label+"-tree", "document", "inspect", "--detail", "structure", *target)
    faces = cli(label+"-faces", "entity", "list", "--kind", "face", *target)
    measure = cli(label+"-measure", "document", "measure", *target)
    for obj in (inspect, faces, measure):
        require(obj["document"] == document, "document changed during observation")
    tree = inspect["structure"]["features"]
    require(not tree["truncated"] and
            [f["name"] for f in tree["items"] if f["type"] in ("Cut", "ICE")] == [seed] and
            [f["name"] for f in tree["items"] if f["type"] == "LPattern"] == ([pattern] if pattern else []),
            "wrong seed or pattern tree")
    centers = [0, pitch, 2*pitch] if pattern else [0]
    return dict(tree=tree, holes=verify_faces(faces, centers), metrics=verify_mass(measure, centers))


def trace(root, reader):
    def request(label):
        return json.loads((root / (label+".json")).read_bytes())["request_id"]

    steps = []
    for case, _ in CASES:
        if not reader:
            steps.extend((request(case+"-pattern"), OP, name) for name in (
                "Edge.Select4", "Feature.Select2", "CreateDefinition", "CreateFeature", "EditRebuild3",
                "diagnose", "GetDefinition", "AccessSelections", "ReleaseSelectionAccess", "ClearSelection2",
                "verify-restoration"))
        steps.append((request(case+("-open" if reader else "-save")),
                      "document.open" if reader else "document.save-as",
                      "SldWorks.OpenDoc7" if reader else "IModelDocExtension.SaveAs3"))
    require(len({rid for rid, _, _ in steps}) == len(CASES)*(1 if reader else 2), "request reuse")
    rows = []
    with (root / "daemon.stderr").open("rb") as stream:
        for line in stream:
            if b"swcli.native-call" not in line:
                continue
            r = json.loads(line)
            if r["stage"] == "feature-linear-pattern":
                if r["call"] == "Body.GetMassProperties":
                    continue
                if r["call"] == "verify-restoration" and r["request_id"] not in {s[0] for s in steps}:
                    continue  # wrong seed/edge preflight also verifies the original state
            elif r["call"] not in ("IModelDocExtension.SaveAs3", "SldWorks.OpenDoc7", "SldWorks.OpenDoc6"):
                continue
            rows.append(r)
    require([(r["request_id"], r["operation"], r["call"], r["phase"]) for r in rows]
            == [(*s, phase) for s in steps for phase in ("begin", "end")], "unexpected native action sequence")
    require(len({r["worker_pid"] for r in rows}) == 1 and all(
        a["sequence"] == b["sequence"] for a, b in zip(rows[::2], rows[1::2])), "worker or boundary mismatch")
    return dict(worker_pid=rows[0]["worker_pid"], steps=steps)


def writer_manifest(folder, session):
    require(folder.is_dir() and not folder.is_symlink(), "missing writer")
    report = json.loads((folder / "report.json").read_bytes())
    require(report["success"] is True and report["session"] != session
            and not report["forced_cad"] and not report["forced_daemon"]
            and report["native_after"] == report["cleanup_errors"] == [] and "first_error" not in report
            and all(type(report[k]) is int and report[k] == 0 for k in ("cad_exit", "daemon_exit")),
            "need successful closed writer")
    items = report["business"]["cases"]
    require([(i["case"], i["pitch_mm"]) for i in items] == list(CASES), "writer plan mismatch")
    for item in items:
        part = folder / (item["case"]+".SLDPRT")
        require(not part.is_symlink() and part.stat().st_size >= 512 and digest(part) == item["sha256"],
                "writer artifact changed")
    return items
