"""Owned Windows gate for explicit standalone-part GLB repacking."""

import argparse
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import shutil
import socket
import stat
import subprocess
import sys
import time


CAPTURE_ROOT = "SWCLI_GATE_GLB_CAPTURE_ROOT"
DEFAULT_CASES = ("cylinder", "box")
CASES = (*DEFAULT_CASES, "perforated-plate")


def digest(path):
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(data)
    return hasher.hexdigest()


def evidence_hook():
    # The Windows spawn worker imports the daemon entry point as __mp_main__.
    # This hook captures the native stage before production verifies or deletes it.
    from swcli.hosts import windows_documents

    root = Path(os.environ[CAPTURE_ROOT]).resolve()
    save_as3 = windows_documents.save_as3

    def capture(document, path, **kwargs):
        saved = save_as3(document, path, **kwargs)
        stage = Path(path)
        case = stage.parent.parent
        if (kwargs.get("stage") == "document-export" and stage.name == "mesh.gltf"
                and case.parent == root and case.name in CASES):
            try:
                entries = sorted(stage.parent.iterdir())
                with (case / "native-stage.json").open("x", encoding="utf-8") as stream:
                    json.dump([entry.name for entry in entries], stream)
                tree = case / "native-files"
                inventory = []
                retained_bytes = 0
                for directory, folders, files in os.walk(stage.parent, followlinks=False):
                    parent = Path(directory)
                    for name in sorted(folders + files):
                        entry = parent / name
                        relative = entry.relative_to(stage.parent)
                        if len(inventory) >= 64 or len(relative.parts) > 8:
                            raise ValueError("native staging capture reached its entry/depth bound")
                        info = entry.lstat()
                        ordinary = not getattr(info, "st_file_attributes", 0) & 0x400
                        kind = "special"
                        if ordinary and stat.S_ISDIR(info.st_mode):
                            kind = "directory"
                        elif ordinary and stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                            kind = "file"
                            retained_bytes += info.st_size
                            if retained_bytes > 64 * 1024 * 1024:
                                raise ValueError("native staging capture reached its byte bound")
                            target = tree / relative
                            target.parent.mkdir(parents=True, exist_ok=True)
                            with entry.open("rb") as origin, target.open("xb") as destination:
                                shutil.copyfileobj(origin, destination)
                        inventory.append({"path": relative.as_posix(), "kind": kind, "bytes": info.st_size})
                    folders[:] = [name for name in folders if any(
                        row["path"] == (parent / name).relative_to(stage.parent).as_posix()
                        and row["kind"] == "directory" for row in inventory
                    )]
                with (case / "native-stage-tree.json").open("x", encoding="utf-8") as stream:
                    json.dump(inventory, stream, indent=2)
            except (OSError, ValueError) as exc:
                # Gate evidence errors must not mask the product's first error.
                print(f"GLB native capture failed for {case.name}: {exc}", file=sys.stderr, flush=True)
        return saved

    windows_documents.save_as3 = capture


if os.environ.get(CAPTURE_ROOT) and __name__ in {"__main__", "__mp_main__"}:
    evidence_hook()


def load_modeling():
    spec = importlib.util.spec_from_file_location(
        "glb_gate_modeling", Path(__file__).with_name("verify-modeling.py"),
    )
    modeling = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modeling)
    return modeling


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def save_as_trace(gate, trace):
    request_id = gate.record["events"][-1]["result"]["request_id"]
    records = [json.loads(line) for line in trace.read_text(encoding="utf-8-sig").splitlines()
               if '"swcli.native-call"' in line]
    calls = [row for row in records if row["request_id"] == request_id and row["call"].endswith("SaveAs3")]
    require(len(calls) == 2 and [row["phase"] for row in calls] == ["begin", "end"]
            and calls[0]["call"] == calls[1]["call"] == "IModelDocExtension.SaveAs3"
            and calls[0]["sequence"] == calls[1]["sequence"]
            and calls[0]["worker_pid"] == calls[1]["worker_pid"], "expected exactly one native SaveAs3 pair")
    return calls


def geometry(gate, document, case):
    if case == "cylinder":
        return gate.measure(document, volume=2160 * math.pi, area=648 * math.pi)["metrics"]
    if case == "perforated-plate":
        face_area = 40 * 30 - 9 * math.pi
        return gate.measure(
            document, volume=10 * face_area,
            area=2 * face_area + 10 * (2 * (40 + 30) + 6 * math.pi),
        )["metrics"]
    return gate.measure(document, volume=17 * 9 * 6, area=2 * (17 * 9 + 17 * 6 + 9 * 6))["metrics"]


def run_case(gate, trace, case):
    folder = gate.directory / case
    folder.mkdir()
    row = {"case": case}
    gate.record["cases"].append(row)
    document = gate.create()
    gate.command("document", "lease", "acquire", "--ttl-seconds", 1800, document=document)
    if case == "cylinder":
        profile = gate.circle(document, radius=12)
        depth = 15
    elif case == "perforated-plate":
        profile = gate.rectangle(document, width=40, height=30)
        depth = 10
    else:
        profile = gate.rectangle(document, width=17, height=9, x=2, y=-3)
        depth = 6
    gate.feature(document, profile["sketch"]["sketch_id"], depth=depth)
    if case == "perforated-plate":
        hole = gate.circle(document, radius=3)
        gate.write("feature", "cut-extrude", hole["sketch"]["sketch_id"], "--through-all", document=document)
    geometry(gate, document, case)
    source = folder / "source.SLDPRT"
    row["save"] = gate.write("document", "save-as", str(source), document=document)
    require(row["save"]["api_saved"] is True and row["save"]["save_errors"] == 0 and source.is_file(),
            "native fixture save did not produce a part")
    gate.close(document)
    row["source_sha256"] = digest(source)
    document = gate.command("document", "open", str(source))["document"]["document_id"]
    gate.command("document", "lease", "acquire", "--ttl-seconds", 1800, document=document)
    row["source_metrics"] = geometry(gate, document, case)
    before = gate.command("document", "inspect", document=document)["document"]
    require(before["type"] == 1 and before["modified"] is False, "reopened fixture is not a clean part")
    stamp = before["update_stamp"]
    guard = ("--if-update-stamp", stamp)

    native = folder / "native.glb"
    sentinel = b"unchanged target before native export"
    native.write_bytes(sentinel)
    row["native"] = gate.write(
        "document", "export", str(native), "--strict", "--overwrite", *guard,
        document=document, allowed_error="ExportVerificationFailed",
    )
    row["native_trace"] = save_as_trace(gate, trace)
    require(row["native"]["api_saved"] is True and row["native"]["save_errors"] == 0,
            "native control did not complete SaveAs3")
    if row["native"]["ok"]:
        row["native_sha256"] = digest(native)
    else:
        raw = folder / "native.invalid-native.glb"
        require(native.read_bytes() == sentinel and raw.is_file(),
                "native failure did not preserve the old target and rejected bytes")
        row["rejected_native_sha256"] = digest(raw)
    gate.checkpoint(case + ".native-captured")

    packed = folder / "packed.glb"
    overwrite = ()
    if case == "perforated-plate":
        packed.write_bytes(sentinel)
        overwrite = ("--overwrite",)
    row["repack"] = gate.write(
        "document", "export", str(packed), "--glb-mode", "gltf-repack", *overwrite, *guard, document=document,
        allowed_error="ExportVerificationFailed" if overwrite else None,
    )
    if overwrite and not row["repack"]["ok"]:
        require(packed.read_bytes() == sentinel, "failed repack changed the previous target")
        gate.checkpoint(case + ".repack-rejected")
        raise RuntimeError("perforated plate repack failed after native capture")
    row["repack_trace"] = save_as_trace(gate, trace)
    require(row["repack"]["api_saved"] is True and row["repack"]["save_errors"] == 0 and
            row["repack"]["artifact"]["size_bytes"] == packed.stat().st_size,
            "repack receipt does not describe the published GLB")
    from swcli.hosts.gltf_repack import native_gltf_files

    gltf, binary = native_gltf_files(folder / "native-files")
    row["files_sha256"] = {path.name: digest(path) for path in (gltf, binary, packed)}
    prior = row["files_sha256"]["packed.glb"]
    row["no_overwrite"] = gate.write(
        "document", "export", str(packed), "--glb-mode", "gltf-repack", *guard,
        document=document, expected_error="OutputExists",
    )
    blocked_request = gate.record["events"][-1]["result"]["request_id"]
    calls = [json.loads(line) for line in trace.read_text(encoding="utf-8-sig").splitlines()
             if '"swcli.native-call"' in line]
    require(digest(packed) == prior and not any(
        item["request_id"] == blocked_request and item["call"].endswith("SaveAs3") for item in calls
    ), "refused overwrite changed the actual published GLB or called SaveAs3")
    require(not list(folder.glob("swcli-gltf-*")), "private staging remained after export")
    after = gate.command("document", "inspect", document=document)["document"]
    require(after == before, "export changed the reopened source document descriptor")
    geometry(gate, document, case)
    gate.close(document)
    require(digest(source) == row["source_sha256"], "fixture bytes changed during export")
    gate.require_empty(after_case=case)
    gate.checkpoint(case + ".native-pair-captured")


def run(output, cases):
    import win32api
    import win32con
    import win32event
    import win32process

    from swcli.host_processes import solidworks_process_ids

    output.mkdir()
    cli = [sys.executable, "-I", "-B", "-m", "swcli"]
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    endpoint = f"127.0.0.1:{port}"
    gate = load_modeling().ModelingSmoke(
        directory=output, host_directory=str(output), endpoint=endpoint,
        cli=cli, request_timeout_seconds=120,
    )
    gate.record.update(
        profile="part-glb-gltf-repack", swcli_python=sys.executable,
        native_before=solidworks_process_ids(), independent_audit_pending=True,
    )
    gate.record_path.touch(exist_ok=False)
    gate.checkpoint("preflight")
    if gate.record["native_before"]:
        gate.record.update(state="failed", first_error={"type": "ExistingHost", "message": "SOLIDWORKS already running"})
        gate.checkpoint("refused")
        return 1

    daemon = None
    ready = False
    native_handle = None
    trace = output / "daemon.stderr.log"
    with (output / "daemon.stdout.log").open("xb") as stdout, trace.open("xb") as stderr:
        env = {key: value for key, value in os.environ.items() if not key.startswith("SWCLI_")}
        env.update({CAPTURE_ROOT: str(output), "SWCLI_TRACE_NATIVE_CALLS": "1", "SWCLI_PRESERVE_REJECTED_GLB": "1"})
        try:
            daemon = subprocess.Popen(
                [sys.executable, "-I", "-B", __file__, "--serve", "--port", str(port)],
                cwd=output, env=env, stdout=stdout, stderr=stderr,
            )
            gate.record["daemon_pid"] = daemon.pid
            gate.checkpoint("daemon-started")
            deadline = time.monotonic() + 150
            while not ready:
                require(time.monotonic() < deadline and daemon.poll() is None, "owned daemon startup failed")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=1):
                        ready = True
                except OSError:
                    time.sleep(1)
            host = gate.health()["host"]
            gate.record["host"] = host
            require(host["owned_by_daemon"] is True and host["visible"] is True and
                    host["shared_interactive"] is False and solidworks_process_ids() == [host["process_id"]],
                    "expected one owned visible SOLIDWORKS host")
            native_handle = win32api.OpenProcess(win32con.SYNCHRONIZE | 0x1000, False, host["process_id"])
            gate.require_empty()
            for case in cases:
                run_case(gate, trace, case)
                if case == "cylinder":
                    require("rejected_native_sha256" in gate.record["cases"][-1],
                            "cylinder did not reproduce the rejected native GLB")
            require(gate.health()["host"]["process_id"] == host["process_id"], "owned host changed")
            gate.record["success"] = True
        except Exception as exc:
            failed = next((event for event in gate.record["events"] if event["state"] == "failed"), {})
            receipt = failed.get("result", {})
            gate.record["first_error"] = receipt.get("error") or {"type": type(exc).__name__, "message": str(exc)}
            gate.record["first_failed_receipt"] = receipt
            gate.checkpoint("first-failure")
        finally:
            gate.cleanup()
            if ready:
                for action in (gate.require_empty, lambda: gate.command("daemon", "stop", timeout_seconds=25)):
                    try:
                        action()
                    except Exception as exc:
                        gate.record["cleanup_errors"].append(str(exc))
            if daemon is not None:
                try:
                    gate.record["daemon_exit"] = daemon.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    gate.record["cleanup_errors"].append("owned daemon still running after shutdown request")
            if native_handle is not None:
                try:
                    if win32event.WaitForSingleObject(native_handle, 30000) == 0:
                        gate.record["native_exit"] = win32process.GetExitCodeProcess(native_handle)
                finally:
                    native_handle.Close()
            gate.record["native_after"] = solidworks_process_ids()
            gate.record["success"] = bool(
                gate.record["success"] and not gate.record["cleanup_errors"]
                and gate.record.get("daemon_exit") == 0 and gate.record.get("native_exit") == 0
                and not gate.record["native_after"]
            )
            gate.record["state"] = "native-capture-completed" if gate.record["success"] else "failed"
            gate.checkpoint("final")
    return int(not gate.record["success"])


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--serve" and os.environ.get(CAPTURE_ROOT):
        from multiprocessing import freeze_support
        from swcli.cli import main as cli_main
        freeze_support()
        return cli_main(["daemon", "serve", "--port", sys.argv[-1], "--visible", "--tray", "off",
                         "--startup-timeout", "120"])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new local evidence directory with an existing parent")
    parser.add_argument("--case", choices=CASES, help="run one fixture instead of the default ASCII pair")
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("this gate requires a scheduled native Windows session")
    return run(args.output.resolve(), (args.case,) if args.case else DEFAULT_CASES)


if __name__ == "__main__":
    raise SystemExit(main())
