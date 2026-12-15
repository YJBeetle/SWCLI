"""A12 public native evidence checks; trace coverage is explicit, not omniscient."""
import json
import os
from pathlib import Path

from .assembly_target_public_plan import digest, require

ROUTES = ("cli", "sdk", "mcp")
EDIT = "feature.linear-pattern-set-pitch"
STEPS = ("ILinearPatternFeatureData.D1Spacing.set", "IFeature.ModifyDefinition",
         "IModelDoc2.EditRebuild3", "IFeature.GetErrorCode2")


def write_once(path, value):
    """Unique immutable checkpoints: no shared report replacement/WinError-5 retry."""
    with Path(path).open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, ensure_ascii=False, allow_nan=False, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())


def trace(root, cases):
    rows = []
    for line in (root / "daemon.stderr").read_bytes().splitlines():
        if b"swcli.native-call" in line:
            rows.append(json.loads(line))
    requests = [item["edit_request_id"] for item in cases]
    require([item["route"] for item in cases] == list(ROUTES)
            and all(type(r) is str and r for r in requests) and len(set(requests)) == len(ROUTES),
            "missing route or repeated edit request")
    # Negative controls may read definitions but must never enter a write.
    writes = STEPS[:3]
    for row in rows:
        if row.get("operation") == EDIT and row.get("call") in writes:
            require(row.get("request_id") in requests, "unattributed native pattern write")
    workers = set()
    for item in cases:
        request = item["edit_request_id"]
        events = [r for r in rows if r.get("request_id") == request]
        require(events and all(r.get("event") == "swcli.native-call" and r.get("operation") == EDIT
                               and type(r.get("worker_pid")) is int and r["worker_pid"] > 0
                               and type(r.get("sequence")) is int for r in events), "missing/wrong edit trace")
        # trace_native_request reserves zero for the outer request only.
        require(len(events) >= 2 and all(
            r["sequence"] == 0 and r.get("stage") == "operation"
            and r.get("call") == EDIT and r.get("phase") == phase
            for r, phase in ((events[0], "begin"), (events[-1], "end"))
        ), "missing or invalid edit request envelope")
        require(all(r["sequence"] > 0 and r.get("stage") != "operation" and r.get("call") != EDIT
                    for r in events[1:-1]), "invalid native sequence or nested request")
        mutations = [r for r in events if r["call"] in STEPS]
        require([(r["call"], r["phase"]) for r in mutations]
                == [(name, phase) for name in STEPS for phase in ("begin", "end")], "missing/repeated/reordered mutation")
        sequences = [r["sequence"] for r in mutations[::2]]
        require(sequences == sorted(set(sequences)), "reused or reordered native sequence")
        for a, b in zip(mutations[::2], mutations[1::2]):
            require(a["sequence"] == b["sequence"]
                    and a["worker_pid"] == b["worker_pid"], "broken native pair")
        require(not any(any(word in r["call"].lower() for word in ("createfeature", "createdefinition", "delete", "undo"))
                        for r in events), "forbidden creation/deletion/recovery in edit window")
        workers.update(r["worker_pid"] for r in events)
    require(len(workers) == 1, "worker mismatch")
    return dict(worker_pid=workers.pop(), requests=requests,
                coverage="explicit native_call boundaries; independent source/identity review required")


def writer_manifest(folder, reader_session):
    require(folder.is_dir() and not folder.is_symlink(), "missing writer evidence")
    report = json.loads((folder/"report.json").read_bytes())
    require(report["success"] is True and report["session"] != reader_session
            and report["forced_cad"] is False and report["forced_daemon"] is False
            and report["native_after"] == report["cleanup_errors"] == [] and "first_error" not in report
            and all(type(report[k]) is int and report[k] == 0 for k in ("cad_exit", "daemon_exit")),
            "writer did not close naturally with complete successful evidence")
    cases=report["business"]["cases"]
    require([c["route"] for c in cases] == list(ROUTES), "incomplete transport cases")
    for c in cases:
        for stage in ("before", "after"):
            path=folder/(c["route"]+"-"+stage+".SLDPRT")
            require(path.is_file() and not path.is_symlink() and path.stat().st_size >= 512
                    and digest(path) == c[stage+"_sha256"], "part evidence missing/changed")
    return report
