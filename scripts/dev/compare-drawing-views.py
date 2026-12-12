"""Compare two offline plate worker reports. No CAD, network or file writes."""

import argparse
import json
import math
import re
import sys
from decimal import Decimal
from pathlib import Path, PureWindowsPath


EVENTS = {
    "generate": ("single-right-view", "three-standard-views"),
    "view-reader": ("view-preflight",),
    "view-reopen": ("moved-read-only",),
}
NATIVE = ("native_type", "base", "dependent_count", "alignment", "position_locked",
          "use_sheet_scale", "use_parent_scale", "scale_decimal")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def label(value):
    require(isinstance(value, str) and value and value.strip() == value, "ambiguous name")
    return value


def digest(value):
    require(isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value), "invalid SHA-256")
    return value


def frame_from_worker(report):
    case = report["case"]
    require(case in EVENTS and report["success"] is True and report["business_complete"] is True,
            "expected a completed generator or read-only worker")

    def one(names):
        matches = [e for e in report["events"] if e["event"] in names]
        require(len(matches) == 1, f"expected exactly one event from {names}")
        return matches[0]

    hashes = report["fixture_sha256"]
    drawings = [name for name in hashes if name.lower().endswith(".slddrw")]
    require(len(drawings) == 1, "expected one original drawing")
    name = label(drawings[0])
    require(name == "drilled-plate.SLDDRW", "unsupported plate drawing")
    original = digest(hashes[name])
    observed = original
    event = one(EVENTS[case])
    if case == "generate":
        frame = event["result"]
        saved = one(("save-drawing",))["result"]
        require(saved["api_saved"] is True and PureWindowsPath(saved["output"]).name == name,
                "generator drawing mismatch")
    elif case == "view-reader":
        frame = event["snapshot"]
        tabs = event["context"]["tabs"]
        require(tabs["sheet_names"] == [frame["sheet"]["name"]] and
                tabs["current_sheet"] == frame["sheet"]["name"], "ambiguous active sheet")
    else:
        frame = event["frame"]
        observed = digest(report["moved_sha256"])
        require(one(("moved-artifact",))["sha256"] == observed, "moved drawing mismatch")

    if case != "generate":
        kind = "move-open" if case == "view-reopen" else "OpenDoc7.return"
        opened = [e for e in report["events"]
                  if e["event"] == kind and e["file"].lower().endswith(".slddrw")]
        require(len(opened) == 1 and opened[0]["receipt"]["open_mode"]["actual_read_only"] is True,
                "expected one read-only drawing")
        expected = name if case == "view-reader" else "drilled-plate-right-1mm.SLDDRW"
        require(opened[0]["file"] == expected, "reader drawing mismatch")

    sheet = frame["sheet"]
    require(sheet["unit"] == "meter", "unsupported sheet unit")
    return (name, original, label(sheet["name"])), observed, index_views(frame["views"], case)


def number(value):
    require(type(value) in (float, int) and math.isfinite(value), "invalid measurement")
    return value


def index_views(rows, case):
    require(isinstance(rows, list) and rows, "empty view inventory")
    views = {}
    roles = set()
    names = set()
    for row in rows:
        name, role = label(row["name"]), label(row["role"])
        require(name.casefold() not in names and role not in roles and role in ("front", "right", "top"),
                "duplicate or unknown view identity")
        roles.add(role)
        names.add(name.casefold())
        require(row["unit"] == "meter" and row["coordinate_system"] == "sheet",
                "expected sheet coordinates in meters")
        require(PureWindowsPath(label(row["path"])).is_absolute(), "ambiguous model path")
        label(row["configuration"])
        for key in ("position", "scale"):
            values = row[key]
            require(isinstance(values, list) and len(values) == 2, f"invalid {key}")
            for value in values:
                number(value)
        a, b = row["scale"]
        require(a > 0 and b > 0 and math.isfinite(a / b), "invalid ratio")
        if case == "generate":
            require(not set(row).intersection(NATIVE), "unexpected generator metadata")
        else:
            for key in ("native_type", "dependent_count", "alignment"):
                require(type(row[key]) is int and row[key] >= 0, f"invalid {key}")
            require(row["alignment"] in range(4), "invalid alignment")
            require(type(row["position_locked"]) is bool, "invalid lock")
            for key in ("use_sheet_scale", "use_parent_scale"):
                require(type(row[key]) in (bool, int) and row[key] in (0, 1), f"invalid {key}")
            require(math.isclose(number(row["scale_decimal"]), a / b, rel_tol=1e-12),
                    "inconsistent scale")
            if row["base"] is not None:
                label(row["base"])
        views[name] = row
    if case != "generate":
        for name, row in views.items():
            seen = {name}
            base = row["base"]
            while base is not None:
                require(base in views and base not in seen, "unknown or cyclic base")
                seen.add(base)
                base = views[base]["base"]
            require(row["dependent_count"] == sum(v["base"] == name for v in rows),
                    "inconsistent dependent count")
    return views


def compare(before, after):
    identity, first, left = frame_from_worker(before)
    other, second, right = frame_from_worker(after)
    require(identity == other, "different original drawing or sheet")
    require(left.keys() == right.keys(), "different view inventories")
    results = []
    for name, row in left.items():
        target = right[name]
        require(row["role"] == target["role"], f"view role mismatch for {name!r}")
        fields = ("scale", "path", "configuration") + NATIVE
        unavailable = [key for key in fields if key not in row or key not in target]
        changes = {key: {"before": row[key], "after": target[key]}
                   for key in fields if key not in unavailable and row[key] != target[key]}
        delta = [number(float((Decimal(str(y)) - Decimal(str(x))) * 1000))
                 for x, y in zip(row["position"], target["position"])]
        results.append({"name": name, "role": row["role"], "delta_mm": delta,
                        "changes": changes, "unobserved": unavailable})
    return {"drawing": identity[0], "original_sha256": identity[1], "sheet": identity[2],
            "before_sha256": first, "after_sha256": second, "views": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    try:
        reports = [json.loads(p.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_fields)
                   for p in (args.before, args.after)]
        print(json.dumps(compare(*reports), indent=2, allow_nan=False))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as error:
        print(f"Cannot compare drawing views: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
