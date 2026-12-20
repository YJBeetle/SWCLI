"""Verify explicit variable replay on a disposable part and two stale-plan refusals."""
import math
from pathlib import Path
import sys

from check_parametric_diagnostics import records, require
from check_variable_preview import PLATE
from swcli.parametric_edits import PREVIEW, VARIABLES
from swcli.result_schemas import validate_operation_result


def single(events, key):
    value, = (e[key] for e in events if key in e)
    return value


def verify(folder):
    for conflict, name, digest in (
        (False, "slotapply01", "7529b0eebfffd4ccdfbfadd1a5a8a32dda46030839362e9f0dae15d8ff6d563c"),
        (True, "slotconflict01", "846d78aab1c885c674ea35552867e8d71a15080b38768803ef8475591788f43b"),
    ):
        _, events = records(folder, name, digest, 0)
        require(dict(closed=PLATE, source=PLATE) in events and {"business": True} in events
                and events[-1] == {"complete": True}, "source or exit")
        opened, reopened = single(events, "opened"), single(events, "reopened")
        require(opened["path"] == reopened["path"], "different part")
        for event, readonly in ((opened, True), (reopened, False)):
            mode = event["open_mode"]
            require(mode["actual_read_only"] is readonly and mode["actual"] == "resolved"
                    and not mode["view_only"] and not event["document"]["modified"], "unexpected open mode")
        preview, edit = single(events, "response"), single(events, "edited")
        validate_operation_result(PREVIEW, preview)
        validate_operation_result(VARIABLES, edit)
        require(preview["ok"] and preview["source_unchanged"] and preview["discarded"]
                and preview["source_sha256"] == PLATE and edit["ok"] and edit["attempted"]
                and edit["completed"] == preview["completed"] == ["depth", "ForceRebuild3"]
                and edit["document"]["document_id"] != preview["document"]["document_id"], "bad replay")
        plan = single(events, "plan")
        require(plan["changes"] == [dict(name="depth", expected='"depth"= 10', value=8)], "wrong plan")
        measurements = [e["measure"] for e in events if "measure" in e]
        require(len(measurements) == (4 if conflict else 2), "missing measurement")
        for result in measurements:
            validate_operation_result("document.measure", result)
            require(result["ok"] and result["document"]["document_id"] == edit["document"]["document_id"],
                    "measurement scope")
        before = measurements[0]["metrics"]["volume_mm3"]
        delta = 2 * (400 - 28.5 * math.pi)
        require(abs(preview["net_mm3"] + delta) < 1e-5, "preview delta")
        for measurement in measurements[1:]:
            require(abs(measurement["metrics"]["volume_mm3"] - before - (delta if conflict else -delta)) < 1e-5
                    and measurement["document"]["update_stamp"] == 362, "unexpected edit or extra write")
        if conflict:
            require(single(events, "intervening") == dict(plan, changes=[dict(plan["changes"][0], value=12)]),
                    "unexpected intervening edit")
            stale, refreshed = [e for e in events if "expected" in e]
            require(stale["expected"] == 341 and stale["raised"] == "DocumentUpdateConflict", "old stamp")
            refusal = refreshed["rejected"]
            validate_operation_result(VARIABLES, refusal)
            require(refreshed["expected"] == 362 and not refusal["ok"] and not refusal["attempted"]
                    and not refusal["may_have_changed"] and not refusal["completed"]
                    and refusal["error"]["message"] == "variable scope, expression or value changed", "old value")
    print("Verified explicit replay, stale stamp and changed variable on reopened parts.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
