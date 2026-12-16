"""Replay private Windows regression ZIPs in place. Never extract or execute their contents."""
import argparse
import hashlib
import json
import math
from pathlib import PureWindowsPath
from zipfile import ZipFile


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def load(archive, *, expected_errors=None):
    names = archive.namelist()
    require(len(names) == len(set(names)), "duplicate archive member")
    root, = [name[:-len("status.jsonl")] for name in names if name.endswith("/status.jsonl")]
    rows = [json.loads(line) for line in archive.read(root + "status.jsonl").splitlines()]
    errors = {i: row for i, row in enumerate(rows) if "error" in row}
    require(errors == (expected_errors or {}), "unexpected errors")
    require(archive.read(root + "task.exit").strip() == b"0"
            and rows[-1].get("complete") is True and rows[-4].get("business") is True
            and rows[-3]["count"] == rows[-2]["code"] == 0
            and rows[-3]["close_pid"] == rows[-2]["exit_pid"] == rows[1]["owned"]["pid"]
            and not any("cleanup_error" in row for row in rows), "lifecycle")
    return root, rows


def parts(archive):
    root, rows = load(archive)
    files = rows[-5]
    require(len(rows) == 23 and len(set(files["original"])) == 4
            and len(files["original"]) == 4 and files["original"] == files["final"], "source inventory")
    ids = {}
    for i in range(4):
        start = 2 + i * 4
        opened, snapshot, saved, digest = rows[start:start + 4]
        doc = opened["open_result"]
        require(doc["ok"] is True and doc["open_mode"]["actual_read_only"] is True
                and doc["open_mode"]["actual"] == "resolved"
                and doc["document"]["modified"] is False
                and PureWindowsPath(doc["document"]["path"]) == PureWindowsPath(doc["path"]), "open")
        path = PureWindowsPath(doc["path"])
        docs = snapshot["snapshot"]["documents"]
        active, = [d for d in docs if d["active"] is True]
        require(PureWindowsPath(active["path"]) == path and active["modified"] is False
                and active["type"] == 1 and path not in ids, "part identity")
        ids[path] = active["document_id"]
        require(len(docs) == len(set(ids.values())) == i + 1
                and {PureWindowsPath(d["path"]): d["document_id"] for d in docs} == ids, "registry")
        result = saved["export"]
        target = path.with_suffix(".STEP")
        require(result["ok"] is True and result["api_saved"] is True
                and result["save_errors"] == result["save_warnings"] == 0
                and result["save_attempted"] is True and result["needs_rebuild"] == 1 and result["artifact"]["format"] == "STEP"
                and PureWindowsPath(result["output"]) == PureWindowsPath(result["artifact"]["path"]) == target,
                "strict STEP export")
        data = archive.read(root + target.name)
        require(len(data) == result["artifact"]["size_bytes"] and data.startswith(b"ISO-10303-21")
                and hashlib.sha256(data).hexdigest() == digest["output_sha"], "STEP artifact")
    return len(ids)


def drawing(archive, changed):
    root, rows = load(archive)
    root += "copy/"
    files = {}
    for ext in (".SLDPRT", ".SLDDRW"):
        name, = [n for n in archive.namelist() if n.startswith(root) and n.endswith(ext)]
        files[ext] = hashlib.sha256(archive.read(name)).digest()
        opened = json.loads(archive.read(name + ".json"))
        require(opened["ok"] is True and opened["open_mode"]["actual_read_only"] is True
                and opened["open_mode"]["actual"] == "resolved", "drawing input")
    width = 12 if changed else 10
    bounds = rows[2]["bounds"]
    require(abs(bounds[1] - bounds[0] - width) < 1e-6 and rows[4]["override"] is False
            and all(math.isclose(x, width / 1000, abs_tol=1e-9) for x in
                    (rows[4]["dimension"], rows[5]["value"])), "dimension")
    state = rows[3]["first"]
    require(state == rows[4]["before"] == rows[5]["after"] and state["rebuild"] == 0
            and state["modified"] is changed, "drawing state")
    result = json.loads(archive.read(root + "gate-result.json"))
    pdf = root + "strict.pdf"
    require(rows[5]["exists"] is (not changed) and (pdf in archive.namelist()) == (not changed)
            and result["ok"] is (not changed), "unexpected output")
    if changed:
        require(result["error"]["type"] == "SourceNotClean"
                and [v["code"] for v in result["error"]["violations"]] == ["source-modified"],
                "refusal reason")
    else:
        require(result["api_saved"] is True and result["save_errors"] == result["save_warnings"] == 0
                and archive.read(pdf).startswith(b"%PDF-"), "PDF control")
    return files


def topology(archive, originals):
    """Compare the sample references with the same four sources used for STEP."""
    _, rows = load(archive)
    require(len(rows) == 30 and rows[0].get("mode") == "topology", "topology run")
    require(len(originals) == len(set(originals)) == 4, "source count")
    for part, source in enumerate(originals):
        start = 2 + part * 6
        captured = {}
        for offset, phase in ((0, "capture"), (3, "resolve")):
            face, edge, close = rows[start + offset:start + offset + 3]
            for kind, event in (("face", face), ("edge", edge)):
                count, match, digest = event["count"], event["match"], event["reference"]
                require(event["part"] == part and event["phase"] == phase
                        and event["kind"] == kind and event["source"] == source
                        and type(count) is int and type(match) is int and 0 <= match < count
                        and isinstance(digest, str) and len(digest) == 64
                        and all(ch in "0123456789abcdef" for ch in digest), "topology sample")
                if phase == "capture":
                    require(match == 0, "wrong captured entity")
                    captured[kind] = (count, digest)
                else:
                    # Array positions may change after reopening.
                    require(captured[kind] == (count, digest), "changed census or reference")
            require(close["part"] == part and close["closed"] == phase
                    and close["sha"] == source and close["unchanged"] is True
                    and type(close["stamp"]) is int, "part changed")
    return len(originals) * 2


def check(parts_zip, control_zip, changed_zip, topology_zip=None):
    with ZipFile(parts_zip) as archive:
        count = parts(archive)
        originals = load(archive)[1][-5]["original"]
    with ZipFile(control_zip) as archive:
        a = drawing(archive, False)
    with ZipFile(changed_zip) as archive:
        b = drawing(archive, True)
    require(a[".SLDDRW"] == b[".SLDDRW"] and a[".SLDPRT"] != b[".SLDPRT"], "unpaired inputs")
    result = {"parts": count, "control_pdf": True, "changed_refused": True}
    if topology_zip is not None:
        with ZipFile(topology_zip) as archive:
            result["reopened_references"] = topology(archive, originals)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("parts_zip", "control_zip", "changed_zip"):
        parser.add_argument(key)
    parser.add_argument('--topology-zip', help='paired read-only reference observations')
    print(json.dumps(check(**vars(parser.parse_args()))))
