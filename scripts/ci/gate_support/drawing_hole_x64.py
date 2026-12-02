"""Hosted English-only hole table lifecycle, using newly synthesized CAD files."""
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path
import re
from shutil import copyfile

from gate_support.drawing_hole_geometry import (
    _call, _inch_precision, _selection_plan, _select, _snapshot,
)
from swcli.hosts.drawing_geometry import numbers, require
from swcli.hosts.windows import _dispatch
from swcli.hosts.windows_document_unit_profile import _read_snapshot
from swcli.hosts.windows_drawing_bom import _table_dispatch
from swcli.hosts.windows_drawing_details import _close, _same, _target
from swcli.hosts.windows_drawings import _active, _get, _healthy
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_open_modes import open_explicit_document
from swcli.hosts.windows_step_export import _read_native_enum_constants


PART = "drilled-plate.SLDPRT"
DRAWING = "drilled-plate.SLDDRW"
SAVED = "drilled-plate-with-hole-table.SLDDRW"
HOLE_TEMPLATE = "standard hole table--letters.sldholtbt"
HOLE_TEMPLATE_SHA256 = "d9829672ba256df6b16bd04af94ea0006a9691c0ff8afe01acf2de89b95a83f5"
HOLE_TEMPLATE_SIZE = 6066
HOLES = ((-.008, -.003, .008, .002), (.01, .005, .008, .003))
DATUM = (-.02, -.015, .008)
MARKS = [1, 4, 8, 2, 2]
DECIMAL_2 = r"(?:0|[1-9][0-9]*)\.[0-9]{2}"
DIAMETER = re.compile(rf"<MOD-DIAM>({DECIMAL_2}) THRU")
ENGLISH_HEADER = ["TAG", "X LOC", "Y LOC", "SIZE"]


def digest(path):
    sha256 = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            sha256.update(block)
    return sha256.hexdigest()


def input_digests(directory, names):
    return {name: digest(directory / name) for name in names}


def template_identity(image):
    installed = image.resolve().parent
    english = installed / "lang" / "english"
    require(english.is_dir() and english.resolve() == english, "installed English template directory differs")
    matches = [path for path in english.iterdir() if path.name.casefold() == HOLE_TEMPLATE]
    require(len(matches) == 1, "expected one exact installed standard letters hole template")
    path = matches[0]
    require(path.is_file() and not path.is_symlink() and path.resolve().parent == english and path.stat().st_size > 0,
            "standard letters hole template is not an installed nonempty file")
    return path, {"name": path.name, "sha256": digest(path), "size": path.stat().st_size}


def check_runtime(app, image, note):
    language = _get(app, "GetCurrentLanguage")
    note("hole-runtime-language", language=language)
    require(language == "english", "English SOLIDWORKS runtime required")
    template, proof = template_identity(image)
    note("hole-installed-template", template=proof)
    require(proof["sha256"] == HOLE_TEMPLATE_SHA256 and proof["size"] == HOLE_TEMPLATE_SIZE,
            "installed English letters hole template differs from the observed template")
    tlb = image.resolve().with_name("swconst.tlb")
    expected = {"swViewEntityType_Edge": 1, "swViewEntityType_Vertex": 2, "swTableAnnotation_HoleChart": 1}
    observed = _read_native_enum_constants(tlb, {
        "swViewEntityType_e": {"swViewEntityType_Edge", "swViewEntityType_Vertex"},
        "swTableAnnotationType_e": {"swTableAnnotation_HoleChart"},
    })
    note("hole-installed-enums", swconst_sha256=digest(tlb), enums=observed)
    require(observed == expected, "installed hole table enums differ")
    return template, proof


def require_ips(profile):
    values = profile["values"]
    require(values["system"] == {"value": "ips", "native_value": 3}
            and profile["linkage"]["swUnitsDecimalRounding"] == 0,
            "expected the calibrated IPS and rounding mode")
    return _inch_precision(profile)


def english_rows(table, circles, profile):
    quantum = require_ips(profile)
    using_doc = table["location_use_document_precision"]
    precision = table["location_precision"]
    require(type(using_doc) is bool and (using_doc or type(precision) is int and precision == 2),
            "expected explicit two-place hole location precision")
    rows, raw = table["rows"], table["raw_rows"]
    require(len(rows) == len(raw) == 3 and all(len(row) == 4 for row in (*rows, *raw)),
            "expected an unsplit four-column hole table with two rows")
    require(rows[0] == ENGLISH_HEADER and raw[0] == ENGLISH_HEADER,
            "unexpected standard English hole table header")
    require(raw == rows, "native raw and displayed English hole table cells differ")
    mapped = {}
    for tag, x, y, size in rows[1:]:
        require(tag in ("A1", "B1") and tag not in mapped, "expected unique A1 and B1 hole tags")
        match = DIAMETER.fullmatch(size)
        require(match and re.fullmatch(DECIMAL_2, x) and re.fullmatch(DECIMAL_2, y),
                f"unexpected English decimal-inch through-hole display for {tag}")
        displayed = (Decimal(x), Decimal(y), Decimal(match[1]))
        matching = []
        for cx, cy, _, radius in circles:
            exact_mm = ((cx - DATUM[0]) * 1000, (cy - DATUM[1]) * 1000, radius * 2000)
            model_inches = tuple(
                (Decimal(str(value)) / Decimal("25.4")).quantize(quantum, rounding=ROUND_HALF_UP)
                for value in exact_mm
            )
            if displayed == model_inches:
                matching.append(exact_mm)
        require(len(matching) == 1 and matching[0] not in mapped.values(),
                "displayed row does not identify exactly one physical hole")
        mapped[tag] = matching[0]
    require(_close(mapped["A1"], (12, 12, 4)) and _close(mapped["B1"], (30, 20, 6)),
            "hole tags or independent 4/6 mm geometry differ")
    return mapped


def member_hole_features(document, view_name):
    parent = document.FeatureByName(view_name)
    require(parent is not None and _get(parent, "Name") == view_name, "exact view feature did not resolve")
    child = _get(parent, "GetFirstSubFeature")
    tables = []
    for _ in range(128):
        if child is None:
            return tables
        if _get(child, "GetTypeName2") == "HoleTableFeat":
            tables.append(child)
        child = _get(child, "GetNextSubFeature")
    raise RuntimeError("view feature child chain exceeds its bound")


def read_bound_table(app, document, view_name, feature_name):
    features = member_hole_features(document, view_name)
    require(len(features) == 1 and _get(features[0], "Name") == feature_name,
            "expected the exact persisted hole-table child")
    feature = features[0]
    specific = _get(feature, "GetSpecificFeature2")
    require(specific is not None and _same(app, _get(specific, "GetFeature"), feature),
            "native hole table does not round-trip to its child")
    annotations = _get(specific, "GetTableAnnotations")
    require(isinstance(annotations, (tuple, list)) and len(annotations) == 1,
            "expected exactly one native hole chart annotation")
    annotation = _dispatch(annotations[0])
    require(_get(_table_dispatch(annotation), "Type") == 1
            and _same(app, _get(_get(annotation, "HoleTable"), "GetFeature"), feature),
            "annotation type or feature identity differs")
    result = {"annotation_type": 1}
    _snapshot(annotation, result)
    return result


def open_document(app, path, kind, readonly, note):
    receipt = {}
    document = open_explicit_document(app, path, kind, "resolved", {}, readonly, None, receipt)
    note("hole-OpenDoc7.return", file=path.name, receipt=receipt)
    mode = receipt["open_mode"]
    require(document is not None and receipt["api_errors"] == 0 and mode["actual"] == "resolved"
            and mode["actual_read_only"] is readonly and mode["view_only"] is False
            and Path(_get(document, "GetPathName")).resolve() == path and _get(document, "GetSaveFlag") is False,
            f"unexpected actual opening mode or file identity for {path.name}")
    return document


def inspect_hole_geometry(app, drawing, part, target, note):
    view_state = {}
    views, front, view = _target(drawing, view_state, **target)
    require(len(views) == 3 and all(_same(app, _get(candidate, "ReferencedDocument"), part) for candidate in views),
            "drawing must bind its three resolved views to the explicit part")
    width, height = view_state["sheet"]["properties"][5:7]
    require(.2 < width and .19 < height, "fixture sheet cannot hold the bounded hole-table position")
    units = _read_snapshot(drawing, 3)
    note("hole-units", units=units)
    require_ips(units)
    plan = _selection_plan(app, front, view, DATUM, (.02, -.015, .008), (-.02, .015, .008), HOLES)
    marks = [mark for mark, _ in plan]
    require(marks == MARKS, "independent native hole geometry/marks differ")
    circles = []
    for _, edge in plan[3:]:
        x, y, z, _, _, _, radius = numbers(_get(_get(edge, "GetCurve"), "CircleParams"), 7, "native circle")
        circles.append((x, y, z, radius))
    require(all(_close(actual, wanted) for actual, wanted in zip(circles, HOLES)),
            "independent hole circle radius or center differs")
    geometry = [{key: value for key, value in row.items() if key != "path"} for row in view_state["views"]]
    note("hole-physical-geometry", marks=marks, circles_m=circles, views=geometry)
    return {"geometry": geometry, "units": units, "circles_m": circles}, front, plan


def observation(app, drawing, view_name, feature_name, state, note):
    table = read_bound_table(app, drawing, view_name, feature_name)
    note("hole-native-raw-display-and-type", table=table)
    table["holes_mm"] = english_rows(table, state["circles_m"], state["units"])
    return table


def writer(app, drawing, part, target, template, finish, note):
    state, view, plan = inspect_hole_geometry(app, drawing, part, target, note)
    _active(app, drawing)
    require(_get(drawing, "GetEditSheet") is True
            and not member_hole_features(drawing, target["parent_view"]), "write target is not a pristine sheet")
    manager = _get(drawing, "SelectionManager")
    require(_call(manager, "GetSelectedObjectCount2", -1) == 0, "write target selection is not empty")
    note("hole-write-intent", marks=MARKS, template_name=template.name)
    primary = False
    try:
        _select(app, drawing, view, plan)
        inserted = _call(view, "InsertHoleTable2", False, .2, .19, 1, "A", str(template))
        note("hole-InsertHoleTable2.return", annotation_returned=inserted is not None)
        require(inserted is not None and _get(_table_dispatch(inserted), "Type") == 1,
                "native InsertHoleTable2 did not return a hole chart")
        feature = _get(_get(inserted, "HoleTable"), "GetFeature")
        features = member_hole_features(drawing, target["parent_view"])
        require(feature is not None and len(features) == 1 and _same(app, feature, features[0]),
                "returned hole chart is not the selected view's child")
        state["table"] = observation(app, drawing, target["parent_view"], _get(feature, "Name"), state, note)
        require(_read_snapshot(drawing, 3) == state["units"] and _get(part, "GetSaveFlag") is False
                and _get(drawing, "GetSaveFlag") is True, "mutation changed units or did not dirty only the drawing")
        _healthy(drawing)
    except Exception:
        primary = True
        raise
    finally:
        try:
            _call(drawing, "ClearSelection2", True)
            require(_call(manager, "GetSelectedObjectCount2", -1) == 0, "selection cleanup failed")
        except Exception as error:
            note("hole-selection-cleanup-error", type=type(error).__name__, message=str(error))
            if not primary:
                raise

    saved = save_as_native_windows(str(finish), document=drawing)
    note("hole-native-SaveAs3", result=saved)
    require(saved["ok"] and saved["api_saved"] is True and saved["save_errors"] == saved["save_warnings"] == 0
            and _get(drawing, "GetSaveFlag") is False, "native hole table drawing SaveAs3 failed")
    return state


def verify_saved(app, drawing, part, target, expected, note):
    before = tuple(_get(document, "GetUpdateStamp") for document in (drawing, part))
    state, _, _ = inspect_hole_geometry(app, drawing, part, target, note)
    state["table"] = observation(app, drawing, target["parent_view"], expected["table"]["feature"], state, note)
    require(json.loads(json.dumps(state)) == expected, "persisted hole chart identity, table, geometry or units differ")
    after = tuple(_get(document, "GetUpdateStamp") for document in (drawing, part))
    note("hole-read-only-update-stamps", before=before, after=after)
    require(before == after and _get(drawing, "GetSaveFlag") is False and _get(part, "GetSaveFlag") is False,
            "read-only hole chart observation changed a native document")
    return state


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, content):
    staging = path.with_suffix(".pending")
    staging.write_text(json.dumps(content, indent=2), encoding="utf-8")
    staging.replace(path)


def front_target(evidence, part):
    report = read_json(evidence / "generate" / "worker.json")
    generation, = (row["result"] for row in report["events"] if row["event"] == "three-standard-views")
    front, = (row for row in generation["views"] if row["role"] == "front")
    require(front["scale"] == [2, 1], "fixture front view is not the proven 2:1 geometry")
    return {"sheet": generation["sheet"]["name"], "parent_view": front["name"],
            "source_path": str(part), "configuration": front["configuration"]}


def prepare_copy(source, destination, expected):
    require(input_digests(source, expected) == expected, "synthetic source bytes differ from the phase contract")
    destination.mkdir()
    for name in expected:
        copyfile(source / name, destination / name)
    require(input_digests(destination, expected) == expected, "synthetic copy bytes differ")


def close_targets(app, directory):
    """Close only the files created for this owned case, after retaining its first error."""
    owned_paths = {(directory / name).resolve() for name in (PART, DRAWING, SAVED)}
    documents = [_dispatch(document) for document in _get(app, "GetDocuments") or ()]
    targets = []
    for document in documents:
        path = Path(_get(document, "GetPathName")).resolve()
        require(path in owned_paths, "opened document is outside this synthetic hole case")
        targets.append((path.name, _get(document, "GetTitle")))
    return sorted(targets, key=lambda row: row[0] == PART)


def observe_english_case(args, app, note):
    """Return fresh in-run file custody for the common CAD close/exit supervisor."""
    evidence = args.output.parent
    final_contract = evidence / "hole-writer-contract.json"
    template, identity = check_runtime(app, args.expected_image, note)
    directory = args.fixtures / args.case
    if args.case == "hole-writer":
        expected = read_json(evidence / "fixture-sha256.json")
        require(set(expected) == {PART, DRAWING}, "unexpected pristine fixture inventory")
        prepare_copy(args.fixtures, directory, expected)
        part_path, drawing_path = (directory / PART).resolve(), (directory / DRAWING).resolve()
        part = open_document(app, part_path, 1, True, note)
        drawing = open_document(app, drawing_path, 3, False, note)
        target = front_target(evidence, part_path)
        import pythoncom
        from win32com.client import VARIANT
        status = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
        active = app.ActivateDoc3(_get(drawing, "GetTitle"), False, 1, status)
        require(active is not None and _same(app, active, drawing), "failed to activate the exact synthetic drawing")
        finish = (directory / SAVED).resolve()
        observed = writer(app, drawing, part, target, template, finish, note)
        expected[SAVED] = digest(finish)
        handoff = {"scope": "english-hole-table-lifecycle-only", "template": identity, "state": observed,
                   "files": {PART: expected[PART], SAVED: expected[SAVED]}}
        require(input_digests(directory, expected) == expected, "writer changed its before-copy bytes")
        write_json(final_contract, handoff)
    else:
        require(args.case == "hole-reader", "unrecognized English hole table phase")
        contract = read_json(final_contract)
        expected = contract["files"]
        require(contract["scope"] == "english-hole-table-lifecycle-only" and identity == contract["template"]
                and set(expected) == {PART, SAVED}, "reader handoff scope/template/files differ")
        prepare_copy(args.fixtures / "hole-writer", directory, expected)
        part_path, drawing_path = (directory / PART).resolve(), (directory / SAVED).resolve()
        part = open_document(app, part_path, 1, True, note)
        drawing = open_document(app, drawing_path, 3, True, note)
        verify_saved(app, drawing, part, front_target(evidence, part_path), contract["state"], note)
    require(template_identity(args.expected_image)[1] == identity, "installed English table template changed")
    return expected
