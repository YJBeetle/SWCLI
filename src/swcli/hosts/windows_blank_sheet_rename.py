"""Private structural validation for supervised work copies only."""
from copy import deepcopy
import ctypes
import json
import math
import re
from pathlib import Path
import sysconfig

from .. import drawing_sheet_edits as edits
from ..daemon.pose_generation import fingerprint
from .native_trace import native_call
from .windows import _com_value as read, _dispatch
from .windows_document_tables import _native_windows_runtime
from .windows_drawing_sheet_edits import WindowsSheetMetadata
from .windows_feature_inspection import _same
from .windows_open_modes import _OWNED_HOST

SHEET_IID = "{83A33D80-27C5-11CE-BFD4-00400513BB57}"
require = edits.require


_ROOT = Path(r"C:\Workspace\SWCLI-native-acceptance")
_CASES = ("e22-struct-writer", "e22-struct-negative")


def _private_source(path):
    """Only a standalone supervised packet, never arbitrary user drawings.

    The external launcher verifies the frozen manifest's SHA before execution.
    Its own deployment pin must not be chosen by a request parameter.
    """
    root = path.parent.parent.parent
    case = path.parent.name
    if (case not in _CASES or root.parent != _ROOT
            or not re.fullmatch("v03-" + case + "-[a-f0-9]{12}-01", root.name)
            or path != root / "receipt" / case / "copy.SLDDRW"
            or Path(__file__).resolve() != root / "v/Lib/site-packages/swcli/hosts/windows_blank_sheet_rename.py"):
        return None
    manifest = root / "manifest.json"
    if manifest.is_symlink() or manifest.resolve(strict=True) != manifest:
        return None
    info = json.loads(manifest.read_bytes())
    if (not isinstance(info, dict) or info.get("case") != case or not isinstance(info.get("files"), dict)
            or not isinstance(info.get("head"), str) or not re.fullmatch("[a-f0-9]{40}", info["head"])
            or root.name != "v03-" + case + "-" + info["head"][:12] + "-01"):
        return None
    source = fingerprint(root / "source.SLDDRW")
    work = fingerprint(path)
    if (info["files"].get("source.SLDDRW") == source[-1] == work[-1]
            and source[1:3] != work[1:3]):
        return work, source
    return None


def opening_source(values):
    """Passive admission only. Never change or fail an unrelated document.open."""
    try:
        if (_OWNED_HOST.get() is not True or values.get("mode") != "resolved"
                or values.get("read_only", False) is not False or values.get("configuration")):
            return None
        path = Path(values["path"])
        if path.is_absolute() and path.suffix.lower() == ".slddrw":
            return _private_source(path)
    except (TypeError, KeyError, ValueError, RuntimeError, OSError):
        pass
    return None


def bind_opened(source, entry, session, result):
    from ..daemon.documents import BlankSheetBinding

    entry.blank_sheet_binding = None
    if source is None:
        return
    try:
        mode = result["open_mode"]
        doc = result["document"]
        if (all(type(result[k]) is int and result[k] == 0 for k in ("api_errors", "api_warnings"))
                and mode["actual"] == "unknown" and mode["actual_read_only"] is False
                and mode["view_only"] is mode["detailing_mode"] is False
                and all(type(mode[k]) is int and mode[k] == 0
                        for k in ("lightweight_count", "resolved_count", "unloaded_count"))
                and not mode.get("observation_error")
                and doc["type"] == 3 and doc["modified"] is False and type(doc["update_stamp"]) is int
                and _private_source(Path(doc["path"])) == source):
            entry.blank_sheet_binding = BlankSheetBinding(source, session, doc["update_stamp"], entry.document)
    except (TypeError, KeyError, ValueError, RuntimeError, OSError):
        pass


def _runtime():
    if not _native_windows_runtime() or sysconfig.get_platform() != "win-amd64":
        return False
    from ctypes import wintypes
    proc, native = wintypes.WORD(), wintypes.WORD()
    query = ctypes.WinDLL("kernel32", use_last_error=True).IsWow64Process2
    query.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.WORD), ctypes.POINTER(wintypes.WORD)]
    query.restype = wintypes.BOOL
    return bool(query(wintypes.HANDLE(-1), ctypes.byref(proc), ctypes.byref(native))
                and (proc.value, native.value) == (0, 0x8664))


def _zero(value):
    require(type(value) is int and value == 0, "occupied or unknown blank sheet content")


def _empty_sketch(sketch):
    if sketch is None:
        return
    for key in ("GetSketchBlockInstanceCount", "GetSketchPictureCount"):
        _zero(read(sketch, key))
    for key in ("GetSketchSegments", "GetSketchPoints2"):
        items = read(sketch, key)
        require(items is None or (type(items) in (tuple, list) and not items), "drawing sketch content")


def _blank(app, doc, sheets):
    groups = read(doc, "GetViews")
    require(type(groups) in (tuple, list) and len(groups) == 2, "expected two blank view groups")
    # No association by group index. Both groups must be empty of model views.
    views = []
    for group in groups:
        require(type(group) in (tuple, list) and len(group) == 1, "unexpected model view")
        pseudo = _dispatch(group[0])
        views.append(pseudo)
        kind = read(pseudo, "Type")
        require(type(kind) is int and kind == 1 and read(pseudo, "GetReferencedModelName") in ("", None),
                "expected unreferenced sheet view")
        for key in ("GetAnnotationCount", "GetTableAnnotationCount", "GetSketchPictureCount"):
            _zero(read(pseudo, key))
        sketch = read(pseudo, "GetSketch")
        require(sketch is not None, "sheet view sketch unavailable")
        _empty_sketch(sketch)
    require(not _same(app, views[0], views[1]) and not _same(app, views[1], views[0]),
            "duplicate sheet view")
    current = read(doc, "GetFirstView")
    require(current is not None and read(current, "GetNextView") is None, "unexpected active view chain")
    matches = [(_same(app, current, v), _same(app, v, current)) for v in views]
    require(sorted(matches) == [(False, False), (True, True)], "ambiguous active sheet view")
    # ISheet comparisons between different pages can be unsupported. Require
    # positive object identity for each independently named, uniquely numbered
    # sheet instead. Never turn an unsupported IsSame result into inequality.
    require(len(sheets) == 2, "incomplete native sheet map")
    names = set()
    for sid, handle in sheets.items():
        name = read(handle, "GetName")
        fresh = native_call("drawing-sheet-edit-read", "IDrawingDoc.Sheet", lambda: doc.Sheet(name))
        require(read(handle, "GetID") == sid and read(fresh, "GetID") == sid
                and read(fresh, "GetName") == name and edits.name_key(name) not in names
                and _same(app, handle, fresh) and _same(app, fresh, handle),
                "native sheet map changed")
        names.add(edits.name_key(name))
    extension = read(doc, "Extension")
    _zero(native_call("drawing-sheet-edit-read", "GetOLEObjectCount", lambda: extension.GetOLEObjectCount(0)))
    _zero(read(extension, "NeedsRebuild2"))
    properties = {}
    for sid, sheet in sheets.items():
        require(read(sheet, "TitleBlock") is None and read(sheet, "GetTemplateName") in ("", "*.drt"),
                "unexpected title block or format")
        _empty_sketch(read(sheet, "GetTemplateSketch"))
        data = tuple(read(sheet, "GetProperties2"))
        require(len(data) == 8 and data[:2] == (6, 13)
                and all(type(data[i]) in (float, int) and math.isfinite(data[i]) for i in (0, 1, 2, 3, 5, 6))
                and all(type(data[i]) in (float, int, bool) and data[i] in (0, 1, -1) for i in (4, 7))
                and min(data[2:4]) > 0 and min(data[5:7]) > 0, "unknown sheet settings")
        properties[sid] = data
    return properties


def _bind_set_name(sheet, name):
    import pythoncom
    dispatch = sheet._oleobj_.QueryInterface(pythoncom.MakeIID(SHEET_IID), pythoncom.IID_IDispatch)
    require(dispatch.GetIDsOfNames("SetName") == 4, "unexpected ISheet.SetName dispatch")
    return lambda: dispatch.InvokeTypes(4, 0, pythoncom.DISPATCH_METHOD, (pythoncom.VT_VOID, 0),
                                        ((pythoncom.VT_BSTR, 1),), name)


class BlankActiveRename(WindowsSheetMetadata):
    def __init__(self, app, entry, path, stamp, session, values):
        super().__init__(app, entry.document, path, stamp)
        require(edits.blank_request(values), "unexpected blank rename request")
        self.values = deepcopy(values)
        self.entry = entry
        self.binding = entry.blank_sheet_binding
        require(self.binding is not None and self.binding.source[0] == self.file
                and self.binding.source == _private_source(Path(path)) and self.binding.session_id == session
                and self.binding.update_stamp == stamp and _runtime(),
                "blank drawing origin or Windows runtime differs")
        self.set_name = None

    def context(self):
        ro = super().context()
        count = read(self.app, "GetDocumentCount")
        require(_OWNED_HOST.get() is True and read(self.app, "Visible") is False
                and type(count) is int and count == 1 and read(self.app, "RevisionNumber") == "33.5.0"
                and not ro and _same(self.app, self.binding.document, self.document)
                and _same(self.app, self.document, self.binding.document), "exclusive drawing identity lost")
        require(_same(self.app, read(self.app, "ActiveDoc"), self.document)
                and self.entry.blank_sheet_binding is (None if self.dirty else self.binding)
                and _private_source(Path(self.path)) == self.binding.source,
                "rename binding changed")
        return ro

    def observe(self):
        frame = super().observe()
        expected = edits.desired(edits.RENAME, self.values) if self.dirty else self.values["expected_sheets"]
        require(frame["sheets"] == expected and frame["current_sheet_id"] == self.values["sheet_id"],
                "unexpected sheet order, name or active page")
        frame["invariants"] = _blank(self.app, self.document, self.handles)
        self.context()
        return frame

    def authorize_change(self):
        require(Path(self.path).parent.name == "e22-struct-writer", "negative fixture unexpectedly admitted")
        self.set_name = _bind_set_name(self.handles[self.values["sheet_id"]], self.values["new_name"])

    def check_live_document(self):
        require(_same(self.app, self.document, self.entry.document)
                and _same(self.app, self.entry.document, self.document), "registry document changed")
        self.context()

    def apply(self, operation, values):
        require(self.set_name is not None and operation == edits.RENAME and edits.blank_request(values)
                and self.values == values and self.entry.blank_sheet_binding is self.binding,
                "rename authorization changed")
        self.entry.blank_sheet_binding = None
        self.dirty = True
        returned = native_call("drawing-sheet-edit", "ISheet.SetName", self.set_name)
        require(returned is None, "unexpected ISheet.SetName return")

    def observe_after(self):
        first = self.observe()
        require(first == self.observe(), "unstable post-rename observation")
        return first
