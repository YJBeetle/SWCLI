"""Read and print the already saved revision drawing with a strictly stable queue."""

import argparse
import csv
import hashlib
import json
import math
import os
import re
from secrets import token_hex
from pathlib import Path
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ElementTree

from gate_support.unit_owned_native import capture
from swcli.daemon.server import PROG_ID, configure_resident_app
from swcli.hosts.drawing_geometry import require
from swcli.hosts.native_sequence import native_api_sequence
from swcli.hosts.native_trace import native_call, trace_native_request
from swcli.hosts.windows_drawing_bom import _table_dispatch
from swcli.hosts.windows_drawing_revision_tables import read_revision_table
from swcli.hosts.windows_drawings import _active, _get, _observe
from swcli.hosts.windows_open_modes import open_explicit_document

WRITTEN_NAME = "revision-lower-margin.SLDDRW"
PDF_NAME = "revision-lower-margin.PDF"
PDF_QUEUE = "Microsoft Print to PDF"
PDF_DRIVER = "Microsoft Print To PDF"
TRACE = "revision-private-virtual-print"
CONTRACT_SHA256 = "773fdb1e6a0d66d08e316ade0320f0905ff9783a0818cdac05d15bf5743aeda0"
SAVED_SHA = "269c8b2c08a1dc4f5116302141bf2c0b66911531d42a8a48d5f73a196e057877"
PART_SHA = "542c6532f82caf3dba73879b2fb8ef77ed90d8b3bb357371a6492fa89fb933a1"
WRITER_RECORD_SHA = "66672eb4bfdc12456e1202cb93c80fe459217c5fba47df4fa18cffcea8649be8"
WRITER_SUPERVISOR_SHA = "85b9caf7e69250f93a5dff77df46075aea51f34af8c2710c04eb18ecebdea37d"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def error_info(error):
    return {"type": type(error).__name__, "message": str(error)}


def method(owner, name, *args):
    flag = getattr(owner, "_FlagAsMethod", None)
    if flag is not None:
        flag(name)
    return getattr(owner, name)(*args)


def observe(record, key, operation):
    try:
        record[key] = operation()
    except Exception as error:
        record[key] = {"error": error_info(error)}


def file_receipt(path, magic):
    if not path.is_file():
        return {"valid": False, "missing": True}
    data = path.read_bytes()
    complete = magic != b"%PDF-" or data.rstrip().endswith(b"%%EOF")
    result = {"sha256": hashlib.sha256(data).hexdigest(), "size_bytes": len(data),
              "valid": data.startswith(magic) and complete}
    if magic == b"BM":
        result["pixel_size"] = [int.from_bytes(data[index:index + 4], "little", signed=True)
                                for index in (18, 22)]
        width, height = result["pixel_size"]
        result["valid"] = result["valid"] and len(data) >= 26 and width > 0 and height != 0
    return result


def snapshot_annotation(doc, table, record):
    annotation = _get(table, "GetAnnotation")
    for name in ("Layer", "Visible", "GetPosition", "GetVisualProperties"):
        observe(record, name, lambda name=name: _get(annotation, name))
    for name in ("AnchorType", "Anchored", "RowCount", "ColumnCount"):
        observe(record, name, lambda name=name: _get(table, name))
    for name, count_key, output_key in (
        ("GetColumnWidth", "ColumnCount", "column_widths_m"),
        ("GetRowHeight", "RowCount", "row_heights_m"),
    ):
        count = record[count_key]
        if type(count) is int and 1 <= count <= 16:
            observe(record, output_key, lambda: [method(table, name, index) for index in range(count)])
    observe(record, "layers", lambda: read_layers(doc))


def read_layers(doc):
    manager = _get(doc, "GetLayerManager")
    result = {"current": _get(manager, "GetCurrentLayer"), "layers": []}
    names = _get(manager, "GetLayerList") or ()
    require(len(names) <= 32, "layer list exceeds diagnostic scope")
    for name in names:
        layer = method(manager, "GetLayer", name)
        row = {"name": name}
        for member in ("GetID", "Visible", "Printable", "Color"):
            observe(row, member, lambda member=member: _get(layer, member))
        result["layers"].append(row)
    return result


def document_state(doc):
    return {member: _get(doc, member) for member in
            ("GetPathName", "IsOpenedReadOnly", "IsOpenedViewOnly", "GetSaveFlag", "GetUpdateStamp")}


def open_case(app, model, part, path, contract, record, *, readonly=False):
    opened = record["open"] = {}
    doc = open_explicit_document(app, path, 3, "resolved", {}, readonly, None, opened)
    mode = opened["open_mode"]
    require(doc is not None and opened["api_errors"] == opened["api_warnings"] == 0
            and mode["actual_read_only"] is readonly and mode["view_only"] is False
            and mode["detailing_mode"] is False and mode["actual"] == "resolved"
            and mode["resolved_count"] == 4, "target drawing did not open with four actual resolved views and the requested access")
    record["before_state"] = document_state(doc)
    require(record["before_state"]["GetSaveFlag"] is False, "fixture open is already dirty")
    observe_case(app, model, part, doc, contract, record)
    return doc


def observe_case(app, model, part, doc, contract, record):
    _active(app, doc)
    geometry = record["geometry"] = {}
    views = _observe(doc, geometry)
    require(len(views) == len(geometry["views"]) == 4, "expected four drawing views")
    refs = record["references"] = []
    for view, info in zip(views, geometry["views"]):
        actual = _get(view, "ReferencedDocument")
        actual_path = Path(_get(actual, "GetPathName")).resolve()
        advertised = Path(info.pop("path")).resolve()
        identical = method(app, "IsSame", actual, model)
        refs.append({"name": info["name"], "advertised": str(advertised),
                     "actual": str(actual_path), "identity": identical})
        require(actual_path == advertised == part and identical == 1,
                "drawing view reference differs from admitted local part")
    require(geometry == contract["geometry"], "model view geometry differs from archived contract")
    sheet = _get(doc, "GetCurrentSheet")
    revision = _get(sheet, "RevisionTable")
    record["table"] = read_revision_table(doc, geometry["sheet"]["name"])
    require(revision is not None and record["table"] == contract["insert"]["table"],
            "saved table no longer matches the archived contract")
    table = _table_dispatch(revision)
    snapshot_annotation(doc, table, record.setdefault("annotation", {}))
    record["cell_typography"] = cell_typography(table, record["annotation"])


def capture_screen(doc, path, record):
    require(not path.exists(), "bitmap path already exists")
    result = record["screen"] = {"api": "IModelDoc2.SaveBMP"}
    try:
        result["return"] = method(doc, "SaveBMP", str(path), 0, 0)
    finally:
        result["artifact"] = file_receipt(path, b"BM")


POLICY_PATHS = (
    r"Software\Microsoft\Windows NT\CurrentVersion\Windows",
    r"Software\Policies\Microsoft\Windows NT\Printers",
    r"Software\Microsoft\PolicyManager\current\device\ADMX_Printing",
    r"Software\Microsoft\PolicyManager\current\user\ADMX_Printing",
)
JOB_FIELDS = ("JobId", "pMachineName", "pUserName", "pDocument", "Status")


def windows_policy():
    import winreg

    observations = {}
    for path in POLICY_PATHS:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_QUERY_VALUE) as key:
                value, kind = winreg.QueryValueEx(key, "LegacyDefaultPrinterMode")
        except FileNotFoundError:
            observations[path] = None
        else:
            require(type(value) is int and kind == winreg.REG_DWORD and value in (0, 1),
                    "default-printer policy has unexpected type or value")
            observations[path] = [value, kind]
    return observations


def manual_default_mapping(values):
    # Microsoft documents that Enabled disables last-printer management.
    # Validate the actual installed ADMX value mapping rather than assuming 1.
    if values.get(POLICY_PATHS[0]) != [1, 4] or any(value not in (None, [1, 4]) for value in values.values()):
        return None
    directory = Path(os.environ["SystemRoot"]) / "PolicyDefinitions"
    path = directory / "Printing.admx"
    if not path.is_file():
        return None
    tree = ElementTree.parse(path)
    policies = [item for item in tree.findall(".//{*}policy")
                if item.get("name") == "LegacyDefaultPrinterMode"
                and item.get("class") == "User" and item.get("key", "").casefold() == POLICY_PATHS[0].casefold()
                and item.get("valueName") == "LegacyDefaultPrinterMode"]
    if len(policies) != 1:
        return None
    value = policies[0].find("{*}enabledValue/{*}decimal")
    disabled = policies[0].find("{*}disabledValue/{*}decimal")
    if value is None or value.get("value") != "1" or disabled is None or disabled.get("value") != "0":
        return None
    return {"sha256": digest(path), "windows_manages_default": False, "enabled": 1, "disabled": 0}


def assert_no_running_cad(com_client):
    tasklist = Path(os.environ["SystemRoot"]) / "System32" / "tasklist.exe"
    result = subprocess.run((str(tasklist), "/FI", "IMAGENAME eq SLDWORKS.exe", "/FO", "CSV", "/NH"),
                            capture_output=True, check=True, timeout=10)
    rows = list(csv.reader(result.stdout.decode("latin-1").splitlines()))
    require(not any(row and row[0].strip().casefold() == "sldworks.exe" for row in rows),
            "pre-existing SOLIDWORKS process observed before COM activation")
    try:
        com_client.GetActiveObject(PROG_ID)
    except Exception as error:
        # MK_E_UNAVAILABLE means no running registered object. Any other COM
        # result is ambiguous and must not be followed by a new activation.
        if getattr(error, "hresult", None) != -2147221021:
            raise
    else:
        raise RuntimeError("pre-existing SOLIDWORKS COM object observed")


def process_session(pid):
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    query = kernel.ProcessIdToSessionId
    query.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    query.restype = wintypes.BOOL
    session = wintypes.DWORD()
    if not query(pid, ctypes.byref(session)):
        raise ctypes.WinError(ctypes.get_last_error())
    return session.value


def process_architecture(handle=None):
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    query = kernel.IsWow64Process2
    query.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.USHORT), ctypes.POINTER(wintypes.USHORT)]
    query.restype = wintypes.BOOL
    if handle is None:
        current = kernel.GetCurrentProcess
        current.argtypes = []
        current.restype = wintypes.HANDLE
        handle = current()
    process, native = wintypes.USHORT(), wintypes.USHORT()
    if not query(int(handle), ctypes.byref(process), ctypes.byref(native)):
        raise ctypes.WinError(ctypes.get_last_error())
    return {"process_machine": process.value, "native_machine": native.value}


def queue_snapshot():
    import win32print
    import win32service

    keys = ("pPrinterName", "pDriverName", "pPortName", "pServerName", "Attributes", "cJobs", "Status")
    names = [entry["pPrinterName"] for entry in
             win32print.EnumPrinters(win32print.PRINTER_ENUM_LOCAL, None, 2)
             if entry.get("pPrinterName") == PDF_QUEUE]
    queues, jobs = [], []
    if len(names) == 1:
        # The default access granted by this plain OpenPrinter is used only to read.
        handle = win32print.OpenPrinter(PDF_QUEUE)
        try:
            printer = win32print.GetPrinter(handle, 2)
            queues = [{key: printer.get(key) for key in keys}]
            for raw in win32print.EnumJobs(handle, 0, 16, 2):
                submitted = raw.get("Submitted")
                value = {field: raw.get(field) for field in JOB_FIELDS}
                value["submitted_utc"] = (submitted.timestamp() if submitted is not None
                                          and submitted.tzinfo is not None else None)
                jobs.append(value)
        finally:
            win32print.ClosePrinter(handle)
    manager = win32service.OpenSCManager(None, None, win32service.SC_MANAGER_CONNECT)
    try:
        service = win32service.OpenService(manager, "Spooler", win32service.SERVICE_QUERY_STATUS)
        try:
            running = win32service.QueryServiceStatus(service)[1] == win32service.SERVICE_RUNNING
        finally:
            win32service.CloseServiceHandle(service)
    finally:
        win32service.CloseServiceHandle(manager)
    default = win32print.GetDefaultPrinter()
    policy = windows_policy()
    manual = manual_default_mapping(policy) if default != PDF_QUEUE else None
    return {"matched_count": len(names), "queues": queues, "jobs": jobs,
            "default_printer": default, "spooler_running": running,
            "legacy_default_policy": policy, "manual_default_mapping": manual}


def qualify_queue(snapshot):
    local, shared, network, work_offline = 0x40, 0x08, 0x10, 0x400
    require(snapshot["matched_count"] == 1 and len(snapshot["queues"]) == 1,
            "expected exactly one named virtual PDF queue")
    item = snapshot["queues"][0]
    attributes = item["Attributes"]
    require(item["pPrinterName"] == PDF_QUEUE and item["pDriverName"] == PDF_DRIVER
            and item["pPortName"] == "PORTPROMPT:" and item["pServerName"] in (None, "")
            and type(attributes) is int and attributes & local
            and not attributes & (shared | network | work_offline)
            and snapshot["spooler_running"] is True, "exact local and online virtual queue identity differs")
    default = snapshot["default_printer"]
    require(default == PDF_QUEUE or (type(default) is str and bool(default)
            and type(snapshot["manual_default_mapping"]) is dict
            and snapshot["manual_default_mapping"].get("windows_manages_default") is False),
            "Windows could auto-change the default printer during this run; read-only preflight stops")
    require(type(item["cJobs"]) is int and item["cJobs"] >= 0
            and type(item["Status"]) is int and item["Status"] >= 0, "invalid raw queue counters")
    return {**item, "jobs": snapshot["jobs"], "default_printer": snapshot["default_printer"],
            "spooler_running": snapshot["spooler_running"],
            "legacy_default_policy": snapshot["legacy_default_policy"],
            "manual_default_mapping": snapshot["manual_default_mapping"]}


def capture_queue(record, output_dir, phase):
    history = record.setdefault("printer_samples", [])
    sample = {"phase": phase, "monotonic_seconds": time.monotonic(), "system_utc_seconds": time.time()}
    try:
        sample["raw"] = queue_snapshot()
    except Exception as error:
        sample["query_error"] = error_info(error)
        raise
    finally:
        index = len(history) + 1
        temporary = output_dir / f"printer-sample-{index:03d}.pending"
        terminal = temporary.with_suffix(".json")
        require(not terminal.exists(), "printer evidence name already exists")
        write_once(temporary, sample)
        temporary.rename(terminal)
        history.append(sample)
    return qualify_queue(sample["raw"])


def queue_identity(sample):
    return {key: value for key, value in sample.items() if key not in ("cJobs", "Status", "jobs")}


def check_initial_queue(record, output_dir, phase="before"):
    observed = capture_queue(record, output_dir, phase)
    require((observed["cJobs"], observed["Status"]) == (0, 0) and not observed["jobs"],
            "selected virtual PDF queue already contains unrelated or busy work")
    return observed


def check_job(job, expected, sample_utc):
    name = job.get("pDocument")
    user = job.get("pUserName")
    computer = job.get("pMachineName")
    timestamp = job.get("submitted_utc")
    token_regex = r"(?<![a-fA-F0-9])" + re.escape(expected["unique_token"]) + r"(?![a-fA-F0-9])"
    require(type(job.get("JobId")) is int and job["JobId"] > 0 and type(name) is str
            and re.search(token_regex, name, re.IGNORECASE) is not None
            and type(user) is str and user.casefold() in expected["users"]
            and type(computer) is str and computer.lstrip("\\").casefold() in expected["machines"]
            and type(timestamp) in (int, float) and expected["start_utc"] - 2 <= timestamp <= sample_utc + 2,
            "observed queued job cannot be attributed to this one held CAD document")


def wait_for_print_queue(initial, record, output_dir, *, expected):
    # Only active I/O, busy, printing, waiting, or processing are transient.
    transient = 0x0100 | 0x0200 | 0x0400 | 0x2000 | 0x4000
    deadline = time.monotonic() + 12
    observed_job = None
    while True:
        observed = capture_queue(record, output_dir, "after")
        require(queue_identity(observed) == queue_identity(initial),
                "printer identity, defaults, policy or service changed")
        jobs, status = observed["cJobs"], observed["Status"]
        observed_jobs = observed["jobs"]
        require(len(observed_jobs) <= 1, "multiple queued jobs are outside the isolated print")
        if observed_jobs:
            require(expected is not None, "unexpected queued job appeared before our print")
            job = observed_jobs[0]
            check_job(job, expected, record["printer_samples"][-1]["system_utc_seconds"])
            require(observed_job in (None, job["JobId"]), "a second job was observed for a single print")
            observed_job = job["JobId"]
        if (jobs, status) == (0, 0) and not observed_jobs:
            record["print_job_evidence"] = {"observed_qualified_job_id": observed_job,
                       "classification": "matched_exact_job" if observed_job is not None else "no_job_seen"}
            return observed
        require(expected is not None and not status & ~transient and jobs <= 1
                and (jobs == 0 or len(observed_jobs) == 1),
                "queue reported an unowned job or nontransient status")
        remaining = deadline - time.monotonic()
        require(remaining > 0, "virtual PDF queue remained busy after 12 seconds")
        time.sleep(min(.5, remaining))


def print_pdf(doc, target, record):
    require(not target.exists(), "virtual print path already exists")
    extension = _get(doc, "Extension")
    spec = _get(extension, "GetPrintSpecification")
    require(spec is not None, "native print specification is unavailable")
    spec.PrinterQueue = PDF_QUEUE
    spec.PrintToFile = True
    spec.PrintFile = str(target)
    observed = record["spec"] = {member: _get(spec, member) for member in
                                 ("PrinterQueue", "PrintToFile", "PrintFile", "SheetCount", "ScaleMethod", "PrintRange")}
    require(observed["PrinterQueue"] == PDF_QUEUE and observed["PrintToFile"] is True
            and Path(observed["PrintFile"]).resolve() == target
            and (observed["SheetCount"], observed["ScaleMethod"]) == (1, 1),
            "print specification differs from the verified single-sheet virtual queue route")
    record["method_attempted"] = True
    try:
        returned = native_call(TRACE, "IModelDocExtension.PrintOut4",
                               lambda: method(extension, "PrintOut4", PDF_QUEUE, str(target), spec))
        record["returned_without_exception"] = True
        record["void_result"] = returned
        require(returned is None, "native PrintOut4 must have a void result")
        deadline = time.monotonic() + 20
        previous = None
        while time.monotonic() < deadline:
            asset = file_receipt(target, b"%PDF-")
            if asset.get("valid") and asset == previous:
                record["stable"] = True
                break
            previous = asset
            time.sleep(.5)
    finally:
        record["artifact"] = file_receipt(target, b"%PDF-")
    require(record.get("stable") and record["artifact"]["valid"],
            "virtual print did not produce one stable preliminary PDF")


def write_once(path, record):
    with path.open("x", encoding="utf-8") as writer:
        json.dump(record, writer, indent=2, ensure_ascii=False)
        writer.flush()
        os.fsync(writer.fileno())


def cell_typography(table, annotation):
    row_count, column_count = (annotation[key] for key in ("RowCount", "ColumnCount"))
    if (row_count, column_count) != (3, 5):
        return []
    rows = []
    for row in range(row_count):
        for column in range(column_count):
            cell = {"row": row, "column": column}
            observe(cell, "use_doc_text_format", lambda: method(table, "GetCellUseDocTextFormat", row, column))

            def get_format():
                fmt = method(table, "GetCellTextFormat", row, column)
                props = {}
                for member in ("TypeFaceName", "CharHeight", "CharHeightInPts", "IsHeightSpecifiedInPts"):
                    observe(props, member, lambda member=member: _get(fmt, member))
                return props

            observe(cell, "format", get_format)
            rows.append(cell)
    return rows


def near(observed, expected):
    return type(observed) in (int, float) and math.isclose(observed, expected, rel_tol=0, abs_tol=1e-8)


def matches_position(observed, expected):
    return isinstance(observed, (list, tuple)) and len(observed) == len(expected) and all(
        near(value, target) for value, target in zip(observed, expected))


def sealed_inputs(fixtures, record):
    files = {"drawing": fixtures / WRITTEN_NAME, "part": fixtures / "detail-fixture.SLDPRT",
             "worker": fixtures / "signed-writer-terminal.json", "supervisor": fixtures / "signed-writer-supervisor.json",
             "contract": fixtures / "writer-contract.json"}
    sealed = {"drawing": SAVED_SHA, "part": PART_SHA, "worker": WRITER_RECORD_SHA,
              "supervisor": WRITER_SUPERVISOR_SHA, "contract": CONTRACT_SHA256}
    observed = {key: digest(path) for key, path in files.items()}
    record["sealed_input_sha256"] = observed
    require(observed == sealed, "saved drawing or its sealed provenance differs")
    worker = json.loads(files["worker"].read_text(encoding="utf-8"))
    supervisor = json.loads(files["supervisor"].read_text(encoding="utf-8"))
    save = worker["save_drawing"]
    require(worker["phase"] == "writer" and worker["ok"] is True and save["ok"] is True
            and save["api_saved"] is True and save["api_errors"] == save["api_warnings"] == 0
            and save["sha256"] == save["after_close_sha256"] == SAVED_SHA
            and worker["cad_identity"] == supervisor["cad_identity"]
            and supervisor["cad_signaled_before_cleanup"] is True
            and worker["cad_exit_code"] == supervisor["cad_exit_code"] == 1,
            "historical writer provenance differs from the retained saved bytes")
    record["historical_writer"] = {
        "save_as_ok": True, "cad_natural_exit": worker["cad_exit_code"],
        "evidence_is_fixture_provenance_only": True,
    }
    return {"paths": {key: files[key] for key in ("drawing", "part")},
            "expected": {key: observed[key] for key in ("drawing", "part")},
            "all_paths": files, "all_hashes": observed, "saved_writer": worker}


def check_reader_hashes(args, record, inputs):
    actual = {key: digest(path) for key, path in inputs["all_paths"].items()}
    require(actual == inputs["all_hashes"], "a sealed source file changed")
    names = record.get("scratch_names") or {}
    copies = {key: args.output_dir / value for key, value in names.items()}
    observed = {key: digest(path) for key, path in copies.items() if path.is_file()}
    record["source_after_sha256"] = actual
    record["copy_after_sha256"] = observed
    require(all(value == inputs["expected"][key] for key, value in observed.items()),
            "printing changed a scratch CAD file")
    if record["ok"]:
        require(observed == inputs["expected"], "successful reader lacks verified scratch copies")


def owned_job_identity(token):
    import win32api

    local = win32api.GetComputerName()
    user = win32api.GetUserName()
    require(local and user, "actual current Windows process identity is unavailable")
    users = {user.casefold(), ("\\".join((local,user))).casefold()}
    if hasattr(win32api, "GetUserNameEx"):
        try:
            users.add(win32api.GetUserNameEx(2).casefold())
        except Exception as error:
            if getattr(error, "winerror", None) not in (1332, 1355):
                raise
    return {"unique_token": token, "users": sorted(users),
            "machines": [local.casefold()], "start_utc": time.time()}


def run_reader(app, args, record, checkpoint, inputs):
    source = inputs["paths"]
    copies = {name: args.output_dir / record["scratch_names"][name] for name in source}
    for name, path in source.items():
        require(digest(path) == inputs["expected"][name], "writer input changed before the copy")
        with copies[name].open("xb") as output, path.open("rb") as incoming:
            shutil.copyfileobj(incoming, output)
        require(digest(copies[name]) == inputs["expected"][name], "reader copy differs")
    record["input_sha256"] = inputs["expected"]
    part = copies["part"].resolve()
    part_open = record["model_open"] = {}
    model = open_explicit_document(app, part, 1, "resolved", {}, True, None, part_open)
    require(model is not None and part_open["open_mode"]["actual_read_only"] is True
            and part_open["api_errors"] == part_open["api_warnings"] == 0, "reader model is not actual clean readonly")
    require(record["cad_identity"]["pid"] != inputs["saved_writer"]["cad_identity"]["pid"] or
            record["cad_identity"]["creation_timestamp"] !=
            inputs["saved_writer"]["cad_identity"]["creation_timestamp"], "reader reused the writer's CAD")
    contract_path = args.fixtures / "writer-contract.json"
    require(digest(contract_path) == CONTRACT_SHA256, "sealed writer contract changed")
    contract = json.loads(contract_path.read_text(encoding="utf-8"))
    before = record["before"] = {}
    doc = open_case(app, model, part, copies["drawing"].resolve(), contract, before, readonly=True)
    try:
        observed_writer = inputs["saved_writer"]["after"]
        position = before["annotation"]["GetPosition"]
        plan = inputs["saved_writer"]["position_plan"]
        require(matches_position(position, plan["requested_m"]) and matches_position(position, (.28, .042, 0.0))
                and plan["minimum_vertical_clearance_m"] >= .005,
                "independent readonly open did not persist the separated table")
        require(all(json.dumps(before[key], sort_keys=True) == json.dumps(observed_writer[key], sort_keys=True)
                    for key in ("table", "geometry", "cell_typography", "annotation")),
                "readonly drawing differs from the writer position, revision cells or views")
        capture_screen(doc, args.output_dir / "reader.bmp", before)
        require(before["screen"]["artifact"]["valid"] and before["screen"]["return"] is True,
                "native readonly drawing screen was not captured")
        require(document_state(doc) == before["before_state"], "document state changed before print")
        title = _get(doc, "GetTitle")
        require(record["print_job_token"] in title, "opened CAD document title lost the unique print token")
        before_queue = check_initial_queue(record, args.output_dir, "before-print")
        require(queue_identity(before_queue) == queue_identity(record["printer_before"]),
                "queue identity or policy changed before the print")
        print_result = record["print"] = {"path": str(args.output_dir / PDF_NAME)}
        checkpoint()
        try:
            record["print_job_identity"] = owned_job_identity(record["print_job_token"])
            print_pdf(doc, (args.output_dir / PDF_NAME).resolve(), print_result)
        finally:
            record["after_print_state"] = document_state(doc)
            checkpoint()
        require(record["after_print_state"] == before["before_state"],
                "virtual printing changed actual access, file state or document update stamp")
        after = record["after"] = {}
        observe_case(app, model, part, doc, contract, after)
        require(all(before[key] == after[key] for key in
                    ("table", "geometry", "references", "cell_typography", "annotation")),
                "virtual printing changed drawing, view bindings or revision content")
    finally:
        prior_error = sys.exc_info()[1]
        try:
            method(app, "CloseDoc", _get(doc, "GetTitle"))
        except Exception as cleanup_error:
            record["cleanup_errors"].append(error_info(cleanup_error))
            if prior_error is None:
                raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("output-dir", "fixtures", "expected-image", "admission"):
        parser.add_argument("--" + field, type=Path, required=True)
    parser.add_argument("--require-native-x64", action="store_true")
    args = parser.parse_args()
    args.output_dir.mkdir()

    import pythoncom
    import win32api
    import win32com.client
    import win32event
    import win32process

    record = {"diagnostic_only": True, "phase": "reader-only", "ok": False, "cleanup_errors": []}
    app = handle = inputs = None
    owned = False

    index = 0

    def checkpoint():
        nonlocal index
        index += 1
        write_once(args.output_dir / f"revision-{index:03d}.json", record)

    pythoncom.CoInitialize()
    try:
        inputs = sealed_inputs(args.fixtures, record)
        record["python_architecture"] = process_architecture()
        if args.require_native_x64:
            require(record["python_architecture"] == {"process_machine": 0, "native_machine": 0x8664},
                    "x64 lane requires real native AMD64 before CAD launches")
        record["printer_before"] = check_initial_queue(record, args.output_dir)
        token = record["print_job_token"] = token_hex(8)
        record["scratch_names"] = {"part": inputs["paths"]["part"].name,
                                   "drawing": f"revision-lower-margin-{token}.SLDDRW"}
        record["worker_session"] = process_session(os.getpid())
        require(record["worker_session"] != 0, "reader requires an authorized interactive Windows session")
        assert_no_running_cad(win32com.client)
        launched = time.time()
        app = win32com.client.DispatchEx(PROG_ID)
        handle, record["cad_identity"] = capture(_get(app, "GetProcessID"), launched, str(args.expected_image),
                                                terminate_right=False)
        record["cad_session"] = process_session(record["cad_identity"]["pid"])
        require(record["cad_session"] == record["worker_session"], "CAD process belongs to another Windows session")
        checkpoint()
        deadline = time.monotonic() + 20
        while not args.admission.is_file():
            require(time.monotonic() < deadline, "external owned-handle admission timed out")
            time.sleep(.1)
        require(json.loads(args.admission.read_text(encoding="utf-8")) == record["cad_identity"],
                "external CAD admission differs from worker identity")
        owned = True
        record["cad_architecture"] = process_architecture(handle)
        if args.require_native_x64:
            require(record["cad_architecture"] == {"process_machine": 0, "native_machine": 0x8664},
                    "held SOLIDWORKS process is not native AMD64")
        configure_resident_app(app, visible=True)
        os.environ["SWCLI_TRACE_NATIVE_CALLS"] = "1"
        with trace_native_request("revision-private-virtual-print-reader", TRACE):
            run_reader(app, args, record, checkpoint, inputs)
        record["ok"] = True
    except Exception as error:
        record["error"] = error_info(error)
    finally:
        if owned and app is not None:
            try:
                docs = _get(app, "GetDocuments") or ()
                for raw in docs:
                    method(app, "CloseDoc", _get(win32com.client.Dispatch(raw), "GetTitle"))
                require(not _get(app, "GetDocuments"), "CAD still has documents")
                _get(app, "ExitApp")
                record["exit_app_returned"] = True
            except Exception as error:
                record["cleanup_errors"].append(error_info(error))
        pythoncom.CoUninitialize()
        if handle is not None:
            try:
                require(win32event.WaitForSingleObject(handle, 30000) == win32event.WAIT_OBJECT_0,
                        "owned CAD did not signal within exit budget")
                record["cad_exit_code"] = win32process.GetExitCodeProcess(handle)
            except Exception as error:
                record["cleanup_errors"].append(error_info(error))
            finally:
                win32api.CloseHandle(handle)
        try:
            if inputs is not None:
                check_reader_hashes(args, record, inputs)
            if "printer_before" in record:
                expected = (record.get("print_job_identity")
                            if record.get("print", {}).get("method_attempted") is True else None)
                record["printer_after"] = wait_for_print_queue(record["printer_before"], record, args.output_dir,
                                                               expected=expected)
        except Exception as error:
            record["evidence_error"] = error_info(error)
            record["ok"] = False
        checkpoint()
    require(record["ok"] and not record["cleanup_errors"] and record.get("cad_exit_code") == 0,
            "reader, queue or native CAD shutdown failed; inspect numbered receipts")


if __name__ == "__main__":
    main()
