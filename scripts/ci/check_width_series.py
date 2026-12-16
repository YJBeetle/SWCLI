"""Replay the six linked regression archives without starting SOLIDWORKS."""
import argparse
import json
import math
from pathlib import Path
from zipfile import ZipFile

from check_linked_drawing import PART, DRAWING, check_step, digest, edge, saved
from check_project_archives import load, require
from swcli.result_schemas import validate_operation_result


def read_run(path, mode, *, expected_errors=None):
    with ZipFile(path) as archive:
        expected = expected_errors
        if mode == "linkedchurn":
            expected = {
                i: dict(counts=counts, error=dict(type="PersistentReferenceTopologyChanged",
                        message="complete face/edge topology counts changed"))
                for i, counts in enumerate(([7, 14], [6, 12]), 4)
            }
        root, rows = load(archive, expected_errors=expected)
        require(rows[0]["mode"] == mode and archive.testzip() is None, "unexpected run")
        files = {name[len(root + "copy/"):]: archive.read(name) for name in archive.namelist()
                 if name.startswith(root + "copy/")}
    return rows, files


def read(files, name, operation=None):
    value = json.loads(files[name + ".json"])
    if operation:
        require(value["action"] == operation, name)
        validate_operation_result(operation, value)
    return value


def edit(files, label, anchor, old, new):
    discovery = read(files, "discover", "dimension.discover-rectangle")
    result = read(files, label, "dimension.set")
    require(discovery["ok"] is True and discovery["width_only"] is True
            and result["ok"] is True and result["width_anchor"] == anchor
            and result["before_value_mm"] == old and result["value_mm"] == new
            and discovery["dimensions"]["width"]["dimension_id"] == result["dimension"]["dimension_id"]
            and discovery["document"]["document_id"] == result["document"]["document_id"], label)
    return result


def check_series(directory):
    rows, files = read_run(directory / "linkedseries02.zip", "linkedseries")
    other, reader = read_run(directory / "linkedreadseries02.zip", "linkedread")
    require(len(rows) == 19 and len(other) == 12 and rows[1]["owned"]["pid"] != other[1]["owned"]["pid"],
            "expected separate writer and reader")
    capture = read(files, "capture", "entity.reference-create")
    sketch, = read(files, "sketches", "sketch.list")["sketches"]
    require(sketch["absorbed"] is True and sketch["sketch_id"] == read(files, "discover")["sketch_id"],
            "wrong profile")
    token = capture["reference"]
    output = read(files, "output")
    require(output["hashes"] == other[7]["hashes"], "reader changed files")
    require(output["reference"] == token and capture["entity_id"] == rows[3]["entity"], "capture")
    check_step(lambda key: read(files, key), rows[2:5], token, capture)
    handles = {rows[3]["entity"]}
    stamp = capture["captured_update_stamp"]
    previous = 10
    for i, width in enumerate((12, 11, 12)):
        result = edit(files, f"edit{i}", "left", previous, width)
        intent, bounds, stage = rows[5 + i * 3:8 + i * 3]
        require(intent == {"intent": width} and stage["stage"] == f"after{i}"
                and stage["reference"] == digest(token.encode()) and stage["entity"] not in handles
                and result["before"]["observation"]["before"]["update_stamp"] == stamp
                and result["final_state"]["update_stamp"] == stage["stamp"] != stamp
                and math.dist(bounds["bounds"], [-5, width - 5, -3, 3]) <= 1e-6, "edit sequence")
        edge(read(files, stage["stage"]), stage, capture["reference_scope"], capture["captured_update_stamp"], width)
        handles.add(stage["entity"])
        previous, stamp = width, stage["stamp"]
    check_step(lambda key: read(files, key), rows[12:15], token, capture)
    require(other[3]["stage"] == "reopen", "reader stage")
    check_step(lambda key: read(reader, key), other[2:5], token, capture)
    for filename, label in ((PART, "savepart"), (DRAWING, "savedrawing")):
        save = read(files, label)
        saved(save)
        opened = read(reader, filename)
        require(digest(files[filename]) == output["hashes"][filename]
                and save["document_after"]["path"] == opened["path"]
                and opened["open_mode"]["actual_read_only"] is True
                and opened["open_mode"]["actual"] == "resolved", "saved file")
    for ext, event, magic in (("pdf", other[5], b"%PDF-"), ("dwg", other[6], b"AC10")):
        export = read(reader, ext)
        saved(export)
        data = reader["final." + ext]
        require(event["export"] == ext and data.startswith(magic) and digest(data) == event["sha"]
                and len(data) == event["size"] == export["artifact"]["size_bytes"], ext)


def check_change(files):
    for label, counts in (("added", (7, 14)), ("removed", (6, 12))):
        result = read(files, label, "entity.reference-resolve")
        require(result["ok"] is False and "entity" not in result and result["observation"]["unchanged"] is True
                and result["error"]["type"] == "PersistentReferenceTopologyChanged"
                and (result["face_count"], result["edge_count"]) == counts, label)


def check_assembly(files):
    snapshot = read(files, "snapshot", "assembly.reference-snapshot")
    result = read(files, "compare", "assembly.reference-compare")
    require(result["ok"] is snapshot["ok"] is True and result["reference_scope"] == snapshot["reference_scope"]
            and result["captured_update_stamp"] == snapshot["captured_update_stamp"]
            and len(result["correspondence"]) == 2, "assembly references")
    before, after = (read(files, key) for key in ("baseline", "updated"))
    for frame in (before, after):
        require(sorted(frame["links"]) == [[False, True], [True, False]], "instance list")
    def height(frame):
        return frame["bounds"][3] - frame["bounds"][1]
    require(abs(height(after) - height(before) - .020) < 1e-8, "drawing height")
    for observation, frame in ((snapshot, before), (result, after)):
        require(observation["observation"]["actual_read_only"] is True
                and observation["observation"]["unchanged"] is True
                and len(frame["matrices"]) == 2
                and sorted(instance["transform"] for instance in observation["instances"])
                == sorted(frame["matrices"]), "reopened assembly pose")
    changes = []
    for old, new in zip(before["matrices"], after["matrices"]):
        expected = old.copy()
        expected[10] = new[10]
        require(math.dist(expected, new) <= 1e-8, "unexpected pose change")
        changes.append(new[10] - old[10])
    require(math.dist(sorted(changes), [0, .010]) <= 1e-8, "instance movement")


def check(directory):
    check_series(directory)
    for name, anchor in (("linkedcenter01", "center"), ("linkedright02", "right")):
        _, files = read_run(directory / (name + ".zip"), "linked" + anchor)
        edit(files, "edit", anchor, 10, 12)
    rows, files = read_run(directory / "linkedchurn02.zip", "linkedchurn")
    check_change(files)
    capture = read(files, "capture", "entity.reference-create")
    require(rows[6]["stage"] == "restored" and rows[6]["reference"] == digest(capture["reference"].encode()),
            "restored reference")
    edge(read(files, "restored"), rows[6], capture["reference_scope"], capture["captured_update_stamp"], 10)
    _, files = read_run(directory / "projectasm06.zip", "project")
    check_assembly(files)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    check(parser.parse_args().directory)
    print("Verified width anchors, linked series, topology changes and assembly drawing.")
