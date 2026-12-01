"""Run one private box-shell calibration with independent owned CAD processes."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback

from swcli.daemon.server import acquire_resident_app
from swcli.hosts.native_trace import trace_native_request
from swcli.hosts.windows import _com_value, wait_windows_host_ready
from swcli.hosts.windows_documents import open_windows_document_with_handle
from swcli.hosts.windows_entity_observation import observe_part_faces_with_handles
from swcli.hosts.windows_feature_inspection import _state
from swcli.hosts.windows_features import extrude_sketch_windows_with_handle
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_parts import create_part_windows_with_handle
from swcli.hosts.windows_shell_geometry import OPENING_FACE, THICKNESS_MM, matches_face
from swcli.hosts.windows_shells import (
    create_box_shell_windows_with_handle, normalize_shell_direction, observe_shell_geometry, shell_features,
)
from swcli.hosts.windows_sketches import create_rectangle_sketch_windows_with_handle


def require(condition, message):
    if not condition:
        raise RuntimeError(str(message))


def write_json(path, data):
    temporary = path.with_suffix(".pending")
    temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(document, path, report, key):
    result = report[key] = save_as_native_windows(str(path), document=document)
    require(result["ok"] and result["save_warnings"] == 0 and path.stat().st_size >= 512, result)
    report[key + "_sha256"] = sha(path)


def writer(app, root, report, live, persist):
    part, document = create_part_windows_with_handle(app=app)
    live["document"] = document
    require(part["ok"], part)
    profile, sketch = create_rectangle_sketch_windows_with_handle(
        app=app, document=document, plane="front", width_mm=40, height_mm=30)
    require(profile["ok"] and not profile.get("warnings"), profile)
    boss, _ = extrude_sketch_windows_with_handle(app=app, document=document, sketch_feature=sketch, depth_mm=10)
    require(boss["ok"] and not boss.get("warnings"), boss)
    save(document, root / "ShellInput.SLDPRT", report, "input")
    persist()

    observation, faces = observe_part_faces_with_handles(app, document)
    require(observation["ok"], observation)
    indexes = [index for index, row in enumerate(observation["faces"]) if matches_face(row, OPENING_FACE)]
    require(len(indexes) == 1 and len(faces) == 6, "opening face missing or ambiguous")
    opening = faces[indexes[0]]
    other = next(face for face in faces if face is not opening)
    before, _, _ = _state(app, document)
    for name, target, thickness, reason in (
        ("other_face", other, THICKNESS_MM, "sole allowed opening"),
        ("other_thickness", opening, 1, "requires 2 mm"),
    ):
        result, feature = create_box_shell_windows_with_handle(
            app=app, document=document, binding=target, thickness_mm=thickness)
        report[name] = result
        persist()
        require(not result["ok"] and feature is None and reason in result.get("error", {}).get("message", "")
                and not any(result["mutation"].values()) and not result["cleanup_errors"]
                and _state(app, document)[0] == before and not shell_features(document),
                "out-of-scope request did not produce the intended unchanged refusal")

    result, _ = create_box_shell_windows_with_handle(
        app=app, document=document, binding=opening, thickness_mm=THICKNESS_MM)
    report["shell"] = result
    persist()
    require(result["ok"], result)
    save(document, root / "ShellOutput.SLDPRT", report, "output")
    require(sha(root / "ShellInput.SLDPRT") == report["input_sha256"], "input artifact changed")


def reader(app, root, report, live, persist):
    writer_report = json.loads((root / "write.json").read_text(encoding="utf-8"))
    require(writer_report["success"] and writer_report["host"]["pid"] != report["host"]["pid"],
            "reader requires a successful writer and independent host process")
    path = root / "ShellOutput.SLDPRT"
    report["artifact_sha256_before"] = sha(path)
    require(report["artifact_sha256_before"] == writer_report["output_sha256"], "saved artifact changed")
    opened, document = open_windows_document_with_handle(
        str(path), read_only=True, app=app, mode="resolved")
    live["document"] = document
    report["open"] = opened
    persist()
    require(opened["ok"] and document is not None and opened["api_errors"] == 0, opened)
    require(_com_value(document, "IsOpenedReadOnly") is True
            and _com_value(document, "IsOpenedViewOnly") is False
            and _com_value(document, "GetSaveFlag") is False, "actual resolved read-only open was not established")
    features = shell_features(document)
    require(len(features) == 1 and _com_value(features[0], "Name") == writer_report["shell"]["feature"]["name"],
            "saved shell feature was not rediscovered")
    definition = _com_value(features[0], "GetDefinition")
    prior = writer_report["shell"]["definition"]
    report["direction_raw"] = _com_value(definition, "Direction")
    report["definition"] = {
        "thickness_m": _com_value(definition, "Thickness"),
        "direction": normalize_shell_direction(report["direction_raw"]),
    }
    require(report["definition"] == {key: prior[key] for key in report["definition"]},
            "saved thickness or direction changed")
    observe_shell_geometry(app, document, report.setdefault("geometry", {}))
    require(_com_value(document, "GetSaveFlag") is False, "read-only inspection dirtied the part")
    report["artifact_sha256_after"] = sha(path)
    require(report["artifact_sha256_after"] == report["artifact_sha256_before"], "read-only inspection changed file")


def worker(root, phase):
    import pythoncom
    import win32com.client
    report = dict(success=False, cleanup_errors=[])
    app = None
    owned = False
    live = {"document": None}
    persist = lambda: write_json(root / (phase + ".json"), report)
    pythoncom.CoInitialize()
    try:
        report["launch_timestamp"] = time.time()
        app, owned = acquire_resident_app(win32com.client, visible=True)
        require(owned, "worker cannot attach to existing SOLIDWORKS")
        report["host"] = dict(pid=_com_value(app, "GetProcessID"))
        persist()
        deadline = time.monotonic() + 45
        while not (root / (phase + ".admitted")).is_file():
            require(time.monotonic() < deadline, "supervisor did not admit CAD identity")
            time.sleep(0.2)
        wait_windows_host_ready(app, timeout_seconds=75)
        report["host"]["revision"] = _com_value(app, "RevisionNumber")
        require(report["host"]["revision"] == "33.5.0" and _com_value(app, "GetDocumentCount") == 0,
                "fixed shell requires an empty native SOLIDWORKS 2025 SP5.0 host")
        (writer if phase == "write" else reader)(app, root, report, live, persist)
        report["success"] = True
    except Exception:
        report["first_error"] = traceback.format_exc()
        print(report["first_error"], file=sys.stderr, flush=True)
    finally:
        if owned:
            for name, operation in (
                ("CloseDoc", lambda: app.CloseDoc(_com_value(live["document"], "GetTitle"))
                 if live["document"] is not None else None),
                ("ExitApp", lambda: _com_value(app, "ExitApp")),
            ):
                try:
                    operation()
                except Exception:
                    report["cleanup_errors"].append(dict(stage=name, error=traceback.format_exc()))
        pythoncom.CoUninitialize()
        report["success"] = report["success"] and not report["cleanup_errors"]
        persist()
    return 0 if report["success"] else 1


def supervise(root, expected_image):
    import win32event
    import win32process
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from gate_support.unit_owned_native import capture, exited, terminate

    reports = {}
    summary = root / "process-receipts.json"
    for phase in ("write", "reopen"):
        receipt = reports[phase] = {}
        def persist():
            write_json(summary, reports)

        handle = identity = process = None
        try:
            launched = time.time()
            env = os.environ.copy()
            env["SWCLI_TRACE_NATIVE_CALLS"] = "1"
            with (root / (phase + ".stdout.log")).open("wb") as stdout, (
                root / (phase + ".stderr.log")
            ).open("wb") as stderr:
                process = subprocess.Popen(
                    [sys.executable, "-I", __file__, "--output-dir", str(root), "--worker", phase],
                    env=env, stdout=stdout, stderr=stderr)
                receipt["worker_pid"] = process.pid
                persist()
                deadline = time.monotonic() + 220
                while process.poll() is None:
                    worker_report = root / (phase + ".json")
                    if handle is None and worker_report.is_file():
                        current = json.loads(worker_report.read_text(encoding="utf-8"))
                        if "host" in current:
                            handle, identity = capture(current["host"]["pid"], launched, expected_image,
                                observe=lambda row: write_json(root / (phase + "-process-identity.json"), row))
                            receipt["owned_cad"] = identity
                            persist()
                            (root / (phase + ".admitted")).touch(exist_ok=False)
                    if time.monotonic() >= deadline:
                        receipt["timed_out"] = True
                        raise TimeoutError("shell worker exceeded 220 seconds")
                    time.sleep(0.2)
            receipt["worker_exit"] = process.returncode
            require(handle is not None, "worker did not yield an admitted CAD process")
            receipt["cad_exit_observed"] = (
                win32event.WaitForSingleObject(handle, 15000) == win32event.WAIT_OBJECT_0)
            if receipt["cad_exit_observed"]:
                receipt["cad_exit_code"] = win32process.GetExitCodeProcess(handle)
            receipt["normal_cad_exit"] = receipt.get("cad_exit_code") == 0
            require(process.returncode == 0, "native worker failed; inspect phase report and logs")
            require(receipt["normal_cad_exit"], "owned CAD did not exit with code zero")
        except Exception:
            receipt["first_supervisor_error"] = traceback.format_exc()
            return 1
        finally:
            try:
                if process is not None and process.poll() is None:
                    process.kill()
                    receipt["worker_exit"] = process.wait(timeout=10)
                if handle is not None and not exited(handle):
                    terminate(handle, identity)
                    receipt["forced_owned_cad_exit"] = (
                        win32event.WaitForSingleObject(handle, 10000) == win32event.WAIT_OBJECT_0)
                    if receipt["forced_owned_cad_exit"]:
                        receipt["cad_exit_code"] = win32process.GetExitCodeProcess(handle)
            except Exception:
                receipt["cleanup_error"] = traceback.format_exc()
            finally:
                if handle is not None:
                    handle.Close()
                persist()
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--expected-image")
    parser.add_argument("--worker", choices=("write", "reopen"))
    args = parser.parse_args()
    root = args.output_dir.resolve()
    if args.worker:
        with trace_native_request("shell-" + args.worker, "shell-calibration"):
            return worker(root, args.worker)
    if not args.expected_image or not Path(args.expected_image).is_file():
        parser.error("--expected-image must identify the installed SLDWORKS.exe")
    root.mkdir(parents=True, exist_ok=False)
    return supervise(root, args.expected_image)


if __name__ == "__main__":
    raise SystemExit(main())
