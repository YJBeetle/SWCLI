"""Replay the occluded assembly drawing and real equation-controlled edits."""
from math import dist
from pathlib import Path, PureWindowsPath
import sys

from check_linked_partial import check_calls, projection
from check_linked_reopen import independent, readonly
from check_width_series import PART, digest, read, read_run, require, saved
from swcli.hosts.drawing_visibility import visible_edge_indices


def compare_arcs(writer, reader):
    original = projection(writer, True)
    reopened = projection(reader, True)
    require(all(dist(a, b) < 1e-9 for a, b in zip(original, reopened)), "reopened arc drift")
    for frame in (writer, reader):
        free = frame["free"]
        require(type(free) is int and free in (0, 1) and len(frame["matrices"]) == 2
                and dist(frame["matrices"][free],
                         [1, 0, 0, 0, 1, 0, 0, 0, 1, .006, 0, .025, 1, 0, 0, 0]) < 1e-9
                and dist(frame["matrices"][1-free],
                         [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, -.005, 1, 0, 0, 0]) < 1e-9,
                "different cylinder poses")


def drawing(folder):
    w, original = read_run(folder / "projectclipwrite01.zip", "project")
    r, reopened = read_run(folder / "projectclipread02.zip", "project")
    independent(w, r)
    files = ["cylinder.SLDPRT", "moved.SLDASM", "moved.SLDDRW"]
    sums = {n: digest(original[n]) for n in files}
    require(sums == read(original, "hashes") == read(reopened, "hashes") == read(reopened, "closed"),
            "drawing or dependency changed")
    require([row["file"] for row in r if "opened" in row] == files, "dependencies")
    for row in r:
        if "opened" in row:
            readonly(row["opened"])
    for key, name in zip(("saved", "drwsaved"), files[1:]):
        result = read(original, key)
        saved(result)
        require(result["document_after"]["modified"] is False
                and result["document_after"]["path"] == result["document"]["path"]
                and PureWindowsPath(result["document_after"]["path"]).name == name, "save target")
    reader_pose = read(reopened, "partial-pose")
    # The polyline objects are not proven drawing-edge identities. Resolve
    # the original references against the independent visible edge census.
    require("issue" not in reader_pose and "matches" in reader_pose, "missing diagnostic")
    compare_arcs(read(original, "partial-pose"), reader_pose)
    groups = read(original, "edge-map")
    require(original["edge-map.json"] == reopened["edge-map.json"] and len(groups) == 2,
            "different original references")
    expected = []
    for group in groups:
        edge, = group["edges"]
        require(all(bytes.fromhex(edge[k]) for k in ("asm", "drawing")), "empty reference")
        expected.append((group["name"], edge["owner"]))
    names = [m["name"] for m in read(original, "baseline-instances")["models"]]
    require(sorted(names) == sorted(owner for _, owner in expected), "wrong instances")
    for events, archive in ((w, original), (r, reopened)):
        indices = visible_edge_indices(expected, read(archive, "partial")["proof"], names)
        require([list(indices)] == [row["mapping"] for row in events if "mapping" in row], "mapping")


def check_solution(state, width):
    require(type(state[0]) is int and state[1] is True and
            dist(state[2], [5-width, 5, -3, .75*width-3]) < 1e-6, "height did not follow width")


def equation(folder, case):
    events, files = read_run(folder / ("linkedguard"+case+"01.zip"), "linkedguard")
    require(digest(files[PART]) == "5901d089be9d5248335072366b144816fb9cb8832a104310134dbc2031924073",
            "changed rectangle")
    plan = read(files, "good", "dimension.discover-rectangle")
    final = read(files, "inspect", "dimension.inspect")
    require(plan["ok"] and plan["preflight"] == dict(target_width_mm=12, target_height_mm=10,
                                                     solver_verified=False), "initial targets")
    width, height = (plan["dimensions"][role] for role in ("width", "height"))
    w, h = ("@".join(dim["native_name"].split("@")[:2]) for dim in (width, height))
    expression = f'"{h}" = "{w}" * 3 / 4'
    added, = [x for x in events if "expr" in x]
    solved, = [x for x in events if "linked" in x]
    require(added == dict(expr=expression, index=0, status=0) and solved["expression"] == expression,
            "wrong equation")
    pid = events[0]["pid"]
    if case == "between":
        first = read(files, "width", "dimension.set")
        require(first["ok"] and first["dimension"]["dimension_id"] == width["dimension_id"]
                and dist(first["geometry_verification"]["actual"]["bounds_mm"], [-7, -3, 5, 5]) < 1e-6,
                "initial edit")
        check_calls(read(files, "width-calls"), "width", pid, True)
        check_calls(read(files, "height-calls"), "height", pid, False)
        before = solved["linked"]
        refused = read(files, "height", "dimension.set")
        require(refused["dimension"]["dimension_id"] == height["dimension_id"]
                and refused["value_mm"] == 10 and refused["before"]["equation_control"]["controlled"]
                and not refused.get("modification_may_have_happened"), "unproven rejection")
    else:
        check_solution(solved["linked"], 11)
        require(events[4]["status"] == 0 and events[4]["expression"] == expression, "upstream edit")
        before = events[4]["upstream"]
        refused = read(files, "refusal", "dimension.discover-rectangle")
        require("preflight" not in refused and set(refused["dimensions"]) == {"width", "height"}
                and all("dimension_id" not in d for d in refused["dimensions"].values())
                and refused["observation"]["unchanged"], "partial plan published")
        calls = read(files, "plan-calls")
        require(calls[0]["phase"] == "begin" and calls[-1]["phase"] == "end"
                and all(x["request_id"] == "plan" and x["worker_pid"] == pid
                        and x["operation"] == "dimension.discover-rectangle"
                        and x["call"] not in ("Dimension.SetSystemValue3", "EditRebuild3") for x in calls),
                "unexpected write")
    check_solution(before, 12)
    require(not refused["ok"] and refused["error"]["type"] == "DimensionExternallyControlled"
            and events[5]["after"] == before and final["ok"]
            and final["dimension"]["dimension_id"] == height["dimension_id"]
            and abs(final["dimension"]["value"] - 9) < 1e-6
            and final["equation_control"] == dict(controlled=True, equation_indices=[0]),
            "unexpected postcondition")
    for result in (refused, final):
        require(result["document"]["update_stamp"] == before[0]
                and result["document"]["document_id"] == plan["document"]["document_id"]
                and result["sketch_id"] == plan["sketch_id"] and result["session_id"] == plan["session_id"],
                "changed context")


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    drawing(directory)
    for scenario in ("between", "upstream"):
        equation(directory, scenario)
    print("Verified independent occlusion reopen and both equation controls.")
