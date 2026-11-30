"""Fixed private front annular-sector calibration on an owned Windows host."""

import hashlib
import json
import math

from swcli.hosts.native_trace import native_call, trace_native_request
from swcli.revolve_geometry import (
    OFFSET_RECTANGLE_AXIS_MM, OFFSET_RECTANGLE_BOUNDS_MM, OFFSET_RECTANGLE_POINTS_MM,
    PARTIAL_REVOLVE_AXIS_DIRECTION, PARTIAL_REVOLVE_ROTATION_SIGN, STANDARD_PLANE_REVOLVE_ANGLE,
    verify_sector_metrics,
)

from .revolve_direction import (
    finish_run, require, require_clean_reopen, require_native_ok, matches_plane_frame,
    points_match, validate_definition, validate_reopened,
)
from .revolve_plane_observation import PlaneObservationBackend, describe_error, same_both

PROFILE = "internal-revolve-front-offset-rectangle-120"
CASE = dict(plane="front", bounds_mm=list(OFFSET_RECTANGLE_BOUNDS_MM), axis_mm=list(OFFSET_RECTANGLE_AXIS_MM),
            angle_deg=STANDARD_PLANE_REVOLVE_ANGLE, rotation_sign=PARTIAL_REVOLVE_ROTATION_SIGN,
            axis_direction=PARTIAL_REVOLVE_AXIS_DIRECTION)
CONTROLS = {
    "missing-axis": "RevolveAxisMismatch",
    "misplaced-axis": "RevolveAxisMismatch",
    "coincident-plane": "UnsupportedRevolvePlane",
}
OPERATION = "feature.revolve.internal-offset-rectangle"


def reference_metrics():
    # Closed-form first moments for this fixture, evaluated independently
    # of the worker's general area/radial-mean calculation.
    return dict(solid_body_count=1, volume_mm3=2800*math.pi/3, surface_area_mm2=280*math.pi+400,
                centroid_mm=dict(x=43*math.sqrt(3)/(7*math.pi), y=5, z=-129/(7*math.pi)))


def require_control(row, name):
    result = row["receipt"]
    require(row["before"] == row["after"] and row["before"]["separate_foreground"] is True
            and row["before"]["bodies"] == row["before"]["selections"] == 0,
            "offset control changed the native target or foreground")
    require(result["ok"] is False and result["error"]["type"] == CONTROLS[name]
            and result["mutation"] == dict(attempted=False, creation_returned=False, may_have_changed=False)
            and result["cleanup_errors"] == [], "offset control lacks a matching zero-write refusal")


def validate_creation(result, retained):
    require_native_ok(result, "offset revolve creation")
    require(retained is True and result["verified"] is True and result["cleanup_errors"] == []
            and result["feature"]["type"] == "Revolution"
            and result["standard_front_plane_verified"] is True
            and result["mutation"] == dict(attempted=True, creation_returned=True, may_have_changed=True),
            "offset creation failed to retain the exact verified feature")
    require(result["expected_profile_mm"] == CASE["bounds_mm"] and result["axis_mm"] == CASE["axis_mm"]
            and result["angle_deg"] == CASE["angle_deg"]
            and result["candidate"]["rotation_sign"] == CASE["rotation_sign"]
            and result["candidate"]["axis_direction"] == CASE["axis_direction"]
            and points_match(result["candidate"]["axis_points_mm"], OFFSET_RECTANGLE_POINTS_MM)
            and matches_plane_frame(result["model_to_sketch_transform"], "front"),
            "offset creation differs from the fixed geometry and direction")
    validate_definition(result["definition"], CASE, OFFSET_RECTANGLE_POINTS_MM)
    expected = reference_metrics()
    verify_sector_metrics(result["expected_metrics"], expected)
    verify_sector_metrics(result["metrics"], expected)
    return expected


def require_resolved_read_only(receipt):
    require_clean_reopen(receipt)
    mode = receipt.get("open_mode") or {}
    require(receipt.get("read_only") is True and mode.get("actual") == "resolved"
            and mode.get("actual_read_only") is True
            and mode.get("view_only") is False and "observation_error" not in mode,
            "offset reopen lacks the actual resolved read-only native mode")


def require_save(saved):
    receipt = saved["save"]
    require_native_ok(receipt, "offset revolve SaveAs3")
    require(receipt.get("save_attempted") is True and receipt.get("api_saved") is True
            and all(type(receipt.get(key)) is int and receipt[key] == 0
                    for key in ("save_errors", "save_warnings"))
            and receipt["document"]["modified"] is False and saved["file_size_bytes"] >= 512,
            "offset SaveAs3 lacks a clean saved model and integer zero errors and warnings")


def run_offset(backend, evidence, source_commit):
    report = dict(profile=PROFILE, source_commit=source_commit, case=CASE, planned_controls=list(CONTROLS),
                  controls=[], public_acceptance=False, public_write_gate="closed", matrix_enabled=False,
                  full_acceptance_eligible=False, success=False, cleanup_errors=[], evidence_errors=[])
    backend.call = evidence.call
    primary_receipt = None
    try:
        evidence.save(report)
        report["host"] = evidence.call("owned-host", backend.start)
        report["installed_plane_contract"] = evidence.call("installed-plane-contract", backend.read_contract)
        evidence.save(report)
        for name in CONTROLS:
            row = dict(name=name, fixture={})
            report["controls"].append(row)
            evidence.save(report)
            evidence.call(name+"-fixture", lambda: backend.fixture_offset(name, row["fixture"]))
            evidence.save(report)
            evidence.call(name+"-preflight", lambda: backend.refusal(name, row))
            evidence.save(report)
            primary_receipt = row.get("receipt")
            require_control(row, name)
            primary_receipt = None
            evidence.call(name+"-close-unsaved", backend.close)
        report["fixture"] = {}
        evidence.call("offset-fixture", lambda: backend.fixture_offset("offset", report["fixture"]))
        evidence.save(report)
        def create():
            report["creation"], report["feature_handle_retained"] = backend.create_offset()
        evidence.call("create-once", create)
        evidence.save(report)
        expected = validate_creation(report["creation"], report["feature_handle_retained"])
        report["saved"] = evidence.call("save-once", backend.save_offset)
        evidence.save(report)
        require_save(report["saved"])
        evidence.call("close-before-reopen", backend.close)
        reopened = report["reopened"] = {}
        evidence.call("reopen-read-only", lambda: backend.reopen_offset(report["saved"], report["creation"], reopened))
        evidence.save(report)
        require_resolved_read_only(reopened["reopen"])
        validate_reopened(reopened, report["saved"], report["creation"], CASE, expected, report["fixture"]["configuration"])
        require(reopened["construction_segment_count"] == 3 and reopened["native_segment_count"] == 7,
                "reopened offset model lost the separate construction centerline")
        evidence.call("close-read-only", backend.close)
        report["success"] = True
    except BaseException as error:
        observed = primary_receipt or report.get("creation", {})
        failure = observed.get("error") or describe_error(error)
        if hasattr(error,"code") and not observed.get("error"):
            failure["type"] = error.code
        report["failure"] = failure
    finally:
        finish_run(backend, evidence, report)
    return report


def verify_offset_artifacts(output, report):
    require(report["profile"] == PROFILE and report["case"] == CASE
            and report["planned_controls"] == list(CONTROLS)
            and [row["name"] for row in report["controls"]] == list(CONTROLS)
            and report["public_write_gate"] == "closed",
            "offset report differs from the frozen single-case plan")
    for row in report["controls"]:
        require_control(row, row["name"])
    expected = validate_creation(report["creation"], report["feature_handle_retained"])
    saved, reopened = report["saved"], report["reopened"]
    require_save(saved)
    require_resolved_read_only(reopened["reopen"])
    validate_reopened(reopened, saved, report["creation"], CASE, expected, report["fixture"]["configuration"])
    require(reopened["construction_segment_count"] == 3 and reopened["native_segment_count"] == 7,
            "reopened offset model lost the separate construction centerline")
    parts = tuple(output.glob("*.SLDPRT"))
    require(len(parts) == 1 and parts[0].name == "front-120-offset.SLDPRT"
            and parts[0].stat().st_size == saved["file_size_bytes"]
            and hashlib.sha256(parts[0].read_bytes()).hexdigest() == saved["file_sha256"],
            "offset output does not match the saved and reopened native bytes")
    verify_offset_trace(output/"stderr.log")


def verify_offset_trace(path):
    events = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if '"event": "swcli.native-call"' in line:
            row = json.loads(line)
            events.setdefault(row["request_id"], []).append((row["call"], row["phase"]))
    writes = ("Sketch.Select2", "Axis.Select4", "FeatureRevolve2", "IModelDocExtension.SaveAs3", "SldWorks.OpenDoc7")
    binding = ("ISketch.GetReferenceEntity", "IRefPlane.IsSame.forward", "IRefPlane.IsSame.reverse")
    expected_requests = {
        **{f"{name}-preflight": binding for name in CONTROLS},
        "offset-create": (*binding, *binding, "Axis.IsSame.forward", "Axis.IsSame.reverse",
                          *writes[:3], "read-definition"),
        "offset-save": (writes[3],),
        "offset-reopen": (writes[4],),
    }
    restricted = set((*writes, *binding, "Axis.IsSame.forward", "Axis.IsSame.reverse", "read-definition"))
    unexpected_io = {"SaveAs", "SaveAs2", "Save3", "OpenDoc6"}
    require(not any(call.split(".")[-1] in unexpected_io for sequence in events.values() for call, _ in sequence),
            "offset group reached an alternate native save or open API")
    for request, calls in expected_requests.items():
        require([(call, phase) for call, phase in events.get(request, []) if call in restricted] ==
                [(call, phase) for call in calls for phase in ("begin", "end")],
                "offset request lacks the expected native call sequence: "+request)
        if request.endswith("-preflight"):
            require(not any(call.split(".")[-1] in ("ActivateDoc", "ActivateDoc2", "ActivateDoc3", "Select2", "Select4")
                            for call, _ in events[request]), "offset refusal reached activation or selection")
    require(not any(call in writes for request, sequence in events.items() if request not in expected_requests
                    for call, _ in sequence), "unexpected offset write, save or open request")


class OffsetBackend(PlaneObservationBackend):
    def fixture_offset(self, name, fixture):
        from unittest import mock
        from swcli.hosts import windows_sketches
        from swcli.hosts.windows_parts import create_part_windows_with_handle
        from swcli.hosts.windows_rectangle_profiles import observe_rectangle_profile
        from swcli.hosts.windows_revolves import _axis_points, observe_offset_rectangle_axis

        fixture["part"], self.document = create_part_windows_with_handle(app=self.app)
        self.close_attempted = False
        require_native_ok(fixture["part"], "offset fixture part")
        require(self.document is not None, "offset fixture part has no exact handle")
        self.plane = "front"
        self.standard = windows_sketches._standard_plane(self.document, "front", primary_only=True)
        require(self.standard is not None, "offset fixture lacks the primary front plane")
        datum = self.create_coincident_datum(fixture) if name == "coincident-plane" else self.standard
        same = same_both(self.app, datum, self.standard)
        fixture["fixture_plane_identity"] = same
        expected = int(name != "coincident-plane")
        require(same == dict(forward=dict(ok=True,value=expected), reverse=dict(ok=True,value=expected)),
                "offset fixture did not bind the intended native plane feature")

        def geometry(manager):
            segments = native_call("offset-fixture", "ISketchManager.CreateCenterRectangle",
                                   lambda: manager.CreateCenterRectangle(.007,.005,0,.012,.015,0))
            require(isinstance(segments,(tuple,list)) and bool(segments), "offset center rectangle unavailable")
            if name == "missing-axis":
                return segments
            x = .001 if name == "misplaced-axis" else 0.0
            line = native_call("offset-fixture", "ISketchManager.CreateCenterLine",
                               lambda: manager.CreateCenterLine(x,-.005,0,x,.015,0))
            require(line is not None, "offset centerline creation returned no segment")
            return (*segments,line)

        def verify_profile(sketch):
            profile = observe_rectangle_profile(sketch)
            require(all(math.isclose(a,b,rel_tol=0,abs_tol=1e-6)
                        for a,b in zip(profile.bounds_mm,OFFSET_RECTANGLE_BOUNDS_MM)),
                    "offset fixture rectangle differs from the planned bounds")
            if name == "missing-axis":
                require(profile.native_segment_count == 6 and profile.construction_segment_count == 2,
                        "missing-axis fixture has unexpected construction geometry")
                axis_points = None
            elif name == "misplaced-axis":
                points = [_axis_points(segment) for segment in self.value(sketch,"GetSketchSegments")
                          if self.value(segment,"ConstructionGeometry") is True]
                candidates = [pair for pair in points if points_match(pair,((1,-5,0),(1,15,0)))]
                require(profile.native_segment_count == 7 and len(points) == 3 and len(candidates) == 1,
                        "misplaced-axis fixture did not retain exactly one +Y line at x=1 mm")
                axis_points = candidates[0]
            else:
                axis_points = _axis_points(observe_offset_rectangle_axis(sketch, profile))
            return dict(passed=True, bounds_mm=profile.bounds_mm, segment_count=profile.native_segment_count,
                        construction_count=profile.construction_segment_count, axis_points_mm=axis_points)

        warnings = []
        with mock.patch.object(windows_sketches, "_standard_plane", return_value=datum):
            fixture["sketch"], self.sketch = windows_sketches._create_profile_sketch_windows_with_handle(
                app=self.app, document=self.document, plane="front", action="internal-offset-revolve-fixture",
                dimensions={"bounds_mm":list(OFFSET_RECTANGLE_BOUNDS_MM)},
                create_segments=lambda manager: windows_sketches._create_rectangle_without_inference(
                    self.app, manager, lambda: geometry(manager), warnings),
                verify_sketch=verify_profile)
        fixture["fixture_warnings"] = warnings
        require_native_ok(fixture["sketch"], "offset fixture sketch")
        require(self.sketch is not None and not warnings
                and matches_plane_frame(fixture["sketch"]["model_to_sketch_transform"], "front"),
                "offset fixture sketch identity, frame or cleanup unavailable")
        configuration = self.value(self.value(self.document,"ConfigurationManager"),"ActiveConfiguration")
        fixture["configuration"] = self.value(configuration,"Name")

    def _registered_sketch(self):
        from swcli.daemon.documents import DocumentRegistry
        registry = DocumentRegistry(self.app)
        target = registry.register(self.document)
        return registry.resolve_sketch(target,registry.register_sketch(target,self.sketch))

    def _preflight(self, sketch):
        from swcli.hosts.windows_revolves import preflight_120_revolve_windows
        return preflight_120_revolve_windows(app=self.app,document=self.document,sketch_feature=sketch,
            expected_profile_mm=OFFSET_RECTANGLE_BOUNDS_MM,axis_mm=OFFSET_RECTANGLE_AXIS_MM,offset_centerline=True)

    def refusal(self, name, row):
        import sys
        from swcli.hosts.windows_feature_inspection import _same
        from swcli.hosts.windows_parts import create_part_windows_with_handle

        opened, foreground = create_part_windows_with_handle(app=self.app)
        owned_foreground = foreground is not None and not _same(self.app,foreground,self.document)
        try:
            require_native_ok(opened, "offset control foreground")
            require(owned_foreground, "offset control requires an independent foreground part")
            sketch = self._registered_sketch()

            def snapshot():
                return dict(separate_foreground=_same(self.app,self.value(self.app,"ActiveDoc"),foreground),
                    update_stamp=self.value(self.document,"GetUpdateStamp"), dirty=self.value(self.document,"GetSaveFlag"),
                    selections=self.value(self.document,"SelectionManager").GetSelectedObjectCount2(-1),
                    bodies=len(tuple(self.document.GetBodies2(-1,False) or ())))

            row["before"] = snapshot()
            with trace_native_request(name+"-preflight", OPERATION):
                plane,row["receipt"] = self._preflight(sketch)
            row["after"] = snapshot()
            require(plane is None and row["receipt"] is not None, "offset refusal unexpectedly admitted")
        finally:
            primary = sys.exc_info()[1]
            if owned_foreground:
                try:
                    self.app.CloseDoc(self.value(foreground,"GetTitle"))
                except Exception as error:
                    row["foreground_cleanup_error"] = describe_error(error)
                    if primary is None:
                        raise

    def create_offset(self):
        from swcli.hosts.windows_revolves import _calibrate_offset_revolve_windows_with_handle
        sketch = self._registered_sketch()
        with trace_native_request("offset-create", OPERATION):
            binding,refusal = self._preflight(sketch)
            if refusal is not None:
                return refusal,False
            result,self.feature = _calibrate_offset_revolve_windows_with_handle(
                app=self.app,document=self.document,sketch_feature=sketch,
                preflight_plane=binding[0],preflight_axis=binding[1])
        return result,self.feature is not None

    def save_offset(self):
        with trace_native_request("offset-save", OPERATION):
            return self.save(CASE,filename="front-120-offset.SLDPRT")

    def reopen_offset(self, saved, creation, observed):
        from swcli.hosts.windows_revolves import observe_offset_rectangle_axis
        with trace_native_request("offset-reopen", OPERATION):
            self.reopen(saved,creation,CASE,observed,open_mode="resolved",axis_observer=observe_offset_rectangle_axis)
