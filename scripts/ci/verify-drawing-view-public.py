"""Hosted AMD64 installed-wheel public writer and independent read-only CAD reader."""
import argparse
import importlib
import json
import math
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gate_support.assembly_target_public_plan import digest, durable, require
from gate_support.drawing_template import drawing_template

host = importlib.import_module("verify-cli-batch")
Clients = importlib.import_module("verify-public-next").Clients
POSITION = "drawing.view.position"
FILES = ("plate.SLDPRT", "original.SLDDRW", "shifted.SLDDRW", "three.SLDDRW")
DEPENDENTS = "GetDependentViewCount"
NAMES = "IModelDoc2.GetModelViewNames"
ROTATIONS = {"GetStandardViewRotation(4)": [0, 0, 1, 0, 1, 0, -1, 0, 0],
             "GetStandardViewRotation(1)": [1, 0, 0, 0, 1, 0, 0, 0, 1]}


def load(path):
    return json.loads(path.read_bytes())


def selection_trace(rows, request_id, pid):
    expected = [("GetSelectedObjectCount2", (0,)), ("GetSelectedObjectCount2", (0,))]
    if len(rows) != 4:
        expected[1:] = [("GetSelectedObjectCount2", (1,)), ("GetSelectedObjectType3", (12,)),
                        ("GetSelectedObject6", None), ("IsSame", (1,)), ("DeSelect2", (-1, 1)),
                        ("GetSelectedObjectCount2", (0,))]
    require(len(rows) == len(expected)*2, "missing or additional selection calls")
    previous = -1
    for (call, values), begin, end in zip(expected, rows[::2], rows[1::2]):
        require(type(begin["sequence"]) is int and previous < begin["sequence"], "selection trace order differs")
        previous = begin["sequence"]
        require(begin["sequence"] == end["sequence"] and begin["phase"] == "begin" and end["phase"] == "end"
                and all(row["worker_pid"] == pid and row["request_id"] == request_id and row["call"] == call
                        for row in (begin, end)), "selection trace identity differs")
        if values is not None:
            require(end["return_type"] == "int" and type(end["value"]) is int and end["value"] in values,
                    "unexpected generated selection value")
    return [row for row in rows if row["phase"] == "end"]


def trace(root, reader):
    # Project only edits and observations. Each observe() reads the dependent
    # count once. Insert observes before and after finish_insert, and move
    # observes twice before the put and once after rebuilding.
    positions = ("position-sdk", "position-mcp", "position")
    reads = [(label, DEPENDENTS) for label in positions for _ in range(2)]
    save_as = "IModelDocExtension.SaveAs3"
    order = reads if reader else [
        ("save-part", save_as),
        ("insert", NAMES), *(("insert", key) for key in ROTATIONS),
        ("insert", "CreateDrawViewFromModelView3"), ("insert", DEPENDENTS), ("insert", DEPENDENTS),
        ("save-before", save_as),
        *reads,
        ("move", DEPENDENTS), ("move", DEPENDENTS), ("move", "Position.put"), ("move", DEPENDENTS),
        ("save-after", save_as),
        ("three", "Create3rdAngleViews2"),
        ("save-three", save_as)]
    labels = [(label, call) for label, call in order if call not in (DEPENDENTS, NAMES, *ROTATIONS)]
    ids = {label: load(root / (label + ".json"))["request_id"]
           for label in dict.fromkeys(name for name, _ in order)}
    require(all(isinstance(v, str) and v.strip() for v in ids.values())
            and len(set(ids.values())) == len(ids), "missing or reused view request ID")
    operations = {"insert": "drawing.view.insert", "move": "drawing.view.move",
                  "three": "drawing.standard-views", **dict.fromkeys(positions, POSITION)}
    stages = {DEPENDENTS: "view-move", "Position.put": "view-move",
              "CreateDrawViewFromModelView3": "view-insert", "Create3rdAngleViews2": "drawing-insert",
              save_as: "native-save-as"}
    stages.update(dict.fromkeys((NAMES, *ROTATIONS), "view-standard"))
    calls, selection = [], []
    with (root / "daemon.stderr").open("rb") as stream:
        for line in stream:
            if b"swcli.native-call" in line:
                row = json.loads(line)
                if row["stage"] == "view-insert-selection":
                    selection.append(row)
                if row["stage"] == "view-standard":
                    require(row["call"] in (NAMES, *ROTATIONS), "unexpected standard view query")
                if row["call"] in stages:
                    calls.append(row)
    require(len(calls) == 2 * len(order), "missing or extra native edit or observation")
    pid = calls[0]["worker_pid"]
    require(type(pid) is int and pid > 0, "invalid view worker")
    previous = {}
    for (label, call), begin, end in zip(order, calls[::2], calls[1::2]):
        sequence = begin.get("sequence")
        require(type(sequence) is int and sequence > previous.get(label, 0),
                f"{label}: invalid native sequence")
        previous[label] = sequence
        for row, phase in ((begin, "begin"), (end, "end")):
            require(row.get("event") == "swcli.native-call"
                    and type(row.get("worker_pid")) is int and row["worker_pid"] == pid
                    and row.get("request_id") == ids[label]
                    and row.get("operation") == operations.get(label, "document.save-as")
                    and row.get("stage") == stages[call] and row.get("call") == call
                    and row.get("phase") == phase and type(row.get("sequence")) is int
                    and row["sequence"] == sequence, f"{label}: unmatched native {call} {phase}")
        if call == NAMES:
            require(end.get("right_matches") in (["*Right"], ["*右视"]), "invalid native view name evidence")
        elif call in ROTATIONS:
            rotation = end.get("rotation")
            require(type(rotation) is list and len(rotation) == 9
                    and all(type(x) is float and abs(x-y) <= 1e-8 for x, y in zip(rotation, ROTATIONS[call])),
                    "invalid native rotation evidence")
    if reader:
        require(not selection, "reader must not manipulate selection")
    else:
        selection = selection_trace(selection, ids["insert"], pid)
    return dict(worker_pid=pid, edits=labels, selection=selection)


def check_files(base, hashes):
    require(isinstance(hashes, dict) and set(hashes) == set(FILES), "incomplete writer manifest")
    for name in FILES:
        path = base / name
        require(path.is_file() and not path.is_symlink() and path.stat().st_size > 0
                and digest(path) == hashes[name], f"{name}: missing or changed file")


def acquire(client, label, doc, leases):
    key = doc["document_id"]
    response = client.cli(label, "document", "lease", "acquire", "--document", key, "--ttl-seconds", "600")
    lease = response["lease"]
    ttl = lease["expires_in_seconds"]
    token = lease["lease_id"]
    require(response["document"]["document_id"] == lease["document_id"] == key
            and response["session_id"] == lease["session_id"] == client.session
            and isinstance(token, str) and token.strip()
            and type(ttl) in (float, int) and math.isfinite(ttl) and ttl > 0,
            "wrong or expired drawing lease")
    leases[key] = token
    return ("--document", key, "--lease", token)


def save(cli, label, path, target, session):
    require(not path.exists(), "destination exists")
    saved = cli("save-" + label, "document", "save-as", str(path), *target)
    require(saved["document"]["document_id"] == target[1] and saved["session_id"] == session
            and saved["api_saved"] is True and saved["save_errors"] == saved["save_warnings"] == 0
            and path.samefile(saved["document"]["path"]) and saved["document"]["modified"] is False,
            "save failed or document not clean")
    return digest(path), saved["document"]["update_stamp"]


def plate(cli, path, session):
    doc = cli("part", "document", "create", "--type", "part")["document"]["document_id"]
    target = ("--document", doc)
    sketch = cli("rectangle", "sketch", "rectangle", "--plane", "front",
                 "--width-mm", "40", "--height-mm", "30", *target)["sketch"]
    cli("boss", "feature", "extrude", sketch["sketch_id"], "--depth-mm", "8", *target)
    for n, x, y, r in (("1", "-8", "-3", "2"), ("2", "10", "5", "3")):
        circle = cli("circle-" + n, "sketch", "circle", "--plane", "front", "--center-x-mm", x,
                     "--center-y-mm", y, "--radius-mm", r, *target)["sketch"]
        cli("cut-" + n, "feature", "cut-extrude", circle["sketch_id"], "--through-all", *target)
    proof, _ = save(cli, "part", path, target, session)
    require(cli("close-part", "document", "close", *target)["closed"], "part close failed")
    return proof


def opened(cli, label, path):
    result = cli(label, "document", "open", str(path), "--mode", "resolved", "--read-only")
    doc, mode = result["document"], result["open_mode"]
    require(mode["actual_read_only"] is True and mode["actual"] == "resolved" and mode["view_only"] is False
            and doc["active"] and not doc["modified"] and path.samefile(doc["path"])
            and result["api_errors"] == 0, "read-only open differs")
    return doc


def geometry(value, moved):
    def close(actual, expected):
        require(len(actual) == len(expected) and all(type(a) in (int, float) and abs(a-b) < 1e-8
                for a, b in zip(actual, expected)), "unexpected view geometry")
    dx = .001 if moved else 0.
    close(value["position_m"], [.1485+dx, .125])
    close(value["outline_m"], [.1363+dx, .0908, .1607+dx, .1592])
    close(value["transform"], [0,0,1,0,1,0,-1,0,0,.1565+dx,.125,0,2,0,0,0])
    close(value["scale_ratio"], [2,1])
    require(value["use_sheet_scale"] is True and value["use_parent_scale"] is False, "scale inheritance")
    return {k: value[k] for k in ("sheet", "view", "configuration")}


def exercise(client, base, reader, leases):
    cli = client.cli
    part, before, after, three = [base / name for name in FILES]
    if reader:
        writer = load(base / "report.json")
        require(writer["success"] is True, "unsuccessful writer")
        prior = writer["business"]
        hashes = prior["files"]
        check_files(base, hashes)
    else:
        hashes = {part.name: plate(cli, part, client.session)}
        template = drawing_template(None, installation=Path(host.owned.EXPECTED_CI_IMAGE).parent)
        create = ("document", "create", "--type", "drawing", "--template", str(template),
                  "--projection", "third-angle")
    source = opened(cli, "source", part)["document_id"]

    doc = opened(cli, "reopen", after) if reader else cli("drawing", *create)["document"]
    target = acquire(client, "lease", doc, leases)
    stamp = doc["update_stamp"]
    if not reader:
        inserted = cli("insert", "drawing", "view", "insert", source, *target, "--if-update-stamp", str(stamp))
        original = geometry(inserted, False)
        hashes[before.name], stamp = save(cli, "before", before, target, client.session)
    else:
        original = prior["identity"]
    guard = (*target, "--if-update-stamp", str(stamp))
    ctx = dict(document_id=doc["document_id"], lease_id=target[-1], expected_update_stamp=stamp)
    params = dict(source_document_id=source)
    sdk = client.sdk("position-sdk", POSITION, params, **ctx)
    mcp = client.mcp("position-mcp", POSITION, params, **ctx)
    current = cli("position", "drawing", "view", "position", source, *guard)
    for result in (sdk, mcp, current):
        require(geometry(result, reader) == original and result["read_only"] is reader
                and ("snapshot_id" in result) != reader, "position mismatch")
    if not reader:
        move = ("drawing", "view", "move", source, "--view", current["view"], "--sheet", current["sheet"])
        stale = cli("stale", *move, "--snapshot-id", sdk["snapshot_id"], *guard, expected=1)
        require(stale["mutation"]["attempted"] is False and "stale view ticket" in stale["error"]["message"],
                "old snapshot accepted or wrong refusal")
        changed = cli("move", *move, "--snapshot-id", current["snapshot_id"], *guard)
        require(geometry(changed, True) == original, "move changed reference")
        hashes[after.name], _ = save(cli, "after", after, target, client.session)
        require(hashes[before.name] != hashes[after.name], "identical files")
    require(cli("close", "document", "close", *target)["closed"], "failed to close drawing")
    catalog = cli("parts", "document", "list")
    if not catalog["count"]:
        source = opened(cli, "second-source", part)["document_id"]
    else:
        require([d["document_id"] for d in catalog["documents"]] == [source], "unexpected remaining documents")
    negative = opened(cli, "three-open", three) if reader else cli("three-new", *create)["document"]
    target = acquire(client, "three-lease", negative, leases)
    if not reader:
        views = cli("three", "drawing", "standard-views", source, "--configuration", original["configuration"], *target)
        require(len(views["views"]) == 3, "expected three standard views")
        hashes[three.name], _ = save(cli, "three", three, target, client.session)
    else:
        denied = cli("three-refused", "drawing", "view", "position", source, *target,
                     "--if-update-stamp", str(negative["update_stamp"]), expected=1)
        require("expected exactly one independent right view" in denied["error"]["message"], "wrong refusal")
    require(cli("close-three", "document", "close", *target)["closed"], "three close failed")
    if cli("remaining", "document", "list")["count"]:
        require(cli("finish", "document", "close", "--document", source)["closed"], "source close failed")
    check_files(base, hashes)
    return dict(files=hashes, identity=original)


def discard_remaining(cli, leases):
    # Closing a drawing may also unload its model. Never close a stale ID.
    remaining = cli("cleanup-list", "document", "list")["documents"]
    original = {doc["document_id"] for doc in remaining}
    while remaining:
        key = max(remaining, key=lambda row: row["type"])["document_id"]
        require(key in original, "unknown or already closed document")
        original.remove(key)
        token = ("--lease", leases[key]) if key in leases else ()
        cli("cleanup-" + key, "document", "close", "--document", key, *token, "--discard")
        remaining = cli("cleanup-after-" + key, "document", "list")["documents"]


def scenario(root, endpoint, session, cli):
    reader = root.name == "public-view-move-reader"
    base = root.with_name("public-view-move") if reader else root
    require(cli("empty", "document", "list")["count"] == 0, "host not empty")
    client = Clients(root, endpoint, session, cli)
    leases = {}
    try:
        report = exercise(client, base, reader, leases)
        require(cli("end", "document", "list")["count"] == 0, "documents remain")
        report["trace"] = trace(root, reader)
        return report
    except Exception:
        try:
            discard_remaining(cli, leases)
        except Exception as cleanup:
            durable(root / "cleanup-failure.json", str(cleanup))
        raise
    finally:
        primary = sys.exc_info()[1]
        try:
            client.stdio.close()
        except Exception as exc:
            durable(root / "stdio-failure.json", str(exc))
            if primary is None:
                raise
        finally:
            durable(root / "mcp-info.json", client.stdio.info)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    output = parser.parse_args().output
    reader = output.with_name("public-view-move-reader")
    require(output.is_absolute() and output.name == "public-view-move"
            and all(not os.path.lexists(p) for p in (output, reader)), "fresh hosted output required")
    require(sys.version_info[:2] == (3,14) and os.environ.get("RUNNER_ARCH") == "X64"
            and re.fullmatch("[0-9a-f]{40}", os.environ["GITHUB_SHA"]), "wrong hosted runtime")
    if host.run_host(output, scenario, "view-writer"):
        return 1
    try:
        return host.run_host(reader, scenario, "view-reader")
    finally:
        if reader.is_dir():
            reader.rename(output / "reader")


if __name__ == "__main__":
    raise SystemExit(main())
