"""Bound the existing revolve edit gate and retain independently proved CAD handles."""
import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import time

from swcli.host_processes import solidworks_process_ids

HERE = Path(__file__).resolve().parent


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def candidates(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def supervise(child, gate_report, owned, image, started, save, report, timeout, native_exit_code, interval=0.25):
    """Capture before timeout. A PID discovered only after timeout is never terminated."""
    retained = {}
    deadline = time.monotonic() + timeout
    try:
        while child.poll() is None and time.monotonic() < deadline:
            for phase in ("writer", "reader"):
                observation = candidates(gate_report).get(phase, {}).get("capture_observation", {})
                expected = observation.get("observed_identity")
                if phase in retained or not expected:
                    continue
                pid = expected["pid"]
                if solidworks_process_ids() != [pid]:
                    continue
                try:
                    handle, identity = owned.capture(pid, started, str(image), terminate_right=True)
                except Exception as exc:
                    report.setdefault("binding_errors", {})[phase] = str(exc)
                    continue
                if identity != expected:
                    handle.Close()
                    report.setdefault("binding_errors", {})[phase] = "worker and supervisor identities differ"
                    continue
                retained[phase] = (handle, identity)
                report.setdefault("bound", {})[phase] = identity
                save()
            if child.poll() is None:
                time.sleep(interval)
        if child.poll() is None:
            report["first_error"] = {"type": "TimeoutError", "message": "native gate exceeded its deadline"}
            save()
            child.kill()
            report["child_exit"] = child.wait(timeout=15)
        else:
            report["child_exit"] = child.wait()
        worker = candidates(gate_report)
        if worker.get("first_error"):
            report["worker_first_error"] = worker["first_error"]
        if report["child_exit"] != 0 or worker.get("success") is not True:
            report.setdefault("first_error", worker.get("first_error") or
                              {"type": "GateFailed", "message": "native gate did not complete successfully"})
            for phase, (handle, identity) in retained.items():
                if owned.exited(handle):
                    continue
                if owned.process_identity(handle) == identity:
                    owned.terminate(handle, identity)
                    report.setdefault("forced_termination", []).append(phase)
                    save()
            until = time.monotonic() + 15
            while any(not owned.exited(handle) for handle, _ in retained.values()) and time.monotonic() < until:
                time.sleep(interval)
        report["retained_exits"] = {phase: owned.exited(handle) for phase, (handle, _) in retained.items()}
        report["native_exit_codes"] = {phase: native_exit_code(retained[phase][0])
                                   for phase, exited in report["retained_exits"].items() if exited}
        report["pids_after"] = solidworks_process_ids()
        report["success"] = (report["child_exit"] == 0 and worker.get("success") is True
                             and report["retained_exits"] == {"writer": True, "reader": True}
                             and report["native_exit_codes"] == {"writer": 0, "reader": 0}
                             and not report["pids_after"] and "first_error" not in report)
        save()
    except Exception as exc:
        report.setdefault("first_error", {"type": type(exc).__name__, "message": str(exc)})
        report["success"] = False
        errors = report.setdefault("cleanup_errors", [])
        worker_stopped = False
        try:
            if child.poll() is None:
                child.kill()
            report["child_exit"] = child.wait(timeout=15)
            worker_stopped = True
        except Exception as stop_error:
            errors.append({"stage": "worker-stop", "message": str(stop_error)})
        if worker_stopped:
            report.setdefault("retained_exits", {})
            report.setdefault("native_exit_codes", {})
            for phase, (handle, identity) in retained.items():
                try:
                    if not owned.exited(handle):
                        if owned.process_identity(handle) != identity:
                            raise RuntimeError("retained CAD identity changed")
                        owned.terminate(handle, identity)
                        report.setdefault("forced_termination", []).append(phase)
                    until = time.monotonic() + 15
                    while not owned.exited(handle) and time.monotonic() < until:
                        time.sleep(interval)
                    exited = report["retained_exits"][phase] = owned.exited(handle)
                    if exited:
                        report["native_exit_codes"][phase] = native_exit_code(handle)
                    else:
                        errors.append({"stage": phase, "message": "retained CAD exit not observed"})
                except Exception as cleanup_error:
                    errors.append({"stage": phase, "message": str(cleanup_error)})
        try:
            report["pids_after"] = solidworks_process_ids()
        except Exception as inventory_error:
            errors.append({"stage": "inventory", "message": str(inventory_error)})
        try:
            save()
        except Exception as persist_error:
            errors.append({"stage": "persist", "message": str(persist_error)})
            print(json.dumps(report, ensure_ascii=True), file=sys.stderr, flush=True)
    finally:
        for handle, _ in retained.values():
            handle.Close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", required=True, type=Path)
    parser.add_argument("--solidworks-exe", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--public", action="store_true", help="run the public CLI acceptance gate")
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("native Windows is required")
    if solidworks_process_ids():
        parser.error("an existing SOLIDWORKS process prevents the owned run")
    from win32process import GetExitCodeProcess

    root = args.output_dir.resolve()
    root.mkdir()
    owned = load("_angle_owned", HERE / "gate_support/unit_owned_native.py")
    arc = load("_angle_evidence", HERE / "run-sweep-arc-native.py")
    image = args.solidworks_exe.resolve(strict=True)
    gate = root / "gate"
    report = {"success": False}

    def save():
        arc.persist(root / "supervisor.json", report)

    with (root / "gate.stdout").open("xb") as out, (root / "gate.stderr").open("xb") as err:
        started = time.time()
        gate_script = "verify-revolve-angle-edit-public.py" if args.public else "verify-revolve-angle-edit-native.py"
        child = subprocess.Popen([sys.executable, "-I", str(HERE / gate_script),
                                  "--fixture", str(args.fixture.resolve(strict=True)),
                                  "--solidworks-exe", str(image), "--output-dir", str(gate)],
                                 stdout=out, stderr=err)
        try:
            supervise(child, gate / "report.json", owned, image, started, save, report, timeout=900,
                      native_exit_code=GetExitCodeProcess)
        except Exception as exc:
            report.setdefault("first_error", {"type": type(exc).__name__, "message": str(exc)})
            if child.poll() is None:
                child.kill()
                report["child_exit"] = child.wait(timeout=15)
            save()
            raise
    return 0 if report["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
