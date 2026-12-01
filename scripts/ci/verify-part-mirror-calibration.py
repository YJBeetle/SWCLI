"""Calibrate one native feature mirror across the standard right plane."""
import argparse
import hashlib
import math
from pathlib import Path
import time
import traceback

from gate_support.revolve_direction import Evidence, require, require_clean_reopen, require_native_ok

from swcli.hosts.windows import _com_value, wait_windows_host_ready
from swcli.hosts.windows_cuts import cut_extrude_sketch_windows_with_handle
from swcli.hosts.windows_documents import _diagnose_features, open_windows_document_with_handle
from swcli.hosts.windows_entity_observation import observe_part_faces_with_handles
from swcli.hosts.windows_feature_inspection import _same, _types
from swcli.hosts.windows_features import extrude_sketch_windows_with_handle
from swcli.hosts.windows_fillets import _null_dispatch, _volume
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_parts import create_part_windows_with_handle
from swcli.hosts.windows_sketches import (
    _features,
    _standard_plane,
    create_circle_sketch_windows_with_handle,
    create_rectangle_sketch_windows_with_handle,
)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def near(actual, expected):
    return math.isclose(actual, expected, rel_tol=0, abs_tol=1e-5)


def geometry(backend, centers):
    app, doc = backend.app, backend.document
    observation, _ = observe_part_faces_with_handles(app, doc)
    require_native_ok(observation, "face observation")
    count = len(tuple(doc.GetBodies2(-1, False) or ()))
    require(count == observation["body_count"] == 1, "expected one body, a solid")
    holes = []
    for face in observation["faces"]:
        if face["surface_kind"] != "cylinder":
            continue
        cylinder = face["surface_geometry"]["cylinder"]
        x, y, _ = cylinder["axis_point_mm"]
        axis = cylinder["axis_direction"]
        area = face["area_mm2"]
        radius = cylinder["radius_mm"]
        require(near(y, 0) and near(axis[0], 0) and near(axis[1], 0)
                and near(abs(axis[2]), 1) and near(radius, 2)
                and near(area, 16 * math.pi), "blind hole geometry differs")
        holes.append(dict(x_mm=x, y_mm=y, axis=axis, radius_mm=radius, wall_area_mm2=area))
    holes.sort(key=lambda hole: hole["x_mm"])
    require(len(holes) == len(centers) and all(near(hole["x_mm"], center)
            for hole, center in zip(holes, centers)), "hole centers differ")
    volume = _volume(doc, "part-mirror-calibration")
    require(near(volume, 18000 - len(centers) * 16 * math.pi), "solid volume differs")
    return dict(body_count=count, volume_mm3=volume, holes=holes)


def fixture(backend, record, evidence):
    app = backend.app
    receipt, backend.document = create_part_windows_with_handle(app=app)
    record["part"] = receipt
    require_native_ok(receipt, "part")
    args = dict(app=app, document=backend.document)
    for name, sketcher, profile, extruder, depth in (
        ("boss", create_rectangle_sketch_windows_with_handle, dict(width_mm=60, height_mm=30),
         extrude_sketch_windows_with_handle, 10),
        ("cut", create_circle_sketch_windows_with_handle, dict(radius_mm=2, center_x_mm=10),
         cut_extrude_sketch_windows_with_handle, 4),
    ):
        receipt, sketch = sketcher(**args, plane="front", **profile)
        record[name + "_sketch"] = receipt
        require_native_ok(receipt, name + " sketch")
        receipt, feature = extruder(**args, sketch_feature=sketch, depth_mm=depth)
        record[name] = receipt
        evidence.save(record)
        require_native_ok(receipt, name)
    require(_types(feature)[1] == "Cut", "seed did not return a native Cut")
    return feature


def identity(app, actual, expected):
    return actual is not None and _same(app, actual, expected) and _same(app, expected, actual)


def observe_definition(backend, feature, plane, seed, output):
    app, doc, get = backend.app, backend.document, backend.value
    data = get(feature, "GetDefinition")
    require(data is not None, "mirror lacks native feature definition")
    require(data.AccessSelections(doc, _null_dispatch()) is True, "mirror definition access failed")
    try:
        mirror_plane = get(data, "Plane")
        plane_matches = identity(app, mirror_plane, plane)
        if not plane_matches:
            from pywintypes import IID
            from win32com.client.dynamic import DumbDispatch
            from swcli.hosts.windows_revolves import _REF_PLANE_IID

            def as_ref_plane(entity):
                return DumbDispatch(DumbDispatch(entity)._oleobj_.QueryInterface(
                    IID(_REF_PLANE_IID), backend.pythoncom.IID_IDispatch))

            plane_matches = identity(app, as_ref_plane(mirror_plane),
                                     as_ref_plane(get(plane, "GetSpecificFeature2")))
        output["plane_matches"] = plane_matches
        seeds = tuple(get(data, "PatternFeatureArray") or ())
        output["seed_count"] = len(seeds)
        output["seed_matches"] = len(seeds) == 1 and identity(app, seeds[0], seed)
        output["geometry_pattern"] = get(data, "GeometryPattern")
        output["mirror_plane_type"] = get(data, "GetMirrorPlaneType")
        require(output["plane_matches"] and output["seed_matches"]
                and output["geometry_pattern"] is False and output["mirror_plane_type"] == 1,
                "native mirror definition differs")
    finally:
        get(data, "ReleaseSelectionAccess")
        doc.ClearSelection2(True)


def check_saved(saved, stage):
    receipt = saved["save"]
    require_native_ok(receipt, stage)
    require(receipt["api_saved"] is True and all(type(receipt[key]) is int and receipt[key] == 0
                for key in ("save_errors", "save_warnings")), stage + " native status differs")
    path = Path(saved["path"])
    require(path.is_file() and path.stat().st_size == saved["file_size_bytes"] >= 512
            and digest(path) == saved["file_sha256"], stage + " file identity differs")


def write(backend, record, evidence):
    seed = fixture(backend, record, evidence)
    doc, app, get = backend.document, backend.app, backend.value
    record["before"] = geometry(backend, (10,))
    record["original"] = backend.save("original.SLDPRT")
    evidence.save(record)
    check_saved(record["original"], "save original")
    plane = _standard_plane(doc, "right", primary_only=True)
    require(plane is not None, "standard right datum plane required")
    # Installed SOLIDWORKS 2025 API Help assigns 1 to features and 2 to mirror planes.
    feature_mark, plane_mark = 1, 2
    selection = get(doc, "SelectionManager")
    manager = get(doc, "FeatureManager")
    require(selection.GetSelectedObjectCount2(-1) == 0, "initial selection is occupied")
    try:
        require(seed.Select2(False, feature_mark) is True and plane.Select2(True, plane_mark) is True,
                "plane or feature selection failed")
        counts = {mark: selection.GetSelectedObjectCount2(mark) for mark in (-1, plane_mark, feature_mark)}
        record["selection_counts"] = counts
        require(counts == {-1: 2, plane_mark: 1, feature_mark: 1}
                and identity(app, selection.GetSelectedObject6(1, plane_mark), plane)
                and identity(app, selection.GetSelectedObject6(1, feature_mark), seed),
                "plane or seed selection identity differs")
        # Scope 0 (all bodies) is the invocation option. It has no definition
        # readback contract when the full feature is solved.
        record["native_options"] = dict(mirror_body=False, geometry_pattern=False,
                                        merge=False, knit=False, scope_options=0)
        record["mutation_attempted"] = True
        evidence.save(record)
        feature = evidence.call("IFeatureManager.InsertMirrorFeature2",
                                lambda: manager.InsertMirrorFeature2(False, False, False, False, 0))
        require(feature is not None, "InsertMirrorFeature2 returned null")
        record["creation_returned"] = True
        record["feature"] = dict(name=get(feature, "Name"), types=_types(feature))
        record["seed"] = get(seed, "Name")
        record["plane"] = get(plane, "Name")
        evidence.save(record)
        require(record["feature"]["types"][1] == "MirrorPattern", "creation did not return MirrorPattern")
    finally:
        doc.ClearSelection2(True)
    require(get(doc, "EditRebuild3") is True, "mirror rebuild failed")
    record["definition"] = {}
    observe_definition(backend, feature, plane, seed, record["definition"])
    record["after"] = geometry(backend, (-10, 10))
    record["diagnostics"] = _diagnose_features(doc, 200)
    require(record["diagnostics"]["healthy"] is True and record["diagnostics"]["truncated"] is False,
            "feature diagnostics incomplete or unhealthy")
    require(digest(Path(record["original"]["path"])) == record["original"]["file_sha256"],
            "original saved part changed")
    record["mirrored"] = backend.save("mirror.SLDPRT")
    evidence.save(record)
    check_saved(record["mirrored"], "save mirror")
    check_saved(record["original"], "preserved original")


def reopen(backend, writer, record, evidence):
    app, get = backend.app, backend.value
    for key, centers in (("original", (10,)), ("mirrored", (-10, 10))):
        saved = writer[key]
        path = Path(saved["path"])
        expected_hash = saved["file_sha256"]
        require(digest(path) == expected_hash, key + " changed before reopening")
        receipt, backend.document = open_windows_document_with_handle(
            str(path), app=app, read_only=True, mode="resolved")
        doc = backend.document
        result = record[key] = dict(open=receipt, file_sha256=expected_hash)
        evidence.save(record)
        require_clean_reopen(receipt)
        require(doc is not None and get(doc, "IsOpenedReadOnly") is True
                and get(doc, "IsOpenedViewOnly") is False and get(doc, "GetSaveFlag") is False,
                "open did not establish a clean resolved read-only document")
        result["geometry"] = geometry(backend, centers)
        features = tuple(_features(doc))
        seed = [f for f in features if get(f, "Name") == writer["seed"] and _types(f)[1] == "Cut"]
        mirror = [f for f in features if get(f, "Name") == writer["feature"]["name"]
                  and list(_types(f)) == writer["feature"]["types"]]
        require(len(seed) == 1 and len(mirror) == (key == "mirrored"), "native feature tree differs")
        if key == "mirrored":
            plane = _standard_plane(doc, "right", primary_only=True)
            require(plane is not None and get(plane, "Name") == writer["plane"], "saved right plane differs")
            result["definition"] = {}
            observe_definition(backend, mirror[0], plane, seed[0], result["definition"])
            result["after_definition"] = geometry(backend, centers)
        require(get(doc, "GetSaveFlag") is False, "read-only inspection marked document as modified")
        backend.close()
        require(digest(path) == expected_hash, key + " changed during read-only reopen")


def read_mirror_members(pythoncom, path):
    members = {}
    library = pythoncom.LoadTypeLib(str(path))
    for index in range(library.GetTypeInfoCount()):
        info = library.GetTypeInfo(index)
        name = info.GetDocumentation(-1)[0]
        if name == "IFeatureManager" or "Mirror" in name and "FeatureData" in name:
            methods = {}
            for offset in range(info.GetTypeAttr().cFuncs):
                desc = info.GetFuncDesc(offset)
                names = info.GetNames(desc[0])
                if names:
                    methods[names[0]] = names[1:]
            members[name] = ({key: value for key, value in methods.items() if "Mirror" in key}
                             if name == "IFeatureManager" else methods)
    return members


class MirrorSession:
    value = staticmethod(_com_value)

    def __init__(self, root):
        self.root = root
        self.app = self.document = self.pythoncom = None

    def attach(self, pid):
        import pythoncom
        import win32com.client as client
        from swcli.host_processes import solidworks_process_ids

        pythoncom.CoInitialize()
        self.pythoncom = pythoncom
        deadline = time.monotonic() + 100
        while True:
            try:
                app = client.GetActiveObject("SldWorks.Application")
                break
            except pythoncom.com_error as error:
                if (error.hresult & 0xFFFFFFFF) != 0x800401E3 or time.monotonic() >= deadline:
                    raise
                time.sleep(.25)
        require(self.value(app, "GetProcessID") == pid and solidworks_process_ids() == [pid],
                "ROT and process inventory must identify the supervisor-owned CAD")
        self.app = app
        wait_windows_host_ready(app, timeout_seconds=120)
        revision = self.value(app, "RevisionNumber")
        require(revision == "33.5.0" and not self.value(app, "GetDocuments"),
                "empty SOLIDWORKS 33.5.0 host required")
        return dict(process_id=pid, revision=revision)

    def save(self, filename):
        path = self.root / filename
        require(not path.exists(), "fresh output file required")
        result = save_as_native_windows(str(path), document=self.document)
        present = path.is_file()
        return dict(path=str(path), save=result,
                    file_size_bytes=path.stat().st_size if present else 0,
                    file_sha256=digest(path) if present else None)

    def close(self):
        document, self.document = self.document, None
        self.app.CloseDoc(self.value(document, "GetTitle"))
        require(not self.value(self.app, "GetDocuments"), "owned part did not close")

    def cleanup(self, evidence):
        errors = []

        def clean(name, function):
            try:
                evidence.call(name, function, required=False)
            except Exception as error:
                errors.append(dict(stage=name, error=str(error)))

        if self.document is not None:
            clean("close-owned-part", self.close)
        if self.app is not None:
            clean("exit-owned-cad", lambda: self.value(self.app, "ExitApp"))
        if self.pythoncom is not None:
            clean("CoUninitialize", self.pythoncom.CoUninitialize)
        return errors


def main(argv=None):
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--host-pid", type=int, required=True)
    parser.add_argument("--sldworks", type=Path, required=True)
    parser.add_argument("--source-commit", required=True)
    parser.add_argument("--writer-receipt", type=Path)
    args = parser.parse_args(argv)
    root = args.output_dir.resolve()
    root.mkdir(parents=True, exist_ok=False)
    evidence = Evidence(root)
    backend = MirrorSession(root)
    record = dict(source_commit=args.source_commit, success=False)
    try:
        record["host"] = evidence.call("attach-owned-host", lambda: backend.attach(args.host_pid))
        record["mirror_typelib"] = evidence.call("inspect-mirror-typelib",
            lambda: read_mirror_members(backend.pythoncom, args.sldworks))
        evidence.save(record)
        if args.writer_receipt is None:
            signature = record["mirror_typelib"].get("IFeatureManager", {}).get("InsertMirrorFeature2")
            require(signature is not None and len(signature) == 5,
                    "installed InsertMirrorFeature2 must expose five parameters")
            evidence.call("write-mirror-fixture", lambda: write(backend, record, evidence))
        else:
            writer = json.loads(args.writer_receipt.read_text(encoding="utf-8"))
            require(writer["success"] is True and writer["source_commit"] == args.source_commit,
                    "writer evidence did not pass at this source commit")
            require(writer["host"]["process_id"] != record["host"]["process_id"],
                    "read-only reopen requires an independent CAD process")
            evidence.call("reopen-mirror-fixtures", lambda: reopen(backend, writer, record, evidence))
        record["success"] = True
    except BaseException:
        record["first_error"] = traceback.format_exc()
        raise
    finally:
        evidence.save(record)
        record["cleanup_errors"] = backend.cleanup(evidence)
        record["success"] = record["success"] and not record["cleanup_errors"]
        evidence.save(record)
    return 0 if record["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
