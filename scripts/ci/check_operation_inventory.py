"""Compare an extracted native smoke artifact with the #1077 inventory column."""
import argparse
from collections import defaultdict
import json
from pathlib import Path


def successes(root):
    found = defaultdict(set)
    for path in root.rglob("*.json"):
        try:
            report = json.loads(path.read_text(encoding="utf-8-sig"))
        except ValueError:
            continue
        if (not isinstance(report, dict) or report.get("state") != "completed"
                or report.get("success") is not True or report.get("cleanup_errors")
                or not isinstance(report.get("events"), list)):
            continue
        for event in report["events"]:
            if event.get("state") != "completed":
                continue
            if event.get("transport") == "protocol":
                response = event.get("response") or {}
                result = response.get("result") or {}
                if response.get("success") is not True or result.get("action") != event.get("operation"):
                    continue
                route = "协议"
            else:
                if event.get("returncode") != 0 or "swcli" not in event.get("command", []):
                    continue
                result = event.get("result") or {}
                route = "CLI"
            if result.get("ok") is True and result.get("action"):
                found[result["action"]].add(route)
    return dict(found)


def check(root):
    inventory = Path(__file__).resolve().parents[2] / "docs/operations.zh-CN.md"
    expected = {}
    for line in inventory.read_text(encoding="utf-8").splitlines():
        if line.startswith("| `"):
            cells = line.split("|")
            if cells[5].strip() != "—":
                expected[cells[1].strip(" `")] = set(cells[5].strip().split("、"))
    observed = successes(root)
    diff = sorted(key for key in expected.keys() | observed.keys()
                  if expected.get(key) != observed.get(key))
    if diff or not expected:
        raise ValueError(f"inventory mismatch: {diff}")
    return len(observed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    print(check(parser.parse_args().root))
