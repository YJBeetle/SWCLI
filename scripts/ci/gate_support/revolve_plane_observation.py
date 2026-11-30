"""Observe the two distinct native sketch-plane bindings in an owned scratch part."""

import json
from unittest import mock

from swcli.revolve_geometry import calibrated_revolve_plane

from .revolve_direction import CASE, finish_run, require, require_native_ok
from .revolve_direction_native import NativeBackend

PRECHECK_OPERATION = "revolve.120-plane-production-preflight"


def profile(plane):
    return f"internal-revolve-{plane}-plane-reference-observation"


def case_names(plane):
    return (f"built-in-{plane}", "coincident-user-plane")


def describe_error(exc):
    return dict(type=type(exc).__name__, message=str(exc), hresult=getattr(exc, "hresult", None))


def probe(function):
    try:
        return dict(ok=True, value=function())
    except Exception as exc:
        return dict(ok=False, error=describe_error(exc))


def same_both(app, left, right):
    if left is None or right is None:
        return None
    return dict(forward=probe(lambda: app.IsSame(left, right)),
                reverse=probe(lambda: app.IsSame(right, left)))


def verify_observation_artifacts(output, report, plane):
    names = case_names(plane)
    require(report.get("profile")==profile(plane) and report.get("plane")==plane
            and report.get("planned_cases")==list(names)
            and [row.get("name") for row in report.get("cases",())]==list(names),
            "worker did not report the planned plane-reference pair")
    for index,row in enumerate(report["cases"]):
        expected_same = int(index==0)
        require(calibrated_revolve_plane(row["sketch_frame"])==plane and row["scratch"]==dict(path="",bodies=0)
                and row["selected_vs_standard"]==dict(forward=dict(ok=True,value=expected_same),
                                                       reverse=dict(ok=True,value=expected_same)),
                "plane fixture did not distinguish exact identity within the same frame")
        for observation in ("dynamic_return","typed_return","parent"):
            success_key = "parents" if observation=="parent" else observation
            require(success_key in row or observation+"_error" in row,
                    "missing reference observation: "+observation)
        require("explicit_byref" in row, "missing original BYREF receipt")
        preflight = row["production_preflight"]
        require(preflight["before"]==preflight["after"]
                and preflight["before"]["background"] is True and preflight["before"]["foreground_same"] is True,
                "production preflight changed the target or separate foreground")
        receipt = preflight["receipt"]
        if expected_same:
            require(receipt is None and preflight["plane"]==plane, "production preflight refused the built-in reference")
        else:
            require(preflight["plane"] is None and receipt["error"]["type"]=="UnsupportedRevolvePlane"
                    and not any(receipt["mutation"].values()),
                    "production preflight did not refuse the coincident reference before write")
    require(not list(output.glob("*.SLDPRT")), "plane observation produced an unexpected model file")
    require_clean_trace(output/"stderr.log",names)


def require_clean_trace(path,names):
    forbidden = {"FeatureRevolve2", "SaveAs", "SaveAs2", "SaveAs3", "Save3", "OpenDoc6", "OpenDoc7"}
    preflight = {}
    methods = (PRECHECK_OPERATION,"ISketch.GetReferenceEntity","IRefPlane.IsSame.forward","IRefPlane.IsSame.reverse")
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if '"event": "swcli.native-call"' in line:
            event = json.loads(line)
            call = event["call"]
            require(call.split(".")[-1] not in forbidden, "observation reached a model write or open")
            if event["operation"] == PRECHECK_OPERATION:
                require(call.split(".")[-1] not in {"ActivateDoc","ActivateDoc2","ActivateDoc3","Select2","Select4"},
                        "production plane preflight activated or selected a document")
                if call in methods:
                    preflight.setdefault(event["request_id"],[]).append((call,event["phase"]))
    expected = [(methods[0],"begin")]
    expected.extend((call,phase) for call in methods[1:] for phase in ("begin","end"))
    expected.append((methods[0],"end"))
    require(preflight.keys()=={f"{name}-preflight" for name in names}
            and all(events==expected for events in preflight.values()),
            "production preflight lacks both unactivated IRefPlane traces")


def run_observation(backend, evidence, source_commit, plane):
    names = case_names(plane)
    report = dict(profile=profile(plane), plane=plane, source_commit=source_commit, planned_cases=list(names), cases=[],
                  scratch_fixture=True, public_acceptance=False, full_acceptance_eligible=False,
                  matrix_enabled=False, success=False, cleanup_errors=[], evidence_errors=[])
    backend.call = evidence.call
    try:
        evidence.save(report)
        report["host"] = evidence.call("owned-host", backend.start)
        report["installed_plane_contract"] = evidence.call("installed-plane-contract", backend.read_contract)
        evidence.save(report)

        standard = evidence.call("built-in-fixture", lambda: backend.prepare_standard(plane))
        row = dict(name=names[0], fixture=standard)
        report["cases"].append(row)
        evidence.save(report)
        evidence.call(names[0], lambda: backend.observe(row))
        evidence.save(report)
        evidence.call(names[0]+"-production-preflight", lambda: backend.check_production(row))
        evidence.save(report)

        row = dict(name=names[1], fixture={})
        report["cases"].append(row)
        evidence.save(report)
        evidence.call("coincident-fixture", lambda: backend.prepare_coincident(row["fixture"]))
        evidence.save(report)
        evidence.call(names[1], lambda: backend.observe(row))
        evidence.save(report)
        evidence.call(names[1]+"-production-preflight", lambda: backend.check_production(row))
        evidence.save(report)
        evidence.call("close-unsaved", backend.close)
        report["success"] = True
    except BaseException as exc:
        report["failure"] = describe_error(exc)
    finally:
        finish_run(backend, evidence, report)
    return report


class PlaneObservationBackend(NativeBackend):
    def read_contract(self):
        from win32com.client import build
        self.library = self.pythoncom.LoadTypeLib(str(self.sldworks))
        self.interfaces = {}
        for index in range(self.library.GetTypeInfoCount()):
            item = self.library.GetTypeInfo(index)
            name = item.GetDocumentation(-1)[0]
            if name in ("ISketch", "IFeature", "IRefPlane") and item.GetTypeAttr().typekind == self.pythoncom.TKIND_DISPATCH:
                require(name not in self.interfaces, "duplicate installed dual dispatch: " + name)
                self.interfaces[name] = item
        require(set(self.interfaces) == {"ISketch","IFeature","IRefPlane"}, "installed plane interfaces incomplete")
        info = self.interfaces["ISketch"]
        dispatch = build.DispatchItem(info, info.GetTypeAttr())
        member = dispatch.mapFuncs["GetReferenceEntity"]
        fdesc = member.desc
        self.invocation = (member.dispid, 0, fdesc[4], tuple(fdesc[8][:2]),
                           tuple(tuple(parameter[:2]) for parameter in fdesc[2]))
        args = self.invocation[-1]
        self.can_invoke = bool(len(args) == 1 and args[0][0] == (self.pythoncom.VT_BYREF | self.pythoncom.VT_I4)
                               and args[0][1] & self.pythoncom.PARAMFLAG_FOUT)
        raw_desc = next(info.GetFuncDesc(index) for index in range(info.GetTypeAttr().cFuncs)
                        if info.GetFuncDesc(index)[0] == member.dispid)
        self.enums = {}
        library = self.pythoncom.LoadTypeLib(str(self.swconst))
        wanted = {"swSelDATUMPLANES", "swRefPlaneReferenceConstraint_Parallel", "swRefPlaneReferenceConstraint_Coincident"}
        for index in range(library.GetTypeInfoCount()):
            item = library.GetTypeInfo(index)
            attr = item.GetTypeAttr()
            if attr.typekind != self.pythoncom.TKIND_ENUM:
                continue
            for offset in range(attr.cVars):
                desc = item.GetVarDesc(offset)
                name = item.GetDocumentation(desc[0])[0]
                if name in wanted:
                    require(name not in self.enums, "duplicate installed enum: " + name)
                    self.enums[name] = desc.value
        require(set(self.enums)==wanted, "installed sketch plane enum evidence is incomplete")
        return dict(prototype=dict(names=list(member.names), raw_descriptor=repr(tuple(raw_desc)),
                                   projected_descriptor=repr(tuple(fdesc)), invoke_types=self.invocation,
                                   invoke_supported=self.can_invoke),
                    interfaces={key:str(info.GetTypeAttr().iid) for key,info in self.interfaces.items()},
                    installed_enums=self.enums)

    def prepare_standard(self, plane):
        from swcli.hosts.windows_sketches import _standard_plane
        self.plane = plane
        result = self.fixture(dict(CASE, plane=plane))
        self.standard = _standard_plane(self.document, plane, primary_only=True)
        require(self.standard is not None, f"owned scratch part lacks the built-in {plane} plane")
        self.selected_plane = self.standard
        self.coincident = None
        return result

    def create_coincident_datum(self, fixture):
        from swcli.hosts.windows_sketches import _create_profile_sketch_windows_with_handle, _features
        from swcli.hosts.windows_feature_inspection import _same
        from swcli.hosts.native_trace import native_call

        # A datum parallel to the selected standard plane and coincident with a point
        # at model origin. A different candidate/frame stops the single run.
        points = []

        def add_origin(manager):
            point = manager.CreatePoint(0.0, 0.0, 0.0)
            points.append(point)
            return (point,) if point is not None else ()

        origin, handle = _create_profile_sketch_windows_with_handle(
            app=self.app, document=self.document, plane=self.plane, action="internal-origin-point",
            dimensions={}, create_segments=add_origin, verify_sketch=lambda _: {"passed": True})
        fixture["point_sketch"] = origin
        require_native_ok(origin, "origin point fixture")
        require(handle is not None and len(points) == 1 and points[0] is not None, "owned origin point unavailable")
        # Select4 uses a handle acquired while the owning sketch is in the
        # same edit state. Reobserve the retained profile after its edit closes.
        closed_sketch = self.value(handle,"GetSpecificFeature2")
        inactive_points = self.value(closed_sketch,"GetSketchPoints2")
        require(isinstance(inactive_points,(list,tuple)) and len(inactive_points)==1,
                "closed witness sketch lacks exactly one user point")
        point = inactive_points[0]
        coordinates = [self.value(point, word) for word in ("X", "Y", "Z")]
        fixture["origin_point_m"] = coordinates
        require(coordinates == [0.0,0.0,0.0], "point fixture is outside the origin")
        old = [feature for feature in _features(self.document) if self.value(feature,"GetTypeName2")=="RefPlane"]
        self.document.ClearSelection2(True)
        require(self.standard.Select2(False,0) is True, "primary standard plane selection failed")
        selection = self.value(self.document,"SelectionManager")
        data = self.value(selection,"CreateSelectData")
        data.Mark = 1
        require(point.Select4(True,data) is True and selection.GetSelectedObjectCount2(-1)==2,
                "origin point selection failed")
        parallel = self.enums["swRefPlaneReferenceConstraint_Parallel"]
        coincident = self.enums["swRefPlaneReferenceConstraint_Coincident"]
        fixture["constraints"] = [parallel,coincident]
        manager = self.value(self.document,"FeatureManager")
        native = native_call("plane-observation","IFeatureManager.InsertRefPlane",
                             lambda: manager.InsertRefPlane(parallel,0.0,coincident,0.0,0,0.0))
        self.document.ClearSelection2(True)
        require(native is not None, "coincident fixture plane creation failed")
        added = [feature for feature in _features(self.document)
                 if self.value(feature,"GetTypeName2")=="RefPlane" and
                 not any(_same(self.app,feature,previous) for previous in old)]
        require(len(added)==1, "fixture did not create exactly one distinct datum")
        return added[0]

    def prepare_coincident(self, fixture):
        from swcli.hosts import windows_sketches

        self.selected_plane = self.coincident = self.create_coincident_datum(fixture)
        from swcli.hosts.windows_sketches import create_rectangle_sketch_windows_with_handle
        with mock.patch.object(windows_sketches,"_standard_plane",return_value=self.coincident):
            result,self.sketch = create_rectangle_sketch_windows_with_handle(
                app=self.app,document=self.document,plane=self.plane,width_mm=10,height_mm=20,center_x_mm=5,center_y_mm=5)
        fixture["rectangle"] = result
        require_native_ok(result,"rectangle on coincident datum")
        require(self.sketch is not None,"coincident rectangle did not retain its native sketch")

    def wrap(self, native):
        from win32com.client.dynamic import DumbDispatch
        ole = getattr(native,"_oleobj_",None)
        return DumbDispatch(ole if ole is not None else native)

    def bind(self, native, interface):
        info = self.interfaces[interface]
        ole = self.wrap(native)._oleobj_.QueryInterface(info.GetTypeAttr().iid,self.pythoncom.IID_IDispatch)
        return self.wrap(ole)

    def observe(self, row):
        from win32com.client import VARIANT
        from swcli.hosts.native_trace import trace_native_request, native_call

        sketch = self.value(self.sketch,"GetSpecificFeature2")
        row["sketch_frame"] = list(self.value(self.value(sketch,"ModelToSketchTransform"),"ArrayData"))
        row["scratch"] = dict(path=self.value(self.document,"GetPathName"),
                              bodies=len(tuple(self.document.GetBodies2(-1,False) or ())))
        row["standard_plane"] = self.describe_reference(self.standard)
        row["selected_plane"] = self.describe_reference(self.selected_plane)
        row["selected_vs_standard"] = same_both(self.app,self.selected_plane,self.standard)
        require(calibrated_revolve_plane(row["sketch_frame"])==self.plane,
                "fixture sketch model-to-sketch frame does not match the chosen standard plane")
        require(row["scratch"]==dict(path="",bodies=0),"scratch probe must have no saved path or bodies")

        with trace_native_request(row["name"],"revolve.120-plane-observation"):
            dynamic = self.wrap(sketch)
            dynamic._FlagAsMethod("GetReferenceEntity")
            entity_type = VARIANT(self.pythoncom.VT_BYREF | self.pythoncom.VT_I4,-1)
            raw = None
            try:
                raw = native_call("plane-observation","ISketch.GetReferenceEntity.explicit-byref",
                                  lambda: dynamic.GetReferenceEntity(entity_type))
                row["dynamic_return"] = self.describe_return(raw)
            except Exception as exc:
                row["dynamic_return_error"] = describe_error(exc)
            row["explicit_byref"] = dict(initial=-1, observed=entity_type.value, type=type(entity_type.value).__name__)
            if raw is not None:
                raw_ref = raw[0] if isinstance(raw,tuple) and raw else raw
                row["dynamic_comparisons"] = probe(lambda:self.compare_reference(raw_ref))

            try:
                require(self.can_invoke,"installed reference getter does not expose one BYREF int output")
                typed = self.bind(sketch,"ISketch")
                raw = native_call("plane-observation","ISketch.GetReferenceEntity.InvokeTypes",
                                  lambda: typed._oleobj_.InvokeTypes(*self.invocation,-1))
                row["typed_return"] = self.describe_return(raw)
                if raw is not None:
                    reference = raw[0] if isinstance(raw,tuple) and raw else raw
                    row["typed_comparisons"] = probe(lambda:self.compare_reference(reference))
            except Exception as exc:
                row["typed_return_error"] = describe_error(exc)

            try:
                parents = native_call("plane-observation","IFeature.GetParents",
                                      lambda:self.value(self.sketch,"GetParents"))
                row["parent_return_type"] = type(parents).__name__
                row["parents"] = [
                    dict(description=probe(lambda:self.describe_reference(parent)),
                         standard=same_both(self.app,parent,self.standard),
                         selected=same_both(self.app,parent,self.selected_plane))
                    for parent in parents or ()
                ]
            except Exception as exc:
                row["parent_error"] = describe_error(exc)

    def check_production(self, row):
        import sys
        from swcli.daemon.documents import DocumentRegistry
        from swcli.hosts.native_trace import trace_native_request
        from swcli.hosts.windows_feature_inspection import _same
        from swcli.hosts.windows_parts import create_part_windows_with_handle
        from swcli.hosts.windows_revolves import preflight_120_revolve_windows

        result, foreground = create_part_windows_with_handle(app=self.app)
        require_native_ok(result,"separate scratch foreground")
        require(foreground is not None and not _same(self.app,foreground,self.document),
                "preflight needs an independent foreground part")
        data = row["production_preflight"] = {}

        def snapshot():
            active = self.value(self.app,"ActiveDoc")
            return dict(background=not _same(self.app,active,self.document),foreground_same=_same(self.app,active,foreground),
                        update_stamp=self.value(self.document,"GetUpdateStamp"),dirty=self.value(self.document,"GetSaveFlag"),
                        selections=self.value(self.document,"SelectionManager").GetSelectedObjectCount2(-1),
                        bodies=len(tuple(self.document.GetBodies2(-1,False) or ())))

        try:
            registry = DocumentRegistry(self.app)
            entry = registry.register(self.document)
            token = registry.register_sketch(entry,self.sketch)
            exact_sketch = registry.resolve_sketch(entry,token)
            data["before"] = snapshot()
            with trace_native_request(row["name"]+"-preflight",PRECHECK_OPERATION):
                data["plane"], data["receipt"] = preflight_120_revolve_windows(app=self.app,document=self.document,
                    sketch_feature=exact_sketch,expected_profile_mm=CASE["bounds_mm"],axis_mm=CASE["axis_mm"])
            data["after"] = snapshot()
            if row["name"]==case_names(self.plane)[0]:
                require(data["receipt"] is None and data["plane"]==self.plane,"built-in production preflight did not admit the known reference")
            else:
                receipt = data["receipt"]
                require(data["plane"] is None and receipt is not None and receipt["error"]["type"]=="UnsupportedRevolvePlane"
                        and not any(receipt["mutation"].values()),
                        "coincident reference was not refused by production preflight")
        finally:
            first = sys.exc_info()[1]
            try:
                self.app.CloseDoc(self.value(foreground,"GetTitle"))
            except Exception as error:
                data["foreground_cleanup_error"] = describe_error(error)
                if first is None:
                    raise

    def describe_return(self, native):
        values = native if isinstance(native,tuple) else (native,)
        return dict(python_type=type(native).__name__,
                    values=[value if isinstance(value,(bool,int,float,str,type(None))) else probe(
                        lambda:self.describe_reference(value)) for value in values])

    def describe_reference(self, reference):
        item = self.wrap(reference)

        def typelib():
            info = item._oleobj_.GetTypeInfo()
            return dict(name=info.GetDocumentation(-1)[0],iid=str(info.GetTypeAttr().iid))

        return dict(python_type=type(reference).__name__,
                    typeinfo=probe(typelib),name=probe(lambda:self.value(item,"Name")),
                    feature_type=probe(lambda:self.value(item,"GetTypeName2")),
                    has_plane_transform=probe(lambda:len(self.value(self.value(item,"Transform"),"ArrayData"))==16))

    def compare_reference(self, reference):
        candidates = {"standard":self.standard,"selected":self.selected_plane}
        return {role:dict(raw=same_both(self.app,self.wrap(reference),plane),
            as_feature=probe(lambda:same_both(self.app,self.bind(reference,"IFeature"),self.bind(plane,"IFeature"))),
            as_ref_plane=probe(lambda:same_both(self.app,self.bind(reference,"IRefPlane"),
                self.bind(self.value(plane,"GetSpecificFeature2"),"IRefPlane"))))
            for role,plane in candidates.items()}
