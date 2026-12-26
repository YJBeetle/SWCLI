"""Exercise one variable preview on a disposable part in an exclusive empty daemon.

Start each case in a fresh directory. The caller owns supervision. On failure
leave files and documents in place, without retrying the edit or saving.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import shutil

from swcli.sdk import Client


SOURCE = "731f97e7a24a2e50c44ede92179aab84c6040f79ac29ee057c85c9f3af339094"
AREA = 400 - 28.5 * math.pi
CHANGE = dict(name="depth", expected='"depth"= 10', value=8)
CASES = ("apply", "replace", "different")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _copy(source, path):
    with source.open("rb") as src, path.open("xb") as out:
        shutil.copyfileobj(src, out)
    require(digest(source) == digest(path) == SOURCE and not path.samefile(source),
            "unexpected source or working copy")


def _check_file(path, original):
    current = path.stat()
    require(not path.is_symlink() and path.is_file() and current.st_ino > 0 and os.path.samestat(current, original)
            and current.st_nlink == 1 and digest(path) == SOURCE, "working copy changed")


def _redact(value):
    if isinstance(value, dict):
        return {k: ("[redacted]" if k in ("preview_id", "lease_id") else _redact(v))
                for k, v in value.items()}
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value


def run_stage(client, source, path, record, *, case):
    source, path = Path(source), Path(path)
    doc = client.document
    require(case in CASES and path.is_absolute() and path.suffix.lower() == ".sldprt"
            and path.parent.is_dir() and not path.exists() and not path.is_symlink(), "fresh part path required")
    require(source.is_absolute() and source.is_file() and not source.is_symlink()
            and digest(source) == SOURCE, "wrong original")

    def receive(reply, *, refusal=False):
        record(sdk=_redact(reply.raw))
        require(not reply.replayed, "unexpected daemon replay")
        if refusal:
            require(not reply.ok and isinstance(reply.result, dict), "missing native refusal")
            return reply.result
        return reply.require_result()

    def owner():
        health = receive(client.daemon.health())
        host = health["host"]
        require(health["worker_alive"] and health["host_connected"] and not health["recovery_required"]
                and host and host["owned_by_daemon"] is True and host["shared_interactive"] is False
                and host["visible"] is False and type(host["process_id"]) is int and host["process_id"] > 0,
                "hidden daemon-owned host required")
        return host["process_id"]

    def check(result, ctx, dirty=False):
        state = result["document"]
        require(state["type"] == 1 and state["active"] and Path(state["path"]) == path
                and state["document_id"] == ctx["document_id"] and state["modified"] is dirty
                and type(state["update_stamp"]) is int and state["update_stamp"] == ctx["expected_update_stamp"],
                "target changed")

    def open_part(read_only):
        opened = receive(doc.open(path=str(path), read_only=read_only, mode="resolved"))
        mode, state = opened["open_mode"], opened["document"]
        require(mode["actual"] == "resolved" and mode["actual_read_only"] is read_only
                and mode["view_only"] is False and opened["api_errors"] == 0, "unexpected open mode")
        ctx = dict(document_id=state["document_id"], expected_update_stamp=state["update_stamp"])
        check(opened, ctx)
        lease = receive(doc.lease.acquire(document_id=ctx["document_id"], ttl_seconds=240))
        check(lease, ctx)
        return ctx, lease["lease"]["lease_id"]

    def observe(ctx, depth):
        frame = receive(doc.diagnose(parametric=True, **ctx))
        measurement = receive(doc.measure(**ctx))
        for result in (frame, measurement):
            check(result, ctx, dirty=depth == 8)
        model = frame["parametric"]
        require(model["scope"] == "tree_end" and model["update_stamp"] == ctx["expected_update_stamp"]
                and frame["diagnostics"]["healthy"] and not frame["diagnostics"]["truncated"]
                and frame["needs_rebuild"] == 0, "unexpected tree")
        row, = (r for r in model["equations"] if r["global_variable"]
                and r["expression"].partition("=")[0].strip() == '"depth"')
        require(row["value"] == depth and row["configuration_option"] == 2
                and (depth != 10 or row["expression"] == CHANGE["expected"])
                and abs(measurement["metrics"]["volume_mm3"] - (180 + depth * AREA)) < 1e-5,
                "unexpected variable or volume")
        return model["configuration"], model["equations"]

    def close(ctx, lease, discard=False):
        _check_file(path, working)
        closed = receive(doc.close(**ctx, lease_id=lease, discard=discard))
        require(closed["closed"] and closed["discard"] is discard
                and closed["document"]["document_id"] == ctx["document_id"]
                and receive(doc.list())["count"] == 0, "part did not close")
        _check_file(path, working)
        require(digest(source) == SOURCE, "original changed")

    pid = owner()
    require(receive(doc.list())["count"] == 0, "exclusive empty host required")
    _copy(source, path)
    working = path.stat()
    first, first_lease = open_part(True)
    baseline = observe(first, 10)
    plan = dict(configuration=baseline[0], scope="all-configurations", changes=[CHANGE])
    require(owner() == pid, "host changed before preview")
    preview = receive(doc.preview_variables(**first, lease_id=first_lease, prepare_apply=True, **plan))
    check(preview, first)
    require(preview["copy_attempted"] and preview["discarded"] and preview["source_unchanged"]
            and not preview["cleanup_errors"] and preview["source_sha256"] == SOURCE and preview["preview_id"]
            and preview["completed"] == ["depth", "ForceRebuild3"]
            and abs(preview["net_mm3"] + 2 * AREA) < 1e-5, "invalid preview")
    close(first, first_lease)

    if case != "apply":
        # Both files must coexist before replacement. Never bypass a lock or
        # try another path after an error. The original is only ever read.
        other = path.with_name(path.stem + "-second.SLDPRT")
        _copy(source, other)
        os.utime(other, ns=(working.st_atime_ns, working.st_mtime_ns))
        second = other.stat()
        require(second.st_mtime_ns == working.st_mtime_ns and not other.samefile(path),
                "expected distinct files with matching timestamps")
        _check_file(path, working)
        _check_file(other, second)
        if case == "replace":
            other.replace(path)
        else:
            path = other
        working = second
        _check_file(path, working)
        record(case=case, distinct_files=True, same_mtime=True, sha256=SOURCE)

    ctx, lease = open_part(False)
    require(ctx["document_id"] != first["document_id"] and lease != first_lease
            and observe(ctx, 10) == baseline, "wrong reopen context")
    _check_file(path, working)
    require(owner() == pid, "host changed before apply")
    applied = receive(doc.apply_variables(**ctx, lease_id=lease, preview_id=preview["preview_id"], **plan),
                      refusal=case != "apply")
    if case == "apply":
        stamp = applied["document"]["update_stamp"]
        require(stamp != ctx["expected_update_stamp"] and applied["attempted"] and applied["may_have_changed"]
                and applied["completed"] == preview["completed"] and not applied["cleanup_errors"], "edit failed")
        ctx["expected_update_stamp"] = stamp
        check(applied, ctx, dirty=True)
        require(observe(ctx, 8)[0] == baseline[0], "configuration changed")
    else:
        reason = "file identity or version changed" if case == "replace" else "source path changed"
        check(applied, ctx)
        require(applied["action"] == "document.apply-variables" and applied["ok"] is False
                and applied["error"]["type"] == "ValueError" and applied["error"]["message"] == reason
                and applied["attempted"] is False and applied["may_have_changed"] is False
                and applied["completed"] == [] and not applied["cleanup_errors"], "wrong refusal")
        require(observe(ctx, 10) == baseline, "rejected request changed the part")
    close(ctx, lease, discard=case == "apply")
    require(owner() == pid, "host changed after apply")
    return dict(process_id=pid, case=case, applied=case == "apply", sha256=SOURCE)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--case", choices=CASES, required=True)
    parser.add_argument("source", type=Path)
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    summary = run_stage(Client(endpoint=args.endpoint), args.source, args.path,
                        lambda **event: print(json.dumps(event), flush=True), case=args.case)
    print(json.dumps(summary))
