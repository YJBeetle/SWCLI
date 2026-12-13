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
    workers = set()
    for item in cases:
        request = item["edit_request_id"]
        events = [r for r in rows if r.get("request_id") == request]
        require(events and all(r["operation"] == EDIT for r in events), "missing/wrong edit trace")
        mutations = [r for r in events if r["call"] in STEPS]
        require([(r["call"], r["phase"]) for r in mutations]
                == [(name, phase) for name in STEPS for phase in ("begin", "end")], "missing/repeated/reordered mutation")
        for a, b in zip(mutations[::2], mutations[1::2]):
            require(type(a["sequence"]) is int and a["sequence"] == b["sequence"]
                    and a["worker_pid"] == b["worker_pid"], "broken native pair")
        require(not any(any(word in r["call"].lower() for word in ("createfeature", "createdefinition", "delete", "undo"))
                        for r in events), "forbidden creation/deletion/recovery in edit window")
        workers.update(r["worker_pid"] for r in events)
    require(len(workers) == 1 and len({c["edit_request_id"] for c in cases}) == 3, "request replay or worker mismatch")
    return dict(worker_pid=workers.pop(), requests=[c["edit_request_id"] for c in cases],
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
