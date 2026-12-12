"""Bind every new native edit to the exact successful public request."""
import json

from .assembly_target_public_plan import require


def planned(name):
    if name == "drawing":
        return "drawing-sheet", [(label, "ActivateSheet") for label in ("sheet-switch", "sheet-restore")]
    if name == "circle":
        return "circle-position", [
            ("circle-dimensions", "AddHorizontalDimension2"),
            ("circle-dimensions", "AddVerticalDimension2"),
            ("circle-move-x", "SetSystemValue3.x"),
            ("circle-move-y", "SetSystemValue3.y"),
        ]
    if name == "constraints":
        return "line-constraints", [
            ("constraints-" + route + "-create-lines", method + "-" + role)
            for route in ("cli", "sdk", "mcp")
            for method in ("CreateLine", "AddRelation")
            for role in ("horizontal", "vertical")
        ]
    if name == "plate":
        return "two-hole-plate", [
            ("plate-" + route + "-create-plate", method)
            for route in ("cli", "sdk", "mcp")
            for method in ("CreateLine[0]", "CreateLine[1]", "CreateLine[2]", "CreateLine[3]",
                           "CreateCircleByRadius[0]", "CreateCircleByRadius[1]", "blind-boss")
        ]
    require(name == "contour", "unknown trace scope")
    return "contour", [
        ("contour-" + route + "-profile", method + "[" + str(index) + "]")
        for route in ("cli", "sdk", "mcp")
        for index, method in enumerate(("CreateLine", "CreateArc", "CreateLine", "CreateArc"))
    ]


def verify_edits(root, name):
    stage, steps = planned(name)
    ids = {label: json.loads((root / (label + ".json")).read_bytes())["request_id"] for label, _ in steps}
    require(len(set(ids.values())) == len(ids) and all(ids.values()), "reused or missing request ID")
    seen = []
    with (root / "daemon.stderr").open("rb") as stream:
        for line in stream:
            if b"swcli.native-call" not in line:
                continue
            event = json.loads(line)
            if event["stage"] == stage and event["call"] != "GetSelectedObjectCount2":
                seen.append(event)
    expected = [(ids[label], method, phase) for label, method in steps for phase in ("begin", "end")]
    require([(e["request_id"], e["call"], e["phase"]) for e in seen] == expected,
            "missing, repeated or unexpected native writes for " + stage)
    require(len({e["worker_pid"] for e in seen}) == 1
            and all(a["sequence"] == b["sequence"] for a, b in zip(seen[::2], seen[1::2])),
            "worker changed or native trace pair differs")
    return dict(worker_pid=seen[0]["worker_pid"], requests=ids, calls=len(steps))
