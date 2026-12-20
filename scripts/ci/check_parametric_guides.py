"""Replay equation guide, loft-cut, pattern and endpoint constraint evidence."""
import math
from pathlib import Path
import sys

from check_parametric_diagnostics import records, require
from swcli.result_schemas import validate_operation_result


ARCHIVES = {
    "guard02": "166427f7c7dd1e33935b44b15efdb6da4c066ae86771cd0f521f8a15c7002a0a",
    "varfixed01": "caa2e0a5bda7f796e91a838f9f047586ab8b95c815498826f9b2a3cad6af02ff",
    "guide01": "cf854e2090bba29a5aed5017961ebd9d09539ccf416c22d5bf53fb4b493cd58e",
    "ring01": "1d14d5503682dc7142ac60ed4c5b279c1280a1d112165526c51cef278fbe49a2",
    "ring02": "3d430450d6fe716571f5b14a7657b52c3243953ab024b194a2a0254f81f48ac7",
    "ringread01": "272e93d7326dfbfe8e0b709e2884fe710085d6d936b387673fe4863021914300",
    "guard01": "9b2269aa77395a284b17d4ea6346cf9eeee64bacc7e981b4908c9f0a745bb334",
    "conflict01": "87545509fd51a75053ddfc2c992cc3be38928855f72202439eb6fe2c2f979df7",
    "conflict02": "95c281fdc8d86dad1c8ec061dd31ea881e6f07c720c1210dfa09409d9d5fc90b",
    "fixed01": "67bae7e8b1070ad9d4fdf49ea9163d352c140d14ebf522bf4ff6f65a2b8bc5d4",
    "checkfixed01": "a8d3209a22ee25dc2b5aa0e4eca26613bb22ca5bf9d26f9d98ea1b6dcae3ab4c",
    "fixedguard01": "c5fb6aa1c4f29ed9be29f94b324341836b4a2318cfc27aa673fc9b6332f6de3d",
    "free01": "4fc4194625364be246dd99fbcb2d227f2ba54c8f703d55ba62bcb469183c939f",
}


def one(events, field):
    value, = [e[field] for e in events if field in e]
    return value


def source_hash(events):
    return one([e for e in events if "closed" in e], "source")


def curve(frame):
    return next(c for f in frame["features"] for c in f.get("equation_curves", []))


def samples(events, expected):
    rows = [e for e in events if "hits" in e]
    require([e["bulge"] for e in rows] == expected, "missing geometry stage")
    for row in rows:
        hits, control = row["hits"], row["control"]
        require(row["count"] == 23 and len(hits) == len(control) == 20, "incomplete face sampling")
        require(len({index for _, index in hits}) == 20 and
                all(0 <= index < 23 and 0 <= error < .01 for error, index in hits),
                "missing, duplicated or shifted cut face")
        require(all(error > .05 for error, _ in control), "negative sample too close")


def verify(folder):
    runs = {}
    failures = {"conflict01", "conflict02", "fixed01"}
    for name, digest in ARCHIVES.items():
        pid, events = records(folder, name, digest, int(name in failures))
        if name in failures:
            require("AssertionError" in events[-1]["error"], "missing historical failure")
        else:
            require(events[-1] == {"complete": True} and {"business": True} in events, name)
        require((one(events, "closed") != source_hash(events)) == (name == "ring02"), "disk change")
        for e in events:
            if "raw" in e:
                validate_operation_result(e["operation"], e["raw"])
        runs[name] = events

    for name in ("guide01", "ring01", "ring02"):
        require(one(runs[name], "cut") == "BlendCut", "missing loft cut")
        require(one(runs[name], "raw")["ok"], "variable edit")
    writer, reader = runs["ring02"], runs["ringread01"]
    for events in (writer, runs["ring01"]):
        require(one(events, "pattern") == "CirPattern", "missing circular pattern")
        samples(events, [1, 2])
    save = one(writer, "saved")
    require(save["api_saved"] and save["save_errors"] == save["save_warnings"] == 0
            and not save["document_after"]["modified"], "save failure")
    require(one(writer, "exit_pid") != one(reader, "exit_pid"), "shared process")
    for name in ("ringread01", "guard01", "guard02", *failures, "checkfixed01", "fixedguard01"):
        require(source_hash(runs[name]) == one(writer, "closed"), "unrelated fixture")
    mode = one(reader, "opened")["open_mode"]
    require(mode["actual"] == "resolved" and mode["actual_read_only"] and not mode["view_only"], "open")
    diag = one(reader, "diag")
    require(diag["diagnostics"]["healthy"] and not diag["document"]["modified"]
            and diag["needs_rebuild"] == 0, "dirty or unhealthy reopen")
    samples(reader, [2])
    samples(runs["guard01"], [2, 1.5])
    samples(runs["guard02"], [2, 1.25])
    batch = runs["varfixed01"]
    accepted, blocked = [e["raw"] for e in batch if "raw" in e]
    require(accepted["ok"] and accepted["completed"] == ["span", "ForceRebuild3"]
            and one(batch, "fixed") == 17 and one(batch, "unchanged") and not blocked["ok"]
            and blocked["error"]["message"] == "constrained or unreadable curve endpoint"
            and not blocked["attempted"] and not blocked["may_have_changed"]
            and not blocked["completed"], "dependent endpoint preflight")
    for frame, x in ((diag["parametric"], .0032), (one(runs["guard01"], "raw")["parametric"], .003075)):
        c = curve(frame)
        require(math.dist(c["domain_quartiles_m"][1], [x, .015, 0]) < 1e-9 and
                math.dist(c["endpoints_m"][1], [.0027, .03, 0]) < 1e-9, "guide shape")

    for name in failures:
        old = one(runs[name], "raw")
        require(old["ok"] and old["diagnostics"]["healthy"] and
                curve(old["parametric"])["endpoints_m"] != one(runs[name], "before")["endpoints_m"],
                "missing unexpected endpoint change")
    require(one(runs["fixed01"], "fixed") == 17, "missing fixed relation")
    before, after = [e for e in runs["checkfixed01"] if "points" in e and "stage" in e]
    require(before["points"] == [0, 0] and after["points"] == [0, 1] and 17 in after["types"]
            and before["solver"] == after["solver"] == 2, "point relation contrast")
    fixed = runs["fixedguard01"]
    refusal = one(fixed, "raw")
    require(one(fixed, "fixed") == 17 and one(fixed, "unchanged") and not refusal["ok"]
            and not refusal["attempted"] and not refusal["may_have_changed"]
            and refusal["error"]["message"] == "constrained or unreadable curve endpoint", "guard")
    free = one(runs["free01"], "raw")
    require(free["ok"] and math.dist(curve(free["parametric"])["endpoints_m"][1],
                                    [.02, .002, .009]) < 1e-9, "free endpoint edit")
    print("Guide replay passed. Three historical fixture failures retained.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
