"""Verify original edge bindings after motion and anchored edits of saved rectangles."""
import argparse
from math import dist
from pathlib import Path, PureWindowsPath

from check_linked_reopen import independent, readonly, verify_edges
from check_width_series import PART, digest, read, read_run, require, saved


def anchored_bounds(width, height, horizontal, vertical):
    x = {"right": 5 - width, "left": -5, "center": -width / 2}[horizontal]
    y = {"bottom": -3, "top": 3 - height, "center": -height / 2}[vertical]
    return [x, y, x + width, y + height]


def check_corner(directory, case, horizontal, vertical):
    w, files = read_run(directory / f"linkeddual{case}01.zip", "linkeddual")
    prompt = read(files, "prompt-restored")
    require(prompt["verified"] is True and not prompt["errors"]
            and prompt["value"] is prompt["original"] is read(files, "prompt-before-dimension")["original"],
            "prompt was not restored")
    initial = read(files, "discover", "dimension.discover-rectangle")
    stamp = initial["document"]["update_stamp"]
    before = anchored_bounds(10, 6, horizontal, vertical)
    for i, (kind, width, height) in enumerate((("width", 12, 6), ("height", 12, 8), ("width", 11, 8))):
        edit = read(files, f"edit{i}", "dimension.set")
        require(edit["ok"] is True and edit["dimension"]["kind"] == kind
                and edit["dimension"]["dimension_id"] == initial["dimensions"][kind]["dimension_id"]
                and edit["document"]["document_id"] == initial["document"]["document_id"]
                and edit[kind + "_anchor"] == (horizontal if kind == "width" else vertical)
                and edit["before"]["observation"]["before"]["update_stamp"] == stamp
                and edit["final_state"]["update_stamp"] != stamp, "edit or stamp mismatch")
        stamp = edit["final_state"]["update_stamp"]
        current = anchored_bounds(width, height, horizontal, vertical)
        require(dist(edit["before"]["geometry_verification"]["bounds_mm"], before) <= 1e-6
                and dist(edit["geometry_verification"]["actual"]["bounds_mm"], current) <= 1e-6,
                "wrong fixed point")
        before = current
    save = read(files, "saved")
    saved(save)
    require(digest(files[PART]) == w[-5]["model"], "saved part digest")
    if case == "corner":
        r, reopened = read_run(directory / "linkedpairreadcorner01.zip", "linkedpairread")
        independent(w, r)
        opened = read(reopened, "opened")
        readonly(opened["open_mode"])
        final = read(reopened, "discover", "dimension.discover-rectangle")
        require(PureWindowsPath(opened["path"]) == PureWindowsPath(save["document_after"]["path"])
                and r[-5]["model"] == w[-5]["model"] and final["ok"] is True
                and dist(final["geometry_verification"]["actual"]["bounds_mm"], before) <= 1e-6,
                "wrong reopened model")


def movement(before, after, mapping):
    order = [item["instance"] for item in mapping]
    require(all(type(i) is int for i in order) and sorted(order) == [0, 1]
            and len(before) == len(after) == 2, "instance bijection")
    shifts = []
    for old, index in zip(before, order):
        new = after[index]
        expected = old["transform"].copy()
        expected[10] = new["transform"][10]
        require(new["name"] == old["name"] and dist(expected, new["transform"]) < 1e-8,
                "unexpected instance or pose")
        shifts.append(expected[10] - old["transform"][10])
    require(dist(sorted(shifts), [0, .010]) < 1e-8, "expected a single 10 mm Y translation")


def check_motion(directory):
    w, files = read_run(directory / "projectmotion01.zip", "project")
    r, reopened = read_run(directory / "projectmotionread01.zip", "project")
    independent(w, r)
    hashes = read(files, "hashes")
    require(hashes == r[-5]["hashes"] and set(hashes) == {"cylinder.SLDPRT", "moved.SLDASM", "moved.SLDDRW"}
            and all(digest(files[name]) == h for name, h in hashes.items()), "file identity")
    for label in ("saved", "drwsaved"):
        saved(read(files, label))
    require({row["file"] for row in r[2:5]} == set(hashes), "reader inventory")
    for row in r[2:5]:
        readonly(row["opened"])
    original = read(files, "snapshot", "assembly.reference-snapshot")
    current = read(reopened, "compare", "assembly.reference-compare")
    require(original["ok"] is current["ok"] is True
            and original["reference_scope"] == current["reference_scope"]
            and original["captured_update_stamp"] == current["captured_update_stamp"], "wrong snapshot")
    movement(original["instances"], current["instances"], current["correspondence"])
    a, b = (read(files, key) for key in ("baseline", "updated"))
    for frame, result in ((a, original), (b, current)):
        require(sorted(frame["matrices"]) == sorted(item["transform"] for item in result["instances"]),
                "wrong assembly frame")
    require(abs((b["bounds"][3] - b["bounds"][1]) - (a["bounds"][3] - a["bounds"][1]) - .010) < 1e-8,
            "stale drawing")
    groups = read(files, "edge-map")
    for rows, archive in ((w, files), (r, reopened)):
        proof = read(archive, "proof")
        require(dist(proof["bounds"], b["bounds"]) < 1e-8
                and proof["edges"] == [row["edge"] for row in rows if "edge" in row], "wrong frame")
        verify_edges(groups, proof["edges"], [item["name"] for item in current["instances"]])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    folder = parser.parse_args().directory
    check_motion(folder)
    for args in (("corner", "right", "bottom"), ("top", "left", "top"), ("center", "center", "center")):
        check_corner(folder, *args)
    print("Verified drawing references after motion and three rectangle anchors.")
