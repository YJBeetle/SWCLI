"""Replay the three aligned loft comparisons from the native read-only run."""
import math
from pathlib import Path
import sys

from check_parametric_diagnostics import records, require
from swcli.result_schemas import validate_operation_result


def check_direction(section, source, target, radius, distance, status):
    rows = section["samples"]
    require(section["status"] == status and len(rows) == 20
            and {r["source_face_id"] for r in rows} == set(source)
            and {r["target_face_id"] for r in rows} == set(target), "wrong region coverage")
    unmatched = status == "unknown"
    distances = []
    for i, row in enumerate(rows):
        angle = i * math.pi / 10
        point = [radius * math.cos(angle), 15., radius * math.sin(angle)]
        gap = math.dist(row["source_mm"], row["target_mm"])
        require(math.dist(row["input_mm"], point) < 1e-8
                and math.dist(row["source_mm"], point) < 1e-8
                and row["source_ties"] == row["target_ties"] == 1
                and abs(gap - distance) < 1e-8
                and row["status"] == ("outside-limit" if unmatched else status), "wrong section match")
        distances.append(gap)
    require(section["uncovered_face_ids"] == (source if unmatched else []), "wrong uncovered faces")
    if unmatched:
        require(not {"max_mm", "peak_index", "rms_mm"}.intersection(section), "unexpected statistics")
    else:
        rms = math.sqrt(sum(d*d for d in distances) / len(rows))
        require(abs(section["max_mm"] - max(distances)) < 1e-10
                and abs(section["rms_mm"] - rms) < 1e-10
                and abs(distances[section["peak_index"]] - max(distances)) < 1e-10, "wrong metrics")


def verify(folder):
    _, events = records(folder, "compare01",
        "e3845213a5713a969c72a8e099e3caa33c8416470901e354afbb2ec3ed8d3c6e", 0)
    require({"business": True} in events and events[-1] == {"complete": True}, "incomplete run")
    answers = [e["response"] for e in events if "response" in e]
    require([r["action"] for r in answers] == ["entity.list"]*3 + ["entity.compare-samples"]*3,
            "unexpected operations")
    for result in answers:
        validate_operation_result(result["action"], result)
        require(result["ok"] and not result["document"]["modified"], "unexpected write")
    original = "2cf089d092cbcfb68aa6362f49ade83df4dc5ebe11a158d8496656d0a72766b6"
    changed = "cdace363c63a9367297f1c5c2c7ba2a0b86f343a167eac7948a3ac391b82ad95"
    opened = [e["opened"] for e in events if "opened" in e]
    require(len(opened) == 3, "wrong open count")
    faces, docs = [], []
    for i, (name, stamp, digest) in enumerate((
            ("original", 225, original), ("changed", 249, changed), ("control", 225, original))):
        title = name + ".SLDPRT"
        mode, doc = opened[i]["open_mode"], answers[i]["document"]
        require(mode["actual"] == "resolved" and mode["actual_read_only"] and not mode["view_only"]
                and doc["title"] == title and doc["update_stamp"] == stamp
                and dict(title=title, stamp=stamp, final=stamp, dirty=False) in events
                and dict(title=title, closed=digest, source=digest) in events, "wrong document state")
        docs.append(doc["document_id"])
        ids = [f["entity_id"] for f in answers[i]["entities"] if f["surface_kind"] == "unclassified"]
        require(len(set(ids)) == len(ids) == 20 and answers[i]["face_count"] == 23, "wrong loft")
        faces.append(ids)
    require(len(set(docs)) == 3, "duplicate document")
    cases = [(2, 1, "within"), (1, 1, "exceeded"), (1, .05, "unknown")]
    for r, (other, limit, status) in zip(answers[3:], cases):
        require(r["document"]["document_id"] == docs[0] and r["document"]["update_stamp"] == 225
                and r["other_document_id"] == docs[other]
                and r["other_update_stamp"] == answers[other]["document"]["update_stamp"]
                and r["face_ids"] == faces[0] and r["other_face_ids"] == faces[other]
                and r["tolerance_mm"] == .005 and r["match_limit_mm"] == limit
                and r["status"] == status, "wrong comparison")
        control = other == 2
        check_direction(r["forward"], faces[0], faces[other], 3.2, 0 if control else .25, status)
        check_direction(r["reverse"], faces[other], faces[0], 3.2 if control else 2.95,
                        0 if control else .15, status)
    print("Verified 120 samples across identical, changed and out-of-range loft regions.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
