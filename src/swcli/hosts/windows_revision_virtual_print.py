"""Print one saved read-only revision drawing to the verified local PDF queue."""

from hashlib import sha256
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import time

from .drawing_geometry import numbers, require
from .native_trace import native_call
from .windows import _error
from .windows_drawing_bom import _table_dispatch
from .windows_drawing_details import _same
from .windows_drawing_revision_tables import read_revision_table
from .windows_drawing_table_instances import require_table_runtime
from .windows_drawings import _active, _get, _observe

QUEUE = "Microsoft Print to PDF"
DRIVER = "Microsoft Print To PDF"
POLICY_PATHS = (
    r"Software\Microsoft\Windows NT\CurrentVersion\Windows",
    r"Software\Policies\Microsoft\Windows NT\Printers",
    r"Software\Microsoft\PolicyManager\current\device\ADMX_Printing",
    r"Software\Microsoft\PolicyManager\current\user\ADMX_Printing",
)
TRANSIENT_STATUS = 0x0100 | 0x0200 | 0x0400 | 0x2000 | 0x4000


def _method(owner, name, *args):
    flag = getattr(owner, "_FlagAsMethod", None)
    if flag is not None:
        flag(name)
    return native_call("revision-virtual-print", name, lambda: getattr(owner, name)(*args))


def _digest(path):
    with path.open("rb") as stream:
        checksum = sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def _printer_policy():
    import winreg

    values = []
    for path in POLICY_PATHS:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_QUERY_VALUE) as key:
                value, kind = winreg.QueryValueEx(key, "LegacyDefaultPrinterMode")
        except FileNotFoundError:
            values.append(None)
        else:
            require(type(value) is int and kind == winreg.REG_DWORD and value in (0, 1),
                    "default printer policy has an unexpected type or value")
            values.append(value)
    return values


def _queue():
    import win32print
    import win32service

    names = [entry["pPrinterName"] for entry in win32print.EnumPrinters(
        win32print.PRINTER_ENUM_LOCAL, None, 2) if entry.get("pPrinterName") == QUEUE]
    require(names == [QUEUE], "expected one local Microsoft Print to PDF queue")
    handle = win32print.OpenPrinter(QUEUE)
    try:
        printer = win32print.GetPrinter(handle, 2)
        jobs = win32print.EnumJobs(handle, 0, 16, 2)
    finally:
        win32print.ClosePrinter(handle)
    attributes = printer["Attributes"]
    require(printer["pPrinterName"] == QUEUE and printer["pDriverName"] == DRIVER
            and printer["pPortName"] == "PORTPROMPT:" and printer["pServerName"] in (None, "")
            and type(attributes) is int and attributes & 0x40 and not attributes & (0x08 | 0x10 | 0x400),
            "virtual PDF queue must match the verified local driver and port and be online")

    service_manager = win32service.OpenSCManager(None, None, win32service.SC_MANAGER_CONNECT)
    try:
        service = win32service.OpenService(service_manager, "Spooler", win32service.SERVICE_QUERY_STATUS)
        try:
            require(win32service.QueryServiceStatus(service)[1] == win32service.SERVICE_RUNNING,
                    "Windows Print Spooler must be running")
        finally:
            win32service.CloseServiceHandle(service)
    finally:
        win32service.CloseServiceHandle(service_manager)

    default = win32print.GetDefaultPrinter()
    require(default == QUEUE, "Microsoft Print to PDF must already be the current Windows default printer")
    count, status = printer["cJobs"], printer["Status"]
    require(type(count) is int and count >= 0 and type(status) is int and status >= 0,
            "unavailable Windows print queue counters")
    return (attributes, default, _printer_policy()), count, status, jobs


def _wait_idle(identity, title, start):
    import win32api

    user = win32api.GetUserName().casefold()
    computer = win32api.GetComputerName().casefold()
    users = {user, computer + "\\" + user}
    if hasattr(win32api, "GetUserNameEx"):
        try:
            users.add(win32api.GetUserNameEx(2).casefold())
        except Exception as error:
            if getattr(error, "winerror", None) not in (1332, 1355):
                raise
    stem = Path(title.split(" - ", 1)[0]).stem
    require(bool(stem), "native drawing title is unavailable")
    pattern = re.compile(r"(?<![\w-])" + re.escape(stem) + r"(?![\w-])", re.IGNORECASE)
    deadline = time.monotonic() + 12
    observed_id = None
    while True:
        observed, count, status, jobs = _queue()
        require(observed == identity, "printer policy, default, or identity changed")
        if (count, status) == (0, 0) and not jobs:
            return "matched_exact_job" if observed_id is not None else "no_job_seen"
        require(count <= 1 and not status & ~TRANSIENT_STATUS and len(jobs) == count,
                "unexpected queued jobs or printer status")
        if jobs:
            job = jobs[0]
            job_id = job.get("JobId")
            submitted = job.get("Submitted")
            require(type(job_id) is int and job_id > 0 and observed_id in (None, job_id)
                    and pattern.search(job.get("pDocument") or "") is not None
                    and (job.get("pUserName") or "").casefold() in users
                    and (job.get("pMachineName") or "").lstrip("\\").casefold() == computer
                    and submitted is not None and submitted.tzinfo is not None
                    and start - 2 <= submitted.timestamp() <= time.time() + 2,
                    "queued job could not be attributed to this drawing")
            observed_id = job_id
        remaining = deadline - time.monotonic()
        require(remaining > 0, "virtual PDF queue did not become idle")
        time.sleep(min(.5, remaining))


def _pdf_receipt(path):
    if not path.is_file():
        return None
    with path.open("rb") as stream:
        size = stream.seek(0, 2)
        if size < 12:
            return None
        stream.seek(0)
        if stream.read(5) != b"%PDF-":
            return None
        stream.seek(max(0, size - 1024))
        if not stream.read().rstrip().endswith(b"%%EOF"):
            return None
    return {"size_bytes": size, "sha256": _digest(path)}


def _stable_pdf(path):
    previous = None
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        observed = _pdf_receipt(path)
        if observed is not None and observed == previous:
            return observed
        previous = observed
        time.sleep(.5)
    raise RuntimeError("virtual print did not produce a stable complete PDF")


def _document_state(document):
    return tuple(_get(document, name) for name in ("GetPathName", "IsOpenedReadOnly", "IsOpenedViewOnly",
                                                  "GetSaveFlag", "GetUpdateStamp"))


def _snapshot(app, document, sheet):
    _active(app, document)
    state = _document_state(document)
    require(_get(document, "GetType") == 3 and bool(state[0]) and state[1] is True
            and state[2] is False and state[3] is False and type(state[4]) is int
            and _get(document, "IsDetailingMode") is False,
            "print requires a saved, clean drawing already active in resolved read-only mode")
    drawing = Path(state[0]).resolve(strict=True)
    geometry = {}
    views = _observe(document, geometry)
    require(geometry["sheet"]["name"] == sheet and len(views) == 4,
            "print requires the named A4 sheet with four resolved model views")
    model = _get(views[0], "ReferencedDocument")
    require(model is not None and _get(model, "GetType") == 1, "resolved part reference is unavailable")
    source_state = _document_state(model)
    require(bool(source_state[0]) and source_state[1] is True and source_state[2] is False
            and source_state[3] is False and type(source_state[4]) is int,
            "the resolved source part must be saved, clean and actually read-only")
    source_path = Path(source_state[0]).resolve(strict=True)
    require(all(_same(app, _get(view, "ReferencedDocument"), model)
                and Path(record["path"]).resolve(strict=True) == source_path
                for view, record in zip(views, geometry["views"])),
            "the four views must reference the same resolved part")

    revision = read_revision_table(document, sheet)
    require([row["revision"] for row in revision["revisions"]] == ["A"],
            "print requires one revision A in the requested sheet")
    table = _table_dispatch(_get(_get(document, "GetCurrentSheet"), "RevisionTable"))
    annotation = _get(table, "GetAnnotation")
    x, y, z = numbers(_get(annotation, "GetPosition"), 3, "revision table position")
    row_heights = [_method(table, "GetRowHeight", row) for row in range(len(revision["rows"]))]
    widths = [_method(table, "GetColumnWidth", column) for column in range(len(revision["columns"]))]
    require(all(value > 0 for value in numbers(row_heights, len(row_heights), "revision row heights"))
            and all(value > 0 for value in numbers(widths, len(widths), "revision column widths")),
            "revision table row or column sizes are invalid")
    bottom = y - sum(row_heights)
    require(_get(annotation, "Visible") == 1 and _get(table, "AnchorType") == 2
            and abs(z) <= 1e-6 and 0 < x - sum(widths) < x <= .297
            and 0 < bottom < y and min(view["outline"][1] for view in geometry["views"]) - y >= .005,
            "revision table must be visible below the model views with at least 5 mm of clearance")
    return state, source_state, geometry, revision, (x, y, z, widths, row_heights), drawing, source_path


def print_revision_pdf_windows(*, app, document, sheet, output):
    result = dict(ok=False, sheet=sheet, print_attempted=False)
    try:
        require_table_runtime(app)
        requested = Path(output)
        require(requested.is_absolute() and requested.suffix.casefold() == ".pdf"
                and ":" not in requested.name, "an absolute PDF output path is required")
        target = requested.parent.resolve(strict=True) / requested.name
        require(target.parent.is_dir() and not target.exists() and not target.is_symlink(),
                "the PDF output directory must exist and the output must not")
        before = _snapshot(app, document, sheet)
        originals = {_path: _digest(_path) for _path in before[-2:]}
        identity, count, status, jobs = _queue()
        require((count, status) == (0, 0) and not jobs, "virtual PDF queue must be idle before printing")
        with TemporaryDirectory(prefix="swcli-print-", dir=target.parent) as work_dir:
            temporary = Path(work_dir) / "revision.pdf"
            extension = _get(document, "Extension")
            spec = _get(extension, "GetPrintSpecification")
            require(spec is not None, "native print specification is unavailable")
            spec.PrinterQueue = QUEUE
            spec.PrintToFile = True
            spec.PrintFile = str(temporary)
            require(_get(spec, "PrinterQueue") == QUEUE and _get(spec, "PrintToFile") is True
                    and Path(_get(spec, "PrintFile")).resolve() == temporary
                    and (_get(spec, "SheetCount"), _get(spec, "ScaleMethod")) == (1, 1),
                    "native print specification differs from the verified single-sheet route")
            result["print_attempted"] = True
            started = time.time()
            title = _get(document, "GetTitle")
            try:
                require(_method(extension, "PrintOut4", QUEUE, str(temporary), spec) is None,
                        "native PrintOut4 must return void")
                receipt = _stable_pdf(temporary)
            except Exception:
                try:
                    result["queue_evidence"] = _wait_idle(identity, title, started)
                except Exception as queue_error:
                    result["queue_error"] = _error(queue_error)
                raise
            result["queue_evidence"] = _wait_idle(identity, title, started)
            require(_snapshot(app, document, sheet) == before
                    and all(_digest(path) == digest for path, digest in originals.items()),
                    "virtual printing changed the drawing, view references or source files")
            require(_pdf_receipt(temporary) == receipt, "the staged virtual PDF changed before publication")
            # On Windows rename fails if another process has already created the destination.
            temporary.rename(target)
        result.update(ok=True, output=str(target), printer=QUEUE, **receipt, source_unchanged=True)
    except Exception as error:
        result["error"] = _error(error)
    return result
