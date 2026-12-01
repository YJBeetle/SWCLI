"""Check the frozen packet and run it once using a fresh installed Windows venv."""
import argparse
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import sysconfig
import time


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(packet, expected_sha):
    metadata = packet / "packet.json"
    require(digest(metadata) == expected_sha, "packet manifest SHA256 differs")
    manifest = json.loads(metadata.read_bytes())
    expected = manifest["files"]
    actual = {entry.relative_to(packet).as_posix() for entry in packet.rglob("*") if entry.is_file()}
    require(actual == set(expected) | {"packet.json"}, "frozen packet inventory differs")
    for relative, sha in expected.items():
        path = packet / relative
        require(path.resolve().is_relative_to(packet) and not path.is_symlink() and digest(path) == sha,
                "frozen packet file differs: " + relative)
    fixtures = manifest["fixtures"]
    require([row["precision"] for row in fixtures] == [0, 3, 8]
            and len({row["sha256"] for row in fixtures}) == 3
            and all(expected[row["path"]] == row["sha256"] for row in fixtures),
            "frozen Diameter fixture identities differ")
    return manifest


def check_console():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    session = wintypes.DWORD()
    lookup = kernel.ProcessIdToSessionId
    lookup.argtypes = (wintypes.DWORD, ctypes.POINTER(wintypes.DWORD))
    lookup.restype = wintypes.BOOL
    active = kernel.WTSGetActiveConsoleSessionId
    active.argtypes = ()
    active.restype = wintypes.DWORD
    require(lookup(os.getpid(), ctypes.byref(session)) and session.value == active() == 1,
            "gate requires active Console 1")


def run(packet, out, manifest):
    out.mkdir(exist_ok=False)
    root = out / "evidence"
    root.mkdir()
    started = time.monotonic()
    receipt = {"candidate": manifest["candidate"], "first_error": None, "gate_exit": None, "exit": 1}
    stage = "runtime-preflight"

    def launch(label, argv, timeout):
        nonlocal stage
        stage = label
        (root / (label + "-intent.json")).write_text(json.dumps(argv), encoding="utf-8")
        with (root / (label + ".stdout.log")).open("xb") as stdout, (root / (label + ".stderr.log")).open("xb") as stderr:
            child = subprocess.run(argv, stdout=stdout, stderr=stderr, timeout=timeout)
        (root / (label + "-exit.json")).write_text(json.dumps({"exit": child.returncode}), encoding="utf-8")
        return child.returncode

    try:
        # The guest can be ARM64 while this interpreter runs the AMD64 wheel set.
        runtime = receipt["runtime"] = {
            "executable": sys.executable,
            "os": sys.platform,
            "host_machine": platform.machine(),
            "python_target": sysconfig.get_platform(),
            "python_version": list(sys.version_info[:3]),
            "isolated": sys.flags.isolated,
            "dont_write_bytecode": sys.dont_write_bytecode,
        }
        require(runtime["os"] == "win32", "gate requires Windows")
        require(runtime["python_target"] == "win-amd64", "gate requires the win-amd64 Python target")
        require(runtime["python_version"] == [3, 14, 7], "gate requires Python 3.14.7")
        require(runtime["isolated"] and runtime["dont_write_bytecode"], "gate requires Python -I -B")
        check_console()
        require(shutil.disk_usage(out).free >= 1024 ** 3, "run volume has less than 1 GiB free")
        for entry in manifest["type_libraries"]:
            require(digest(Path(entry["path"])) == entry["sha256"], "installed TLB differs: " + entry["path"])
        venv = out / "venv"
        python = venv / "Scripts" / "python.exe"
        require(launch("venv", [sys.executable, "-I", "-B", "-m", "venv", str(venv)], 60) == 0,
                "fresh Windows venv creation failed")
        require(launch("install", [str(python), "-I", "-B", "-m", "pip", "--disable-pip-version-check",
                    "install", "--no-index", "--find-links", str(packet / "wheels"),
                    str(packet / manifest["wheel"]) + "[mcp]", "pywin32==312", "mcp==1.30.0", "Pillow==13.0.0"], 80) == 0,
                "exact offline wheel installation failed")
        stage = "native-preflight"
        check_console()
        for row in manifest["fixtures"]:
            fixture = packet / row["path"]
            # Keep the gate inputs protected in addition to requesting native READONLY.
            fixture.chmod(0o444)
            require(digest(fixture) == row["sha256"] and fixture.stat().st_file_attributes & 1,
                    "native fixture input is not the exact read-only copy")
        driver = manifest.get("gate", "verify-diameter-precision-public.py")
        require(driver in manifest["files"], "gate driver does not belong to the verified packet")
        receipt["gate_exit"] = launch("gate", [str(python), "-I", "-B",
                    str(packet / driver),
                    "--packet", str(packet), "--run", str(root)], min(1700, 1800 - (time.monotonic() - started)))
        receipt["exit"] = receipt["gate_exit"]
        if receipt["gate_exit"] != 0:
            first = root / "first-error.json"
            receipt["first_error"] = (json.loads(first.read_bytes()) if first.is_file() else
                                      {"stage": "gate", "type": "ChildExit", "message": "See gate.stdout/stderr.log"})
    except Exception as exc:
        receipt["first_error"] = {"stage": stage, "type": type(exc).__name__, "message": str(exc)}
    finally:
        receipt["elapsed_seconds"] = round(time.monotonic() - started, 3)
        (root / "launcher-exit.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
        print(json.dumps(receipt, ensure_ascii=True))
    return receipt["exit"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packet-sha", required=True)
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--run-dir", type=Path)
    args = parser.parse_args()
    packet = Path(__file__).resolve().parent
    manifest = verify(packet, args.packet_sha)
    if args.verify_only:
        print(json.dumps({"candidate": manifest["candidate"], "verified_files": len(manifest["files"])}))
        return 0
    if args.run_dir is None:
        parser.error("an unused --run-dir is required for native execution")
    out = args.run_dir.resolve()
    require(not out.is_relative_to(packet) and not packet.is_relative_to(out), "run directory must be separate from packet")
    return run(packet, out, manifest)


if __name__ == "__main__":
    raise SystemExit(main())
