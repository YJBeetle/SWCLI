"""Replace exact duplicate successful modeling journals with reversible receipts.

Run compact after successful full validation and summary, before artifact upload.
Originals are moved outside the upload tree only after byte-for-byte replay.
Run restore against an extracted artifact to recreate missing journal files.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

SUFFIX = ".replay.json"
JOURNAL = re.compile(r"([a-z][a-z0-9_-]*)-events-(modeling-smoke-[a-f0-9]{12})\.jsonl")
FIELDS = ("command", "state", "request_timeout_seconds", "returncode", "stdout", "stderr", "result")


class Keep(Exception):
    """A fixed diagnostic, never native output or command arguments."""


def require(condition, message):
    if not condition:
        raise Keep(message)


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate JSON key")
    return obj


def parse(raw):
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def regular(path, directory=False):
    info = path.lstat()
    require(not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            and (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)),
            "unexpected file type or link")
    return info


def eligible(env, summary):
    require(env.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
            and env.get("GITHUB_REF") == "refs/heads/main"
            and env.get("SWCLI_NATIVE_FULL") == "true"
            and env.get("SWCLI_NATIVE_PROFILE") == "full"
            and re.fullmatch("[0-9a-f]{40}", env.get("GITHUB_SHA", "")),
            "not a manual full main run")
    regular(summary)
    report = parse(summary.read_bytes())
    src = report["source"]
    require(report["schema_version"] == 1 and src["scope"] == "windows-installed-full"
            and src["host"] == "windows" and src["commit"] == env["GITHUB_SHA"]
            and report["first_failure"] is None and report["cleanup_errors"] == [],
            "ineligible summary")
    phases = report["phases"]
    statuses = {row["name"]: row["status"] for row in phases}
    require(len(statuses) == len(phases) and all(v in ("PASS", "SKIP") for v in statuses.values())
            and all(statuses.get(k) == "PASS" for k in (
                "functional-tests", "cleanup", "hidden/runtime-sets/runtime-sets", "visible/visible"))
            and report["totals"] == dict(phases=len(phases), **{
                v.lower(): list(statuses.values()).count(v) for v in ("PASS", "FAIL", "SKIP")}),
            "incomplete or unsuccessful summary")


def frames(event, index, newline):
    # verify-modeling.py stores the same dict in the receipt after updating it
    # from running to completed. Its command preserves the original stage.
    require(tuple(event) == FIELDS and event["state"] == "completed", "unsupported event shape")
    command = event["command"]
    require(isinstance(command, list) and all(isinstance(v, str) for v in command)
            and "--request-timeout" in command and command[-1] == "--json", "unexpected command")
    pos = command.index("--request-timeout") + 2
    if command[pos:pos + 1] == ["--request-id"]:
        pos += 2
    stage = ".".join(command[pos:pos + 2])
    start = dict(command=command, state="running", request_timeout_seconds=event["request_timeout_seconds"])
    for suffix, fields in ((".started", start), (".completed", event)):
        row = {"event_index": index, "stage": stage + suffix, **fields}
        yield json.dumps(row, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode() + newline


def replay(journal, ending, *, original=None, output=None):
    match = JOURNAL.fullmatch(journal.name)
    require(match is not None and ending in ("crlf", "lf"), "unknown replay format")
    final = journal.with_name(match[1] + ".json")
    require(regular(final).st_size <= 64 * 1024 * 1024, "oversize final receipt")
    raw = final.read_bytes()
    data = parse(raw)
    require(data.get("session_id") == match[2] and data["state"] == "completed"
            and data["success"] is True and data["cleanup_errors"] == []
            and data.get("completed", True) is True and data.get("full_acceptance_eligible", True) is True
            and not any(data.get(k) for k in ("checkpoint_error", "error", "failure", "first_error",
                                               "first_failure", "evidence_errors")), "incomplete receipt")
    events = data["events"]
    require(isinstance(events, list) and events, "no completed events")
    digest = hashlib.sha256()
    length = 0
    for index, event in enumerate(events):
        for frame in frames(event, index, b"\r\n" if ending == "crlf" else b"\n"):
            if original is not None:
                require(original.read(len(frame)) == frame, "journal differs from final events")
            if output is not None:
                output.write(frame)
            digest.update(frame)
            length += len(frame)
    if original is not None:
        require(not original.read(1), "trailing journal bytes")
    return dict(schema="swcli.modeling-journal.v1", final=final.name, final_sha256=sha(raw),
                journal=journal.name, journal_sha256=digest.hexdigest(), journal_bytes=length,
                events=len(events), lines=2 * len(events), newline=ending)


def publish(target, writer):
    # A same-directory link publishes only complete bytes and never overwrites
    # an existing receipt, journal, symlink, or concurrent recovery.
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as temp:
        path = Path(temp.name)
        try:
            writer(temp)
            temp.flush()
            os.fsync(temp.fileno())
            temp.close()
            os.link(path, target)
        finally:
            temp.close()
            path.unlink()


def compact_one(journal, backup):
    original = regular(journal)
    require(original.st_size <= 64 * 1024 * 1024, "oversize journal")
    index = journal.with_name(journal.name + SUFFIX)
    require(not os.path.lexists(index), "existing replay index")
    with journal.open("rb") as stream:
        first = stream.readline(65536)
        require(first.endswith(b"\n"), "unknown first line")
        stream.seek(0)
        info = replay(journal, "crlf" if first.endswith(b"\r\n") else "lf", original=stream)
    payload = (json.dumps(info, sort_keys=True, indent=2) + "\n").encode()
    require(len(payload) < info["journal_bytes"], "no size benefit")
    backup.parent.mkdir(parents=True, exist_ok=True)
    require(not os.path.lexists(backup), "backup exists")
    publish(index, lambda stream: stream.write(payload))
    # Re-read the published metadata, final receipt and original immediately
    # before moving. No overwrite or removal of any final JSON evidence.
    current = regular(journal)
    require(index.read_bytes() == payload and os.path.samestat(original, current)
            and original.st_mtime_ns == current.st_mtime_ns and original.st_size == current.st_size
            and sha(journal.read_bytes()) == info["journal_sha256"]
            and sha(journal.with_name(info["final"]).read_bytes()) == info["final_sha256"],
            "evidence changed during verification")
    journal.rename(backup)
    return info["journal_bytes"] - len(payload)


def restore_one(index):
    require(regular(index).st_size <= 4096, "oversize replay index")
    journal = index.with_name(index.name[:-len(SUFFIX)])
    require(not os.path.lexists(journal), "journal already present")
    info = parse(index.read_bytes())

    def write(stream):
        actual = replay(journal, info["newline"], output=stream)
        require(actual == info, "receipt or replay digest mismatch")

    publish(journal, write)


def candidates(root, restoring):
    for base, folders, names in os.walk(root, followlinks=False):
        directory = Path(base)
        for folder in list(folders):
            try:
                regular(directory / folder, directory=True)
            except (Keep, OSError):
                folders.remove(folder)
        for name in names:
            if restoring:
                if not name.endswith(SUFFIX):
                    continue
                name = name[:-len(SUFFIX)]
            if JOURNAL.fullmatch(name):
                yield directory / (name + SUFFIX if restoring else name)


def process(root, backup=None):
    restoring = backup is None
    regular(root, directory=True)
    if not restoring:
        require(not backup.resolve().is_relative_to(root.resolve()), "backup inside upload root")
        backup.mkdir(mode=0o700, exist_ok=False)
        require(regular(backup, directory=True).st_dev == root.stat().st_dev, "different volumes")
    completed = skipped = saved = 0
    for path in candidates(root, restoring):
        try:
            if restoring:
                restore_one(path)
            else:
                saved += compact_one(path, backup / path.relative_to(root))
            completed += 1
        except Exception as exc:
            skipped += 1
            why = str(exc) if isinstance(exc, Keep) else type(exc).__name__
            print(f"Skipped {path.name}: {why}", file=sys.stderr)
    print(f"Modeling journals: processed={completed} skipped={skipped} bytes_saved={saved}")
    return 1 if restoring and skipped else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    compact = sub.add_parser("compact")
    compact.add_argument("--evidence-root", type=Path, required=True)
    compact.add_argument("--summary", type=Path, required=True)
    compact.add_argument("--backup-dir", type=Path, required=True)
    sub.add_parser("restore").add_argument("--evidence-root", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.mode == "compact":
            eligible(os.environ, args.summary)
            return process(args.evidence_root, args.backup_dir)
        return process(args.evidence_root)
    except Exception as exc:
        why = str(exc) if isinstance(exc, Keep) else type(exc).__name__
        print(f"Skipped journal {args.mode}: {why}", file=sys.stderr)
        return 1 if args.mode == "restore" else 0


if __name__ == "__main__":
    sys.exit(main())
