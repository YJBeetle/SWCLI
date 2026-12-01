"""Private Windows probe for existing DimXpert features on an owned part copy."""

import argparse
import hashlib
import importlib.util
import json
from math import isclose
import os
from pathlib import Path
import shutil
import sys
import time

if sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from swcli.hosts.windows import _com_value, _dispatch
from swcli.hosts.windows_documents import open_windows_document_with_handle
from swcli.hosts.windows_features import extrude_sketch_windows_with_handle
from swcli.hosts.windows_measurements import measure_part_windows
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_parts import create_part_windows_with_handle
from swcli.hosts.windows_sketches import create_rectangle_sketch_windows_with_handle


spec = importlib.util.spec_from_file_location(
    "_dimxpert_owned_harness", Path(__file__).with_name("verify-through-all-calibration.py")
)
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)
checked = harness.checked


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def type_library_evidence(pythoncom, path, interfaces):
    library = pythoncom.LoadTypeLib(str(path))
    found = {name: {} for name in interfaces}
    for index in range(library.GetTypeInfoCount()):
        info = library.GetTypeInfo(index)
        name = info.GetDocumentation(-1)[0]
        if name not in interfaces:
            continue
        for offset in range(info.GetTypeAttr().cFuncs):
            descriptor = info.GetFuncDesc(offset)
            names = tuple(info.GetNames(descriptor[0]))
            if names and names[0] in interfaces[name]:
                found[name][names[0]] = {
                    "arguments": names[1:],
                    "argument_count": len(descriptor[2]),
                    "descriptor": repr(tuple(descriptor)),
                    "dispid": descriptor[0],
                    "invoke_kind": descriptor[4],
                }
    return {"path": str(path), "sha256": digest(path),
            "identity": repr(tuple(library.GetLibAttr())), "interfaces": found}


def require_supervisor(output, report, pythoncom):
    import win32gui
    import win32process

    pid = report["host"]["process_id"]
    windows = []

    def collect(hwnd, _):
        if win32gui.IsWindowVisible(hwnd) and win32process.GetWindowThreadProcessId(hwnd)[1] == pid:
            windows.append(hwnd)

    win32gui.EnumWindows(collect, None)
    checked(len(windows) == 1, "owned CAD window identity is ambiguous")
    marker = output / "window.json"
    temporary = marker.with_suffix(".tmp")
    temporary.write_text(json.dumps({"worker_pid": os.getpid(), "cad_pid": pid, "hwnd": windows[0]}),
                         encoding="utf-8")
    temporary.replace(marker)
    admission = output / "admitted.json"
    deadline = time.monotonic() + 20
    while not admission.exists() and time.monotonic() < deadline:
        pythoncom.PumpWaitingMessages()
        time.sleep(0.1)
    checked(admission.is_file(), "supervisor did not retain the owned CAD handle")
    checked(json.loads(admission.read_text(encoding="utf-8")) == {"worker_pid": os.getpid(), "cad_pid": pid},
            "supervisor admission identity differs")


def create_control(app, template, fixture, call, case, live):
    case["part_template"] = {"path": str(template), "sha256": digest(template)}
    made, document = call("create-control-part", lambda: create_part_windows_with_handle(
        app=app, template=str(template)
    ))
    live["document"] = document
    checked(made["ok"] and document is not None, f"part creation failed: {made}")
    profile, sketch = call("create-control-sketch", lambda: create_rectangle_sketch_windows_with_handle(
        app=app, document=document, plane="front", width_mm=40, height_mm=30
    ))
    checked(profile["ok"] and sketch is not None, f"control sketch failed: {profile}")
    boss, feature = call("create-control-boss", lambda: extrude_sketch_windows_with_handle(
        app=app, document=document, sketch_feature=sketch, depth_mm=10
    ))
    checked(boss["ok"] and feature is not None, f"control extrusion failed: {boss}")
    result = call("save-control-part", lambda: save_as_native_windows(str(fixture), document=document))
    checked(result["ok"], f"control SaveAs failed: {result}")
    call("close-control-part", lambda: app.CloseDoc(_com_value(document, "GetTitle")))
    live["document"] = None
    harness.require_catalog(app, (), call, "before-reopen")


def geometry_matches(reference, observed):
    if not reference["ok"] or not observed["ok"]:
        return False
    before, after = reference["metrics"], observed["metrics"]
    return (
        before["solid_body_count"] == after["solid_body_count"] == 1
        and all(isclose(before[key], after[key], rel_tol=1e-12, abs_tol=1e-9)
                for key in ("volume_mm3", "surface_area_mm2"))
        and all(isclose(before["centroid_mm"][axis], after["centroid_mm"][axis],
                        rel_tol=0, abs_tol=1e-9) for axis in ("x", "y", "z"))
    )


def read_part(document, case, call, *, manager_signature, expect_features, control):
    kind = _com_value(document, "GetType")
    checked(type(kind) is int and kind == 1, "fixture is not a native part")
    checked(_com_value(document, "IsOpenedReadOnly") is True, "part must open read-only")
    measured = case["geometry"] = call("measure-solid-geometry", lambda: measure_part_windows(document=document))
    checked(measured["ok"] and measured["metrics"]["solid_body_count"] == 1
            and measured["metrics"]["volume_mm3"] > 0, "fixture needs one positive-volume solid")
    if control:
        checked(isclose(measured["metrics"]["volume_mm3"], 12000, abs_tol=0.01),
                "control geometry volume differs from the 40 × 30 × 10 mm box")
    configuration = _com_value(_com_value(document, "ConfigurationManager"), "ActiveConfiguration")
    name = case["configuration"] = _com_value(configuration, "Name")
    checked(type(name) is str and name, "active part configuration has no name")
    stamp = _com_value(document, "GetUpdateStamp")
    dirty = _com_value(document, "GetSaveFlag")
    checked(type(stamp) is int and dirty is False, "fixture did not start clean")

    baseline = case["geometry_repeat"] = call(
        "repeat-geometry-before-dimxpert", lambda: measure_part_windows(document=document)
    )
    checked(geometry_matches(measured, baseline), "control geometry measurement is not repeatable")

    extension = _com_value(document, "Extension")
    # Indexed PROPERTYGET. Explicit dispatch avoids pywin32 treating this as
    # an argumentless property or sending DISPATCH_METHOD.
    manager = call("IModelDocExtension.DimXpertManager", lambda: extension._oleobj_.Invoke(
        manager_signature["dispid"], 0, manager_signature["invoke_kind"], True, name, False
    ))
    if manager is not None:
        manager = _dispatch(manager)
    case["manager_present"] = manager is not None
    if manager is not None:
        part = call("IDimXpertManager.DimXpertPart", lambda: _com_value(manager, "DimXpertPart"))
        case["dimxpert_part_present"] = part is not None
        if part is not None:
            part = _dispatch(part)
            count = case["feature_count"] = call("IDimXpertPart.GetFeatureCount",
                                                lambda: _com_value(part, "GetFeatureCount"))
            checked(type(count) is int and count >= 0, "unexpected GetFeatureCount result")
            features = call("IDimXpertPart.GetFeatures", lambda: _com_value(part, "GetFeatures"))
            checked(features is None or isinstance(features, (list, tuple)), "unexpected GetFeatures result")
            checked(len(features or ()) == count, "feature count and array length differ")
            types = case["feature_types"] = []
            for raw_feature in features or ():
                feature = _dispatch(raw_feature)
                kind = call("IDimXpertFeature.Type", lambda: _com_value(feature, "Type"))
                checked(type(kind) is int, "DimXpert feature type is not an integer")
                types.append(kind)
    checked(_com_value(document, "GetUpdateStamp") == stamp and _com_value(document, "GetSaveFlag") is False,
            "DimXpert reads changed the fixture stamp or dirty state")
    after = case["geometry_after"] = call(
        "remeasure-solid-geometry", lambda: measure_part_windows(document=document)
    )
    checked(geometry_matches(measured, after) and geometry_matches(baseline, after),
            "geometry after DimXpert exceeded the measurement tolerance or failed")
    checked(bool(case.get("feature_types")) is expect_features, "unexpected DimXpert feature presence")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("output-dir", "swconst", "sldworks", "swdimxpert"):
        parser.add_argument("--" + option, type=Path, required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--fixture", type=Path)
    source.add_argument("--part-template", type=Path)
    parser.add_argument("--expect-features", action="store_true")
    args = parser.parse_args(argv)
    if sys.platform != "win32" or not sys.flags.isolated:
        parser.error("requires native Windows and the supervisor's isolated worker")
    for path in (args.fixture or args.part_template, args.swconst, args.sldworks, args.swdimxpert):
        if not path.is_file():
            parser.error(f"required file is missing: {path}")
    if args.fixture and args.fixture.suffix.casefold() != ".sldprt":
        parser.error("--fixture must be a SOLIDWORKS part")
    if args.part_template and args.part_template.suffix.casefold() != ".prtdot":
        parser.error("--part-template must be a SOLIDWORKS part template")
    if args.expect_features and args.part_template:
        parser.error("--expect-features requires an existing annotated --fixture")
    args.output_dir.mkdir()

    # The reused harness supplies the owned STA, closed catalog, and first-error trace.
    def run_case(app, output, constants, plane, reverse, call, case, report, live, *, profile_kind):
        import pythoncom

        checked(report["host"]["revision"] == "33.5.0", "probe requires SOLIDWORKS 2025 SP5")
        call("admit-owned-cad", lambda: require_supervisor(output, report, pythoncom))
        model_members = {"IModelDocExtension": {"DimXpertManager"}, "IDimXpertManager": {"DimXpertPart"}}
        dimxpert_members = {"IDimXpertPart": {"GetFeatureCount", "GetFeatures"},
                           "IDimXpertFeature": {"Type"}}
        evidence = case["type_libraries"] = {}
        for path, wanted in ((args.sldworks, model_members), (args.swdimxpert, dimxpert_members)):
            observed = evidence[path.name] = call(
                "read-installed-" + path.name, lambda: type_library_evidence(pythoncom, path, wanted)
            )
            for interface, names in wanted.items():
                checked(set(observed["interfaces"][interface]) == names,
                        f"installed {interface} members differ from probe contract")
        manager = evidence[args.sldworks.name]["interfaces"]["IModelDocExtension"]["DimXpertManager"]
        checked(manager["dispid"] == 195 and manager["invoke_kind"] == 2 and manager["argument_count"] == 2
                and manager["arguments"] == ("Configuration", "CreateSchema"),
                "manager signature does not identify the no-create argument")

        fixture = output / "owned-dimxpert.SLDPRT"
        if args.fixture:
            case["source_fixture_sha256"] = digest(args.fixture)
            shutil.copyfile(args.fixture, fixture)
            checked(digest(fixture) == case["source_fixture_sha256"], "fixture copy differs from source")
        else:
            create_control(app, args.part_template, fixture, call, case, live)
        before_hash = case["fixture_sha256"] = digest(fixture)
        opened, document = call("open-owned-fixture-read-only", lambda: open_windows_document_with_handle(
            str(fixture), app=app, read_only=True
        ))
        case["open"] = opened
        live["document"] = document
        checked(opened["ok"] and document is not None, "owned fixture failed to open")
        read_part(document, case, call, manager_signature=manager,
                  expect_features=args.expect_features, control=args.part_template is not None)
        call("close-owned-fixture", lambda: app.CloseDoc(_com_value(document, "GetTitle")))
        live["document"] = None
        harness.require_catalog(app, (), call, "after-close")
        checked(digest(fixture) == before_hash, "owned fixture bytes changed")
        if args.fixture:
            checked(digest(args.fixture) == before_hash, "original fixture bytes changed")

    return harness.run(args.output_dir.resolve(), args.swconst.resolve(), True,
                       case_runner=run_case, case_plan=(("part", None, None),),
                       diagnostic_case="dimxpert-part-read")


if __name__ == "__main__":
    raise SystemExit(main())
