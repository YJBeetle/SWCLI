"""Private one-shot front-plane hole experiment. Never accepts an input model."""

import argparse
from contextlib import redirect_stderr
import ctypes
from ctypes import wintypes
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import time

from swcli.hosts.native_trace import trace_native_request
from swcli.hosts.windows import _com_value
from swcli.hosts.windows_circle_positions import (
    create_circle_position_dimensions, inspect_reopened_circle, move_circle_axis,
)
from swcli.hosts.windows_cuts import cut_extrude_sketch_windows_with_handle
from swcli.hosts.windows_dimension_discovery import _state
from swcli.hosts.windows_dimensions import create_circle_diameter_windows_with_handle, _same
from swcli.hosts.windows_documents import open_windows_document_with_handle
from swcli.hosts.windows_feature_depth_profiles import _owned_profile
from swcli.hosts.windows_feature_inspection import _types
from swcli.hosts.windows_features import extrude_sketch_windows_with_handle
from swcli.hosts.windows_measurements import measure_part_windows
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_parts import create_part_windows_with_handle
from swcli.hosts.windows_sketches import (
    _features, create_circle_sketch_windows_with_handle,
    create_rectangle_sketch_windows_with_handle,
)


def load_helper(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).parent / name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


harness = load_helper("verify-through-all-calibration.py")
owned = load_helper("gate_support/unit_owned_native.py")
checked = harness.checked


def verify_solid(metrics, x, y):
    """Volume alone cannot distinguish an unmoved or mirrored through-hole."""
    evidence = harness.verify_geometry(metrics, 10, cut=True)
    ratio = -9 * math.pi / (1200 - 9 * math.pi)
    target = dict(x=ratio * x, y=ratio * y, z=5.0)
    for axis, value in target.items():
        actual = metrics["centroid_mm"][axis]
        checked(type(actual) in (float, int) and math.isclose(actual, value, abs_tol=1e-5, rel_tol=0),
                "unexpected solid centroid on " + axis)
    evidence["expected_centroid_mm"] = target
    return evidence


def verify_stage(app, document, constants, call, evidence, x, y, *, profile=None):
    cuts = [f for f in _features(document) if _types(f)[1] == "Cut"]
    checked(len(cuts) == 1, "expected exactly one cut")
    cut = cuts[0]
    harness.observe(document, cut, constants, False, call, evidence.setdefault("definition", {}))
    circle, _, _ = _owned_profile(app, document, cut)
    if profile is None:
        read = evidence["rediscovery"] = call("read-reopened-xy", lambda:
            inspect_reopened_circle(app=app, document=document, sketch_feature=circle))
        checked(read["ok"], "read-only dimension rediscovery failed")
        checked(all(math.isclose(read["geometry_mm"][key], value, abs_tol=1e-6, rel_tol=0)
                    for key, value in {"center_x": x, "center_y": y, "diameter": 6}.items()),
                "unexpected persisted circle")
    else:
        checked(_same(app, profile, circle), "cut consumed the wrong circle")
    measured = evidence["measurement"] = call("measure", lambda: measure_part_windows(document=document))
    checked(measured["ok"], "native body measurement unavailable")
    evidence["solid"] = verify_solid(measured["metrics"], x, y)


def write_fixture(app, document, constants, call, case, path):
    def build(label, function, **kwargs):
        result, handle = call(label, lambda: function(app=app, document=document, **kwargs))
        case[label] = result
        checked(result["ok"] and handle is not None and not result.get("warnings"),
                label + " failed or left warnings")
        return handle

    base = build("base", create_rectangle_sketch_windows_with_handle,
                 plane="front", width_mm=40, height_mm=30)
    build("boss", extrude_sketch_windows_with_handle, sketch_feature=base, depth_mm=10)
    profile = build("circle", create_circle_sketch_windows_with_handle,
                    plane="front", radius_mm=3, center_x_mm=4, center_y_mm=5)
    diameter = build("diameter", create_circle_diameter_windows_with_handle,
                     sketch_feature=profile, diameter_mm=6)
    handles = build("center", create_circle_position_dimensions,
                    sketch_feature=profile, diameter=diameter)
    build("cut", cut_extrude_sketch_windows_with_handle, sketch_feature=profile,
          end_condition="through-all")
    checked(call("rebuild-cut", lambda: _com_value(document, "EditRebuild3")) is True,
            "cut rebuild failed")
    config = case["center"]["after"]["state"]["configuration"]
    verify_stage(app, document, constants, call, case.setdefault("initial", {}), 4, 5,
                 profile=profile)
    for axis, x, y in (("x", 8, 5), ("y", 8, 7)):
        stage = case["move_" + axis] = {}
        stamp = _state(document)[0]["update_stamp"]
        moved = stage["edit"] = call("move-" + axis, lambda: move_circle_axis(
            app=app, document=document, sketch_feature=profile, handles=handles, axis=axis,
            value_mm=x if axis == "x" else y, expected_stamp=stamp, expected_configuration=config))
        checked(moved["ok"], "hole edit failed on " + axis)
        verify_stage(app, document, constants, call, stage, x, y, profile=profile)
    saved = case["save"] = call("save", lambda: save_as_native_windows(str(path), document=document))
    checked(saved["ok"] and saved["save_errors"] == saved["save_warnings"] == 0
            and not saved.get("warnings"), "native save failed or warned")
    return config


def run_case(app, output, constants, plane, reverse, call, case, report, live, *, profile_kind):
    case.update(success=False, plane=plane, reverse=reverse)
    path = output / "circle-position.SLDPRT"
    made, document = call("part", lambda: create_part_windows_with_handle(app=app))
    live["document"] = document
    case["part"] = made
    checked(made["ok"] and document is not None and not made.get("warnings"), "part creation failed")
    config = write_fixture(app, document, constants, call, case, path)
    digest = case["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()

    def close():
        nonlocal document
        title = _com_value(document, "GetTitle")
        document = live["document"] = None
        call("close", lambda: app.CloseDoc(title))
        harness.require_catalog(app, (), call, "after-close")

    close()
    opened, document = call("reopen", lambda:
        open_windows_document_with_handle(str(path), read_only=True, app=app))
    live["document"] = document
    case["open"] = opened
    checked(opened["ok"] and opened["api_errors"] == 0 and document is not None
            and path.samefile(_com_value(document, "GetPathName"))
            and _com_value(document, "IsOpenedReadOnly") is True
            and _com_value(document, "IsOpenedViewOnly") is False
            and _com_value(document, "GetSaveFlag") is False, "wrong reopen state")
    before = _state(document)[0]
    checked(before["configuration"] == config, "configuration changed on reopen")
    verify_stage(app, document, constants, call, case.setdefault("reopened", {}), 8, 7)
    checked(_state(document)[0] == before and _com_value(document, "GetSaveFlag") is False,
            "readback changed document state")
    close()
    checked(hashlib.sha256(path.read_bytes()).hexdigest() == digest, "model bytes changed")
    case["success"] = True


def session(pid):
    query = ctypes.WinDLL("kernel32", use_last_error=True).ProcessIdToSessionId
    query.argtypes = (wintypes.DWORD, ctypes.POINTER(wintypes.DWORD))
    query.restype = wintypes.BOOL
    value = wintypes.DWORD()
    if not query(pid, ctypes.byref(value)):
        raise ctypes.WinError(ctypes.get_last_error())
    return value.value


def run(output, swconst, image, *, scenario=None, label="circle-position"):
    import win32process

    handle = None
    receipt = {"cad_exit": None, "success": False, "worker_pid": os.getpid(),
               "worker_session": session(os.getpid())}
    original_trace = os.environ.get("SWCLI_TRACE_NATIVE_CALLS")
    os.environ["SWCLI_TRACE_NATIVE_CALLS"] = "1"
    launched = time.time()

    def admitted(app, *args, **kwargs):
        nonlocal handle
        pid = _com_value(app, "GetProcessID")
        checked(type(pid) is int and pid > 0, "invalid claimed CAD process ID")
        handle, identity = owned.capture(
            pid, launched, str(image), terminate_right=False,
            observe=lambda item: (output / "identity.json").write_text(
                json.dumps(item, indent=2) + "\n", encoding="utf-8"))
        receipt.update(cad=identity, cad_session=session(pid))
        checked(receipt["cad_session"] == receipt["worker_session"]
                and not owned.exited(handle), "CAD session differs or target already exited")
        (output / "admission.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        return (scenario or run_case)(app, *args, **kwargs)

    try:
        with (output / "native-call.jsonl").open("x", encoding="utf-8") as trace:
            with redirect_stderr(trace), trace_native_request(label, "private." + label):
                rc = receipt["harness_exit"] = harness.run(
                    output, swconst, False, case_runner=admitted,
                    case_plan=[("circle", "front", False)], diagnostic_case=label)
        if handle is not None and owned.exited(handle):
            receipt["cad_exit"] = win32process.GetExitCodeProcess(handle)
        receipt["success"] = rc == 0 and type(receipt["cad_exit"]) is int and receipt["cad_exit"] == 0
    finally:
        if original_trace is None:
            os.environ.pop("SWCLI_TRACE_NATIVE_CALLS", None)
        else:
            os.environ["SWCLI_TRACE_NATIVE_CALLS"] = original_trace
        if handle is not None:
            handle.Close()
        (output / "exit.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return 0 if receipt["success"] else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-generated-part", action="store_true", required=True)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--swconst", required=True, type=Path)
    parser.add_argument("--cad-image", required=True, type=Path)
    args = parser.parse_args(argv)
    for path, name in ((args.swconst, "swconst.tlb"), (args.cad_image, "sldworks.exe")):
        if not path.is_file() or path.name.lower() != name:
            parser.error("expected installed " + name)
    args.output_dir.mkdir(exist_ok=False)
    return run(args.output_dir.resolve(), args.swconst.resolve(), args.cad_image.resolve())


if __name__ == "__main__":
    raise SystemExit(main())
