"""Public CLI/SDK/MCP front-plane through-hole case for a dedicated daemon."""

import hashlib
import math


def _check(condition, message):
    if not condition:
        raise RuntimeError(message)


def _verify(result, x, y, *, cut=True):
    _check(result["ok"] is True and not result.get("warnings"), "circle operation failed or warned")
    for role, target in (("center_x", x), ("center_y", y), ("diameter", 6)):
        dim = result["dimensions"][role]
        _check(dim["driven_state"] == 2 and dim["configuration"] == result["configuration"]
               and dim["kind"] == role and dim["unit"] == "millimeter"
               and all(math.isclose(value, target, rel_tol=0, abs_tol=1e-6)
                       for value in (dim["value"], result["geometry_mm"][role])), "wrong " + role)
    _solid(result["metrics"], x, y, cut=cut)


def _solid(metrics, x, y, *, cut=True):
    hole = math.pi * 9 if cut else 0
    ratio = -hole / (1200 - hole)
    _check(metrics["solid_body_count"] == 1 and
           math.isclose(metrics["volume_mm3"], (1200 - hole) * 10, rel_tol=1e-7) and
           math.isclose(metrics["surface_area_mm2"], 3800 + (42 * math.pi if cut else 0), rel_tol=1e-7),
           "unexpected body count, volume or area")
    for axis, target in (("x", x * ratio), ("y", y * ratio), ("z", 5)):
        _check(math.isclose(metrics["centroid_mm"][axis], target, abs_tol=1e-5, rel_tol=0),
               "solid centroid mismatch on " + axis)


def run(client, output):
    path = (output / "positioned-hole.SLDPRT").resolve()
    _check(not path.exists(), "circle case refuses an existing part")
    active = None

    def cli(label, *args):
        result = client.cli("circle-" + label, *args)
        _check(result["ok"] is True, "unsuccessful " + label)
        return result

    def empty(label):
        catalog = cli(label, "document", "list")
        _check(catalog["count"] == 0 and not catalog["documents"], "expected empty document catalog")

    def close(label, *, discard=False):
        nonlocal active
        doc, active = active, None  # never retry a failed close
        cli(label, "document", "close", "--document", doc, *(["--discard"] if discard else []))
        empty(label + "-empty")

    def reject(label, sketch, stamp, error, value):
        refused = client.cli("circle-" + label, "dimension", "set-circle-position", sketch,
                             "--axis", "x", "--value-mm", value, "--document", active,
                             "--if-update-stamp", str(stamp), expected=1)
        _check(refused["ok"] is False and refused["error"]["type"] == error
               and not refused.get("modification_may_have_happened"), "unexpected rejection for " + label)
        return refused["error"]

    empty("start")
    try:
        created = cli("create", "document", "create", "--type", "part")
        active = created["document"]["document_id"]
        doc = ("--document", active)
        rect = cli("rectangle", "sketch", "rectangle", "--plane", "front",
                   "--width-mm", "40", "--height-mm", "30", *doc)
        cli("boss", "feature", "extrude", rect["sketch"]["sketch_id"], "--depth-mm", "10", *doc)
        circle = cli("profile", "sketch", "circle", "--plane", "front", "--radius-mm", "3",
                     "--center-x-mm", "4", "--center-y-mm", "5", *doc)
        sketch = circle["sketch"]["sketch_id"]
        diameter = cli("diameter", "sketch", "dimension-diameter", sketch, "--diameter-mm", "6", *doc)
        start = cli("dimensions", "sketch", "dimension-circle-position", sketch, "--diameter-id",
                    diameter["dimension"]["dimension_id"], *doc, "--if-update-stamp",
                    str(diameter["document"]["update_stamp"]))
        _verify(start, 4, 5, cut=False)
        cut = cli("cut", "feature", "cut-extrude", sketch, "--through-all", *doc)
        _check(cut["end_condition"] == "through-all", "unexpected cut")
        rebuilt = cli("rebuild", "document", "rebuild", *doc)
        _check(rebuilt["rebuilt"] and rebuilt["needs_rebuild_after"] == 0
               and rebuilt["diagnostics"]["healthy"], "initial cut did not rebuild")
        stamp = rebuilt["document"]["update_stamp"]
        stale = reject("stale", sketch, stamp + 1, "DocumentUpdateConflict", "8")
        edge = reject("edge", sketch, stamp, "DimensionVerificationFailed", "17")
        initial = cli("initial", "document", "measure", *doc, "--if-update-stamp", str(stamp))
        _solid(initial["metrics"], 4, 5)
        edits = []
        for axis, x, y, invoke in (("x", 8, 5, client.sdk), ("y", 8, 7, client.mcp)):
            moved = invoke("circle-move-" + axis, "dimension.set-circle-position",
                           dict(sketch_id=sketch, axis=axis, value_mm=x if axis == "x" else y),
                           document_id=active, expected_update_stamp=stamp)
            _verify(moved, x, y)
            _check(moved["native_status"] == 0 and moved["rebuilt"] and moved["needs_rebuild"] == 0
                   and moved["diagnostics"]["healthy"] and not moved["diagnostics"]["truncated"]
                   and moved["configuration"] == start["configuration"], "axis edit failed")
            stamp = moved["document"]["update_stamp"]
            edits.append(moved["geometry_mm"])
        saved = cli("save", "document", "save-as", str(path), *doc, "--if-update-stamp", str(stamp))
        _check(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
               and not saved.get("warnings") and path.samefile(saved["document"]["path"]), "native save failed")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        close("close")
        opened = cli("open", "document", "open", str(path), "--read-only")
        active = opened["document"]["document_id"]
        _check(opened["read_only"] and not opened["document"]["modified"]
               and opened["api_errors"] == 0 and path.samefile(opened["document"]["path"]),
               "unexpected reopen state")
        doc = ("--document", active)
        stamp = opened["document"]["update_stamp"]
        selection = (*doc, "--if-update-stamp", str(stamp))
        sketches = cli("list", "sketch", "list", *selection)["sketches"]
        _check(len(sketches) == 2, "expected two absorbed sketches")
        profiles = []
        for i, item in enumerate(sketches):
            inspection = cli("inspect-" + str(i), "sketch", "inspect", item["sketch_id"], *selection)
            segments = inspection["segments"]
            if item["absorbed"] and len(segments) == 1 and segments[0]["geometry"].get("complete_circle"):
                profiles.append(item["sketch_id"])
        _check(len(profiles) == 1, "ambiguous cut profile")
        fresh = profiles[0]
        observed = cli("discover", "dimension", "discover-circle-position", fresh, *selection)
        _verify(observed, 8, 7)
        _check(observed["configuration"] == start["configuration"], "configuration drift on reopen")
        for channel, invoke in (("sdk", client.sdk), ("mcp", client.mcp)):
            read = invoke("circle-read-" + channel, "dimension.discover-circle-position",
                          {"sketch_id": fresh}, document_id=active, expected_update_stamp=stamp)
            _verify(read, 8, 7)
            _check(read["dimensions"] == observed["dimensions"] and read["update_stamp"] == stamp,
                   "rediscovery changed between clients")
        readonly = reject("readonly", fresh, stamp, "DimensionVerificationFailed", "4")
        close("close-read")
        _check(hashlib.sha256(path.read_bytes()).hexdigest() == digest, "part changed after reopen")
        return dict(geometry_mm=observed["geometry_mm"], dimensions=observed["dimensions"], edits=edits,
                    metrics=observed["metrics"], sha256=digest, api_warnings=opened["api_warnings"],
                    rejections=[stale, edge, readonly])
    except Exception as first:
        if active is not None:
            try:
                close("abort", discard=True)
            except Exception as cleanup:
                raise RuntimeError(f"{first} (circle cleanup also failed: {cleanup})") from first
        raise
