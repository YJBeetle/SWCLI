"""Create a reference axis on an isolated copy of the SDK-generated stock only."""
import hashlib
from pathlib import Path

from swcli.hosts.windows import _com_value as get
from swcli.hosts.windows_entity_observation import observe_part_faces_with_handles
from swcli.hosts.windows_feature_selections import _healthy
from swcli.hosts.windows_full_circle import _count, _match
from swcli.hosts.windows_radial_pattern import _axis_match, _line
from swcli.hosts.windows_save_as import save_as3
from swcli.hosts.windows_sketch_inspection import _list_features
from swcli.radial_pattern import require


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(mode, app, base, record):
    import pythoncom
    from win32com.client import VARIANT
    from win32com.client.dynamic import DumbDispatch

    source, output = base / "stock.SLDPRT", base / "axis.SLDPRT"
    require(mode == "axis" and source.is_absolute() and source.is_file() and not source.is_symlink()
            and not output.exists() and get(app, "GetDocumentCount") == 0, "expected empty host and stock copy")
    original = digest(source)
    record(source_sha256=original)
    errors, warnings = [VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, -1) for _ in range(2)]
    doc = app.OpenDoc6(str(source), 1, 1, "", errors, warnings)
    record(opened=doc is not None, errors=errors.value, warnings=warnings.value)
    require(doc is not None and errors.value == warnings.value == 0 and Path(get(doc, "GetPathName")) == source
            and get(doc, "GetSaveFlag") is False and get(doc, "IsOpenedReadOnly") is False,
            "expected clean stock")
    _match(app, get(app, "ActiveDoc"), doc, "owned part")
    selection = get(doc, "SelectionManager")
    require(_count(selection) == 0 and not any(get(f, "GetTypeName2") == "RefAxis"
            for f in _list_features(app, doc)), "unexpected selections or pre-existing axis")
    obs, handles = observe_part_faces_with_handles(app, doc)
    require(obs["ok"] and len(handles) == 5, "wrong disk")
    outer, = [h.face for row, h in zip(obs["faces"], handles) if row["surface_kind"] == "cylinder"
              and abs(row["surface_geometry"]["cylinder"]["radius_mm"]-30) < 1e-6]
    mark = get(selection, "CreateSelectData")
    mark.Mark = 0
    require(outer.Select4(True, mark) is True and _count(selection) == 1, "axis selection failed")
    _match(app, selection.GetSelectedObject6(1, -1), outer, "selected cylinder")
    _match(app, get(app, "ActiveDoc"), doc, "axis target")
    dispatch = DumbDispatch(doc)
    dispatch._FlagAsMethod("InsertAxis2")
    record(insert_axis_attempted=True)
    ok = dispatch.InsertAxis2(True)
    record(insert_axis_returned=ok)
    require(ok is True, "InsertAxis2 failed")
    axis, = [f for f in _list_features(app, doc) if get(f, "GetTypeName2") == "RefAxis"]
    if _count(selection):
        require(_count(selection) == 1, "foreign selection")
        picked = selection.GetSelectedObject6(1, -1)
        if hasattr(picked, "GetRefAxisParams") or hasattr(picked, "GetTypeName2"):
            _axis_match(app, picked, axis, False)
        else:
            _match(app, picked, outer, "retained cylinder")
        doc.ClearSelection2(True)
    require(_count(selection) == 0 and doc.ForceRebuild3(False) is True, "axis rebuild failed")
    origin, vector = _line(axis)
    record(origin_mm=origin, direction=vector, diagnostics=_healthy(doc))
    require(abs(origin[0]-2) < 1e-5 and abs(origin[1]-1) < 1e-5 and abs(abs(vector[2])-1) < 1e-8
            and not output.exists(), "wrong axis or output appeared")
    _match(app, get(app, "ActiveDoc"), doc, "save target")
    receipt = {}
    try:
        save_as3(doc, str(output), receipt=receipt)
    finally:
        record(save=receipt)
    require(receipt["api_saved"] and receipt["save_errors"] == receipt["save_warnings"] == 0
            and Path(get(doc, "GetPathName")) == output and get(doc, "GetSaveFlag") is False, "axis save failed")
    saved = digest(output)
    app.CloseDoc(get(doc, "GetTitle"))
    require(get(app, "GetDocumentCount") == 0 and digest(source) == original and digest(output) == saved,
            "close or hash failed")
    record(complete=True, sha256=saved)
