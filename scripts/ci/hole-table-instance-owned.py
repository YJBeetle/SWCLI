"""Invoke the byte-identical insertion probe after owned CAD admission."""
import argparse
import importlib.util
import json
from pathlib import Path
import time

from gate_support.unit_owned_native import capture
from swcli.hosts.windows_step_export import _read_native_enum_constants

spec = importlib.util.spec_from_file_location(
    "hole_probe", Path(__file__).with_name("verify-drawing-hole-table-instance.py"))
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("fixture-dir", "output-dir", "hole-template", "expected-image", "admission"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--hole-template-sha256", required=True)
    parser.add_argument("--face-z-mm", type=int, choices=(0, 8), required=True)
    args = parser.parse_args()
    args.output_dir.mkdir()
    import pythoncom
    import win32com.client
    import win32event
    import win32process

    record = dict(ok=False, cleanup_errors=[])
    app = handle = None

    def checkpoint():
        path = args.output_dir / "hole-table.json"
        scratch = path.with_suffix(".pending")
        scratch.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
        scratch.replace(path)

    pythoncom.CoInitialize()
    try:
        launch = time.time()
        app, owned = probe.acquire_resident_app(win32com.client, visible=True)
        probe.require(owned, "expected an owned CAD")
        handle, record["cad_identity"] = capture(
            probe._get(app, "GetProcessID"), launch, str(args.expected_image), terminate_right=False)
        with (args.output_dir / "hole-table-admission.json").open("x", encoding="utf-8") as stream:
            json.dump(record, stream, ensure_ascii=False)
        deadline = time.monotonic() + 20
        while not args.admission.is_file():
            probe.require(time.monotonic() < deadline, "CAD admission timed out")
            time.sleep(.1)
        probe.require(json.loads(args.admission.read_text(encoding="utf-8")) == record["cad_identity"],
                      "external CAD admission differs")
        record["template_sha256"] = probe.digest(args.hole_template)
        probe.require(record["template_sha256"] == args.hole_template_sha256,
                      "installed hole table template hash differs")
        swconst = args.expected_image.resolve().with_name("swconst.tlb")
        record["swconst_sha256"] = probe.digest(swconst)
        enums = {"swViewEntityType_Edge": 1, "swViewEntityType_Vertex": 2}
        record["view_entity_enum"] = _read_native_enum_constants(swconst, {"swViewEntityType_e": set(enums)})
        probe.require(record["view_entity_enum"] == enums, "installed drawing entity enums differ")
        probe.run(args, app, record)
        record["ok"] = True
    except Exception as error:
        record["error"] = dict(type=type(error).__name__, message=str(error))
    finally:
        if app is not None:
            try:
                for document in probe._get(app, "GetDocuments") or ():
                    app.CloseDoc(probe._get(win32com.client.Dispatch(document), "GetTitle"))
                probe.require(not probe._get(app, "GetDocuments"), "owned CAD still has documents")
                probe._get(app, "ExitApp")
            except Exception as error:
                record["cleanup_errors"].append(str(error))
        pythoncom.CoUninitialize()
        if handle is not None:
            try:
                probe.require(win32event.WaitForSingleObject(handle, 30000) == win32event.WAIT_OBJECT_0,
                              "owned CAD did not signal")
                record["cad_exit_code"] = win32process.GetExitCodeProcess(handle)
            finally:
                handle.Close()
                checkpoint()
        else:
            checkpoint()
    probe.require(record["ok"] and not record["cleanup_errors"] and record.get("cad_exit_code") == 0,
                  "hole table insertion or CAD shutdown failed")


if __name__ == "__main__":
    main()
