"""Offline replay of recorded SDK requests and replies. Never opens CAD."""
import argparse
import json
from pathlib import Path

from swcli.sdk.contact import contact_intervals, gear_contact_intervals


def replay(rows):
    """Accept SDK cycle log records or a single explicit request and raw reply."""
    scans = {}
    cycles = {}
    for row in rows:
        if ("error" in row or "cleanup_error" in row or row.get("business", True) is not True
                or row.get("worker", 0) != 0 or row.get("code", 0) != 0
                or row.get("stop", {}).get("success", True) is not True):
            raise ValueError("failed run or cleanup in archive")
        side = row.get("side")
        if "cycle" in row:
            if side in cycles:
                raise ValueError("duplicate cycle for side")
            cycles[side] = row["cycle"]
        if "sdk" in row:
            reply = row["sdk"]
            if reply.get("success") is not True:
                raise ValueError("failed SDK call in archive")
            if reply["result"]["action"] == "assembly.scan-solids":
                scans.setdefault(side, []).append(reply)
    if not scans:
        raise ValueError("no successful solid scans")
    if cycles:
        if any("request" in row for row in rows):
            raise ValueError("mixed single and cycle requests")
        if scans.keys() != cycles.keys():
            raise ValueError("unmatched cycle or scan group")
        for side, cycle in cycles.items():
            yield dict(side=side, report=gear_contact_intervals(cycle, replies=scans[side]))
    else:
        request, = [r["request"] for r in rows if "request" in r]
        reply, = [s for group in scans.values() for s in group]
        yield dict(report=contact_intervals(reply, **request))


def run(mode, endpoint, base, record):
    if mode != "replay" or endpoint:
        raise ValueError("expected offline replay without an endpoint")
    rows = [json.loads(line) for line in (base / "status.jsonl").read_text(encoding="utf-8").splitlines()]
    for result in replay(rows):
        record(**result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path, help="directory containing a trusted status.jsonl")
    run("replay", None, parser.parse_args().base, lambda **row: print(json.dumps(row, allow_nan=False)))
