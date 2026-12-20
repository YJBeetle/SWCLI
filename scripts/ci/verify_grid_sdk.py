"""Exercise five existing drivers on the synthetic grid01 part via public SDK only."""
import hashlib
import math
from pathlib import Path
import shutil

from swcli.sdk import Client

SOURCE = "0dafad58e8d60ff2cfbf4aa0bb95a0c05043654d9a33d15c806af6c444a40500"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def anchor(segments):
    return grid_references(segments, (34, 45), (34, 42), "center")[0]


def grid_references(segments, xs, ys, role):
    """Match references in column-major order independently of native enumeration."""
    circles = [r for r in segments if r["geometry"].get("complete_circle")]
    indexed = {}
    for row in circles:
        p = row["geometry"]["center_mm"]
        match, = [(x, y) for x in xs for y in ys if math.dist([p["x"], p["y"]], [x, y]) < 1e-6]
        indexed[match] = row["references"][role]
    require(len(circles) == len(indexed) == len(set(indexed.values())) == 4, "ambiguous anchor")
    return [indexed[x, y] for x in xs for y in ys]


def check_plate(bodies):
    require(sorted(len(b["faces"]) for b in bodies) == [6, 12], "unexpected solids")
    plate, = [b["faces"] for b in bodies if len(b["faces"]) == 12]
    holes = [(f["surface_geometry"]["cylinder"], f["area_mm2"]) for f in plate
             if f["surface_kind"] == "cylinder" and abs(f["surface_geometry"]["cylinder"]["radius_mm"]-2) < 1e-6]
    require(len(holes) == 4, "missing cylinder")
    centers = [(x, y) for x in (35, 44) for y in (35, 41)]
    for c, area in holes:
        match, = [p for p in centers if math.dist(c["axis_point_mm"][:2], p) < 1e-6]
        centers.remove(match)
        require(abs(abs(c["axis_direction"][2])-1) < 1e-8 and abs(area-40*math.pi) < 1e-4,
                "hole axis or wall area differs")


def run_stage(endpoint, source, output, record, expected=None):
    client = Client(endpoint=endpoint)
    doc = client.document
    reader = expected is not None

    def receive(reply):
        record(sdk=reply.raw)
        return reply.require_result()

    require(receive(doc.list())["count"] == 0, "exclusive host required")
    require(digest(source) == SOURCE, "wrong synthetic part")
    if not reader:
        with output.open("xb") as dest, source.open("rb") as src:
            shutil.copyfileobj(src, dest)
    require(digest(output) == (expected if reader else SOURCE), "input changed")
    opened = receive(doc.open(path=str(output), mode="resolved", read_only=reader))
    mode, desc = opened["open_mode"], opened["document"]
    require(mode["actual"] == "resolved" and mode["actual_read_only"] is reader and not mode["view_only"]
            and desc["active"] and not desc["modified"] and Path(desc["path"]) == output, "open state")
    ctx = dict(document_id=desc["document_id"], expected_update_stamp=desc["update_stamp"])
    write = {}
    if not reader:
        lease = receive(doc.lease.acquire(document_id=ctx["document_id"], ttl_seconds=240))
        write["lease_id"] = lease["lease"]["lease_id"]
        sketches = receive(client.sketch.list(**ctx))["sketches"]
        sid, = [s["sketch_id"] for s in sketches if s["name"] == "草图4"]
        sketch = receive(client.sketch.inspect(sketch_id=sid, references=True, **ctx))
        result = receive(client.sketch.set_grid(sketch_id=sid, anchor_id=anchor(sketch["segments"]),
                         from_x_mm=11, from_y_mm=8, from_diameter_mm=3.5,
                         pitch_x_mm=9, pitch_y_mm=6, diameter_mm=4, **ctx, **write))
        require(result["completed_steps"] == ["width", "center_x", "height", "center_y", "diameter"],
                "incomplete edit")
        ctx["expected_update_stamp"] = result["document"]["update_stamp"]
    check_plate(receive(client.entity.surfaces(**ctx))["bodies"])
    diag = receive(doc.diagnose(**ctx))["diagnostics"]
    require(diag["healthy"] and not diag["truncated"], "feature health")
    if not reader:
        saved = receive(doc.save(**ctx, **write))
        require(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
                and not saved["document_after"]["modified"], "save failed")
        ctx["expected_update_stamp"] = saved["document_after"]["update_stamp"]
        expected = digest(output)
        require(expected != SOURCE, "no saved change")
    require(receive(doc.close(**ctx, **write))["closed"] and receive(doc.list())["count"] == 0, "close")
    require(digest(output) == expected and digest(source) == SOURCE, "file changed")
    record(closed=expected, source=SOURCE)
