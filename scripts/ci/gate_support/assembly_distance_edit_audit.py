"""Audit J23 native-call counts; trace consistency is not native acceptance."""
from collections import Counter
import json

WRITES = {
    ("assembly-distance-edit", "DistanceMateFeatureData.Distance.set"): "edit",
    ("assembly-distance-edit", "IFeature.ModifyDefinition"): "edit",
    ("assembly-mates", "EditRebuild3"): "edit",
    ("document-save", "ModelDoc2.Save3"): "explicit-save",
}


def require(value, message):
    if not value:
        raise ValueError(message)


def audit(report, trace):
    require(report["schema"] == "j23-candidate-driver-v1" and report.get("observation_pass") is True
            and report["first_error"] is None and not report["cleanup_errors"]
            and report["native_acceptance_proven"] is False, "candidate report is not a completed observation")
    requests = report["requests"]
    require(len(set(requests.values())) == len(requests) and all(requests.values()), "request IDs alias")
    phase = report["phase"]
    require(phase in ("writer", "reader"), "unknown driver phase")
    required = ({"before", "wrong-stamp", "wrong-mate", "stale-snapshot", "edit", "repeat-old-dirty",
                 "explicit-save", "repeat-old-saved", "after-saved", "repeat-fresh"} if phase == "writer"
                else {"readonly-list", "readonly-census"})
    require(set(requests) == required, "request matrix is incomplete")
    counts, observed, order = Counter(), set(), []
    for line in trace.splitlines():
        if not line.startswith('{"event": "swcli.native-call"'):
            continue
        event = json.loads(line)
        request = event["request_id"]
        if request not in requests.values():
            continue
        observed.add(request)
        key = event["stage"], event["call"]
        name = key[1]
        dangerous = (name.endswith(".set") or any(token in name for token in
            ("ModifyDefinition", "CreateMate", "AddMate", "EditMate", "Save3", "SaveAs", "SaveSilent",
             "SetSaveFlag", "SetSuppression", "DeleteSelection", "SetTransform", "Transform2.set",
             "EditRebuild", "ForceRebuild", "Select2", "ClearSelection", "ActivateDoc")))
        if dangerous:
            require(phase == "writer" and key in WRITES and request == requests[WRITES[key]],
                    "unexpected write/repair/activation or negative request crossed boundary: " + name)
            require(event["phase"] in ("begin", "end"), "native write error event")
            counts[key, event["phase"]] += 1
            if event["phase"] == "begin":
                order.append(key)
    # All positive observations must have real native trace coverage. Early request
    # validation/lease/stamp negatives may legitimately have no native event.
    positives = ("before", "edit", "explicit-save", "after-saved") if phase == "writer" else tuple(required)
    require(all(requests[label] in observed for label in positives), "positive native trace missing")
    if phase == "writer":
        require(all(counts[key, boundary] == 1 for key in WRITES for boundary in ("begin", "end")),
                "missing, incomplete or repeated write")
        require(order == list(WRITES), "setter/modify/rebuild/save order differs")
    return dict(trace_contract_pass=True, phase=phase, native_acceptance_proven=False,
                write_counts={key[1]: counts[key, "begin"] for key in WRITES})
