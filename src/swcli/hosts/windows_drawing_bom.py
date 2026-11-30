"""Bounded, single-sheet parts-only BOM operations on the native STA."""

import ntpath
from pathlib import Path

from .drawing_geometry import require
from .native_trace import native_call
from .windows import _dispatch, _error
from .windows_drawings import _active, _get, _sheet, _source

PARTS_ONLY = 1
TOP_LEFT = 1
HEADER_TOP = 1
_TABLE_ANNOTATION_IID = "{C108723C-AC56-4C08-9591-7980B0A5AAB2}"


def _path(value):
    return ntpath.normcase(ntpath.normpath(value))


def _call(obj, member, *args):
    return native_call("drawing-bom", member, lambda: getattr(obj, member)(*args))


def _table_dispatch(annotation):
    import pythoncom
    from pywintypes import IID
    from win32com.client.dynamic import DumbDispatch

    # BOM annotation dispatch may reject GetTypeInfo. The official ITableAnnotation
    # IID is stable and selecting it directly retains the queried dispatch pointer.
    ole = annotation._oleobj_
    queried = native_call("drawing-bom", "QueryInterface.ITableAnnotation",
                          lambda: ole.QueryInterface(IID(_TABLE_ANNOTATION_IID), pythoncom.IID_IDispatch))
    return DumbDispatch(queried)


def _displayed_text(table, row_count, column_count):
    from pythoncom import DISPATCH_PROPERTYGET

    ole = table._oleobj_
    member = ole.GetIDsOfNames("DisplayedText2")
    return [
        [native_call("drawing-bom", "DisplayedText2",
                     lambda: ole.Invoke(member, 0, DISPATCH_PROPERTYGET, True, row, column, True))
         for column in range(column_count)]
        for row in range(row_count)
    ]


def _page(document):
    require(_get(document, "GetType") == 3, "target must be a drawing")
    _, sheet = _sheet(document)
    groups = _get(document, "GetViews")
    require(len(groups) == 1 and 1 <= len(groups[0]) <= 33,
            "expected a single sheet with at most 32 model views")
    return sheet, [_dispatch(raw) for raw in groups[0][1:]]


def _features(document):
    feature = _get(document, "FirstFeature")
    found = []
    for _ in range(500):
        if feature is None:
            return found
        if _get(feature, "GetTypeName2") == "BomFeat":
            found.append(feature)
        feature = _get(feature, "GetNextFeature")
    require(feature is None, "drawing feature limit exceeded")
    return found


def _find_bom(document):
    features = _features(document)
    require(len(features) <= 1, "only one BOM feature is supported")
    if not features:
        return None
    feature = features[0]
    bom = _get(feature, "GetSpecificFeature2")
    require(_get(bom, "TableType") == PARTS_ONLY, "only parts-only BOMs are supported")
    annotations = _get(bom, "GetTableAnnotations")
    require(annotations is not None and len(annotations) == 1, "expected an unsplit BOM table")
    annotation = _dispatch(annotations[0])
    return feature, bom, annotation, _table_dispatch(annotation)


def _observe(document, views, *, selected=None):
    selected = _find_bom(document) if selected is None else selected
    if selected is None:
        return []
    feature, bom, annotation, table = selected
    row_count, column_count = (_get(table, key) for key in ("TotalRowCount", "TotalColumnCount"))
    require(1 <= row_count <= 64 and 1 <= column_count <= 12, "BOM exceeds row or column limits")
    require(_get(table, "GetHeaderStyle") == HEADER_TOP, "expected a top-header BOM")
    header_rows = _get(table, "GetHeaderCount") + int(_get(table, "TitleVisible"))
    require(1 <= header_rows <= row_count, "BOM header count is invalid")
    configuration = _get(bom, "Configuration")
    model = _get(bom, "GetReferencedModelName")
    require(bool(configuration) and bool(model), "BOM model/configuration is unavailable")
    matching_views = [
        _get(view, "GetName2") for view in views
        if _path(_get(view, "GetReferencedModelName")) == _path(model)
        and _get(view, "ReferencedConfiguration") == configuration
    ]
    columns = [
        dict(index=index, title=_call(table, "GetColumnTitle2", index, True),
             native_type=_call(table, "GetColumnType2", index, True),
             custom_property=_call(annotation, "GetColumnCustomProperty", index) or "")
        for index in range(column_count)
    ]
    rows = []
    component_total = 0
    for index, cells in enumerate(_displayed_text(table, row_count, column_count)):
        # SOLIDWORKS uses an empty configuration argument for parts-only rows.
        components = () if index < header_rows else (_call(annotation, "GetComponents2", index, "") or ())
        component_total += len(components)
        require(component_total <= 256, "BOM component limit exceeded")
        bindings = []
        for raw in components:
            component = _dispatch(raw)
            bindings.append(dict(name=_get(component, "Name2"), path=_get(component, "GetPathName"),
                                 configuration=_get(component, "ReferencedConfiguration")))
        require(all(isinstance(cell, str) and len(cell) <= 512 for cell in cells),
                "BOM displayed text is unavailable or exceeds the cell limit")
        rows.append(dict(index=index, header=index < header_rows, cells=cells, components=bindings))
    return [dict(name=_get(feature, "Name"), model=model, configuration=configuration,
                 matching_views=matching_views, columns=columns, rows=rows)]


def list_drawing_bom_windows(document):
    result = dict(ok=False, action="drawing.bom.list")
    try:
        sheet, views = _page(document)
        result["sheet_name"] = sheet["name"]
        result["read_only"] = _get(document, "IsOpenedReadOnly")
        result["tables"] = _observe(document, views)
        result["ok"] = True
    except Exception as exc:
        result["error"] = _error(exc)
    return result


def insert_drawing_bom_windows(*, app, document, source_document, view_name, configuration, template, x_mm, y_mm, check_target):
    result = dict(ok=False, action="drawing.bom.insert",
                  mutation=dict(attempted=False, may_have_changed=False, annotation_returned=False),
                  cleanup_errors=[])
    source_before = None
    try:
        _active(app, document)
        sheet, views = _page(document)
        result["sheet_name"] = sheet["name"]
        require(_get(document, "IsOpenedReadOnly") is False
                and _get(document, "IsOpenedViewOnly") is False
                and _get(document, "GetEditSheet") is True, "drawing must be writable in sheet mode")
        require(not _features(document), "drawing already contains a BOM")
        selected = [view for view in views if _get(view, "GetName2") == view_name]
        require(len(selected) == 1, "drawing view name must identify exactly one model view")
        view = selected[0]
        referenced = _get(view, "ReferencedDocument")
        require(referenced is not None and _call(app, "IsSame", referenced, source_document) == 1,
                "view must resolve to the requested source document")
        source_before = _source(source_document)
        require(source_before["type"] == 2 and not source_before["modified"]
                and source_before["needs_rebuild"] == 0 and source_before["path"]
                and Path(source_before["path"]).is_file(), "view must reference a saved, clean assembly")
        require(_path(_get(view, "GetReferencedModelName")) == _path(source_before["path"])
                and _get(view, "ReferencedConfiguration") == configuration,
                "view model/configuration does not match the request")
        require(_call(source_document, "GetConfigurationByName", configuration) is not None,
                "configuration must exist in the referenced assembly")
        path = Path(template).expanduser()
        require(path.is_absolute(), "BOM template must be an absolute host path")
        path = path.resolve()
        require(path.suffix.casefold() == ".sldbomtbt" and path.is_file() and path.stat().st_size > 0,
                "BOM template must be an existing nonempty SLDBOMTBT")
        x, y = x_mm / 1000, y_mm / 1000
        require(0 < x < sheet["properties"][5] and 0 < y < sheet["properties"][6],
                "BOM origin must lie inside the drawing sheet")
        result.update(view_name=view_name, template_path=str(path))
        check_target()
        result["mutation"].update(attempted=True, may_have_changed=True)
        annotation = _call(view, "InsertBomTable4", False, x, y, TOP_LEFT, PARTS_ONLY,
                           configuration, str(path), False, 0, False)
        result["mutation"]["annotation_returned"] = annotation is not None
        require(annotation is not None, "SOLIDWORKS returned no BOM annotation")
        result["tables"] = _observe(document, views)
        require(len(result["tables"]) == 1, "inserted BOM could not be enumerated")
        table = result["tables"][0]
        inserted_feature = _get(_get(annotation, "BomFeature"), "GetFeature")
        require(_get(inserted_feature, "Name") == table["name"], "inserted annotation has a different BOM feature")
        require(_path(table["model"]) == _path(source_before["path"])
                and table["configuration"] == configuration and view_name in table["matching_views"]
                and any(row["components"] for row in table["rows"]), "BOM binding could not be verified")
        result["ok"] = True
    except Exception as exc:
        result["error"] = _error(exc)
    finally:
        if source_before is not None:
            try:
                require(_source(source_document) == source_before, "BOM operation changed source assembly state")
                result["source_unchanged"] = True
            except Exception as exc:
                result["source_unchanged"] = False
                result["ok"] = False
                result.setdefault("error", _error(exc))
        if result["mutation"]["attempted"] and "tables" not in result:
            try:
                result["tables"] = _observe(document, views)
            except Exception as exc:
                result["cleanup_errors"].append({"stage": "observe-partial-bom", "error": _error(exc)})
    return result
