"""Replay the paired rectangle and two-instance drawing checks on private copies."""
import argparse
from pathlib import Path, PureWindowsPath
from math import dist

from check_width_series import PART, digest, read, read_run, require, saved


def unique(pairs, count):
    require(len(pairs) == count and all(
        pair in ([0, 0], [1, 1]) and all(type(v) is int for v in pair)
        for pair in pairs
    ) and pairs.count([1, 1]) == 1, "ambiguous native correspondence")
    return pairs.index([1, 1])


def verify_edges(groups, rows, names):
    expected = []
    for group in groups:
        for item in group["edges"]:
            require(all(bytes.fromhex(item[key]) for key in ("drawing", "asm")), "missing reference")
            expected.append((group["name"], item["owner"]))
    require(len(names) == len(set(names)) == len(groups) == 2 and len(expected) == len(rows) == 3
            and {owner for _, owner in expected} == set(names), "unexpected instance census")
    winners = set()
    for (name, owner), row in zip(expected, rows):
        index = unique(row["visible"], 3)
        component = unique(row["component"], 2)
        unique([row["reverse"]], 1)
        require(row["groups"] == rows[0]["groups"] and len(row["groups"]) == 3
                and row["components"] == rows[0]["components"] and sorted(row["components"]) == sorted(names)
                and row["groups"][index] == row["name"] == name
                and name.split("/")[-1] == owner == row["owner"] == row["components"][component],
                "edge belongs to another instance")
        winners.add(index)
    require(len(winners) == 3, "two references resolve to one visible edge")


def independent(writer, reader):
    require(writer[1]["owned"]["pid"] != reader[1]["owned"]["pid"], "same CAD process")


def readonly(mode):
    require(mode["actual_read_only"] is True and mode["actual"] == "resolved"
            and mode["view_only"] is False, "wrong open mode")


def matching_instances(original, current, mapping):
    indices = [item["instance"] for item in mapping]
    return (len(current) == len(original) == 2 and all(type(i) is int for i in indices)
            and sorted(indices) == [0, 1] and original == [current[i] for i in indices])


def drawing(directory):
    w, source = read_run(directory / "projectfollow01.zip", "project")
    r, reopened = read_run(directory / "projectcheck02.zip", "project")
    independent(w, r)
    hashes = read(source, "hashes")
    require(set(hashes) == {"cylinder.SLDPRT", "moved.SLDASM", "moved.SLDDRW"}
            and hashes == r[-5]["hashes"] and all(digest(source[k]) == h for k, h in hashes.items()),
            "changed assembly or drawing")
    require([row["file"] for row in r[2:5]] == ["cylinder.SLDPRT", "moved.SLDASM", "moved.SLDDRW"],
            "wrong model set")
    for row in r[2:5]:
        readonly(row["opened"])
    save = read(source, "save")
    require(save["save_attempted"] is save["api_saved"] is True
            and save["save_errors"] == save["save_warnings"] == 0, "drawing save")
    before = read(source, "snapshot", "assembly.reference-snapshot")
    after = read(reopened, "compare", "assembly.reference-compare")
    require(before["ok"] is after["ok"] is True and before["reference_scope"] == after["reference_scope"]
            and before["captured_update_stamp"] == after["captured_update_stamp"]
            and matching_instances(before["instances"], after["instances"], after["correspondence"]), "assembly mismatch")
    proof = read(reopened, "proof")
    require(dist(read(source, "baseline")["bounds"], proof["bounds"]) <= 1e-8
            and proof["edges"] == [row["edge"] for row in r[5:-5]], "drawing readback")
    verify_edges(read(source, "edge-map"), proof["edges"], [item["name"] for item in after["instances"]])


def profile(actual, width, height):
    require(dist(actual["bounds_mm"], [-width/2, -height/2, width/2, height/2]) <= 1e-6
            and dist([actual["width_mm"], actual["height_mm"]], [width, height]) <= 1e-6,
            "unexpected rectangle size or position")


def dimensions(directory):
    w, source = read_run(directory / "linkeddual01.zip", "linkeddual")
    r, reopened = read_run(directory / "linkedpairread01.zip", "linkedpairread")
    independent(w, r)
    prompt = read(source, "prompt-restored")
    require(prompt["verified"] is True and not prompt["errors"]
            and prompt["value"] is prompt["original"] is read(source, "prompt-before-dimension")["original"],
            "input prompt not restored")
    initial = read(source, "discover", "dimension.discover-rectangle")
    profile(initial["geometry_verification"]["actual"], 10, 6)
    stamp = initial["document"]["update_stamp"]
    for index, (kind, width, height) in enumerate((("width", 12, 6), ("height", 12, 8), ("width", 11, 8))):
        edit = read(source, f"edit{index}", "dimension.set")
        require(edit["ok"] is True and edit["dimension"]["kind"] == kind
                and edit["dimension"]["dimension_id"] == initial["dimensions"][kind]["dimension_id"]
                and edit["document"]["document_id"] == initial["document"]["document_id"]
                and edit["before"]["observation"]["before"]["update_stamp"] == stamp
                and edit["final_state"]["update_stamp"] != stamp, "wrong dimension or stale state")
        stamp = edit["final_state"]["update_stamp"]
        profile(edit["geometry_verification"]["actual"], width, height)
    save = read(source, "saved")
    saved(save)
    opened = read(reopened, "opened")
    readonly(opened["open_mode"])
    require(digest(source[PART]) == w[-5]["model"] == r[-5]["model"]
            and PureWindowsPath(opened["path"]) == PureWindowsPath(save["document_after"]["path"])
            and opened["document"]["modified"] is False, "different part")
    final = read(reopened, "discover", "dimension.discover-rectangle")
    require(final["ok"] is initial["ok"] is True and set(final["dimensions"]) == {"width", "height"},
            "missing dimension")
    profile(final["geometry_verification"]["actual"], 11, 8)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    directory = parser.parse_args().directory
    dimensions(directory)
    drawing(directory)
    print("Verified two driving dimensions and three visible edges across two assembly instances.")
