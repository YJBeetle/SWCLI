"""Offline acceptance of segmented SDK cycles on the 1.79 mm star-prism fixture."""
import math
from pathlib import Path
import sys

from check_parametric_diagnostics import require
from check_toothed_pair import stage
from swcli.assembly_motion_contract import SOLIDS, validate_reply
from toothed_pair import overlap


def verify(replies, report):
    refined = report.get("adaptive_depth") == 1
    stride = 42 if refined else 60
    count = 3 if refined else 2
    require(len(replies) == len({r["request_id"] for r in replies}) == count, "expected fresh requests")
    first = replies[0]["result"]
    context = dict(document_id=first["document"]["document_id"], expected_update_stamp=first["assembly_update_stamp"],
                   session_id=first["session_id"])
    params = {k: first[k] for k in ("part_document_id", "part_update_stamp", "moving_part_document_id",
                                    "moving_part_update_stamp", "fixed_component", "moving_component")}
    params.update(driver_gear=dict(teeth=20, axis=[0, 0, 1], phase_deg=0, pivot_mm=[0, 0, 0]),
                  follower_gear=dict(teeth=30, axis=[1, 0, 0], phase_deg=0, pivot_mm=[0, 0, 0]),
                  follower_offset_mm=1.79)
    if refined:
        params["driver_gear"]["phase_deg"] = 4.5
        params["follower_gear"]["phase_deg"] = -3
        params["adaptive_depth"] = 1
    rows, segments, errors = [], [], []
    for i, reply in enumerate(replies):
        angles = list(range(i*stride*9, min(1080, (i+1)*stride*9)+1, 9))
        validate_reply(SOLIDS, reply, dict(context, request_id=reply["request_id"],
                                           parameters=dict(params, angles_deg=angles)))
        require(reply["success"] and not reply.get("replayed"), "failed or replayed scan")
        result = reply["result"]
        require(result["document"] == first["document"] and result["placements"] == first["placements"],
                "assembly state changed")
        for placement, shift, n, volume in zip(result["placements"], ([.0092, 0, 0], [0, 0, .0142]),
                                               (30, 20), result["source_volumes_mm3"]):
            expected = [1, 0, 0, 0, 1, 0, 0, 0, 1, *shift, 1, 0, 0, 0]
            require(math.dist(placement["transform"], expected) < 1e-10, "unexpected placement")
            require(abs(volume - 2*n*(n/2+1)*(n/2-1.25)*math.sin(math.pi/n)) < 1e-5, "source volume")
        for row, angle in zip(result["samples"], result["driver_angles_deg"]):
            expected = overlap(angle, -angle*2/3, x_limits=(10.99, 12.99))
            require(bool(row["piece_count"]) == (expected > 0), "unexpected intersection state")
            errors.append(abs(row["overlap_mm3"] - expected))
        if i:
            for before, after in [(rows[-1], result["samples"][0])] + ([(rows[0], result["samples"][-1])] if i == count-1 else []):
                require(before["piece_count"] == after["piece_count"] and
                        abs(before["overlap_mm3"] - after["overlap_mm3"]) <= 1e-8, "pose repeat")
        start = max(0, len(rows)-1)
        rows.extend(result["samples"][int(i > 0):])
        segments.append(dict(request_id=reply["request_id"], first_index=start, last_index=len(rows)-1,
                             duration_ms=reply["duration_ms"]))
    require(max(errors) < 1e-8, "section integral mismatch")
    require(report["samples"] == rows and report["segments"] == segments and report["added_sample_count"] == (240 if refined else 0)
            and report["samples_per_pitch"] == 2 and report["step_deg"] == 9
            and report["continuous_clearance_verified"] is False, "cycle summary")
    if refined:
        grid = [18*i+x for i in range(60) for x in (0, 4.5, 9, 11.25, 13.5, 15.75)] + [1080]
        require(report["midpoint_probe_count"] == 120 and [row["angle_deg"] for row in rows] == grid
                and report["driver_angles_deg"] == [x+4.5 for x in grid]
                and report["follower_angles_deg"] == [-x*2/3-3 for x in grid], "unexpected refinement")
        require(report["first_hit_index"] == 3 and report["peak_index"] ==
                max(range(len(rows)), key=lambda j: rows[j]["overlap_mm3"]), "adaptive peak")
        for k, run in enumerate(report["hit_runs"]):
            j = 6*k + 2
            require(run == dict(first_index=j+1, last_index=j+3, peak_index=j+2,
                                entry_deg=grid[j:j+2], exit_deg=grid[j+3:j+5]), "hidden transition")
        require(len(report["hit_runs"]) == 60, "missing hidden runs")
        return max(errors)
    require(report["driver_angles_deg"] == list(range(0, 1081, 9))
            and report["follower_angles_deg"] == list(range(0, -721, -6)), "angle sequence")
    require(report["first_hit_index"] == 0 and
            report["peak_index"] == max(range(121), key=lambda j: rows[j]["overlap_mm3"]), "peak")
    expected_runs = [dict(first_index=j, last_index=j, peak_index=j,
                          entry_deg=[9*j-9, 9*j] if j else None,
                          exit_deg=[9*j, 9*j+9] if j != 120 else None) for j in range(0, 121, 2)]
    require(report["hit_runs"] == expected_runs, "cross-segment transition mismatch")
    return max(errors)


def check(folder, name, sha):
    _, build = stage(folder, "teeth0511", "aa72a79a05ab840801b121649385fb9ae11ab0541250fa4ccaab5bbe46be7396")
    _, events = stage(folder, name, sha)
    keys, = [e["keys"] for e in build if "keys" in e]
    require({"unchanged": keys} in events, "source hashes")
    sdk = [e["sdk"] for e in events if "sdk" in e]
    require(all(r["success"] and not r.get("replayed") for r in sdk)
            and sdk[-1]["result"]["action"] == "document.list" and sdk[-1]["result"]["count"] == 0,
            "SDK lifecycle")
    opened = [r["result"] for r in sdk if r["result"]["action"] == "document.open"]
    scans = [r for r in sdk if r["result"]["action"] == SOLIDS]
    report, = [e["cycle"] for e in events if "cycle" in e]
    error = verify(scans, report)
    first = scans[0]["result"]
    expected = {(first["document"]["document_id"], first["assembly_update_stamp"], 2),
                (first["part_document_id"], first["part_update_stamp"], 1),
                (first["moving_part_document_id"], first["moving_part_update_stamp"], 1)}
    require(len(opened) == 3 and {(r["document"]["document_id"], r["document"]["update_stamp"],
                                   r["document"]["type"]) for r in opened} == expected, "opened sources")
    after = sdk[sdk.index(scans[-1])+1]["result"]
    require(after["action"] == "document.list" and after["count"] == 3, "post-scan documents")
    originals = {r["document"]["document_id"]: r["document"] for r in opened}
    require({d["document_id"] for d in after["documents"]} == set(originals), "post-scan identities")
    for d in after["documents"]:
        require(all(d[k] == originals[d["document_id"]][k] for k in ("path", "type", "update_stamp", "modified")),
                "post-scan source drift")
    for r in opened:
        mode = r["open_mode"]
        require(mode["actual"] == "resolved" and mode["actual_read_only"] is True and mode["view_only"] is False
                and not r["document"]["modified"], "open state")
    return error


if __name__ == "__main__":
    print(check(Path(sys.argv[1]), sys.argv[2], sys.argv[3]))
