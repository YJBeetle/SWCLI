"""Public bindings for the verified native drawing table profiles."""

from hashlib import sha256
from pathlib import Path
import platform
import sysconfig

from ..drawing_table_instances import HOLE_INSERT, REVISION_EDIT, REVISION_INSERT
from . import windows_drawing_hole_tables as hole
from . import windows_drawing_revision_tables as revision
from .drawing_geometry import require
from .windows import _dispatch, _error
from .windows_document_tables import _native_windows_runtime
from .windows_document_unit_profile import _read_snapshot
from .windows_drawing_bom import _table_dispatch
from .windows_drawing_details import _path, _same, _target
from .windows_drawings import _get, _source

HOLE_DATUM = (-.020, -.015, .008)
HOLE_X_END = (.020, -.015, .008)
HOLE_Y_END = (-.020, .015, .008)
HOLE_CIRCLES = ((-.008, -.003, .008, .002), (.010, .005, .008, .003))
HOLE_TEMPLATE = "standard hole table--letters.sldholtbt"
HOLE_TEMPLATE_SHA256 = "c94e1c77183df2b25b9f982c96be04fa501dd7ee18d5e4b5d4366f96eac77dbd"
ENGLISH_HOLE_TEMPLATE_SHA256 = "d9829672ba256df6b16bd04af94ea0006a9691c0ff8afe01acf2de89b95a83f5"
REVISION_TEMPLATE = "standard revision block.sldrevtbt"
REVISION_TEMPLATE_SHA256 = "0839ab3750340cf7fb4befd5cc5da896dea2cfc327eedcd84842327f039ff2af"


def require_table_runtime(app):
    require(_native_windows_runtime() and platform.machine().casefold() in ("amd64", "x86_64")
            and sysconfig.get_platform() == "win-amd64"
            and _get(app, "RevisionNumber") == "33.5.0",
            "drawing table instances require native Windows x64 SOLIDWORKS 2025 SP5")


def _installed_chinese_template(app, name, checksum):
    require(_get(app, "GetCurrentLanguage") == "chinese-simplified",
            "table insertion requires the verified Simplified Chinese SOLIDWORKS environment")
    return _installed_template(app, "chinese-simplified", name, checksum)


def _installed_template(app, language, name, checksum):
    install = Path(_get(app, "GetExecutablePath"))
    if install.name.casefold() == "sldworks.exe":
        install = install.parent
    path = install / "lang" / language / name
    require(path.is_absolute() and path.is_file() and not path.is_symlink()
            and sha256(path.read_bytes()).hexdigest() == checksum,
            f"installed {language} drawing-table template differs")
    return path


def _hole_features(document, name):
    parent = document.FeatureByName(name)
    require(parent is not None and _get(parent, "Name") == name, "exact drawing view feature did not resolve")
    tables = []
    child = _get(parent, "GetFirstSubFeature")
    for _ in range(128):
        if child is None:
            return tables
        if _get(child, "GetTypeName2") == "HoleTableFeat":
            tables.append(child)
        child = _get(child, "GetNextSubFeature")
    raise RuntimeError("drawing view feature chain exceeds its supported bound")


def _bound_hole_table(app, features, units, language):
    require(len(features) == 1, "expected exactly one hole table on the requested view")
    feature = features[0]
    native = _get(feature, "GetSpecificFeature2")
    require(native is not None and _same(app, _get(native, "GetFeature"), feature),
            "native hole table does not round-trip to its view feature")
    annotations = _get(native, "GetTableAnnotations")
    require(isinstance(annotations, (list, tuple)) and len(annotations) == 1,
            "expected one unsplit native hole chart annotation")
    annotation = _dispatch(annotations[0])
    require(_get(_table_dispatch(annotation), "Type") == 1
            and _same(app, _get(_get(annotation, "HoleTable"), "GetFeature"), feature),
            "hole chart annotation does not bind to the view feature")
    result = {}
    hole._snapshot(annotation, result)
    require(result["rows"] == result["raw_rows"], "native raw and displayed hole table cells differ")
    sizes = hole._hole_rows(result, HOLE_DATUM, HOLE_CIRCLES, units, language=language)
    result["holes"] = [
        dict(tag=tag, x_mm=x, y_mm=y, diameter_mm=diameter)
        for tag, (x, y, diameter) in sizes.items()
    ]
    return result


def _hole_context(app, document, source, sheet, parent_view, configuration):
    require_table_runtime(app)
    language = _get(app, "GetCurrentLanguage")
    require(language in hole.HOLE_FORMATS, "hole table requires a verified English or Simplified Chinese environment")
    state = _source(source)
    require(state["type"] == 1 and state["modified"] is False and state["needs_rebuild"] == 0
            and state["configuration"] == configuration and bool(state["path"]),
            "source must be a clean saved part in the requested active configuration")
    target = dict(sheet=sheet, parent_view=parent_view, source_path=state["path"], configuration=configuration)
    observation = {}
    views, front, record = _target(document, observation, **target)
    require(_get(document, "IsOpenedViewOnly") is False and len(views) == 3 and
            all(_same(app, _get(view, "ReferencedDocument"), source) for view in views)
            and all(_path(view["path"]) == _path(state["path"]) and view["configuration"] == configuration
                    for view in observation["views"]), "the three resolved views must reference the explicit part")
    units = _read_snapshot(document, 3)
    hole._inch_precision(units)
    require(units["values"]["system"] == {"value": "ips", "native_value": 3}
            and units["linkage"]["swUnitsDecimalRounding"] == 0, "hole table requires IPS drawing units")
    hole._selection_plan(app, front, record, HOLE_DATUM, HOLE_X_END, HOLE_Y_END, HOLE_CIRCLES)
    return state, target, units, language


def hole_table_windows(operation, *, app, document, source, sheet, parent_view, configuration, check_target):
    result = dict(ok=False, sheet=sheet, view_name=parent_view)
    if operation == HOLE_INSERT:
        result["mutation"] = dict(attempted=False, may_have_changed=False)
    try:
        state, target, units, language = _hole_context(app, document, source, sheet, parent_view, configuration)
        features = _hole_features(document, parent_view)
        if operation == HOLE_INSERT:
            require(not features, "the requested view already has a hole table")
            checksum = ENGLISH_HOLE_TEMPLATE_SHA256 if language == "english" else HOLE_TEMPLATE_SHA256
            template = _installed_template(app, language, HOLE_TEMPLATE, checksum)
            check_target()
            inserted = hole.insert_plate_hole_table(
                app=app, document=document, target=target, datum=HOLE_DATUM,
                x_endpoint=HOLE_X_END, y_endpoint=HOLE_Y_END, holes=HOLE_CIRCLES,
                template=template, position=(.2, .19), language=language)
            attempted = inserted["mutation"]["attempted"]
            result["mutation"] = dict(attempted=attempted, may_have_changed=attempted)
            if inserted["cleanup_errors"]:
                result["cleanup_errors"] = inserted["cleanup_errors"]
            if not inserted["ok"]:
                result["error"] = inserted.get("error", {"type": "HoleTableCleanupFailed",
                                                        "message": "native selection cleanup failed"})
                return result
            features = _hole_features(document, parent_view)
        result["table"] = _bound_hole_table(app, features, units, language)
        if operation == HOLE_INSERT:
            require(all(result["table"][field] == inserted["table"][field]
                        for field in ("feature", "rows", "raw_rows")),
                    "inserted hole table differs from the chart bound to the drawing view")
        require(_source(source) == state and _read_snapshot(document, 3) == units,
                "hole table operation changed the source part or drawing units")
        result["ok"] = True
    except Exception as error:
        result["error"] = _error(error)
    return result


def revision_table_windows(operation, *, app, document, sheet, check_target, **values):
    result = dict(ok=False, sheet=sheet)
    if operation in (REVISION_INSERT, REVISION_EDIT):
        result["mutation"] = dict(attempted=False, may_have_changed=False)
    try:
        require_table_runtime(app)
        require(_get(document, "GetType") == 3 and _get(document, "IsOpenedViewOnly") is False
                and len(_get(document, "GetViews")) == 1, "expected a single-sheet native drawing")
        if operation == REVISION_INSERT:
            installed = _installed_chinese_template(app, REVISION_TEMPLATE, REVISION_TEMPLATE_SHA256)
            template = Path(values["template"])
            require(template.is_absolute() and template.samefile(installed),
                    "revision insertion requires the exact installed Chinese standard revision block template")
            check_target()
            native = revision.insert_revision_table(
                app=app, document=document, sheet_name=sheet, template=installed,
                position=(.280, .042), initial_revision="A")
            attempted = native["mutation"]["table_attempted"]
            result["mutation"] = dict(attempted=attempted, may_have_changed=attempted)
            result["row_attempted"] = native["mutation"]["row_attempted"]
        elif operation == REVISION_EDIT:
            baseline = revision.read_revision_table(document, sheet)
            require([item["revision"] for item in baseline["revisions"]] == ["A"],
                    "the native revision table must contain exactly revision A")
            check_target()
            native = revision.edit_revision_description(
                app=app, document=document, sheet_name=sheet, revision="A",
                expected=values["expected_text"], replacement=values["replacement"])
            result["mutation"] = native["mutation"]
            for field in ("changed", "save_flag_attempted"):
                if field in native:
                    result[field] = native[field]
        else:
            native = dict(ok=True, table=revision.read_revision_table(document, sheet))
        for field in ("ok", "table", "error"):
            if field in native:
                result[field] = native[field]
        if result["ok"]:
            require([item["revision"] for item in result["table"]["revisions"]] == ["A"],
                    "the native revision table must contain exactly revision A")
    except Exception as error:
        result.update(ok=False, error=_error(error))
    return result
