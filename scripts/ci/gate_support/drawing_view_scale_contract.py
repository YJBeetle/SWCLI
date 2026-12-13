"""Fixed generated-plate experiment. No input paths, targets or poses from clients."""
import os
from pathlib import Path
import re

PART = "drilled-plate.SLDPRT"
DRAWING = "drilled-plate.SLDDRW"
SCALED = "drilled-plate-right-1to1.SLDDRW"
IMAGE = "911309f7494e806f22914bab40aa65531c01b45888ec482ac555fbd8b4f0a18b"
TEMPLATE = "8662d4f8719a39fb18ebdc9e1cf363a71162c1c0c6d660db5ce04fe118d25783"
REFUSAL = "aligned three-view dependency graph blocks scale"


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def hosted_root(env=os.environ):
    ref = env["GITHUB_REF"]
    require(env["GITHUB_EVENT_NAME"] == "workflow_dispatch" and env["RUNNER_ARCH"] == "X64"
            and env["RUNNER_OS"] == "Windows" and env["RUNNER_ENVIRONMENT"] == "github-hosted"
            and env["GITHUB_REPOSITORY"] == "YJBeetle/SWCLI" and ref.startswith("refs/heads/")
            and env["GITHUB_WORKFLOW_REF"] == "YJBeetle/SWCLI/.github/workflows/ci.yml@" + ref
            and re.fullmatch("[a-f0-9]{40}", env["GITHUB_SHA"])
            and env["GITHUB_WORKFLOW_SHA"] == env["GITHUB_SHA"]
            and env["GITHUB_RUN_ATTEMPT"] == "1" and env["GITHUB_RUN_ID"].isdigit()
            and env["SWCLI_NATIVE_PROFILE"] == "full", "unexpected hosted profile")
    return Path(env["RUNNER_TEMP"]).resolve(strict=True) / "v03-view-scale"


def generated_view(creation, proof):
    original, = creation["views"]
    observed, = proof["snapshot"]["views"]
    for key in ("name", "configuration", "role", "path", "coordinate_system", "unit"):
        require(observed[key] == original[key], "reader differs from generated view")
    require(creation["sheet"] == proof["snapshot"]["sheet"], "generated sheet changed")
    geometry({"sheet": creation["sheet"], "views": [{**observed, **original}]}, False)


def refusal(proof):
    rows = proof["snapshot"]["views"]
    front, = [r for r in rows if r["role"] == "front"]
    require(len(rows) == 3 and front["dependent_count"] == 2 and front["base"] is None
            and {r["role"] for r in rows} == {"front", "right", "top"}
            and len(proof["targets"]) == 6, "missing three-view control")
    for row, target in zip(rows, proof["targets"][1::2]):
        reason = "dependent-views" if row is front else "derived-or-unsupported"
        require((row is front or row["base"] == front["name"]) and row["alignment"] != 0
                and target["view"] == row["name"] and reason in target["blocked_by"]
                and "alignment" in target["blocked_by"], "expected scale dependency refusal")


def geometry(frame, scaled):
    """Projection of the same 8 x 30 mm right silhouette, with a 4.2 mm A4 border."""
    sheet = frame["sheet"]
    require(sheet["properties"] == [6, 13, 2, 1, 0, .297, .210, 1]
            and sheet["format_available"] is False and sheet["format_path"] in ("", "*.drt")
            and sheet["projection"] == "third-angle", "unexpected sheet")
    row, = frame["views"]
    s = 1. if scaled else 2.
    require(row["role"] == "right" and row["native_type"] == 7 and row["base"] is None
            and row["position_locked"] is False and row["alignment"] == row["dependent_count"] == 0
            and row["use_parent_scale"] is False and row["use_sheet_scale"] is (not scaled)
            and type(row["scale_decimal"]) in (float, int) and row["scale_decimal"] == s,
            "view constraints or scale changed")
    x, y = .1485, .125
    dx, dy = .004*s + .0042, .015*s + .0042
    expected = {"scale": [s, 1.], "position": [x, y], "outline": [x-dx, y-dy, x+dx, y+dy],
                "transform": [0,0,1,0,1,0,-1,0,0,x+.004*s,y,0,s,0,0,0]}
    for key, values in expected.items():
        require(len(row[key]) == len(values) and all(
            type(a) in (int, float) and abs(a-b) <= (0 if key == "scale" else 1e-8)
            for a, b in zip(row[key], values)), "unexpected " + key)


def trace_scale(calls, counts, *, writing):
    reads = 3 if writing else 2
    for member in ("PositionLocked", "GetAlignment", "ScaleDecimal", "UseParentScale",
                   "UseSheetScale", "ScaleRatio", "Position", "GetBaseView"):
        before = member in ("UseSheetScale", "PositionLocked", "GetBaseView", "UseParentScale", "GetAlignment")
        after = member in ("UseSheetScale", "UseParentScale", "ScaleDecimal")
        require(counts["read", member] == reads + (int(before) + int(after) if writing else 0), member)
    inventory = [("view-preflight", "GetDependentViewCount"), ("view-move", "GetOLEObjectCount")]
    sequence = [("document-open", "SldWorks.OpenDoc7")]*2 + inventory*2
    if writing:
        sequence += [("view-scale", "GetDependentViewCount"), ("view-scale", "ScaleDecimal.put"),
                     ("drawing", "EditRebuild3"), ("read", "EditRebuild3")] + inventory + [
                     ("native-save-as", "IModelDocExtension.SaveAs3")]
    selected = [pair for pair in calls if pair in inventory or pair == ("view-scale", "GetDependentViewCount")
                or pair[1] == "SldWorks.OpenDoc7"
                or re.search(r"SaveAs|^Save[0-9]*$|SetPosition|SetScale|ActivateSheet|Rebuild3|\.(?:put|set)$", pair[1])]
    require(selected == sequence, "scale write or inventory order")
    if writing:
        rebuild = calls.index(("read", "EditRebuild3"))
        end = calls.index(("native-save-as", "IModelDocExtension.SaveAs3"))
        for member in ("UseSheetScale", "UseParentScale", "ScaleDecimal"):
            require(calls[rebuild+1:end].count(("read", member)) == 2,
                    "missing post-rebuild readback: " + member)
