"""Write or independently reopen the bounded circular-pattern calibration part."""

import argparse
import hashlib
import json
from pathlib import Path
import traceback
import time

from swcli.hosts.native_trace import trace_native_request

from swcli.hosts.windows import _com_value as get, wait_windows_host_ready
from swcli.hosts.windows_circular_patterns import (
    SEED_CENTER_MM, _fixture_axis_binding, create_fixture_pattern,
    observe_fixture_holes, observe_fixture_pattern,
)
from swcli.hosts.windows_cuts import cut_extrude_sketch_windows_with_handle
from swcli.hosts.windows_documents import open_windows_document_with_handle
from swcli.hosts.windows_feature_inspection import _types
from swcli.hosts.windows_features import extrude_sketch_windows_with_handle
from swcli.hosts.windows_fillets import _check
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_parts import create_part_windows_with_handle
from swcli.hosts.windows_sketches import (
    _features, create_circle_sketch_windows_with_handle, create_rectangle_sketch_windows_with_handle,
)


def handle(response):
    result, obj = response
    _check(result["ok"] and obj is not None, str(result))
    return obj


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(app, document, record, artifact, feature_id):
    options = dict(app=app, document=document)
    rectangle = handle(create_rectangle_sketch_windows_with_handle(
        **options, plane="front", width_mm=60, height_mm=30))
    handle(extrude_sketch_windows_with_handle(**options, sketch_feature=rectangle, depth_mm=10))
    x, y = SEED_CENTER_MM
    circle = handle(create_circle_sketch_windows_with_handle(
        **options, plane="front", radius_mm=2, center_x_mm=x, center_y_mm=y))
    seed = handle(cut_extrude_sketch_windows_with_handle(**options, sketch_feature=circle, depth_mm=4))
    create_fixture_pattern(app, document, seed, feature_id, record, **record["fixture"])
    saved = save_as_native_windows(str(artifact), document=document)
    record["save"] = saved
    _check(saved["ok"] and saved["api_saved"] is True and saved["save_errors"] == saved["save_warnings"] == 0
           and artifact.stat().st_size >= 512,
           "SOLIDWORKS did not save the native part")
    record["artifact_sha256"] = digest(artifact)


def reopen(app, document, record, writer):
    _check(get(document, "IsOpenedReadOnly") is True and get(document, "IsOpenedViewOnly") is False
           and get(document, "GetType") == 1 and get(document, "GetSaveFlag") is False,
           "resolved native read-only part required")
    features = list(_features(document))
    patterns = [feature for feature in features if _types(feature)[1] == "CirPattern"]
    seeds = [feature for feature in features if _types(feature)[1] == "Cut"]
    _check(len(patterns) == len(seeds) == 1, "expected exactly one native circular pattern and one Cut")
    binding, _ = _fixture_axis_binding(app, document)
    reverse = writer["definition"]["settings"]["ReverseDirection"]
    fixture = record["fixture"]
    record["definition"] = observe_fixture_pattern(app, document, patterns[0], seeds[0], binding, reverse, **fixture)
    record["after"] = observe_fixture_holes(app, document, fixture["total_instances"], pitch_deg=fixture["pitch_deg"])
    _check(get(document, "GetSaveFlag") is False, "readback modified the saved part")


def run(args, record):
    import pythoncom
    import win32com.client as client

    artifact = args.writer_directory / "pattern.SLDPRT" if args.writer_directory else args.output_dir / "pattern.SLDPRT"
    pythoncom.CoInitialize()
    try:
        deadline = time.monotonic() + 100
        while True:
            try:
                app = client.GetActiveObject("SldWorks.Application")
                break
            except pythoncom.com_error as exc:
                if (exc.hresult & 0xFFFFFFFF) != 0x800401E3 or time.monotonic() >= deadline:
                    raise
                time.sleep(0.25)
        _check(get(app, "GetProcessID") == args.host_pid,
               "ROT object does not match the supervisor-owned process")
        wait_windows_host_ready(app, timeout_seconds=120)
        record["host"] = dict(pid=get(app, "GetProcessID"), revision=get(app, "RevisionNumber"))
        _check(not get(app, "GetDocuments"), "empty SOLIDWORKS process required")
        if args.writer_directory:
            writer = json.loads((args.writer_directory / "report.json").read_text(encoding="utf-8"))
            _check(writer["success"] is True and writer["host"]["pid"] != record["host"]["pid"]
                   and writer["source_head"] == args.source_head and writer["fixture"] == record["fixture"]
                   and digest(artifact) == writer["artifact_sha256"], "writer receipt or artifact differs")
            opened, document = open_windows_document_with_handle(str(artifact), app=app, read_only=True, mode="resolved")
            record["open"] = opened
            _check(opened["ok"] and opened["api_errors"] == opened["api_warnings"] == 0 and document is not None,
                   "native reopen failed")
            reopen(app, document, record, writer)
        else:
            typelib = json.loads(args.typelib.read_bytes())
            feature_id = typelib["constants"]["swFmCirPattern"]
            _check(type(feature_id) is int and feature_id == 5, "installed circular feature enum differs")
            record["type_library_sha256"] = digest(args.typelib)
            document = handle(create_part_windows_with_handle(app=app))
            write(app, document, record, artifact, feature_id)
        app.CloseDoc(get(document, "GetTitle"))
        _check(not get(app, "GetDocuments"), "owned part did not close")
        _check(digest(artifact) == (writer if args.writer_directory else record)["artifact_sha256"],
               "saved part changed")
        app.ExitApp()
    finally:
        pythoncom.CoUninitialize()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--source-head", required=True)
    parser.add_argument("--host-pid", required=True, type=int)
    parser.add_argument("--fixture", default="30x3", choices=("30x3", "45x2"))
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--typelib", type=Path)
    inputs.add_argument("--writer-directory", type=Path)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=False)
    pitch, count = map(int, args.fixture.split("x"))
    record = dict(success=False, source_head=args.source_head, phase="reopen" if args.writer_directory else "write",
                  fixture=dict(pitch_deg=pitch, total_instances=count))
    try:
        with trace_native_request("circular-pattern", "circular-pattern." + record["phase"]):
            run(args, record)
        record["success"] = True
    except Exception:
        record["first_error"] = traceback.format_exc()
        raise
    finally:
        (args.output_dir / "report.json").write_text(json.dumps(record, indent=2, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    main()
