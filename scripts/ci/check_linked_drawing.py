"""Replay the fixed 10 to 12 mm anchored-width writer and independent reader."""
import argparse
import hashlib
import json
import math
from pathlib import PureWindowsPath
from zipfile import ZipFile

from check_project_archives import load, require

PART = "v21-seed.SLDPRT"
DRAWING = "v21-front.SLDDRW"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def edge(result, stage, scope, stamp, width):
    require(result["ok"] is True and result["action"] == "entity.reference-resolve"
            and result["reference_scope"] == scope and result["captured_update_stamp"] == stamp
            and result["face_count"] == 6 and result["edge_count"] == 12
            and result["kind"] == "edge" and result["topology_verified"] is True
            and type(result["native_status"]) is int and result["native_status"] == 0
            and result["observation"]["unchanged"] is True, "incomplete topology proof")
    entity = result["entity"]
    require(entity["entity_id"] == stage["entity"] and entity["curve_kind"] == "line"
            and result["document"]["update_stamp"] == stage["stamp"]
            and PureWindowsPath(result["document"]["path"]) == PureWindowsPath(scope["document_path"]),
            "wrong entity or document")
    data = entity["parameter_data"]
    a, b = data["start_point_mm"], data["end_point_mm"]
    require(any(math.dist(x, [-5, -3, 3]) <= 1e-6 and math.dist(y, [width - 5, -3, 3]) <= 1e-6
                for x, y in ((a, b), (b, a))), "wrong anchored edge")


def check_step(read, rows, token, original):
    bounds, stage, dimension = rows
    label = stage["stage"]
    width = 10 if label == "before" else 12
    require(stage["reference"] == digest(token.encode()), "different persistent reference")
    edge(read(label), stage, original["reference_scope"], original["captured_update_stamp"], width)
    require(math.dist(bounds["bounds"], [-5, width - 5, -3, 3]) <= 1e-6, "profile changed")
    prefix = "drawing-before" if width == 10 else "drawing-final"
    require(dimension["dimension"] == width and dimension["override"] is False
            and dimension["modified"] is (label in ("after", "after2"))
            and read(prefix + "-override")["value"] is False
            and abs(read(prefix + "-value")["value_m"] - width / 1000) < 1e-9,
            "stale or overridden drawing")
    link = read(prefix + "-attachment-0")
    require(link["view"] == link["model"] == [1, 1]
            and all(type(v) is int for v in link["view"] + link["model"]), "attachment mismatch")


def saved(result):
    require(result["ok"] is True and result["api_saved"] is True
            and result["save_errors"] == result["save_warnings"] == 0, "save failed")


def check(writer, reader):
    with ZipFile(writer) as w, ZipFile(reader) as r:
        wr, a = load(w)
        rr, b = load(r)
        require(len(a) == 14 and len(b) == 12 and a[0]["mode"] == "linked"
                and b[0]["mode"] == "linkedread" and a[1]["owned"]["pid"] != b[1]["owned"]["pid"],
                "independent processes required")

        def first(name):
            return json.loads(w.read(wr + "copy/" + name + ".json"))

        def second(name):
            return json.loads(r.read(rr + "copy/" + name + ".json"))

        capture = first("capture")
        output = first("output")
        token = capture["reference"]
        require(capture["ok"] is True and capture["action"] == "entity.reference-create"
                and capture["observation"]["unchanged"] is True and capture["kind"] == "edge"
                and token == output["reference"] and token.startswith("swref1.")
                and capture["entity_id"] == a[3]["entity"] != a[8]["entity"]
                and capture["captured_update_stamp"] == a[3]["stamp"] != a[8]["stamp"],
                "capture or handle invalidation")
        require(a[5] == {"intent": "width"} and type(a[6]["setter"]) is int
                and a[6]["setter"] == 0, "missing successful edit")
        for read, rows, name in ((first, a[2:5], "before"), (first, a[7:10], "after"),
                                 (second, b[2:5], "reopen")):
            require(rows[1]["stage"] == name, "stage sequence")
            check_step(read, rows, token, capture)
        require(output["hashes"] == b[7]["hashes"], "files changed during readback")
        paths = {}
        for name, receipt in ((PART, "savepart"), (DRAWING, "savedrawing")):
            save = first(receipt)
            saved(save)
            path = PureWindowsPath(save["document_after"]["path"])
            paths[name] = path
            require(path.name == name and save["document_after"]["modified"] is False
                    and save["document"]["modified"] is True
                    and digest(w.read(wr + "copy/" + name)) == output["hashes"][name], "save identity")
            for read, ro in ((first, False), (second, True)):
                opened = read(name)
                mode = opened["open_mode"]
                require(opened["ok"] is True and PureWindowsPath(opened["path"]) == path
                        and mode["actual_read_only"] is ro and mode["actual"] == "resolved"
                        and mode["view_only"] is False and opened["document"]["modified"] is False,
                        "wrong open mode")
        require(paths[PART] == PureWindowsPath(capture["reference_scope"]["document_path"]), "reference path")
        for event, ext, magic in ((b[5], "pdf", b"%PDF-"), (b[6], "dwg", b"AC10")):
            result = second(ext)
            saved(result)
            data = r.read(rr + "copy/final." + ext)
            require(result["action"] == "document.export" and result["document"]["modified"] is False
                    and PureWindowsPath(result["document"]["path"]) == paths[DRAWING]
                    and result["artifact"]["format"] == ext.upper() and event["export"] == ext
                    and data.startswith(magic) and len(data) == event["size"] == result["artifact"]["size_bytes"]
                    and digest(data) == event["sha"], "export mismatch")
    return dict(width_mm=[10, 12, 12], topology_verified=True, exports=["PDF", "DWG"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("writer")
    parser.add_argument("reader")
    print(json.dumps(check(**vars(parser.parse_args()))))
