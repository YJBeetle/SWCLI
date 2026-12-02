"""Prepare owned native inputs for public annotation verification, without editing annotation preferences."""

import argparse
import hashlib
import importlib.util
import math
import sys
from pathlib import Path

from swcli.hosts.windows import _com_value
from swcli.hosts.windows_assemblies import create_assembly_windows_with_handle
from swcli.hosts.windows_documents import open_windows_document_with_handle, _inspect_configurations
from swcli.hosts.windows_drawings import create_drawing_windows_with_handle
from swcli.hosts.windows_features import extrude_sketch_windows_with_handle
from swcli.hosts.windows_measurements import measure_part_windows
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_parts import create_part_windows_with_handle
from swcli.hosts.windows_sketches import create_rectangle_sketch_windows_with_handle

spec = importlib.util.spec_from_file_location(
    "_annotation_fixture_owned_harness", Path(__file__).with_name("verify-through-all-calibration.py")
)
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)
checked = harness.checked
sys.path.insert(0, str(Path(__file__).resolve().parent))
from gate_support.drawing_checks import empty_drawing_configurations

KINDS = {"part": (1, "SLDPRT"), "assembly": (2, "SLDASM"), "drawing": (3, "SLDDRW")}


def part_geometry(document, call):
    measured = call("measure-annotation-part", lambda: measure_part_windows(document=document))
    checked(measured["ok"], "annotation part measurement failed")
    harness.verify_geometry(measured["metrics"], 10, cut=False)
    return measured["metrics"]


def standard_fixture_identity(document, call, label):
    extension = _com_value(document, "Extension")
    code = call(label + "-code", lambda: extension.GetUserPreferenceInteger(13, 0))
    name = call(label + "-name", lambda: extension.GetUserPreferenceString(65, 0))
    checked(type(code) is int and type(name) is str, "standard fixture identity is unreadable")
    return {"native_value": code, "native_name": name}


def initialize_standards_fixture(document, kind, call, case):
    """Private fixture setup only; never used by public standards operations."""
    evidence = case["standard_initialization"] = {"before": standard_fixture_identity(document, call, "standard-before"),
                                                  "setter_attempted": False}
    if kind in (1, 2):
        evidence["setter_attempted"] = True
        returned = call("fixture-set-standard-gb", lambda: _com_value(document, "Extension").SetUserPreferenceInteger(13, 0, 7))
        evidence["setter_return"] = returned
        checked(returned is True, "fixture GB standard setter failed")
    evidence["after"] = standard_fixture_identity(document, call, "standard-after")
    checked(evidence["after"] == {"native_value": 7, "native_name": "GB"}, "fixture GB standard identity differs")
    if kind in (1, 2):
        evidence["dirty_before_mark"] = _com_value(document, "GetSaveFlag")
        checked(type(evidence["dirty_before_mark"]) is bool, "fixture dirty state is unreadable")
        evidence["mark_attempted"] = False
        if evidence["dirty_before_mark"] is False:
            evidence["mark_attempted"] = True
            call("fixture-mark-standard-dirty", lambda: document.SetSaveFlag())
        evidence["dirty_after_mark"] = _com_value(document, "GetSaveFlag")
        checked(evidence["dirty_after_mark"] is True, "fixture GB standard was not marked dirty")


def prepare_case(app, output, constants, plane, reverse, call, case, report, live,
                 *, profile_kind, drawing_template, filename_stem="annotations", part_template=None, assembly_template=None,
                 initialize_gb=False):
    kind, suffix = KINDS[profile_kind]
    case.update(kind=profile_kind, document_type=kind, preparation_only=True, success=False)
    explicit = part_template if kind == 1 else assembly_template if kind == 2 else None
    if explicit is not None:
        case["explicit_template"] = str(explicit)
    if initialize_gb:
        selected_template = Path(drawing_template if kind == 3 else explicit)
        case["fixture_template_sha256"] = hashlib.sha256(selected_template.read_bytes()).hexdigest()
    if profile_kind == "drawing":
        made, document = call("create-annotation-drawing", lambda: create_drawing_windows_with_handle(
            app=app, template=str(drawing_template), projection="first-angle"))
    else:
        creator = create_part_windows_with_handle if kind == 1 else create_assembly_windows_with_handle
        made, document = call("create-annotation-" + profile_kind,
                              lambda: creator(app=app, template=str(explicit)) if explicit else creator(app=app))
    live["document"] = document
    case["creation"] = made
    if explicit is not None:
        checked(made.get("template", {}).get("path") == str(explicit),
                "explicit standard fixture template differs")
    checked(made["ok"] and document is not None and _com_value(document, "GetType") == kind,
            "annotation fixture creation failed or returned the wrong document type")
    if kind == 1:
        rectangle, sketch = call("create-annotation-box-profile", lambda: create_rectangle_sketch_windows_with_handle(
            app=app, document=document, plane="front", width_mm=40, height_mm=30))
        case["profile"] = rectangle
        checked(rectangle["ok"] and sketch is not None and not rectangle.get("warnings"),
                "annotation box profile creation or restoration failed")
        boss, feature = call("create-annotation-box", lambda: extrude_sketch_windows_with_handle(
            app=app, document=document, sketch_feature=sketch, depth_mm=10))
        case["boss"] = boss
        checked(boss["ok"] and feature is not None and not boss.get("warnings"),
                "annotation box creation or restoration failed")
        case["geometry"] = part_geometry(document, call)
        sketch = feature = None
    if kind == 3:
        checked(made["views"] == [] and made["template"]["path"] == str(drawing_template),
                "annotation drawing must use its explicit template without model references")
        case["drawing_template"] = str(drawing_template)
        case["model_references"] = []
        case["configurations_before"] = call("read-drawing-empty-configurations-before",
                                             lambda: _inspect_configurations(document))
        empty_drawing_configurations(case["configurations_before"])
    if initialize_gb:
        initialize_standards_fixture(document, kind, call, case)
    path = output / (filename_stem + "." + suffix)
    case["path"] = str(path)
    case["save"] = call("save-annotation-fixture", lambda: save_as_native_windows(str(path), document=document))
    saved = case["save"]
    checked(saved["ok"] and saved["api_saved"] and saved["save_errors"] == 0
            and saved["save_warnings"] == 0 and not saved["document"]["modified"]
            and path.is_file() and path.stat().st_size >= 512,
            "annotation fixture did not save cleanly")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    case["file_size_bytes"] = path.stat().st_size
    title = _com_value(document, "GetTitle")
    live["document"] = document = None
    call("close-annotation-fixture", lambda: app.CloseDoc(title))
    checked(_com_value(app, "GetDocumentCount") == 0, "saved annotation fixture remains open")
    opened, document = call("reopen-annotation-fixture-readonly", lambda: open_windows_document_with_handle(
        str(path), app=app, read_only=True))
    live["document"] = document
    case["reopen"] = opened
    checked(opened["ok"] and opened["api_errors"] == opened["api_warnings"] == 0
            and opened["read_only"] is True and document is not None
            and _com_value(document, "GetType") == kind and not _com_value(document, "GetSaveFlag"),
            "annotation fixture did not reopen read-only and cleanly with its original type")
    if initialize_gb:
        checked(_com_value(document, "IsOpenedReadOnly") is True, "standard fixture was not opened actually read-only")
        case["standard_reopened"] = standard_fixture_identity(document, call, "standard-reopened")
        checked(case["standard_reopened"] == {"native_value": 7, "native_name": "GB"},
                "reopened standard fixture identity differs")
    if kind == 3:
        case["configurations_reopened"] = call("read-drawing-empty-configurations-reopened",
                                               lambda: _inspect_configurations(document))
        empty_drawing_configurations(case["configurations_reopened"])
    if kind == 1:
        case["geometry_reopened"] = part_geometry(document, call)
        for key in ("volume_mm3", "surface_area_mm2"):
            checked(math.isclose(case["geometry"][key], case["geometry_reopened"][key], rel_tol=1e-9, abs_tol=1e-6),
                    "annotation part geometry changed after reopening")
        checked(all(math.isclose(case["geometry"]["centroid_mm"][axis], case["geometry_reopened"]["centroid_mm"][axis],
                                 rel_tol=0, abs_tol=1e-6) for axis in ("x", "y", "z")),
                "annotation part centroid changed after reopening")
    checked(hashlib.sha256(path.read_bytes()).hexdigest() == digest and not _com_value(document, "GetSaveFlag"),
            "annotation fixture readback changed its file or modified flag")
    case["file_sha256"] = digest
    title = _com_value(document, "GetTitle")
    live["document"] = document = None
    call("close-reopened-annotation-fixture", lambda: app.CloseDoc(title))
    checked(_com_value(app, "GetDocumentCount") == 0, "reopened annotation fixture remains open")
    checked(_com_value(app, "GetProcessID") == report["host"]["process_id"], "annotation fixture preparation changed host")
    if initialize_gb:
        checked(hashlib.sha256(selected_template.read_bytes()).hexdigest() == case["fixture_template_sha256"],
                "standard fixture template changed during preparation")
    case["success"] = True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--swconst", type=Path, required=True)
    parser.add_argument("--drawing-template", type=Path, required=True)
    parser.add_argument("--part-template", type=Path)
    parser.add_argument("--assembly-template", type=Path)
    parser.add_argument("--initialize-gb-standards-fixtures", action="store_true")
    args = parser.parse_args(argv)
    checked(args.swconst.is_file(), "official swconst type library is required")
    checked(args.drawing_template.is_file() and not args.drawing_template.is_symlink()
            and args.drawing_template.suffix.lower() == ".drwdot" and args.drawing_template.stat().st_size > 0,
            "an explicit regular nonempty drawing template is required")
    for template, suffix in ((args.part_template, ".prtdot"), (args.assembly_template, ".asmdot")):
        if template is not None:
            checked(template.is_file() and not template.is_symlink() and template.suffix.lower() == suffix
                    and template.stat().st_size > 0, "explicit model template must be a regular nonempty file")
    checked((args.part_template is None) == (args.assembly_template is None),
            "both explicit model templates are required together")
    checked(not args.initialize_gb_standards_fixtures or args.part_template is not None,
            "GB standards fixture initialization requires both explicit model templates")
    args.output_dir.mkdir()

    def case_runner(*arguments, **keywords):
        return prepare_case(*arguments, **keywords, drawing_template=args.drawing_template.resolve(),
                            part_template=args.part_template.resolve() if args.part_template else None,
                            assembly_template=args.assembly_template.resolve() if args.assembly_template else None,
                            initialize_gb=args.initialize_gb_standards_fixtures)

    return harness.run(
        args.output_dir.resolve(), args.swconst.resolve(), False,
        case_runner=case_runner,
        case_plan=[(kind, "front", False) for kind in KINDS],
        diagnostic_case="document-annotations-fixture-preparation",
    )


if __name__ == "__main__":
    raise SystemExit(main())
