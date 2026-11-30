"""Private readback of the assembly-slot drawing option and attached marks."""

from dataclasses import dataclass
from functools import partial
import hashlib
import importlib.util
import json
import os
from pathlib import Path

from swcli.hosts.windows import _com_value, _dispatch
from swcli.hosts import windows_document_detailing as detailing
from swcli.hosts.windows_assemblies import add_part_component_windows, create_assembly_windows_with_handle
from swcli.hosts.windows_assembly_target_observation import OfficialInterfaces, transform
from swcli.hosts.windows_documents import open_windows_document_with_handle
from swcli.hosts.windows_drawings import _source
from swcli.hosts.windows_feature_inspection import _same
from swcli.hosts.windows_native_files import save_as_native_windows


def load(name):
    spec = importlib.util.spec_from_file_location(Path(name).stem, Path(__file__).with_name(name))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


part_probe = load("verify-detailing-slot-autoinsert.py")
base, gate, require = part_probe.base, part_probe.gate, part_probe.require
check_inputs = part_probe.check_inputs
call = part_probe.call
PROFILE = "drawing-detailing-assembly-slot-autoinsert-v1"
MODE = "private-assembly-slot-autoinsert"
SWITCH = "auto_center_marks.assembly_slots"
STANDARD = part_probe.STANDARD
REFERENCES = part_probe.REFERENCE_ENUMS
IDENTITY = (*part_probe.FRONT, 0, 0, 0, 1, 0, 0, 0)


@dataclass(frozen=True)
class AssemblyProbe:
    kind: str
    switch: str
    enum: int
    part_stem: str
    references: dict
    prepare: object
    read_rims: object
    check_part: object
    feature_calls: dict

    @property
    def label(self):
        return "assembly-" + self.kind

    @property
    def profile(self):
        return "drawing-detailing-" + self.label + "-autoinsert-v1"

    @property
    def mode(self):
        return "private-" + self.label + "-autoinsert"

    @property
    def part_filename(self):
        return self.part_stem + ".SLDPRT"

    @property
    def assembly_filename(self):
        return self.part_stem + "-assembly.SLDASM"

    def drawing_label(self, enabled):
        return self.label + ("-on" if enabled else "-off")


def check_slot_part(part):
    part_probe.fixture_volume(part["volume"]["metrics"])
    require(part["cut_types"]["underlying"] == "Cut" and part["cut_definition"]["end_condition"] == 1
            and all(part_probe.arc_identity(raw) == label for label, raw in part["rim_arcs"].items())
            and len(part["rim_arcs"]) == 4, "fixture is not the exact through slot with four contextual edges")


SLOT = AssemblyProbe("slot", SWITCH, 449, "straight-slot", REFERENCES,
                     part_probe.prepare_slot, part_probe.slot_edges, check_slot_part, {})


def check_transform(values):
    require(len(values) == 16 and all(type(value) in (int, float) for value in values)
            and all(abs(value - target) <= 1e-9 for value, target in zip(values[:9], IDENTITY[:9]))
            and all(abs(value) <= 0.1 for value in values[9:12])
            and abs(values[12] - 1) <= 1e-12
            and all(abs(value) <= 1e-9 for value in values[13:]),
            "component pose is not a bounded unit-scale translation in the part front frame")


def actual_readonly(result, *, component_count=None):
    mode = result.get("open_mode", {})
    require(result["ok"] is True and all(type(result.get(key)) is int and result[key] == 0
                                         for key in ("api_errors", "api_warnings"))
            and mode.get("actual_read_only") is True and mode.get("view_only") is False
            and mode.get("actual") == "resolved" and "observation_error" not in mode,
            "native source did not resolve cleanly and actually read-only: " + str(result))
    if component_count is not None:
        require(mode.get("large_design_review_state") == 0 and mode.get("resolved_count") == component_count
                and mode.get("suppressed_count") == mode.get("lightweight_count") == 0,
                "source is not resolved with a single component")


def components(assembly):
    top = call("IAssemblyDoc.GetComponents(top)", lambda: assembly.GetComponents(True)) or ()
    all_components = call("IAssemblyDoc.GetComponents(all)", lambda: assembly.GetComponents(False)) or ()
    require(len(top) == len(all_components) == 1, "expected exactly one top-level component and no extras")
    return _dispatch(top[0]), _dispatch(all_components[0])


def component_state(app, assembly, part_fixture, interfaces, *, profile=SLOT):
    component, all_component = components(assembly)
    require(_same(app, component, all_component), "top-level and complete assembly inventories differ")
    require(_com_value(component, "IsFixed") is True and _com_value(component, "IsVirtual") is False
            and _com_value(component, "GetSuppression2") in (2, 3), "component must be fixed, external and resolved")
    visible = _com_value(component, "Visible")
    require(type(visible) is int and visible == 1, "component is not natively visible")
    values = list(transform(component))
    check_transform(values)
    source = _com_value(component, "GetModelDoc2")
    require(source is not None, "resolved component has no native part handle")
    observed, rim = part_probe.verify_source(source, part_fixture, read_rims=profile.read_rims)
    path, config = _com_value(component, "GetPathName"), _com_value(component, "ReferencedConfiguration")
    require(os.path.samefile(path, observed["path"]) and config == observed["configuration"],
            "component path/configuration does not match the saved part")
    name = _com_value(component, "Name2")
    require(type(name) is str and name, "component instance identity was not available")
    mapped = {}
    for label, (edge, params) in rim.items():
        raw = call("IComponent2.GetCorrespondingEntity", lambda: component.GetCorrespondingEntity(edge))
        require(raw is not None, "part rim has no contextual component edge: " + label)
        instance_edge = _dispatch(raw)
        entity = interfaces.bind(instance_edge, "IEntity")
        owner = call("IEntity.GetComponent", lambda: _com_value(entity, "GetComponent"))
        require(owner is not None and _same(app, _dispatch(owner), component),
                "assembly-context rim is not owned by the tested instance: " + label)
        require(not any(_same(app, same_edge, instance_edge) for same_edge, _ in mapped.values()),
                "distinct part rims map to the same component edge")
        mapped[label] = instance_edge, params
    return dict(name=name, path=path, configuration=config, transform=values, fixed=True,
                mapped_rims=sorted(mapped)), mapped


def only_source_documents(app, allowed):
    loaded = part_probe.native_catalog(app)
    for document in loaded:
        path = _com_value(document, "GetPathName")
        require(path and any(os.path.samefile(path, expected) for expected in allowed),
                "unexpected native document in assembly fixture catalog: " + str(path))
    return loaded


def close_source_documents(app, allowed):
    closed = 0
    for allowed_path in allowed:
        for document in only_source_documents(app, allowed):
            if os.path.samefile(_com_value(document, "GetPathName"), allowed_path):
                title = _com_value(document, "GetTitle")
                call("SldWorks.CloseDoc", lambda: app.CloseDoc(title))
                closed += 1
                break
    require(not only_source_documents(app, allowed), "source documents did not retire from the native catalog")
    return closed


def create_fixture(app, output, constants, engine, live, fixture, interfaces, profile):
    part_fixture = fixture["part"] = {}
    part_probe.source_model(app, output, constants, live, part_fixture, engine, prepare=profile.prepare,
                           read_rims=profile.read_rims, filename=profile.part_filename)
    source_path = part_fixture["model"]["path"]
    fixture["open_component"], component_model = open_windows_document_with_handle(
        source_path, app=app, mode="resolved", read_only=True)
    live["foreground"] = component_model
    actual_readonly(fixture["open_component"])
    part_probe.verify_source(component_model, part_fixture, read_rims=profile.read_rims)

    made, assembly = create_assembly_windows_with_handle(app=app)
    live["document"] = assembly
    fixture["assembly_creation"] = made
    part_probe.check_ok(made, "create native assembly")
    require(assembly is not None, "assembly creation returned no handle")
    inserted = add_part_component_windows(app=app, document=assembly, path=source_path,
                                          configuration=part_fixture["model"]["configuration"])
    fixture["insertion"] = inserted
    part_probe.check_ok(inserted, "add exact saved part instance")
    require(inserted["component_count_before"] == 0 and inserted["component_count_after"] == 1,
            "assembly did not start empty or has more than one component")
    native, _ = components(assembly)
    placement = fixture["placement"] = list(transform(native))
    check_transform(placement)
    require(_com_value(assembly, "EditRebuild3") is True, "assembly rebuild failed")
    path = output / profile.assembly_filename
    fixture["save"] = save_as_native_windows(str(path), document=assembly)
    part_probe.verify_save(fixture["save"], path)
    fixture["file"] = gate.file_proof(path)
    fixture["model"] = _source(assembly)
    require(fixture["model"]["type"] == 2 and fixture["model"]["modified"] is False
            and fixture["model"]["needs_rebuild"] == 0 and fixture["model"]["configuration"],
            "saved assembly was not clean and rebuilt")
    fixture["component"], _ = component_state(app, assembly, part_fixture, interfaces, profile=profile)
    close_source_documents(app, (str(path), source_path))
    live["document"] = live["foreground"] = None
    fixture["initial_writable_source_closed"] = True
    return True


def check_assembly_model(app, assembly, fixture, row, interfaces, profile):
    expected = fixture["model"]
    state = _source(assembly)
    require(os.path.samefile(state["path"], expected["path"]) and state["configuration"] == expected["configuration"]
            and state["type"] == 2 and state["modified"] is False and state["needs_rebuild"] == 0,
            "live source assembly path, configuration or clean native state differs")
    instance, edges = component_state(app, assembly, fixture["part"], interfaces, profile=profile)
    require(instance == fixture["component"], "instance path, name, pose, or contextual rim geometry drifted")
    row.setdefault("model_checks", []).append({
        "path": state["path"], "configuration": state["configuration"], "component": instance,
        "actual_read_only": _com_value(assembly, "IsOpenedReadOnly"),
    })
    return state, edges


def mark_reader(app, view, assembly, edges, constants, instance):
    marks = part_probe.mark_records(app, view, assembly, edges, constants)
    for mark in marks:
        for attachment in mark["attachments"]:
            # Each match is an assembly-context edge, whose owning component
            # was confirmed by GetComponent before mapping it into this view.
            if attachment["slot_rim_ids"]:
                attachment["component_instance"] = instance["name"]
                attachment["component_configuration"] = instance["configuration"]
    return marks


def attachment_matches(attachment, fixture):
    instance = fixture["component"]
    return (attachment.get("component_instance") == instance["name"]
            and attachment.get("component_configuration") == instance["configuration"]
            and attachment.get("method") in ("view-correspondence", "model-edge-identity")
            and set(attachment["slot_rim_ids"]).issubset(instance["mapped_rims"]))


def run_probe(app, pid, args, output, engine, report, live, standards, *, profile=SLOT):
    constants = detailing._load_constants(str(args.swconst), tuple(profile.references))
    require(constants == profile.references and all(type(value) is int for value in constants.values())
            and constants[part_probe.PREFERENCES[profile.switch]] == profile.enum,
            f"installed enum map does not confirm {profile.switch} {profile.enum}")
    report["official_constants"] = constants
    fixture = report["fixture"] = {}
    interfaces = OfficialInterfaces(app)
    trace = part_probe.private.capture(output, profile.label + "-fixture", {}, lambda:
        engine.step("create_saved_assembly_fixture",
                    lambda: create_fixture(app, output, constants, engine, live, fixture, interfaces, profile), report, "created_fixture"))
    report["fixture_request_id"] = trace["request_id"]
    pair = {"entry": STANDARD, "cases": []}
    report["writes"].append(pair)
    assembly_path = fixture["model"]["path"]
    component_path = fixture["part"]["model"]["path"]
    allowed = (assembly_path, component_path)
    for enabled in (False, True):
        row = {"enabled": enabled, "label": profile.drawing_label(enabled)}
        pair["cases"].append(row)

        def open_source(app, live, path, row):
            require(not only_source_documents(app, allowed), "case must open a fresh native assembly source")
            result, document = open_windows_document_with_handle(path, app=app, mode="resolved", read_only=True)
            live["foreground"] = document
            row["source_open"] = result
            actual_readonly(result, component_count=1)
            require(document is not None, "source assembly did not return a native handle")
            row["source_acquisition"] = "OpenDoc7"
            row["source_actual_read_only"] = _com_value(document, "IsOpenedReadOnly")
            require(row["source_actual_read_only"] is True, "source ASM is not actually read-only")
            return document

        def isolated_catalog(app, drawing, fixture):
            docs = part_probe.native_catalog(app)
            require(len(docs) in (2, 3), "expected drawing, assembly and optional catalog component")
            require(sum(1 for doc in docs if _same(app, drawing, doc)) == 1, "fresh drawing is not in native catalog")
            paths = [_com_value(doc, "GetPathName") for doc in docs if not _same(app, drawing, doc)]
            require(any(path and os.path.samefile(path, assembly_path) for path in paths)
                    and all(path and any(os.path.samefile(path, candidate) for candidate in allowed) for path in paths),
                    "unexpected native model in drawing catalog")

        def close_drawing(app, live, path):
            title = _com_value(live["document"], "GetTitle")
            call("SldWorks.CloseDoc", lambda: app.CloseDoc(title))
            live["document"] = None
            loaded = only_source_documents(app, allowed)
            live["foreground"] = next((doc for doc in loaded if os.path.samefile(
                _com_value(doc, "GetPathName"), assembly_path)), None)
            # The read-only drawing open will resolve its own reference. Close
            # any retained documents first so reload behavior matches both arms.
            closed = close_source_documents(app, allowed)
            live["foreground"] = None
            return {"drawing_closed": True, "catalog_after": 0, "source_close_calls": closed}

        reopen_binding = {}

        def before_reopen():
            receipt = row["reopen_source"] = {}
            document = open_source(app, live, assembly_path, receipt)
            require(_same(app, document, _com_value(app, "ActiveDoc")), "reopen source is not the active ASM")
            state, edges = check_assembly_model(app, document, fixture, receipt, interfaces, profile)
            reopen_binding.update(document=document, state=state, edges=edges)
            return True

        def bind_model(model, fixture):
            if not reopen_binding:
                return check_assembly_model(app, model, fixture, row, interfaces, profile)
            # Before opening the drawing, validate all owners in the active
            # assembly. A background GetComponent can use the drawing's
            # context even for an edge obtained through the proper component.
            require(_same(app, model, reopen_binding["document"]),
                    "reopened drawing does not reference the prebound native ASM")
            state = _source(model)
            require(state == reopen_binding["state"] and _com_value(model, "IsOpenedReadOnly") is True,
                    "reopened drawing changed the prebound source state or access")
            row["reopen_referenced_same_native_asm"] = True
            return state, reopen_binding["edges"]

        def run():
            return part_probe.run_case(
                app, args, output, constants, standards, engine, live, STANDARD, row, switch=profile.switch,
                open_source=open_source, verify_model=bind_model,
                observe_catalog=isolated_catalog, close_drawing=close_drawing, before_reopen=before_reopen,
                read_marks=lambda app, view, model, edges, enums: mark_reader(app, view, model, edges, enums, fixture["component"]))

        trace = part_probe.private.capture(output, profile.label + "-view", {"enabled": enabled}, run)
        row["request_id"] = trace["request_id"]
        require(gate.file_proof(component_path) == fixture["part"]["file"], "source component bytes changed")
    pair["comparison"] = part_probe.compare_cases(pair["cases"], switch=profile.switch,
                                                  validate_attachment=lambda row: attachment_matches(row, fixture))
    report["verdict"] = pair["comparison"]["verdict"]
    engine.persist()


def verify_model_receipts(row, fixture):
    for receipt in (row, row["reopen_source"]):
        actual_readonly(receipt["source_open"], component_count=1)
        require(receipt["source_actual_read_only"] is True and len(receipt["model_checks"]) == 1
                and receipt["model_checks"][0]["actual_read_only"] is True,
                "source opening or active model identity sample is incomplete")
        model, = receipt["model_checks"]
        require(model["path"] == fixture["model"]["path"]
                and model["configuration"] == fixture["model"]["configuration"]
                and model["component"] == fixture["component"], "native assembly identity or instance drifted")
    require(row["reopen_referenced_same_native_asm"] is True
            and row["reopened_model"]["path"] == fixture["model"]["path"]
            and row["reopened_model"]["configuration"] == fixture["model"]["configuration"],
            "reopened drawing did not reference the prebound native assembly")
    require(row["close_writable"]["catalog_after"] == row["close_readonly"]["catalog_after"] == 0,
            "an arm reopened with old native documents still resident")
    opened = row["open_readonly"]["open_mode"]
    require(opened["actual_read_only"] is True and opened["view_only"] is False
            and opened["detailing_mode"] is False and opened["actual"] == "resolved",
            "retained reopen lacks actual native read-only mode")


def verify_report(output, watchdog, args, *, final=True, profile=SLOT):
    path = output / "report.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    base.verify_run(output, watchdog, args, report, profile=profile.profile, mode=profile.mode, final=final)
    require(check_inputs(args) == report["inputs_before"] and report["official_constants"] == profile.references
            and report["official_constants"][part_probe.PREFERENCES[profile.switch]] == profile.enum, "assembly enum or frozen inputs differ")
    fixture = report["fixture"]
    component = fixture["component"]
    check_transform(component["transform"])
    check_transform(fixture["placement"])
    require(fixture["placement"] == component["transform"], "native placement changed across save")
    require(fixture["initial_writable_source_closed"] is True and component["fixed"] is True
            and fixture["insertion"]["component_count_after"] == 1, "fixture assembly proof is incomplete")
    part = fixture["part"]
    profile.check_part(part)
    require(set(component["mapped_rims"]) == set(part["rim_arcs"]),
            "component rim inventory differs from prepared part")
    for item, name in ((part, profile.part_filename), (fixture, profile.assembly_filename)):
        target = output / name
        require(item["file"] == gate.file_proof(target), "source CAD artifact has changed")
        part_probe.verify_save(item["save"], target)
    group, = report["writes"]
    require(group["entry"] == STANDARD
            and part_probe.compare_cases(group["cases"], switch=profile.switch,
                                         validate_attachment=lambda row: attachment_matches(row, fixture)) == group["comparison"]
            and report["verdict"] == group["comparison"]["verdict"], "assembly source or native comparison differs")
    # compare_cases above requires exactly the ordered off/on pair.
    labels = (profile.drawing_label(False), profile.drawing_label(True))
    for row, expected_name in zip(group["cases"], labels):
        target = output / (expected_name + ".SLDDRW")
        require(row["label"] == expected_name and row["file"] == row["file_after"] == gate.file_proof(target),
                "drawings differ from their retained originals")
        part_probe.verify_save(row["save"], target)
        verify_model_receipts(row, fixture)
    trace_path = output / "native-trace.jsonl"
    rows = [json.loads(line) for line in trace_path.read_text(encoding="utf-8").splitlines()]
    part_probe.verify_trace(rows, report, watchdog["process_id"],
                            fixture_extras={part_probe.private.SAVE_API: 2, "AssemblyDoc.AddComponent5": 1,
                                            **profile.feature_calls})
    watchdog["behavior"] = report["verdict"]
    watchdog["worker_report_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    watchdog["native_trace_sha256"] = hashlib.sha256(trace_path.read_bytes()).hexdigest()
    return report


def close_owned_documents(app, live, output, *, profile=SLOT):
    known = {output / name for name in (profile.part_filename, profile.assembly_filename,
                                         profile.drawing_label(False) + ".SLDDRW",
                                         profile.drawing_label(True) + ".SLDDRW")}
    closed = []
    for kind in (3, 2, 1):
        for document in part_probe.native_catalog(app):
            if _com_value(document, "GetType") != kind:
                continue
            path = _com_value(document, "GetPathName")
            title = _com_value(document, "GetTitle")
            require((path and Path(path) in known) or any(
                _same(app, document, live.get(key)) for key in ("document", "foreground")),
                "unexpected document in owned cleanup catalog")
            call("SldWorks.CloseDoc", lambda: app.CloseDoc(title))
            closed.append({"type": kind, "title": title, "path": path})
            break
    return closed


def run_owned(args, output, supervision, profile):
    require(not args.supervision_probe, "requires explicitly supervised native assembly probe")
    return base.run_owned(
        args, output, supervision, mode=profile.mode, profile=profile.profile,
        work=partial(run_probe, profile=profile), verify=partial(verify_report, profile=profile),
        check=check_inputs, close_owned=partial(close_owned_documents, profile=profile),
    )


def main(argv=None):
    args, output, supervision = base.shared.supervised_worker(
        __doc__, argv, require_wheel=True, configure_parser=base.bound_inputs)
    return run_owned(args, output, supervision, SLOT)


if __name__ == "__main__":
    raise SystemExit(main())
