"""Exercise three installed public surfaces on generated, disjoint line constraints."""
import hashlib
import math
import sys

from swcli.result_schemas import validate_operation_result
from .public_contour import require


CREATE = "sketch.line-constraints"
INSPECT = "sketch.line-constraints-inspect"


def verified(result, name, doc, sketch=None):
    validate_operation_result(name, {k: v for k, v in result.items() if k != "request_id"})
    require(result["ok"] and result["document"]["document_id"] == doc
            and result["relation_count"] == result["constraint_status"] == 2
            and result["modification_may_have_happened"] is (name == CREATE)
            and (sketch is None or result["sketch_id"] == sketch), "constraint receipt mismatch")
    lines = {}
    for role, start, end in (("horizontal", (2, 3, 0), (12.04987562112089, 3, 0)),
                             ("vertical", (22, 13, 0), (22, 24.045361017187265, 0))):
        row = lines[role] = result[role]
        for field, expected in (("start_mm", start), ("end_mm", end)):
            require(math.dist([row[field][k] for k in "xyz"], expected) <= 1e-6, "wrong solved endpoints")
    return lines


def exercise(client, output, route):
    prefix = "constraints-" + route + "-"
    path = output / (prefix + "part.SLDPRT")
    require(not path.exists() and not path.is_symlink(), "refuse existing part")
    pending = []

    def cli(label, *args, expected=0):
        return client.cli(prefix + label, *args, expected=expected)

    def close(label):
        args = pending.copy()
        pending.clear()
        require(cli(label, "document", "close", *args)["closed"], "part close failed")
        require(cli(label + "-empty", "document", "list")["count"] == 0, "part still open")
        require(hashlib.sha256(path.read_bytes()).hexdigest() == digest, "part bytes changed")

    def inspect(label, document, initial_id):
        doc = document["document_id"]
        rows = cli(label + "-profiles", "sketch", "list", "--document", doc)["sketches"]
        require(len(rows) == 1 and not rows[0]["absorbed"], "expected one free sketch")
        sketch = rows[0]["sketch_id"]
        require((sketch == initial_id) is (label == "writer"), "wrong sketch handle scope")
        stamp = document["update_stamp"]
        if route == "cli":
            value = cli(label, "sketch", "line-constraints-inspect", sketch,
                        "--document", doc, "--if-update-stamp", str(stamp))
        else:
            value = getattr(client, route)(prefix + label, INSPECT, dict(sketch_id=sketch),
                                           document_id=doc, expected_update_stamp=stamp)
        require(value["update_stamp"] == stamp and value["document"]["modified"] is document["modified"],
                "query changed the document")
        return verified(value, INSPECT, doc, sketch)

    try:
        doc = cli("create", "document", "create", "--type", "part")["document"]["document_id"]
        target = ["--document", doc]
        pending[:] = target
        lease = cli("lease", "document", "lease", "acquire", *target, "--ttl-seconds", "600")["lease"]
        require(lease["document_id"] == doc and lease["session_id"] == client.session, "wrong lease")
        pending.extend(["--lease", lease["lease_id"]])
        before = cli("before", "document", "inspect", *target)["document"]
        stamp = before["update_stamp"]
        args = ["sketch", "line-constraints", "--plane", "front", *pending, "--if-update-stamp"]
        if route == "cli":
            stale = cli("stale", *args, str(stamp + 1), expected=1)
            require(stale["error"]["type"] == "DocumentUpdateConflict"
                    and cli("unchanged", "document", "inspect", *target)["document"] == before,
                    "stale request was not refused cleanly")
            result = cli("create-lines", *args, str(stamp))
        else:
            result = getattr(client, route)(prefix + "create-lines", CREATE, dict(plane="front"),
                                            document_id=doc, expected_update_stamp=stamp, lease_id=lease["lease_id"])
        created = verified(result, CREATE, doc)
        sketch = result["sketch_id"]
        if route == "cli":
            duplicate = cli("duplicate", *args, str(result["update_stamp"]), expected=1)
            require(duplicate["error"]["type"] == "ValueError"
                    and "blank unsaved part" in duplicate["error"]["message"]
                    and cli("after-rejection", "document", "inspect", *target)["document"]["update_stamp"]
                    == result["update_stamp"], "duplicate profile was not refused cleanly")
        initial = inspect("writer", result["document"], sketch)
        require(initial == created, "inconsistent live endpoints")
        saved = cli("save", "document", "save-as", str(path), *pending,
                    "--if-update-stamp", str(result["update_stamp"]))
        require(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
                and not saved["document"]["modified"] and not saved.get("warnings")
                and path.stat().st_size >= 512 and path.samefile(saved["document"]["path"]), "save failed")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        close("close")
        opened = cli("open", "document", "open", str(path), "--read-only", "--mode", "resolved")
        fresh, mode = opened["document"], opened["open_mode"]
        pending[:] = ["--document", fresh["document_id"]]
        require(opened["api_errors"] == opened["api_warnings"] == 0 and fresh["document_id"] != doc
                and path.samefile(fresh["path"]) and mode["actual_read_only"] and not mode["view_only"]
                and mode["actual"] == "resolved" and mode["matches_request"] and not fresh["modified"],
                "wrong read-only reopen")
        final = inspect("reader", fresh, sketch)
        after = cli("after", "document", "inspect", *pending)["document"]
        require(not after["modified"] and after["update_stamp"] == fresh["update_stamp"],
                "reader changed document")
        close("finish")
        return dict(route=route, initial=initial, reopened=final, sha256=digest)
    except Exception:
        if pending:
            try:
                cli("cleanup", "document", "close", *pending, "--discard")
            except Exception as exc:
                print(f"line constraints cleanup failed: {exc}", file=sys.stderr)
        raise


def run(client, output):
    return dict(cases=[exercise(client, output, route) for route in ("cli", "sdk", "mcp")])
