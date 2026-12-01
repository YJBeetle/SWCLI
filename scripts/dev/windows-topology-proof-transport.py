"""Freeze and invoke the host transport for an assigned Windows topology proof."""

import argparse
import base64
import hashlib
import json
from pathlib import Path
import subprocess
from zipfile import ZipFile

ACTIONS = ("inspect", "launch", "progress", "collect")
FILES = ("scope.ps1", *(action + ".ps1" for action in ACTIONS))
PRLCTL = "/usr/local/bin/prlctl"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def freeze(source, snapshot):
    payloads = {name: (source / name).read_bytes() for name in FILES}
    hashes = {name: digest(content) for name, content in payloads.items()}
    snapshot.mkdir(parents=True, exist_ok=False)
    for name, content in payloads.items():
        path = snapshot / name
        with path.open("xb") as stream:
            stream.write(content)
        path.chmod(0o444)
    lock = snapshot / "scripts.sha256.json"
    write_json(lock, hashes)
    lock.chmod(0o444)
    return hashes


def frozen_hashes(snapshot):
    hashes = read_json(snapshot / "scripts.sha256.json")
    if hashes != {name: digest((snapshot / name).read_bytes()) for name in FILES}:
        raise ValueError("frozen host transport scripts changed")
    return hashes


def command(snapshot, action, hashes):
    if action not in ACTIONS:
        raise ValueError(f"unknown host transport action {action!r}")
    shared = r"\\Mac\AllFiles" + str(snapshot.resolve()).replace("/", "\\")
    shared = shared.replace("'", "''")
    # The transport itself is a single invocation. The guest reads the
    # selected script bytes once, verifies them, and executes the same bytes.
    source = f"""$ErrorActionPreference = 'Stop';
$base = '{shared}';
function Read-FrozenScript($name, $expectedHash) {{
    $bytes = [IO.File]::ReadAllBytes((Join-Path $base $name));
    $sha = [Security.Cryptography.SHA256]::Create();
    try {{ $actual = [BitConverter]::ToString($sha.ComputeHash($bytes)).Replace('-', '').ToLowerInvariant(); }}
    finally {{ $sha.Dispose(); }}
    if ($actual -cne $expectedHash) {{ throw "Frozen proof script differs: $name"; }}
    [ScriptBlock]::Create([Text.UTF8Encoding]::new($false, $true).GetString($bytes));
}}
. (Read-FrozenScript 'scope.ps1' '{hashes["scope.ps1"]}');
& (Read-FrozenScript '{action}.ps1' '{hashes[action + ".ps1"]}');
if ($null -ne $LASTEXITCODE) {{ exit $LASTEXITCODE }};"""
    encoded = base64.b64encode(source.encode("utf-16-le")).decode("ascii")
    return [PRLCTL, "exec", "Windows", "--current-user", "powershell.exe",
            "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]


def invoke(snapshot, action, output):
    output.mkdir(parents=True, exist_ok=False)
    record = {"action": action, "transport_exit": None, "wrapper_error": None}
    try:
        snapshot = snapshot.resolve(strict=True)
        hashes = frozen_hashes(snapshot)
        record.update(snapshot=str(snapshot), sha256=hashes)
        with (output / "stdout.log").open("xb") as stdout, (output / "stderr.log").open("xb") as stderr:
            process = subprocess.run(command(snapshot, action, hashes), stdout=stdout, stderr=stderr)
        record["transport_exit"] = process.returncode
    except (OSError, ValueError) as exc:
        record["wrapper_error"] = {"type": type(exc).__name__, "message": str(exc)}
    write_json(output / "host-receipt.json", record)
    return record


def replay(evidence):
    path = evidence / "native-public-originals.zip"
    archive_hash = digest(path.read_bytes())
    expected = (evidence / "native-public-originals.guest.sha256").read_text(encoding="ascii").strip()
    if archive_hash != expected:
        raise ValueError("native evidence ZIP differs from the original guest hash")
    transport = read_json(evidence / "host-transport-receipt.json")
    with ZipFile(path) as archive:
        entries = {name.replace(chr(92), "/"): name for name in archive.namelist()}
        if len(entries) != len(archive.namelist()) or archive.testzip() is not None:
            raise ValueError("native evidence ZIP paths or integrity differ")
        launcher = int(archive.read(entries["launcher.exit"]).decode("utf-8-sig"))
        if launcher != transport["host_launch_transport"]["guest_launcher_exit_file"]:
            raise ValueError("guest launcher receipt differs from the collected original")
        phases = {}
        for phase in ("capture", "reopen"):
            name = f"evidence/{phase}/supervisor.json"
            state = json.loads(archive.read(entries[name]))
            phases[phase] = {key: state[key] for key in
                             ("worker_exit", "stop_exit", "daemon_exit", "native_exit", "native_exit_confirmed")}
    return {"originals_sha256": archive_hash, "host_transport": transport["host_launch_transport"],
            "guest_launcher_exit": launcher, "phases": phases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="operation", required=True)
    copy = subcommands.add_parser("freeze", help="freeze all guest scripts before launch")
    copy.add_argument("source", type=Path)
    copy.add_argument("snapshot", type=Path)
    dispatch = subcommands.add_parser("invoke", help="run one action and retain its own transport receipt")
    dispatch.add_argument("snapshot", type=Path)
    dispatch.add_argument("action", choices=ACTIONS)
    dispatch.add_argument("output", type=Path)
    historical = subcommands.add_parser("replay", help="read the two historical guest exits and host transport receipt")
    historical.add_argument("evidence", type=Path)
    args = parser.parse_args()
    if args.operation == "freeze":
        result = freeze(args.source, args.snapshot)
    elif args.operation == "replay":
        result = replay(args.evidence)
    else:
        result = invoke(args.snapshot, args.action, args.output)
    print(json.dumps(result, indent=2))
    if args.operation == "invoke":
        status = result["transport_exit"]
        return (status if status >= 0 else 128 - status) if status is not None else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
