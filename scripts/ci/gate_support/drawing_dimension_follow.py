"""Replay the D9 unsaved 10→12 mm part/drawing diagnostic, never admit creation."""
import base64
import hashlib
import math


def require(condition, label):
    if not condition:
        raise ValueError(label)


def pair(values, expected=1):
    require(len(values) == 2 and all(type(v) is int and v == expected for v in values),
            "unexpected native identity")


def vector(values, expected):
    require(len(values) == len(expected) and all(
        type(value) in (int, float) and math.isclose(value, goal, rel_tol=0, abs_tol=1e-9)
        for value, goal in zip(values, expected)), "unexpected geometry")


def checked(row, expected):
    require(row["ok"] is True and row["type"] == type(expected).__name__
            and type(row["value"]) is type(expected) and row["value"] == expected,
            "unexpected native readback")


def replay_follow(rows):
    report = rows["fixture-report"]
    require(report["success"] is True and report["diagnostic_complete"] is True
            and report["native_acceptance"] is False and report["original_identity_gate_rejected"] is True
            and report["cleanup_errors"] == [], "not the private rebind observation")
    selection = rows["drawing-selection"]
    for name in ("view", "edge", "reverse"):
        pair(selection[name])
    for name in ("count", "kind"):
        require(type(selection[name]) is int and selection[name] == 1, "unexpected selection")
    ref = rows["edge-reference"]
    pair(ref["pre_same"])
    raw = base64.b64decode(ref["base64"], validate=True)
    require(raw and hashlib.sha256(raw).hexdigest() == ref["sha256"], "reference digest")
    pair(rows["resolved-edge"]["same"], 0)
    identities = rows["current-edge-identities"]
    require(len(identities) == 12, "incomplete edge census")
    matches = []
    for index, entry in enumerate(identities):
        require(type(entry["index"]) is int and entry["index"] == index, "bad edge index")
        same = entry["same"]
        if same == [1, 1]:
            matches.append(index)
        expected = int(same == [1, 1])
        pair(same, expected)
        individual = rows[f"current-edge-{index:03d}"]
        require(type(individual["index"]) is int and individual["index"] == index, "edge mismatch")
        pair(individual["same"], expected)
    require(len(matches) == 1, "ambiguous resolved edge")
    geometry = rows["resolved-edge"]["geometry"]
    data = geometry["parameter_data"]
    require(geometry["kind"] == "edge" and geometry["curve_kind"] == "line"
            and data["coordinate_system"] == "part-model", "wrong edge geometry")
    vector(data["start_point_mm"], (-5, -3, 3))
    vector(data["end_point_mm"], (7, -3, 3))
    pair(rows["view-after-reverse"]["same"])
    for name in rows:
        if name.startswith(("drawing-before-attachment-", "drawing-after-attachment-")):
            require(name == "drawing-before-attachment-0" or name.startswith("drawing-after-attachment-0-"),
                    "extra attachment")
    for target in ("view", "model"):
        pair(rows["drawing-before-attachment-0"][target])
        for direction in ("forward", "reverse"):
            checked(rows[f"drawing-after-attachment-0-{target}-{direction}"], 1)
    for phase in ("before", "after"):
        checked(rows[f"drawing-{phase}-override"], False)
    before = rows["drawing-before-value"]
    require(before["type"] == "float" and before["value_m"] == .010, "wrong initial dimension")
    checked(rows["drawing-after-value"], .012)
    status = rows["width-change-return"]["status"]
    require(type(status) is int and status == 0 and rows["part-rebuild"]["value"] is True
            and rows["drawing-rebuild"]["value"] is True, "change or rebuild failed")
    vector(rows["width-after-add"]["bounds_mm"], (-5, 5, -3, 3))
    vector(rows["width-after-change"]["bounds_mm"], (-5, 7, -3, 3))
    require(rows["width-after-change"]["value_m"] == .012, "wrong model width")
    return dict(width_mm=[10, 12], current_edge_index=matches[0], old_handle_same=False,
                saved=False, native_acceptance=False)


def check_prompt(before, disabled, restored):
    require(before["original"] is True and before["current"] is True
            and before["current_type"] == "bool" and disabled["value"] is False
            and disabled["type"] == "bool" and restored["original"] is True
            and restored["value"] is True and restored["type"] == "bool"
            and restored["verified"] is True and restored["errors"] == [],
            "missing confirmation of prompt restoration")


def replay_archive(path):
    import json
    import zipfile

    prefix = "receipt/direct-d9-rebind/"
    with zipfile.ZipFile(path) as archive:
        rows = {}
        for name in archive.namelist():
            if name.startswith(prefix) and name.endswith(".json"):
                key = name[len(prefix):-5]
                require(key not in rows, "duplicate receipt")
                rows[key] = json.loads(archive.read(name))
    for scope in ("model", "drawing"):
        check_prompt(*(rows[f"{scope}-prompt/prompt-{suffix}"]
                       for suffix in ("before-dimension", "disabled", "restored")))
    result = replay_follow(rows)
    result["prompts_restored"] = True
    return result


if __name__ == "__main__":
    import json
    import sys

    print(json.dumps(replay_archive(sys.argv[1])))
