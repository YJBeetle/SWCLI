"""Offline evidence checks for variable chains and suppressed sketch relations."""
import math
from pathlib import Path
import sys

from check_parametric_diagnostics import records, require
from check_parametric_edits import transport
from swcli.result_schemas import validate_operation_result


ARCHIVES = {
    "chain01": "5b1b57c3079250fa09bfd664be2c07feadd0c5bd8820631b1cad16e0de55159e",
    "hidden01": "111d3d4ea561a82dec2a4b9186da945d43c71a955338b8f31075956ac5c38cb1",
    "hidden02": "8e7430d1f5bc7c69b1a3712b0abbdb7ba9c2735c0968820537a521e2556b0bd8",
}


def verify_saved_chain(folder):
    writer, events = records(folder, "chainwrite01",
        "c032a2315e376f1b355020b56a6257c90e7ea3bcdbfd32b80d28deb2de0f0de2", 0)
    key = "b65704802140d9a0211651362bcb34550b6d47d73b02bf594d53a688721e8a20"
    require(events[-1] == {"complete": True} and {"business": True} in events and
            {"closed": key, "source": "c562da6734bdf7c1d61224a31a406dd1af888d09fe1edc9bab46308e128cc1c1"}
            in events, "writer lifecycle")
    edit, = [e["raw"] for e in events if "raw" in e]
    validate_operation_result("document.set-variables", edit)
    require(edit["ok"] and not edit["cleanup_errors"] and
            edit["completed"] == ["基数", "ForceRebuild3"], "derived edit")
    save, = [e["saved"] for e in events if "saved" in e]
    require(save["ok"] and save["api_saved"] and save["save_errors"] == save["save_warnings"] == 0
            and not save["document_after"]["modified"], "save")
    reader, evidence, results = transport(folder, "chainread01",
        "f74fcf64a29676c385b2a33b41868838a5b9cc42c88d36aa720029c7cd424694")
    opened, checked, closed = results
    mode = opened["open_mode"]
    require(reader != writer and mode["actual"] == "resolved" and mode["actual_read_only"]
            and not mode["view_only"] and not opened["document"]["modified"] and
            checked["diagnostics"]["healthy"] and checked["needs_rebuild"] == 0 and
            closed["closed"] and {"closed": key, "source": key} in evidence, "independent reopen")
    for frame in (edit["parametric"], checked["parametric"]):
        rows = frame["equations"]
        require(frame["configuration"] == "P0B" and len(rows) == 3 and
                all(r["global_variable"] and r["configuration_option"] == 2 for r in rows) and
                {tuple(side.strip() for side in r["expression"].split("=")): r["value"] for r in rows}
                == {('"基数"', '11'): 11, ('"middle"', '"基数" * 2'): 22, ('"span"', '"middle" + 2'): 24},
                "derived equations")
        ends = [c["endpoints_m"][1] for f in frame["features"] for c in f.get("equation_curves", [])]
        require(len(ends) == 2 and all(math.dist(a, b) <= 1e-9 for a, b in
                zip(ends, [[.024, .002, .007], [.024, .003, .008]])), "derived endpoints")


def verify(folder):
    verify_saved_chain(folder)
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
