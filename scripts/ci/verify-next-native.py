"""Opt-in hosted probes. No existing model paths or attachment."""
import argparse
import hashlib
import importlib.util
from pathlib import Path

from swcli.hosts.windows import _com_value as read
from swcli.hosts.windows_documents import open_windows_document_with_handle
from swcli.hosts.windows_save_as import save_as3


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runner = load("verify-circle-position.py")
checked = runner.checked


def contour(app, output, constants, plane, reverse, call, case, report, live, **kwargs):
    probe = runner.load_helper("gate_support/contour_native.py")
    result = probe.run_smoke(app, output, admitted_pid=report["host"]["process_id"])
    checked(result["success"], "contour smoke failed")
    case["success"] = True


def drawing(app, output, constants, plane, reverse, call, case, report, live, **kwargs):
    import pythoncom

    installation = Path(runner.owned.EXPECTED_CI_IMAGE).parent
    template = runner.load_helper("gate_support/drawing_template.py").drawing_template(
        None, installation=installation)
    paper = load("verify-drawing-calibration.py").read_paper_constant(
        pythoncom, installation / "swconst.tlb")
    observe = runner.load_helper("gate_support/drawing_sheet_inventory.py").observe

    def close():
        name = read(live["document"], "GetTitle")
        call("close", lambda: app.CloseDoc(name))
        live["document"] = None
        runner.harness.require_catalog(app, (), call, "after-close")

    for count in (1, 3):
        frame = case[str(count)] = {}
        path = output / ("drawing-%s.SLDDRW" % count)
        doc = live["document"] = call("create", lambda: app.NewDocument(str(template), paper, 0., 0.))
        checked(read(doc, "GetSheetCount") == 1, "expected one initial sheet")
        names = list(read(doc, "GetSheetNames"))
        if count == 3:
            props = read(read(doc, "GetCurrentSheet"), "GetProperties2")
            for name in ("定位-2", "Review-3"):
                checked(call("add-sheet", lambda: doc.NewSheet3(
                    name, paper, 13, 1., 1., bool(props[4]), "", props[5], props[6], "")),
                    "adding test sheet failed")
                names.append(name)
            frame["rebuilt"] = []
            for name in names:
                if read(read(doc, "GetCurrentSheet"), "GetName") != name:
                    checked(doc.ActivateSheet(name), "sheet activation failed")
                checked(read(read(doc, "GetCurrentSheet"), "GetName") == name,
                        "rebuilding unexpected sheet")
                checked(call("rebuild-generated-sheet", lambda: read(doc, "EditRebuild3")) is True,
                        "generated sheet rebuild failed")
                frame["rebuilt"].append(name)
            checked(doc.ActivateSheet(names[1]), "fixture activation failed")
        frame["before_save_order"] = list(read(doc, "GetSheetNames"))
        checked(frame["before_save_order"] == names, "generated tab order differs")
        frame["expected"] = names
        selected = names[count // 2]
        checked(read(read(doc, "GetCurrentSheet"), "GetName") == selected, "fixture active sheet differs")
        receipt = frame["save"] = {}
        checked(not path.exists() and save_as3(doc, str(path), receipt=receipt)
                and receipt["save_errors"] == receipt["save_warnings"] == 0, "fixture save failed")
        try:
            observe(app, doc, expected_path=str(path), expected_stamp=read(doc, "GetUpdateStamp"))
        except ValueError as exc:
            checked(str(exc) == "unsafe drawing state" and read(doc, "IsOpenedReadOnly") is False,
                    "wrong writable refusal")
            frame["writable_rejected"] = True
        else:
            raise RuntimeError("writable drawing accepted")
        close()
        digest = frame["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        opened, doc = call("reopen", lambda: open_windows_document_with_handle(
            str(path), app=app, read_only=True))
        live["document"] = doc
        frame["open"] = opened
        checked(opened["ok"] and opened["api_errors"] == 0 and doc is not None, "reopen failed")
        stamp = read(doc, "GetUpdateStamp")
        frame["entry"] = {key: read(doc, key) for key in
                          ("IsOpenedReadOnly", "IsOpenedViewOnly", "IsDetailingMode", "GetSaveFlag")}
        actual = frame["actual"] = observe(app, doc, expected_path=str(path), expected_stamp=stamp)
        checked(actual["sheet_names"] == names and actual["current_sheet"] == selected, "sheet order differs")
        try:
            observe(app, doc, expected_path=str(path), expected_stamp=stamp + 1)
        except ValueError as exc:
            checked(str(exc) == "drawing update stamp changed", "unexpected negative control")
            frame["stale_rejected"] = True
        else:
            raise RuntimeError("stale stamp accepted")
        close()
        checked(hashlib.sha256(path.read_bytes()).hexdigest() == digest, "drawing changed")
    case["success"] = True


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from gate_support.concentric_fixture import probe as concentric

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generate", required=True, choices=("contour", "drawing", "concentric"))
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    image = Path(runner.owned.EXPECTED_CI_IMAGE)
    args.output.mkdir()
    raise SystemExit(runner.run(args.output.resolve(), image.with_name("swconst.tlb"), image,
                                scenario={"drawing": drawing, "contour": contour, "concentric": concentric}[args.generate],
                                label=args.generate))
