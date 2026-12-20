"""Replay variable previews and rejected baselines without starting CAD."""
import math
from pathlib import Path
import sys

from check_parametric_diagnostics import records, require
from swcli.parametric_edits import PREVIEW
from swcli.result_schemas import validate_operation_result

PLATE = "731f97e7a24a2e50c44ede92179aab84c6040f79ac29ee057c85c9f3af339094"
MULTI = "ac6626ea3e93ea675e7675af5175eb86cda6d2665b7d1f787880af66e11b2281"
LOFT = "2cf089d092cbcfb68aa6362f49ade83df4dc5ebe11a158d8496656d0a72766b6"


def verify(folder):
    _, setup = records(folder, "trialplate03", "fdf61ac97f275e96104eb61debcd30203794f562c27f7dc77ff2d192f10072ae", 0)
    require(dict(closed=PLATE, source=MULTI) in setup, "unexpected single configuration fixture")
    for name, sha, source, reason in (
        ("preview01", "1b79c70cef66b8164039be956fb5f7281fbde2bcb32891baf5f15849c79b7d9f",
         LOFT, "intersection larger than its source solid"),
        ("preview02", "33449399750bb3f4f502b244310fba3722434baf938562797b0304e8aa55dd1b",
         MULTI, "exactly one active named configuration"),
    ):
        _, events = records(folder, name, sha, 1)
        reply, = (e["response"] for e in events if "response" in e)
        require(not reply["ok"] and not reply["copy_attempted"] and reason in reply["error"]["message"]
                and dict(closed=source, source=source) in events, "unexpected baseline failure")

    area = 400 - 28.5 * math.pi
    for name, sha, target in (
        ("preview03", "0d2e6e71c25459535012ed89ad617672e7dbc1e78384437267cda1369ebbee6f", 12),
        ("preview04", "034285aed594e94f98df278cc2feade18f936e87facfbd678876d36aa7b7554b", 8),
    ):
        _, events = records(folder, name, sha, 0)
        opened, = (e["opened"]["open_mode"] for e in events if "opened" in e)
        require(opened["actual_read_only"] and opened["actual"] == "resolved" and not opened["view_only"],
                "source mode")
        plan, = (e["plan"] for e in events if "plan" in e)
        require(plan["changes"] == [dict(name="depth", expected='"depth"= 10', value=target)], "plan")
        reply, = (e["response"] for e in events if "response" in e)
        validate_operation_result(PREVIEW, reply)
        require(reply["ok"] and reply["source_sha256"] == PLATE and reply["completed"] == ["depth", "ForceRebuild3"]
                and reply["document"]["update_stamp"] == 341 and not reply["document"]["modified"], "receipt")
        expected = [max(0, target-10)*area, max(0, 10-target)*area, (target-10)*area, 180+min(10,target)*area]
        measured = [reply[k] for k in ("added_mm3", "removed_mm3", "net_mm3", "intersection_mm3")]
        require(math.dist(measured, expected) < 1e-5, "volume change")
        if target == 8:
            refusal, = (e["refusal"] for e in events if "refusal" in e)
            validate_operation_result(PREVIEW, refusal)
            require(not refusal["ok"] and refusal["discarded"] and refusal["source_unchanged"]
                    and not refusal["copy_attempted"] and not refusal["cleanup_errors"]
                    and refusal["document"]["document_id"] == reply["document"]["document_id"]
                    and "expression or value changed" in refusal["error"]["message"], "stale variable")
        require(dict(stamp=341, final=341, dirty=False) in events and dict(closed=PLATE, source=PLATE) in events
                and {"business": True} in events and events[-1] == {"complete": True}, "source or exit")
    print("Verified both volume changes, stale expression refusal and two retained baseline failures")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
