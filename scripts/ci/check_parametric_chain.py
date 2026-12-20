"""Offline evidence checks for variable chains and suppressed sketch relations."""
from pathlib import Path
import sys

from check_parametric_diagnostics import records, require
from swcli.result_schemas import validate_operation_result


ARCHIVES = {
    "chain01": "5b1b57c3079250fa09bfd664be2c07feadd0c5bd8820631b1cad16e0de55159e",
    "hidden01": "111d3d4ea561a82dec2a4b9186da945d43c71a955338b8f31075956ac5c38cb1",
    "hidden02": "8e7430d1f5bc7c69b1a3712b0abbdb7ba9c2735c0968820537a521e2556b0bd8",
}


def verify(folder):
    for name, digest in ARCHIVES.items():
        _, events = records(folder, name, digest, 0)
        require(events[-1] == {"complete": True} and {"business": True} in events, name)
        closed, = [e for e in events if "closed" in e]
        require(closed["closed"] == closed["source"] ==
                "c562da6734bdf7c1d61224a31a406dd1af888d09fe1edc9bab46308e128cc1c1", "input changed")
        edits = [e["raw"] for e in events if "raw" in e]
        for result in edits:
            validate_operation_result("document.set-variables", result)
            require(not result["cleanup_errors"], "cleanup")
        changed, refused = edits[:2]
        require(changed["ok"] and changed["completed"] == ["基数", "ForceRebuild3"], "chain edit")
        require({row["expression"].split("=")[0].strip(): row["value"]
                 for row in changed["parametric"]["equations"]} ==
                {'"基数"': 10, '"middle"': 20, '"span"': 22}, "equation values")
        points = [e["ends"] for e in events if "ends" in e]
        require(points[:2] == [[[.020, .002, .007], [.020, .003, .008]],
                              [[.022, .002, .007], [.022, .003, .008]]], "curve endpoints")
        require(not refused["ok"] and not refused["attempted"] and not refused["may_have_changed"]
                and not refused["completed"] and {"unchanged": True} in events and
                refused["error"]["message"] == "constrained or unreadable curve endpoint", "batch guard")
        if name != "chain01":
            other, = [e["other"] for e in events if "other" in e]
            require(other["configuration"] == "默认" and {"returned": True} in events and
                    [f["suppressed"] for f in other["features"] if f["kind"] == "3DProfileFeature"]
                    == [True, True], "suppressed state")
        if name == "hidden01":
            require([e["counts"] for e in events if "counts" in e] == [[0, 0], [0, 1]], "fixed point")
        if name == "hidden02":
            require(refused["document"]["update_stamp"] == other["update_stamp"]
                    and edits[2]["ok"] and edits[2]["completed"] == ["spare", "ForceRebuild3"]
                    and points[2] == points[1], "unrelated variable or suppressed guard")
    print("Variable chain and suppression evidence passed.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
