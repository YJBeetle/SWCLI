"""Replay cross-step invariants from an extracted full native smoke run. No CAD."""
import argparse
import json
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def operations(report, case):
    require(report["success"] is True and report["state"] == "completed"
            and report["cleanup_errors"] == [] and case in report["cases"], case)
    for event in report["events"]:
        result = event.get("result") or {}
        if result.get("action") and result.get("ok") is True:
            require(event["returncode"] == 0 and result["session_id"] == report["session_id"],
                    "unbound successful operation")
            yield result


def check_exports(report):
    rows = [row for row in operations(report, "sample-exports") if row["action"] == "document.export"]
    require(len(rows) >= 2 and len({r["document"]["document_id"] for r in rows}) == 1,
            "missing repeated export of the same document")
    require(len({r["artifact"]["path"].casefold() for r in rows}) == len(rows), "duplicate output")
    for row in rows:
        require(row["api_saved"] is True and row["artifact"]["format"] == "STEP"
                and row["artifact"]["size_bytes"] > 0, "invalid STEP receipt")
    return len(rows)


def check_reopen(report, kind):
    case = {2: "generated-assembly", 3: "drawing-save-reopen"}[kind]
    rows = list(operations(report, case))
    saves = [(i, r) for i, r in enumerate(rows)
             if r["action"] == "document.save" and r["document"]["type"] == kind]
    require(len(saves) == 1, "expected one save")
    index, saved = saves[0]
    before, after = saved["document"], saved["document_after"]
    require(saved["api_saved"] is True and saved["save_errors"] == saved["save_warnings"] == 0
            and after["modified"] is False and after["path"] == before["path"] and after["path"]
            and after["type"] == kind, "save did not produce a clean document")
    old = before["document_id"]
    if kind == 2:
        require(any(r["action"] == "assembly.add-component" and r["document"]["document_id"] == old
                    and r["inserted"] is True and r["component_count_after"] == r["component_count_before"] + 1
                    for r in rows[:index]), "component not added to saved assembly")
    closed = False
    current = None
    for row in rows[index+1:]:
        doc = row.get("document") or {}
        if doc.get("path") != after["path"] or doc.get("type") != kind:
            continue
        action = row["action"]
        if action == "document.close" and row["closed"] is True:
            closed = closed or doc["document_id"] == old
            if current == doc["document_id"]:
                current = None
        elif closed and action == "document.open" and row["read_only"] is True:
            mode = row.get("open_mode")
            require(isinstance(mode, dict) and mode.get("actual_read_only") is True,
                    "native read-only access was not confirmed")
            require(doc["document_id"] != old and doc["modified"] is False, "stale or dirty reopen")
            current = doc["document_id"]
        elif action == "document.inspect" and current and doc["document_id"] == current:
            require(row["needs_rebuild"] == 0 and doc["modified"] is False, "dirty or stale inspection")
            return True
    raise ValueError("missing close and independent read-only document inspection")


def check(root):
    def load(group):
        path = root / "hidden" / "runtime-sets" / group / "modeling" / "modeling.json"
        return json.loads(path.read_text(encoding="utf-8-sig"))

    return {"step_exports": check_exports(load("exports")),
            "assembly_reopen": check_reopen(load("assemblies"), 2),
            "drawing_reopen": check_reopen(load("drawing-save"), 3)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="extracted swcli-native-smoke directory")
    print(json.dumps(check(parser.parse_args().root)))
