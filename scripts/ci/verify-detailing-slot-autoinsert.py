"""Observe automatic slot center marks in newly created native drawing views."""

import hashlib
import importlib.util
import json
from math import isclose, pi
import os
from pathlib import Path

from swcli.hosts import windows_document_detailing as detailing
from swcli.hosts.drawing_geometry import numbers, standard_layout
from swcli.hosts.native_trace import native_call
from swcli.hosts.windows import _com_value, _dispatch
from swcli.hosts.windows_documents import open_windows_document_with_handle
from swcli.hosts.windows_drawings import _active, _empty_target, _observe, _source
from swcli.hosts.windows_feature_inspection import _same, _types
from swcli.hosts.windows_features import extrude_sketch_windows_with_handle
from swcli.hosts.windows_measurements import measure_part_windows
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_parts import create_part_windows_with_handle
from swcli.hosts.windows_sketches import _sketch_feature, _standard_plane, create_rectangle_sketch_windows_with_handle


def load(name):
    spec = importlib.util.spec_from_file_location(Path(name).stem, Path(__file__).with_name(name))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


private = load("verify-detailing-part-slot-write.py")
base, gate = private.readonly, private.gate
cut_harness = load("verify-through-all-calibration.py")
require = gate.require
check_inputs = private.check_inputs

PROFILE = "drawing-detailing-slot-autoinsert-v1"
MODE = "private-slot-autoinsert"
STANDARD = "Create1stAngleViews2"
SINGLE = "CreateDrawViewFromModelView3"
FIRST_MARK = "IView.GetFirstCenterMark"
NEXT_MARK = "ICenterMark.GetNext"
ATTACHMENTS = "IAnnotation.GetAttachedEntities3"
OPEN_API = "SldWorks.OpenDoc7"
FRONT = (1, 0, 0, 0, 1, 0, 0, 0, 1)
TOP = (1, 0, 0, 0, 0, 1, 0, -1, 0)
LEFT = (0, 0, -1, 0, 1, 0, 1, 0, 0)
ORIENTATIONS = {"front": FRONT, "top": TOP, "left": LEFT}
SWITCH = private.FIELD
PREFERENCES = {
    **private.probe.SNAPSHOT_FIELDS,
    "auto_dowel_symbols.part": "swDetailingAutoInsertDowelSymbols",
    "auto_dowel_symbols.assembly": "swDetailingAutoInsertDowelSymbolsAsm",
    "auto_cosmetic_threads.assembly": "swDetailingAutoInsertCosmeticThreadForHolesAsm",
}
FIXTURE_ENUMS = {
    "swSketchSlotCreationType_line": 0,
    "swSketchSlotLengthType_CenterCenter": 0,
    "swEndCondThroughAll": 1,
    "swEndCondBlind": 0,
    "swSelEDGES": 1,
    "swCenterMarkSym": 13,
    "swDetailingAutoInsertDowelSymbols": 522,
    "swDetailingAutoInsertDowelSymbolsAsm": 523,
    "swDetailingAutoInsertCosmeticThreadForHolesAsm": 807,
}
REFERENCE_ENUMS = {**private.probe.REFERENCE_CONSTANTS, **FIXTURE_ENUMS}


def call(api, function):
    return native_call("slot-autoinsert", api, function)


def check_ok(result, operation):
    require(result["ok"] is True, operation + " failed: " + str(result.get("error")))
    return result


def fixture_volume(metrics):
    expected = (40 * 30 - (12 * 6 + pi * 3**2)) * 10
    require(metrics["solid_body_count"] == 1
            and isclose(metrics["volume_mm3"], expected, rel_tol=1e-7, abs_tol=1e-5),
            "fixture did not remove precisely one through straight slot")
    return {"expected_volume_mm3": expected, "metrics": metrics}


def make_sketch_slot(app, document, constants, record):
    plane = _standard_plane(document, "front", primary_only=True)
    require(plane is not None, "native front origin plane not found")
    require(call("IFeature.Select2", lambda: plane.Select2(False, 0)) is True, "cannot select front origin plane")
    manager = _com_value(document, "SketchManager")
    call("ISketchManager.InsertSketch", lambda: manager.InsertSketch(True))
    sketch = _com_value(manager, "ActiveSketch")
    require(sketch is not None, "native front sketch did not start")
    slot = call("ISketchManager.CreateSketchSlot", lambda: manager.CreateSketchSlot(
        constants["swSketchSlotCreationType_line"], constants["swSketchSlotLengthType_CenterCenter"],
        0.006, -0.006, 0., 0., 0.006, 0., 0., 0., 0., 0., 1, False))
    require(slot is not None, "CreateSketchSlot returned no native sketch-slot object")
    record["slot_arguments"] = dict(kind="line", length_type="center-center", width_m=0.006,
                                   centers_m=[[-0.006, 0.0, 0.0], [0.006, 0.0, 0.0]])
    call("ISketchManager.InsertSketch", lambda: manager.InsertSketch(True))
    call("IModelDoc2.ClearSelection2", lambda: document.ClearSelection2(True))
    require(_com_value(manager, "ActiveSketch") is None, "straight-slot sketch did not leave edit mode")
    feature = _sketch_feature(app, document, sketch)
    require(feature is not None, "cannot bind the slot sketch to its native feature")
    record["slot_sketch"] = _com_value(feature, "Name")
    return feature


def near(a, b):
    return abs(a - b) <= 1e-7


def arc_identity(parameters):
    x, y, z, ax, ay, az, radius = numbers(parameters, 7, "native circle parameters")
    centers = [side for side in (-1, 1) if near(x, side * .006)]
    levels = [level for level, expected in (("base", 0.0), ("top", .01), ("bottom", -.01)) if near(z, expected)]
    if len(centers) == len(levels) == 1 and near(y, 0) and near(ax, 0) and near(ay, 0) and near(abs(az), 1) and near(radius, .003):
        return f"{'left' if centers[0] == -1 else 'right'}-{levels[0]}"
    return None


def slot_edges(document):
    bodies = document.GetBodies2(0, False) or ()
    require(len(bodies) == 1, "slot part must contain exactly one solid")
    edges = {}
    for edge in map(_dispatch, _com_value(_dispatch(bodies[0]), "GetEdges")):
        curve = _com_value(edge, "GetCurve")
        if curve is None or _com_value(curve, "IsCircle") is not True:
            continue
        parameters = list(_com_value(curve, "CircleParams"))
        label = arc_identity(parameters)
        require(label is not None and label not in edges, "unexpected, duplicate, or unresolved arc in slot body")
        edges[label] = edge, parameters
    require(set(edges) in ({"left-base", "right-base", "left-top", "right-top"},
                           {"left-base", "right-base", "left-bottom", "right-bottom"}),
            "expected exactly four solid rim arcs for the two slot ends")
    return edges


def desired_options(enabled, *, switch=SWITCH):
    require(switch in PREFERENCES, "unknown slot toggle")
    return {key: enabled if key == switch else False for key in PREFERENCES}


def configure(document, constants, enabled, record, *, switch=SWITCH):
    extension = _com_value(document, "Extension")
    record["defaults_before"] = detailing._read_options(document, constants, fields=PREFERENCES)
    target = desired_options(enabled, switch=switch)
    for field, value in target.items():
        if record["defaults_before"][field] is value:
            continue
        enum = constants[PREFERENCES[field]]
        entry = {"field": field, "value": value, "enum": enum, "option": 0, "attempted": True}
        record.setdefault("preference_calls", []).append(entry)
        returned = call(gate.SETTER, lambda: extension.SetUserPreferenceToggle(enum, 0, value))
        entry["returned"] = returned if type(returned) is bool else None
        require(returned is True, "drawing fixture preference setter failed for " + field)
    record["defaults_after"] = detailing._read_options(document, constants, fields=PREFERENCES)
    require(record["defaults_after"] == target, "drawing controls did not agree with the isolated switch matrix")
    return True


def find_matches(app, entity, candidates):
    return sorted(label for label, other in candidates.items() if _same(app, entity, other))


def mark_records(app, view, source, edges, constants):
    mark = call(FIRST_MARK, lambda: _com_value(view, "GetFirstCenterMark"))
    result = []
    if mark is None:
        return result
    model_edges = {key: edge for key, (edge, _) in edges.items()}
    projected_edges = {}
    for key, edge in model_edges.items():
        projected = call("IView.GetCorrespondingEntity", lambda: view.GetCorrespondingEntity(edge))
        if projected is not None:
            projected_edges[key] = _dispatch(projected)
    model_extension = _com_value(source, "Extension")
    while mark is not None:
        require(len(result) < 16, "unexpected or repeating center-mark traversal")
        annotation = call("ICenterMark.GetAnnotation", lambda: _com_value(mark, "GetAnnotation"))
        require(annotation is not None, "native center mark lacks its annotation")
        raw_entities = call(ATTACHMENTS, lambda: _com_value(annotation, "GetAttachedEntities3")) or ()
        attachment_types = _com_value(annotation, "GetAttachedEntityTypes") or ()
        require(len(raw_entities) == len(attachment_types) <= 16, "incomplete mark attachment inventory")
        attachments = []
        for raw, kind in zip(raw_entities, attachment_types):
            attachment = {"entity_type": kind, "slot_rim_ids": []}
            if kind == constants["swSelEDGES"] and raw is not None:
                entity = _dispatch(raw)
                matches = find_matches(app, entity, projected_edges)
                if matches:
                    attachment["method"] = "view-correspondence"
                else:
                    matches = find_matches(app, entity, model_edges)
                    if matches:
                        attachment["method"] = "model-edge-identity"
                    else:
                        mapped = call("IModelDocExtension.GetCorrespondingEntity2",
                                      lambda: model_extension.GetCorrespondingEntity2(entity))
                        if mapped is not None:
                            matches = find_matches(app, _dispatch(mapped), model_edges)
                            attachment["method"] = "reverse-correspondence"
                attachment["slot_rim_ids"] = matches
            attachments.append(attachment)
        result.append(dict(
            name=_com_value(annotation, "GetName"), annotation_type=_com_value(annotation, "GetType"),
            dangling=_com_value(annotation, "IsDangling"),
            position_m=list(numbers(_com_value(annotation, "GetPosition"), 3, "annotation position")),
            attachments=attachments,
        ))
        mark = call(NEXT_MARK, lambda: _com_value(mark, "GetNext"))
    return result


def sheet(document, standards, layout):
    base.check_sheet(layout["sheet"])
    require(layout["sheet"]["projection"] == "first-angle", "fixture must use first angle")
    extension = _com_value(document, "Extension")
    standard = extension.GetUserPreferenceInteger(standards["swDetailingDimensionStandard"], 0)
    require(type(standard) is int and standard == standards["swDetailingStandardGB"], "fixture must be native GB")
    return layout["sheet"]


def orientation(transform):
    roles = [role for role, matrix in ORIENTATIONS.items() if all(near(x, y) for x, y in zip(transform[:9], matrix))]
    require(len(roles) == 1, "unexpected native view orientation")
    return roles[0]


def observe(app, drawing, model, model_state, edges, constants, standards, entry, *, read_marks=mark_records):
    layout = {}
    _observe(drawing, layout)
    sheet_info = sheet(drawing, standards, layout)
    if entry == STANDARD:
        standard_layout(layout, "first-angle")
    require(len(layout["views"]) == (3 if entry == STANDARD else 1), "wrong number of model views")
    raw_groups = _com_value(drawing, "GetViews")
    native_views = {_com_value(view, "GetName2"): view for view in map(_dispatch, raw_groups[0][1:])}
    require(len(native_views) == len(layout["views"]), "duplicate or missing native view identity")
    inventory = {}
    for description in layout["views"]:
        require(os.path.samefile(description["path"], model_state["path"])
                and description["configuration"] == model_state["configuration"], "view source/configuration differs")
        role = orientation(description["transform"])
        require(role not in inventory and (entry == STANDARD or role == "front"), "unexpected view role")
        view = native_views[description["name"]]
        inventory[role] = dict(view=description, marks=read_marks(app, view, model, edges, constants))
    require(_source(model) == model_state, "drawing operation changed the saved slot source")
    return {"sheet": sheet_info, "drafting_standard": 7, "views": inventory}


def check_snapshot(options, enabled, *, switch=SWITCH):
    require(set(options) == set(PREFERENCES) and all(type(value) is bool for value in options.values())
            and options == desired_options(enabled, switch=switch), "raw drawing options did not isolate the slot toggle")


def mark_signature(mark):
    return {**{key: value for key, value in mark.items() if key not in ("name", "attachments")},
            "attachments": [{key: value for key, value in attachment.items() if key != "method"}
                            for attachment in mark["attachments"]]}


def view_signature(view):
    return {key: value for key, value in view.items() if key not in ("name", "outline")}


PHASES = ("immediate", "after_rebuild", "after_save", "reopened")


def same_views(before, after):
    require(before["sheet"] == after["sheet"] and before["drafting_standard"] == after["drafting_standard"]
            and before["views"].keys() == after["views"].keys(), "sheet or view roles changed")
    for role, earlier in before["views"].items():
        later = after["views"][role]
        require(view_signature(earlier["view"]) == view_signature(later["view"]), "view pose changed")


def signature(marks):
    return sorted(json.dumps(mark_signature(mark), sort_keys=True) for mark in marks)


def compare_cases(rows, *, switch=SWITCH, validate_attachment=None):
    require(len(rows) == 2 and rows[0]["enabled"] is False and rows[1]["enabled"] is True,
            "expected an independent off/on pair")
    counts = []
    for row in rows:
        for key in ("defaults_after", "defaults_after_view", "reopened_options"):
            check_snapshot(row[key], row["enabled"], switch=switch)
        for phase in PHASES:
            same_views(row["immediate"], row[phase])
        counts.append({phase: {role: len(view["marks"]) for role, view in row[phase]["views"].items()}
                       for phase in PHASES})
    off, on = rows
    same_views(off["reopened"], on["reopened"])
    off_counts, on_counts = counts
    evidence = dict(off=off_counts, on=on_counts)
    first = next((phase for phase in PHASES if on_counts[phase]["front"]), None)
    if not any(count for arm in counts for views in arm.values() for count in views.values()):
        return dict(verdict="not-triggered", counts=evidence, first_observed=None)
    marks = on["reopened"]["views"]["front"]["marks"]
    attached = all(
        type(mark["annotation_type"]) is int and mark["annotation_type"] == FIXTURE_ENUMS["swCenterMarkSym"]
        and mark["dangling"] is False and bool(mark["attachments"])
        and all(attachment["entity_type"] == FIXTURE_ENUMS["swSelEDGES"] and attachment["slot_rim_ids"]
                and (validate_attachment is None or validate_attachment(attachment))
                for attachment in mark["attachments"])
        for mark in marks
    )
    persistent = first is not None and all(
        signature(on[phase]["views"]["front"]["marks"]) == signature(marks)
        for phase in PHASES[PHASES.index(first):])
    verified = (not any(count for stage in off_counts.values() for count in stage.values())
                and bool(marks) and attached and persistent
                and not any(count for stage in on_counts.values() for role, count in stage.items() if role != "front"))
    return dict(verdict="confirmed" if verified else "unexpected-or-unproven",
                counts=evidence, first_observed=first)


def prepare_slot(app, part, constants, record, engine, handle_step, step):
    profile = handle_step("create_native_slot_sketch", lambda: (
        {"ok": True}, make_sketch_slot(app, part, constants, record)))
    # Create once, then check the separately reported underlying type, extent
    # and native diagnostics. Some extrusion features display as ICE.
    def cut_and_rebuild():
        cut = cut_harness.create_cut(part, profile, constants, False, call, engine.report)
        displayed, underlying = _types(cut)
        record["cut_types"] = {"displayed": displayed, "underlying": underlying}
        require(underlying == "Cut", "straight slot did not create a native through cut")
        require(_com_value(part, "EditRebuild3") is True, "slot part rebuild failed")
        cut_harness.observe(part, cut, constants, False, call, record.setdefault("cut_definition", {}))
        return True
    step("cut_and_rebuild", cut_and_rebuild)
    measured = check_ok(measure_part_windows(document=part), "measure slot part")
    record["volume"] = fixture_volume(measured["metrics"])


def source_model(app, output, constants, live, record, engine, *,
                 prepare=prepare_slot, read_rims=slot_edges, filename="straight-slot.SLDPRT"):
    def step(key, work):
        return engine.step(key, work, record, key)

    def handle_step(key, work):
        handle = None
        def operation():
            nonlocal handle
            result, handle = work()
            record[key + "_native"] = result
            check_ok(result, key)
            require(handle is not None, key + " did not return an owned handle")
            return True
        step(key, operation)
        return handle

    made, part = create_part_windows_with_handle(app=app)
    live["foreground"] = part
    record["creation"] = made
    check_ok(made, "create native part")
    require(part is not None, "missing native part")
    sketch = handle_step("rectangle", lambda: create_rectangle_sketch_windows_with_handle(
        app=app, document=part, plane="front", width_mm=40, height_mm=30))
    handle_step("boss", lambda: extrude_sketch_windows_with_handle(
        app=app, document=part, sketch_feature=sketch, depth_mm=10))
    prepare(app, part, constants, record, engine, handle_step, step)
    path = output / filename
    record["save"] = save_as_native_windows(str(path), document=part)
    verify_save(record["save"], path)
    record["file"] = gate.file_proof(path)
    record["model"] = _source(part)
    require(record["model"]["needs_rebuild"] == 0 and record["model"]["modified"] is False
            and bool(record["model"]["configuration"]), "saved part is not clean and rebuilt")
    edges = read_rims(part)
    record["rim_arcs"] = {key: values for key, (_, values) in sorted(edges.items())}
    title = _com_value(part, "GetTitle")
    call("SldWorks.CloseDoc", lambda: app.CloseDoc(title))
    require(native_catalog(app) == (), "model preparation did not retire its writable source handle")
    live["foreground"] = None
    record["initial_writable_source_closed"] = True
    return True


def verify_save(saved, path):
    require(saved["ok"] is saved.get("api_saved") is saved.get("save_attempted") is True
            and all(type(saved.get(key)) is int and saved[key] == 0 for key in ("save_errors", "save_warnings"))
            and saved["document"]["modified"] is False and os.path.samefile(saved["document"]["path"], path),
            "native SaveAs3 did not return strict true/0/0: " + str(saved.get("error")))


def create_views(drawing, model_path, entry):
    if entry == STANDARD:
        require(call("IDrawingDoc." + entry, lambda: drawing.Create1stAngleViews2(model_path)) is True,
                "Create1stAngleViews2 returned false")
    else:
        require(call("IDrawingDoc." + entry, lambda: drawing.CreateDrawViewFromModelView3(
            model_path, "*Front", .1485, .105, 0.0)) is not None, "CreateDrawViewFromModelView3 returned null")
    return True


def verify_open(drawing, result, path):
    mode = result.get("open_mode", {})
    require(result["ok"] is True and drawing is not None
            and all(type(result.get(key)) is int and result[key] == 0 for key in ("api_errors", "api_warnings"))
            and mode.get("actual_read_only") is True and mode.get("view_only") is False
            and mode.get("detailing_mode") is False and mode.get("actual") == "resolved"
            and "observation_error" not in mode,
            "OpenDoc7 did not observe a clean resolved read-only drawing: " + str(result))
    require(_com_value(drawing, "IsOpenedReadOnly") is True and _com_value(drawing, "GetSaveFlag") is False
            and os.path.samefile(_com_value(drawing, "GetPathName"), path),
            "reopened state differs from the saved drawing")


def native_catalog(app):
    documents = tuple(_dispatch(item) for item in (_com_value(app, "GetDocuments") or ()))
    count = _com_value(app, "GetDocumentCount")
    require(type(count) is int and count == len(documents), "native document count and handles disagree")
    return documents


def verify_source(part, fixture, *, read_rims=slot_edges):
    expected = fixture["model"]
    state = _source(part)
    require(os.path.samefile(state["path"], expected["path"]) and state["configuration"] == expected["configuration"]
            and state["type"] == 1 and state["modified"] is False and state["needs_rebuild"] == 0,
            "live source is not the same saved clean part file/configuration")
    edges = read_rims(part)
    require({key: params for key, (_, params) in edges.items()} == fixture["rim_arcs"],
            "reacquired part rim geometry differs")
    return state, edges


def resolve_source(app, live, source_path, row):
    loaded = native_catalog(app)
    require(len(loaded) in (0, 1), "expected at most one resident source part before creating the drawing")
    if loaded:
        part = loaded[0]
        row["source_acquisition"] = "retained"
    else:
        result, part = open_windows_document_with_handle(str(source_path), app=app, mode="resolved", read_only=True)
        live["foreground"] = part
        row["source_open"] = result
        mode = result.get("open_mode", {})
        require(result["ok"] is True and part is not None and result["api_errors"] == result["api_warnings"] == 0
                and mode.get("actual_read_only") is True and mode.get("actual") == "resolved"
                and mode.get("view_only") is False, "could not reacquire the verified slot file")
        row["source_acquisition"] = "OpenDoc7"
    live["foreground"] = part
    row["source_actual_read_only"] = _com_value(part, "IsOpenedReadOnly")
    require(row["source_actual_read_only"] is True, "source part must actually be read-only before view creation")
    return part


def referenced_source(drawing, fixture, *, check_model=verify_source):
    groups = _com_value(drawing, "GetViews")
    part = _com_value(_dispatch(groups[0][1]), "ReferencedDocument")
    require(part is not None, "read-only reopened view did not resolve its native source")
    state, edges = check_model(part, fixture)
    return part, state, edges


def close(app, live, source_path):
    drawing = live["document"]
    title = _com_value(drawing, "GetTitle")
    call("SldWorks.CloseDoc", lambda: app.CloseDoc(title))
    remaining = native_catalog(app)
    paths = [_com_value(doc, "GetPathName") for doc in remaining]
    require(len(paths) <= 1 and all(path and os.path.samefile(path, source_path) for path in paths),
            "close left a drawing or an unexpected unrelated document in the catalog: " + str(paths))
    # A background source referenced by the final drawing can unload with the
    # drawing. Resolve the actual next source by file, never reuse a stale handle.
    live["document"] = None
    live["foreground"] = remaining[0] if remaining else None
    return {"drawing_closed": True, "retained_catalog": paths}


def part_catalog(app, drawing, fixture):
    require(_com_value(app, "GetDocumentCount") == 2, "fixture catalog is not isolated")


def run_case(app, args, output, constants, standards, engine, live, entry, row, *,
             switch=SWITCH, open_source=resolve_source, verify_model=None, observe_catalog=part_catalog,
             close_drawing=None, read_marks=mark_records, before_reopen=None):
    def step(key, operation):
        return engine.step(key, operation, row, key)
    fixture = engine.report["fixture"]
    source_path = fixture["model"]["path"]
    label = row["label"]
    enabled = row["enabled"]
    path = output / (label + ".SLDDRW")
    check_model = verify_source if verify_model is None else verify_model
    close_doc = close if close_drawing is None else close_drawing
    source = open_source(app, live, source_path, row)
    model, edges = check_model(source, fixture)
    drawing = live["document"] = base.create_drawing(app, args.drawing_template)
    require(drawing is not None, "template did not create a fresh drawing")
    _active(app, drawing)
    layout = {}
    _empty_target(drawing, layout)
    row["empty_sheet"] = sheet(drawing, standards, layout)
    observe_catalog(app, drawing, fixture)
    step("configure", lambda: configure(drawing, constants, enabled, row, switch=switch))
    step("create_view", lambda: create_views(drawing, source_path, entry))
    def observation(drawing, part, state, rim):
        return observe(app, drawing, part, state, rim, constants, standards, entry, read_marks=read_marks)
    step("immediate", lambda: observation(drawing, source, model, edges))
    require(step("rebuild", lambda: _com_value(drawing, "EditRebuild3")) is True, "drawing rebuild failed")
    step("after_rebuild", lambda: observation(drawing, source, model, edges))
    step("defaults_after_view", lambda: detailing._read_options(drawing, constants, fields=PREFERENCES))
    saved = step("save", lambda: save_as_native_windows(str(path), document=drawing))
    verify_save(saved, path)
    step("file", lambda: gate.file_proof(path))
    step("after_save", lambda: observation(drawing, source, model, edges))
    step("close_writable", lambda: close_doc(app, live, source_path))
    if before_reopen is not None:
        step("before_reopen", before_reopen)

    def reopen():
        result, document = open_windows_document_with_handle(str(path), app=app, mode="resolved", read_only=True)
        live["document"] = document
        return result
    opened = step("open_readonly", reopen)
    reopened = live["document"]
    verify_open(reopened, opened, path)

    def verify_reopened():
        part, model, rim = referenced_source(reopened, fixture, check_model=check_model)
        live["foreground"] = part
        row["reopened_model"] = model
        return observation(reopened, part, model, rim)
    step("reopened", verify_reopened)
    step("reopened_options", lambda: detailing._read_options(reopened, constants, fields=PREFERENCES))
    step("close_readonly", lambda: close_doc(app, live, source_path))
    step("file_after", lambda: gate.file_proof(path))
    require(row["file_after"] == row["file"] and gate.file_proof(source_path) == fixture["file"],
            "drawings or source bytes changed during save/reopen verification")
    return True


def run_probe(app, pid, args, output, engine, report, live, standards):
    constants = detailing._load_constants(str(args.swconst), tuple(REFERENCE_ENUMS))
    require(constants == REFERENCE_ENUMS and all(type(v) is int for v in constants.values()),
            "installed enum map does not match the slot fixture")
    report["official_constants"] = constants
    record = report["fixture"] = {}
    fixture = private.capture(output, "slot-fixture", {}, lambda: source_model(app, output, constants, live, record, engine))
    report["fixture_request_id"] = fixture["request_id"]
    for entry, prefix in ((STANDARD, "first-angle"), (SINGLE, "single-front")):
        pair = {"entry": entry, "cases": []}
        report["writes"].append(pair)
        for enabled in (False, True):
            row = {"enabled": enabled, "label": prefix + ("-on" if enabled else "-off")}
            pair["cases"].append(row)
            def execute():
                return run_case(app, args, output, constants, standards, engine, live, entry, row)
            envelope = private.capture(output, "slot-auto-view", dict(entry=entry, enabled=enabled), execute)
            row["request_id"] = envelope["request_id"]
        pair["comparison"] = compare_cases(pair["cases"])
        engine.persist()
        # Only a genuine zero/zero observation justifies the next documented entry.
        if pair["comparison"]["verdict"] != "not-triggered":
            break
    report["verdict"] = report["writes"][-1]["comparison"]["verdict"]
    engine.persist()


def verify_trace(rows, report, pid, *, fixture_extras=None):
    require(rows and all(row.get("event") == "swcli.native-call" and row["worker_pid"] == pid for row in rows),
            "trace does not belong to the bounded native worker")
    unauthorized = ("autoinsertcentermark", "insertcentermark", "insertmodelannotations")
    require(not any(any(api in row["call"].casefold() for api in unauthorized) for row in rows),
            "direct annotation insertion appeared in native calls")
    requested = {report["fixture_request_id"]}
    source_calls = [row["call"] for row in rows if row["request_id"] in requested and row["phase"] == "begin"]
    expected = {"ISketchManager.CreateSketchSlot": 1, "FeatureManager.FeatureCut4.through-all": 1, private.SAVE_API: 1}
    expected.update(fixture_extras or {})
    for api, count in expected.items():
        require(source_calls.count(api) == count, "missing or repeated native fixture operation: " + api)
    for pair in report["writes"]:
        for row in pair["cases"]:
            request = row["request_id"]
            require(request not in requested, "native request ID reused")
            requested.add(request)
            calls = [item for item in rows if item["request_id"] == request]
            begins = [item["call"] for item in calls if item["phase"] == "begin"]
            sequence = "IDrawingDoc." + pair["entry"]
            require(calls and calls[0]["phase"] == "begin" and calls[-1]["phase"] == "end"
                    and calls[0]["sequence"] == calls[-1]["sequence"] == 0
                    and begins.count(sequence) == begins.count(private.SAVE_API) == 1
                    and begins.count(OPEN_API) == 1 + (row["source_acquisition"] == "OpenDoc7")
                    + (row.get("reopen_source", {}).get("source_acquisition") == "OpenDoc7")
                    and begins.count("SldWorks.CloseDoc") == 2 + sum(
                        row.get(key, {}).get("source_close_calls", 0) for key in ("close_writable", "close_readonly"))
                    and begins.count(gate.SETTER) == len(row.get("preference_calls", []))
                    and all(index < begins.index(sequence) for index, name in enumerate(begins) if name == gate.SETTER)
                    and begins.index(sequence) < begins.index(FIRST_MARK) < begins.index(private.SAVE_API)
                    < max(index for index, name in enumerate(begins) if name == OPEN_API)
                    and begins.count(FIRST_MARK) == (12 if pair["entry"] == STANDARD else 4)
                    and begins.count(NEXT_MARK) == begins.count(ATTACHMENTS) ==
                    sum(len(view["marks"]) for phase in PHASES
                        for view in row[phase]["views"].values()), "missing native view, mark, settings, or file call evidence")
    require({row["request_id"] for row in rows} == requested and not any(row["phase"] == "error" for row in rows),
            "unknown or failed traced request")


def verify_report(output, watchdog, args, *, final=True):
    path = output / "report.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    base.verify_run(output, watchdog, args, report, profile=PROFILE, mode=MODE, final=final)
    require(check_inputs(args) == report["inputs_before"] and report["official_constants"] == REFERENCE_ENUMS,
            "retained type library and template inputs mismatch")
    fixture = report["fixture"]
    require(fixture["file"] == gate.file_proof(output / "straight-slot.SLDPRT")
            and fixture["initial_writable_source_closed"] is True and fixture["cut_types"]["underlying"] == "Cut"
            and fixture["cut_definition"]["end_condition"] == FIXTURE_ENUMS["swEndCondThroughAll"],
            "retained source part or through-all type mismatch")
    fixture_volume(fixture["volume"]["metrics"])
    require(len(fixture["rim_arcs"]) == 4 and all(arc_identity(values) == key for key, values in fixture["rim_arcs"].items()),
            "raw rim arc evidence is missing")
    plan = report["writes"]
    require([pair["entry"] for pair in plan] in ([STANDARD], [STANDARD, SINGLE])
            and (len(plan) == 1 or plan[0]["comparison"]["verdict"] == "not-triggered"), "unjustified alternate entry")
    files = set()
    for pair in plan:
        require(compare_cases(pair["cases"]) == pair["comparison"]
                and all(row["source_actual_read_only"] is True for row in pair["cases"]),
                "pair classification or matched actual source read-only state differs")
        for row in pair["cases"]:
            drawing = output / (row["label"] + ".SLDDRW")
            require(drawing.parent == output and row["label"] not in files and row["file"] == row["file_after"] == gate.file_proof(drawing),
                    "retained drawing digest or identity differs")
            files.add(row["label"])
            verify_save(row["save"], drawing)
            require(row["open_readonly"]["open_mode"]["actual_read_only"] is True,
                    "case did not reopen actually read-only")
    trace_path = output / "native-trace.jsonl"
    rows = [json.loads(line) for line in trace_path.read_text(encoding="utf-8").splitlines()]
    verify_trace(rows, report, watchdog["process_id"])
    require(report["verdict"] == plan[-1]["comparison"]["verdict"], "outcome differs from native comparison")
    watchdog["behavior"] = report["verdict"]
    watchdog["worker_report_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    watchdog["native_trace_sha256"] = hashlib.sha256(trace_path.read_bytes()).hexdigest()
    return report


def main(argv=None):
    args, output, supervision = base.shared.supervised_worker(
        __doc__, argv, require_wheel=True, configure_parser=base.bound_inputs)
    require(not args.supervision_probe, "requires explicit supervised native slot auto-insertion probe")
    return base.run_owned(args, output, supervision, mode=MODE, profile=PROFILE,
                          work=run_probe, verify=verify_report, check=check_inputs)


if __name__ == "__main__":
    raise SystemExit(main())
