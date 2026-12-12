"""One generated three-sheet drawing, three public frontends, no save or rebuild."""

import hashlib
import sys


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def run(client, output):
    path = output / "drawing-3.SLDDRW"
    original = digest(path)
    report = {"sha256": original}
    opened = client.cli("sheet-open", "document", "open", str(path), "--read-only")
    doc = opened["document"]
    document_id = doc["document_id"]
    target = ("--document", document_id)
    lease = None
    try:
        require(doc["type"] == 3 and doc["active"] and not doc["modified"]
                and path.samefile(doc["path"]) and opened["api_errors"] == 0 and opened["read_only"],
                "drawing fixture open differs")
        stamp = doc["update_stamp"]
        context = dict(document_id=document_id, expected_update_stamp=stamp)
        guard = (*target, "--if-update-stamp", str(stamp))
        inventory = client.cli("sheet-list", "drawing", "sheet", "list", *guard)
        names = report["sheet_names"] = inventory["sheet_names"]
        require(len(names) == 3 and names[1:] == ["定位-2", "Review-3"], "native order differs")

        def check(value, current, changed=None):
            require(value["ok"] and value["sheet_names"] == names and value["current_sheet"] == current
                    and value["update_stamp"] == stamp and value["read_only"]
                    and value["document"]["document_id"] == document_id and value["document"]["active"]
                    and not value["document"]["modified"], "invalid sheet receipt")
            if changed is not None:
                require(value["changed"] is changed and value["mutation"] == {
                    "attempted": changed, "may_have_changed": changed}, "unexpected activation count")

        check(inventory, names[1])
        check(client.sdk("sheet-current", "drawing.sheet.current", {}, **context), names[1])
        lease = client.cli("sheet-lease", "document", "lease", "acquire", *target,
                           "--ttl-seconds", "600")["lease"]["lease_id"]
        writes = dict(context, lease_id=lease)
        for label, expected, token in (("stamp", names[1], stamp + 1), ("current", names[0], stamp)):
            refused = client.cli("sheet-stale-" + label, "drawing", "sheet", "activate", names[2],
                                 "--if-current-sheet", expected, *target, "--if-update-stamp", str(token),
                                 "--lease", lease, expected=1)
            require(refused["ok"] is False, "stale sheet request succeeded")
            if label == "stamp":
                require(refused["error"]["type"] == "DocumentUpdateConflict", "unexpected stamp refusal")
            else:
                require(refused["mutation"] == {"attempted": False, "may_have_changed": False}
                        and "expected_current_sheet" in refused["error"]["message"], "unexpected current refusal")
            report[label + "_refusal"] = refused["error"]

        check(client.mcp("sheet-before", "drawing.sheet.list", {}, **context), names[1])
        change = client.cli("sheet-switch", "drawing", "sheet", "activate", names[2],
                            "--if-current-sheet", names[1], *guard, "--lease", lease)
        check(change, names[2], True)
        check(client.mcp("sheet-noop", "drawing.sheet.activate",
                         dict(sheet=names[2], expected_current_sheet=names[2]), **writes), names[2], False)
        check(client.sdk("sheet-restore", "drawing.sheet.activate",
                         dict(sheet=names[1], expected_current_sheet=names[2]), **writes), names[1], True)
        check(client.cli("sheet-restored", "drawing", "sheet", "current", *guard), names[1])
        report["current_sequence"] = [names[1], names[2], names[2], names[1]]
    finally:
        options = ("--lease", lease) if lease is not None else ()
        primary = sys.exc_info()[1]
        try:
            closed = client.cli("sheet-close", "document", "close", *target, *options)
            require(closed["closed"] and not closed["discard"], "clean close failed")
        except Exception as cleanup:
            if primary is None:
                raise
            print(f"sheet-close secondary failure: {cleanup}", file=sys.stderr)
    require(client.cli("sheet-empty", "document", "list")["count"] == 0, "open documents remain")
    require(digest(path) == original, "drawing file changed")
    return report
