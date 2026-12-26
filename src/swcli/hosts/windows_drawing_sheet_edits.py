"""Read-only metadata backend. Only the bound blank copy subclass can write."""
from pathlib import Path

from ..drawing_sheet_edits import BLOCKERS, DrawingSheetNativeUnverified, check_sheets, require
from ..daemon.pose_generation import fingerprint
from .windows import _com_value as read
from .windows_drawing_sheets import _check_navigation, _names
from .windows_feature_inspection import _same
from .native_trace import native_call


class WindowsSheetMetadata:
    def __init__(self, app, document, path, stamp):
        self.app, self.document, self.path, self.stamp = app, document, path, stamp
        self.handles = None
        self.dirty = False
        self.file = fingerprint(Path(path))

    def context(self):
        d = self.document
        require(_same(self.app, d, read(self.app, "ActiveDoc")), "active document changed")
        require(read(d, "GetType") == 3 and read(d, "GetPathName") == self.path,
                "unexpected drawing identity")
        require(read(d, "GetSaveFlag") is self.dirty and read(d, "IsOpenedViewOnly") is False
                and read(d, "IsDetailingMode") is False, "unsafe drawing state")
        ro = read(d, "IsOpenedReadOnly")
        require(type(ro) is bool, "unavailable read-only state")
        stamp = read(d, "GetUpdateStamp")
        require(type(stamp) is int and stamp == self.stamp,
                f"drawing update stamp changed: expected {self.stamp}, got {stamp!r}")
        require(self.file == fingerprint(Path(self.path)), "drawing file changed/replaced")
        _check_navigation(self.app, d)
        return ro

    def observe(self):
        ro = self.context()
        rows, handles = [], {}
        names = _names(self.document)
        current = read(self.document, "GetCurrentSheet")
        current_id = read(current, "GetID")
        require(type(current_id) is int and current_id >= 0, "invalid current sheet ID")
        for name in names:
            sheet = native_call("drawing-sheet-edit-read", "IDrawingDoc.Sheet",
                                lambda name=name: self.document.Sheet(name))
            sid = read(sheet, "GetID")
            require(read(sheet, "GetName") == name, "sheet lookup/name mismatch")
            rows.append(dict(id=sid, name=name))
            handles[sid] = sheet
        ids = check_sheets(rows)
        require(current_id in ids and _same(self.app, current, handles[current_id])
                and _same(self.app, handles[current_id], current)
                and read(current, "GetName") == next(s["name"] for s in rows if s["id"] == current_id),
                "current sheet identity mismatch")
        if self.handles is None:
            self.handles = handles
        else:
            require(set(self.handles) == set(handles) and all(
                _same(self.app, self.handles[sid], handles[sid])
                and _same(self.app, handles[sid], self.handles[sid]) for sid in handles),
                "sheet object replaced despite identical ID/name")
        require(_names(self.document) == names and self.context() is ro,
                "sheet context/order changed during observation")
        return dict(sheets=rows, current_sheet_id=current_id, update_stamp=self.stamp,
                    read_only=ro, modified=self.dirty, path=self.path, invariants=None)

    def recheck_identity(self):
        self.context()
        require(self.handles is not None, "missing same-process sheet observation")
        for sid, handle in self.handles.items():
            require(read(handle, "GetID") == sid, "sheet identity changed")
            name = read(handle, "GetName")
            fresh = native_call("drawing-sheet-edit-read", "IDrawingDoc.Sheet",
                                lambda: self.document.Sheet(name))
            require(_same(self.app, handle, fresh) and _same(self.app, fresh, handle), "sheet object changed")

    def authorize_change(self):
        # Deliberately unconditional. A version string, env flag, caller assertion,
        # fake witness JSON or matching names cannot activate unverified COM writes.
        raise DrawingSheetNativeUnverified("E22 changing edits are blocked: " + "; ".join(BLOCKERS))
