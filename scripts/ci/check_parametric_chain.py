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


def verify_saved_chain(folder, *, write, read, key, expected, changes,
                       source="c562da6734bdf7c1d61224a31a406dd1af888d09fe1edc9bab46308e128cc1c1",
                       coefficient=False):
    writer, events = records(folder, *write, 0)
    require(events[-1] == {"complete": True} and {"business": True} in events and
            {"closed": key, "source": source}
            in events, "writer lifecycle")
    edits = [e["raw"] for e in events if "raw" in e]
    if coefficient:
        refused, factor, edit = edits
        for outcome in (refused, factor):
            validate_operation_result("document.set-variables", outcome)
        require(not refused["ok"] and not refused["attempted"] and not refused["may_have_changed"]
                and not refused["completed"] and not refused["cleanup_errors"] and {"unchanged": True} in events
                and refused["error"]["message"] == "variable scope, expression or value changed", "stale formula")
        require(factor["ok"] and not factor["cleanup_errors"] and
                factor["completed"] == ["span", "ForceRebuild3"] and
                [r["expression"] for r in factor["parametric"]["equations"] if r["value"] == 12]
                == ['"span"= 1.5 * "总量" / ("上限" - "基数")'], "coefficient edit")
        require([e["ends"] for e in events if "ends" in e] ==
                [[[x, .002, .007], [x, .003, .008]] for x in (.010, .012, .015)], "dependency preserved")
    elif len(changes) == 2:
        refused, edit = edits
        validate_operation_result("document.set-variables", refused)
        require(not refused["ok"] and not refused["attempted"] and not refused["may_have_changed"]
                and not refused["completed"] and not refused["cleanup_errors"] and {"unchanged": True} in events
                and refused["error"]["message"] == "invalid derived operand", "intermediate zero")
    else:
        edit, = edits
    validate_operation_result("document.set-variables", edit)
    require(edit["ok"] and not edit["cleanup_errors"] and
            edit["completed"] == changes + ["ForceRebuild3"], "derived edit")
    save, = [e["saved"] for e in events if "saved" in e]
    require(save["ok"] and save["api_saved"] and save["save_errors"] == save["save_warnings"] == 0
            and not save["document_after"]["modified"], "save")
    reader, evidence, results = transport(folder, *read)
    x = next(v for (lhs, _), v in expected.items() if lhs == '"span"') / 1000
    opened, checked, closed = results
    mode = opened["open_mode"]
    require(reader != writer and mode["actual"] == "resolved" and mode["actual_read_only"]
            and not mode["view_only"] and not opened["document"]["modified"] and
            checked["diagnostics"]["healthy"] and checked["needs_rebuild"] == 0 and
            closed["closed"] and {"closed": key, "source": key} in evidence, "independent reopen")
    for frame in (edit["parametric"], checked["parametric"]):
        rows = frame["equations"]
        require(frame["configuration"] == "P0B" and len(rows) == len(expected) and
                all(r["global_variable"] and r["configuration_option"] == 2 for r in rows) and
                {tuple(side.strip() for side in r["expression"].split("=")): r["value"] for r in rows}
                == expected,
                "derived equations")
        ends = [c["endpoints_m"][1] for f in frame["features"] for c in f.get("equation_curves", [])]
        require(len(ends) == 2 and all(math.dist(a, b) <= 1e-9 for a, b in
                zip(ends, [[x, .002, .007], [x, .003, .008]])), "derived endpoints")


def verify(folder):
    verify_saved_chain(folder, changes=["总量"], coefficient=True,
        source="4ea1fdb798b422397249245b048ab1caa83b797421e693701e64ea2b4251f129",
        write=("coeff01", "32da760bf24f5e24c74c4590123b3dfa652d73c6a3676d26710409b74dd6cf06"),
        read=("coeffread01", "aecb79b644b93298d2b0b55565dd3db858d26acf9c64fffd327979be5b7533c1"),
        key="1c08582458d99548c9267bb89cab320b5c31dedc8b5bc863be26db430ac136bf",
        expected={('"基数"', '11'): 11, ('"上限"', '15'): 15, ('"总量"', '40'): 40,
                  ('"span"', '1.5 * "总量" / ("上限" - "基数")'): 15})
    verify_saved_chain(folder, changes=["上限", "基数"],
        write=("compound01", "76599367f0217d2e9bf866adf2dace8805b1d3631d0126517235816bb98226d6"),
        read=("compoundread01", "8ff37f8d44e3e4b9820c9096c87da7798b10e93b1048b5abeaeae117ebda39d5"),
        key="4ea1fdb798b422397249245b048ab1caa83b797421e693701e64ea2b4251f129",
        expected={('"基数"', '11'): 11, ('"上限"', '15'): 15, ('"总量"', '32'): 32,
                  ('"span"', '1.25 * "总量" / ("上限" - "基数")'): 10})
    verify_saved_chain(folder, changes=["基数"],
        write=("chainwrite01", "c032a2315e376f1b355020b56a6257c90e7ea3bcdbfd32b80d28deb2de0f0de2"),
        read=("chainread01", "f74fcf64a29676c385b2a33b41868838a5b9cc42c88d36aa720029c7cd424694"),
        key="b65704802140d9a0211651362bcb34550b6d47d73b02bf594d53a688721e8a20",
        expected={('"基数"', '11'): 11, ('"middle"', '"基数" * 2'): 22, ('"span"', '"middle" + 2'): 24})
    verify_saved_chain(folder, changes=["上限", "基数"],
        write=("ratio01", "db8562a1a7a7b42e26ffdaffb13fff4bfa7e69f4297333447438ceadba5d0839"),
        read=("ratioread01", "af64160cf0d9af2ef0e4af5ab77ecba50fd707271a2f703009eb9500496e55b1"),
        key="2f7ed9660500f6ddef44636faef248ac74b5335d3d373e6e608b8c5bc3f66663",
        expected={('"基数"', '11'): 11, ('"上限"', '15'): 15, ('"总量"', '40'): 40,
                  ('"差值"', '"上限" - "基数"'): 4, ('"span"', '"总量" / "差值"'): 10})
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
