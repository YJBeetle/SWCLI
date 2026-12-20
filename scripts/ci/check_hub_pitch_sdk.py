"""Replay hub/lug SDK observations and compare each diameter edit with analytic loss."""
import math
from pathlib import Path
import sys
from unittest.mock import patch

from check_hub_sdk import stage
from verify_hub_pitch_sdk import AS_BUILT, INITIAL, FINAL, Client, require, verify

MODEL = "6e1c34b79fc99734f76866dbc445c317eda5d297f893e3d1135274eb28bb4f6c"


def geometry(rows, grid, reader=False):
    doc = rows[0]["document"]
    ctx = dict(document_id=doc["document_id"], expected_update_stamp=doc["update_stamp"])
    pending = iter(rows)

    def replay(request):
        result = next(pending)
        require(result["action"] == request["operation"], "unexpected operation")
        return result

    client = Client()
    with patch.object(client, "_dispatch", side_effect=replay):
        verify(client, ctx, lambda r: r, grid, reader=reader)
    require(next(pending, None) is None and rows[-1]["needs_rebuild"] == 0, "incomplete measurement")
    return rows[0]["metrics"]["volume_mm3"]


def check(folder):
    writer, ops = stage(folder, "hublug0503",
        "6ac4d6cd4a1bf5f8d91fd9cfb25903074c172061b4f92e96829e8da1e83017b8",
        digest_event="saved", model=MODEL)
    reader, reads = stage(folder, "hublugread0501",
        "444b81bf10914594e12f9563a276122e58ad01951559a123797d7c8285178700",
        digest_event="verified", model=MODEL)
    mode = reads[0]["open_mode"]
    require(writer != reader and mode["actual"] == "resolved" and mode["actual_read_only"]
            and not mode["view_only"] and not any(r["document"]["modified"] for r in reads)
            and ops[-1]["output"] == reads[0]["path"] and ops[-1]["api_saved"]
            and ops[-1]["save_errors"] == ops[-1]["save_warnings"] == 0, "save and reopen")
    edit, = [r for r in ops if r["action"] == "sketch.set-grid"]
    require(edit["completed_steps"] == ["width", "center_x", "height", "center_y", "diameter"]
            and math.dist(edit["original_center_mm"], [15, 3]) < 1e-6, "pitch edit")
    _, a, b, c = [i for i, r in enumerate(ops) if r["action"] == "document.measure"]
    grids = (AS_BUILT, INITIAL, FINAL)
    volumes = [geometry(ops[i:i+6], grid) for i, grid in zip((a, b, c), grids)]
    for i in (0, 1):
        loss = 2*math.pi*(grids[i+1][2]**2 - grids[i][2]**2)
        require(abs(volumes[i]-volumes[i+1]-loss) < 1e-5, "hole volume loss")
    require(abs(geometry(reads[1:], FINAL, reader=True)-volumes[-1]) < 1e-5, "reopened volume")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
