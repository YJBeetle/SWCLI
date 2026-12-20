"""Create both controls from one generated part, then observe each twice read-only."""
from pathlib import Path

from swcli.hosts import windows_assembly_mates as mates
from swcli.hosts.windows import _com_value as read
from swcli.hosts.windows_assemblies import add_part_component_windows, create_assembly_windows_with_handle
from swcli.hosts.windows_assembly_mate_create import stage_entities, verify_staged_entities
from swcli.hosts.windows_assembly_target_observation import (
    AssemblyTargetObservationError, configuration, integer, require, sequence, text,
)
from swcli.hosts.windows_documents import open_windows_document_with_handle
from swcli.hosts.windows_features import extrude_sketch_windows_with_handle
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_parts import create_part_windows_with_handle
from swcli.hosts.windows_sketches import create_circle_sketch_windows_with_handle

from .concentric_mate_inventory import _sha, compare_controls, observe


def create_mate(app, part, assembly, alignment, call, *, retain=False):
    components = sorted(mates._catalog(assembly), key=lambda obj: not read(obj, "IsFixed"))
    require([read(obj, "IsFixed") for obj in components] == [True, False], "need fixed and floating")
    body, = part.GetBodies2(0, False)
    face, = [f for f in read(body, "GetFaces") if read(read(f, "GetSurface"), "IsCylinder")]
    faces = tuple(item.GetCorresponding(face) for item in components)
    require(all(f is not None for f in faces), "missing mapped cylinder")
    data = mates.OfficialInterfaces(app).bind_dispatch(assembly.CreateMateData(1), "IConcentricMateFeatureData")
    stage_entities(data, faces, stage="fixture")
    data.MateAlignment = alignment
    data.LockRotation = False
    verify_staged_entities(app, data, faces)
    require(read(data, "MateAlignment") == alignment and read(data, "LockRotation") is False,
            "staged mate differs")
    feature = call("CreateMate", lambda: assembly.CreateMate(data))
    require(feature is not None and read(assembly, "EditRebuild3") is True, "create or solve failed")
    names = [read(item, "Name2") for item in components]
    return (names, feature, faces) if retain else names


def _close_pair(app, assembly, part, source, call, live, frame):
    """Closing the assembly may also invalidate the source COM proxy."""
    title = text(read(assembly, "GetTitle"), "assembly title")
    call("close-assembly", lambda: app.CloseDoc(title))
    live["document"] = None
    count = integer(call("remaining-count", lambda: read(app, "GetDocumentCount")), "remaining count")
    frame["remaining_after_assembly_close"] = count
    require(count <= 1, "unexpected documents remain after closing assembly")
    if not count:
        return
    documents = sequence(call("remaining-documents", lambda: read(app, "GetDocuments")),
                         "remaining documents", 1)
    require(len(documents) == 1, "incomplete remaining catalog")
    current, = documents
    require(Path(read(current, "GetPathName")) == source and mates.same(app, current, part)
            and read(current, "IsOpenedReadOnly") is True and read(current, "GetSaveFlag") is False,
            "remaining document differs from clean read-only source")
    title = text(read(current, "GetTitle"), "source title")
    call("close-source", lambda: app.CloseDoc(title))
    require(integer(read(app, "GetDocumentCount"), "final count") == 0, "catalog not empty")


def run_pairs(app, output, call, case, live, *, fixtures, check, asymmetric=False, capture_saved=None):
    """Generate new fixture files. check runs only after a resolved read-only open."""
    from gate_support.assembly_target_public_plan import durable

    require(fixtures in ((("aligned", 0), ("anti-aligned", 1)), (("free", None), ("mated", 0)),
                         (("free", None),)),
            "unexpected pair plan")
    if asymmetric:
        require(fixtures == (("free", None), ("mated", 0)), "unexpected plate plan")
    if capture_saved:
        require(fixtures == (("aligned", 0), ("anti-aligned", 1)), "capture requires both orientations")
    source = output / ("plate.SLDPRT" if asymmetric else "cylinder.SLDPRT")

    def close(doc):
        title = read(doc, "GetTitle")
        call("close", lambda: app.CloseDoc(title))
        live["document"] = None

    def empty():
        require(read(app, "GetDocumentCount") == 0, "catalog not empty")

    def save(doc, path, frame):
        require(not path.exists(), "unexpected existing output")
        result = frame["save"] = call("save", lambda: save_as_native_windows(str(path), document=doc))
        require(result["ok"] and result["save_errors"] == result["save_warnings"] == 0, "fixture save failed")
        return _sha(path)

    def opened(path, frame):
        result, doc = call("open-readonly", lambda: open_windows_document_with_handle(
            str(path), app=app, mode="resolved", read_only=True))
        live["document"] = doc
        frame[path.name] = result
        require(result["ok"] and result["api_errors"] == 0 and read(doc, "IsOpenedReadOnly") is True
                and not read(doc, "GetSaveFlag") and Path(read(doc, "GetPathName")) == path,
                "unexpected fixture open")
        return doc

    empty()
    case["part"], part = create_part_windows_with_handle(app=app)
    live["document"] = part
    require(case["part"]["ok"], "part creation failed")
    if asymmetric:
        from .asymmetric_move import build_plate
        build_plate(app, part, call, case)
    else:
        case["circle"], sketch = create_circle_sketch_windows_with_handle(
            app=app, document=part, plane="front", radius_mm=4, center_x_mm=0, center_y_mm=0)
        require(case["circle"]["ok"], "sketch creation failed")
        case["boss"], boss = extrude_sketch_windows_with_handle(
            app=app, document=part, sketch_feature=sketch, depth_mm=10)
        require(case["boss"]["ok"] and boss is not None, "cylinder failed")
    source_hash = save(part, source, case)
    if not asymmetric:
        del sketch, boss
    close(part)
    empty()
    controls = []
    for label, alignment in fixtures:
        path = output / (label + ".SLDASM")
        frame = case[label] = {}
        part = opened(source, frame)
        frame["new"], asm = create_assembly_windows_with_handle(app=app)
        live["document"] = asm
        require(frame["new"]["ok"], "assembly creation failed")
        for i in range(2):
            added = frame["insert" + str(i)] = add_part_component_windows(
                app=app, document=asm, path=str(source), configuration=configuration(part), z_mm=i*30.,
                **(dict(x_mm=40., y_mm=-12.) if asymmetric and i and alignment is None else {}))
            require(added["ok"] and added["component_count_after"] == i + 1, "insert failed")
        if alignment is None:
            names = [frame["insert" + str(i)]["component"]["name"] for i in range(2)]
        elif capture_saved:
            names, feature, faces = create_mate(app, part, asm, alignment, call, retain=True)
        else:
            names = create_mate(app, part, asm, alignment, call)
        frame["names"] = names
        config = configuration(asm)
        assembly_hash = save(asm, path, frame)
        previous = None
        if capture_saved:
            key = (path, source, (assembly_hash, source_hash), config, tuple(names), label)
            previous = capture_saved(app, asm, feature, faces, key)
            del feature, faces
        _close_pair(app, asm, part, source, call, live, frame)
        del asm, part
        for phase in ("initial", "reopen"):
            row = frame[phase] = {}
            part = opened(source, row)
            asm = opened(path, row)
            stamp = read(asm, "GetUpdateStamp")
            args = dict(assembly_path=path, source_path=source, configuration=config,
                        component_names=names, expected_stamp=stamp)
            row["result"], previous = check(app, asm, part, label, args, row, previous)
            _close_pair(app, asm, part, source, call, live, row)
            del asm, part
            require((_sha(source), _sha(path)) == (source_hash, assembly_hash), "fixture changed")
            durable(output / (label + "-" + phase + ".json"), row)
        controls.append(frame["reopen"]["result"])
    return controls


def _check_alignment(app, asm, part, label, args, row, previous):
    args["expected_alignment"] = label
    stamp, names = args["expected_stamp"], args["component_names"]
    for control, changes, message in (
        ("stale", dict(expected_stamp=stamp + 1), "stale update stamp"),
        ("swapped", dict(component_names=names[::-1]), "expected fixed and floating instances in that order"),
    ):
        try:
            observe(app, asm, **{**args, **changes})
        except AssemblyTargetObservationError as exc:
            require(str(exc) == message, "unexpected refusal: " + str(exc))
            row[control] = str(exc)
        else:
            raise RuntimeError("invalid control accepted")
    return observe(app, asm, **args, previous=previous)


def probe(app, output, constants, plane, reverse, call, case, report, live, **kwargs):
    controls = run_pairs(app, output, call, case, live,
                         fixtures=(("aligned", 0), ("anti-aligned", 1)), check=_check_alignment)
    case["comparison"] = compare_controls(*controls)
    case["success"] = True
