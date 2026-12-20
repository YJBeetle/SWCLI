"""Verify the fixed twelve-degree guide variable change through the public SDK."""

import argparse
import json
import math
from pathlib import Path
import shutil

from swcli import guide_twelfth
from swcli.parametric_edits import LITERAL
from swcli.sdk import Client

from verify_hub_sdk import digest, require

SOURCE = "03394437c5dd659e28ab3a8f7f5006802cd811ce8e8098ef231949331e540464"
CHANGE = dict(name="bulge", expected='"bulge"= 2', value=1.5)
TAIL = ["3DProfileFeature", "BlendCut", "3DProfileFeature", "CirPattern"]


def point_m(t, bulge):
    bend = t*(1-t)
    return [(2.7 + bulge*bend*(1-.03*(4*bend)**5))/1000, .03*t, 0.]


def inspect_frame(result, bulge, stamp):
    frame, diagnostics = result["parametric"], result["diagnostics"]
    require(frame["scope"] == "tree_end" and frame["first_rolled_back_index"] is None
            and frame["update_stamp"] == stamp and result["needs_rebuild"] == 0
            and diagnostics["healthy"] and not diagnostics["truncated"], "unhealthy or incomplete tree")
    tail = frame["features"][-4:]
    require([row["kind"] for row in tail] == TAIL
            and all(not (row["rolled_back"] or row["suppressed"]) for row in tail)
            and sum(len(row.get("equation_curves", [])) for row in frame["features"]) == 1,
            "unexpected guide or dependent features")
    curve, = tail[0]["equation_curves"]
    variable, = frame["equations"]
    literal = LITERAL.fullmatch(variable["expression"])
    require(literal is not None and literal[1] == "bulge" and float(literal[2]) == bulge
            and variable["value"] == bulge and variable["index"] == 0
            and variable["global_variable"] is True and variable["configuration_option"] == 2
            and (bulge != 2 or variable["expression"] == CHANGE["expected"]), "unexpected bulge literal")
    require(curve["segment_id"] == [1, 2] and curve["xyz"] == list(guide_twelfth.AFTER)
            and curve["parameter_range"] == [0, 1] and curve["locked"] == [False, False]
            and not curve["angle_range"] and curve["rotation_and_offsets"] == [0, 0, 0]
            and math.isfinite(curve["length_m"]) and curve["length_m"] > 0, "wrong guide readback")
    endpoints = curve["endpoints_m"]
    require(len(endpoints) == 2 and all(
        math.dist(p, point_m(i, bulge)) <= guide_twelfth.END_M for i, p in enumerate(endpoints)), "guide endpoints")
    a, b, c = curve["domain_quartiles_m"]
    require(0 < a[1] < b[1] < c[1] < .03 and all(
        math.dist(p, point_m(p[1]/.03, bulge)) <= guide_twelfth.INTERIOR_M for p in (a, b, c)),
        "guide interior differs from formula")
    layout = [(row["index"], row["name"], row["kind"], row["rolled_back"], row["suppressed"])
              for row in frame["features"]]
    return frame["configuration"], layout, curve["length_m"]


def ring_points(t, bulge):
    radius = 1000*point_m(t, bulge)[0]
    return [[radius*math.cos(i*math.pi/10), 30*t, radius*math.sin(i*math.pi/10)] for i in range(20)]


def verify_faces(fetch, bulge, baseline=None):
    assignment = None
    hits = []
    for station, t in enumerate((.25, .5, .75)):
        target = ring_points(t, bulge)
        opposite = ring_points(t, 1.5 if bulge == 2 else 2)
        control = opposite if baseline is None else baseline[20*station:20*(station+1)]
        for expected, is_target in ((target, True), (control, False)):
            result = fetch(expected)
            require(result["coordinate_system"] == "part-model" and result["distance_kind"] == "unsigned"
                    and result["body_count"] == 1 and result["observation"]["unchanged"]
                    and not result.get("candidates"), "unexpected nearest-point scope")
            rows = result["samples"]
            require([row["input_mm"] for row in rows] == expected and len(rows) == 20
                    and all(row["body_index"] == 0 and 0 <= row["face_index"] < 23
                            and abs(math.dist(row["input_mm"], row["point_mm"])-row["distance_mm"]) < 1e-7
                            for row in rows), "invalid nearest-point readback")
            if is_target:
                indices = [row["face_index"] for row in rows]
                require(len(set(indices)) == 20 and assignment in (None, indices)
                        and all(row["tied_faces"] == 1 and row["distance_mm"] < .01 for row in rows),
                        "wrong twenty-face assignment or target distance")
                assignment = indices
                hits.extend(row["point_mm"] for row in rows)
            else:
                require(all(row["distance_mm"] > .05 for row in rows), "obsolete radius still present")
        if baseline is not None:
            def radius(point):
                return math.hypot(point[0], point[2])

            require(all(abs((radius(new)-radius(old))-(radius(a)-radius(b))) < .02
                        for new, old, a, b in zip(hits[-20:], control, target, opposite)),
                    "wrong measured radial shift")
    return hits


def run_stage(client, path, expected_digest, record, *, source=None):
    """Copy and write once when source is provided, or verify the saved file read-only."""
    path = Path(path)
    reading = source is None
    doc = client.document

    def receive(reply):
        record(sdk=reply.raw)
        return reply.require_result()

    def binding(result, stamp, dirty):
        target = result["document"]
        require(target["document_id"] == ctx["document_id"] and target["active"]
                and target["update_stamp"] == stamp and target["modified"] is dirty
                and Path(target["path"]) == path, "document identity or state changed")

    def observe(method, dirty, **params):
        result = receive(method(**ctx, **params))
        binding(result, ctx["expected_update_stamp"], dirty)
        return result

    def frame(dirty, bulge):
        result = observe(doc.diagnose, dirty, parametric=True)
        return inspect_frame(result, bulge, ctx["expected_update_stamp"])

    def geometry(dirty, bulge, baseline=None):
        faces = observe(client.entity.list, dirty, kind="face")
        require(faces["body_count"] == 1 and faces["face_count"] == len(faces["entities"]) == 23
                and faces["observation"]["unchanged"], "expected a complete single-body face census")
        return verify_faces(lambda points: observe(client.entity.closest_points, dirty, points_mm=points),
                            bulge, baseline)

    require(path.is_absolute() and path.suffix.lower() == ".sldprt", "absolute part path required")
    require(receive(doc.list())["count"] == 0, "exclusive empty host required")
    if not reading:
        source = Path(source)
        require(source.is_absolute() and source.is_file() and not source.is_symlink()
                and expected_digest == SOURCE == digest(source), "wrong original")
        with source.open("rb") as src, path.open("xb") as dst:
            shutil.copyfileobj(src, dst)
    require(path.is_file() and not path.is_symlink() and digest(path) == expected_digest
            and (not reading or expected_digest != SOURCE), "input digest mismatch")
    opened = receive(doc.open(path=str(path), mode="resolved", read_only=reading))
    desc, mode = opened["document"], opened["open_mode"]
    require(mode["actual"] == "resolved" and mode["actual_read_only"] is reading and not mode["view_only"]
            and desc["type"] == 1 and desc["active"] and not desc["modified"] and Path(desc["path"]) == path,
            "unexpected open state")
    ctx = dict(document_id=desc["document_id"], expected_update_stamp=desc["update_stamp"])
    write = {}
    if reading:
        frame(False, 1.5)
        geometry(False, 1.5)
    else:
        before = frame(False, 2)
        baseline = geometry(False, 2)
        lease = receive(doc.lease.acquire(document_id=ctx["document_id"], ttl_seconds=240))
        write["lease_id"] = lease["lease"]["lease_id"]
        require(digest(source) == digest(path) == SOURCE, "input changed before edit")
        changed = receive(doc.set_variables(configuration=before[0], scope="all-configurations",
                                            changes=[CHANGE], **ctx, **write))
        stamp = changed["document"]["update_stamp"]
        binding(changed, stamp, True)
        require(stamp != ctx["expected_update_stamp"] and changed["attempted"] and changed["may_have_changed"]
                and changed.get("restored", True) and changed["completed"] == ["bulge", "ForceRebuild3"]
                and not changed["cleanup_errors"], "unexpected write receipt")
        after = inspect_frame(changed, 1.5, stamp)
        require(after[:2] == before[:2] and after[2] < before[2], "guide identity or length changed unexpectedly")
        ctx["expected_update_stamp"] = stamp
        require(frame(True, 1.5) == after, "independent live diagnosis disagrees with edit")
        geometry(True, 1.5, baseline)
        require(digest(source) == digest(path) == SOURCE, "input changed before save")
        saved = receive(doc.save(**ctx, **write))
        binding(saved, stamp, True)
        final = saved["document_after"]
        require(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
                and Path(final["path"]) == path and not final["modified"], "save failed")
        ctx["expected_update_stamp"] = final["update_stamp"]
        expected_digest = digest(path)
        require(expected_digest != SOURCE and path.stat().st_size > 0, "no saved change")
    require(receive(doc.close(**ctx, **write))["closed"] and receive(doc.list())["count"] == 0, "close failed")
    require(digest(path) == expected_digest and (reading or digest(source) == SOURCE), "file changed")
    return expected_digest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("path", type=Path)
    stage = parser.add_mutually_exclusive_group(required=True)
    stage.add_argument("--source", type=Path)
    stage.add_argument("--read-sha256")
    args = parser.parse_args()
    saved = run_stage(Client(endpoint=args.endpoint), args.path, SOURCE if args.source else args.read_sha256,
                      lambda **event: print(json.dumps(event), flush=True), source=args.source)
    print(json.dumps({"sha256": saved}))
