"""Create one isolated 3-section/1-guide, two-solid SOLIDWORKS fixture.

Call run(app, output, record) from an exclusive, supervised native host with
no open documents. The caller owns the host. Only a newly created part is
modified. No source files are opened and no product acceptance is implied.
"""
import hashlib
import math
from pathlib import Path
import sys

# Section coordinates in model mm: center X, plane Y, center Z, radius.
SECTIONS = ((2., 0., 0., .7), (2.2, 15., 0., .7), (2., 30., 0., .7))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def on_circle(point_m, section, tolerance_mm=1e-6):
    x, y, z = (1000 * v for v in point_m)
    cx, cy, cz, radius = section
    return abs(y-cy) <= tolerance_mm and abs(math.hypot(x-cx, z-cz)-radius) <= tolerance_mm


def create_section_circle(sketch_manager, section):
    # SOLIDWORKS expects x, y, z, radius in sketch-local meters.
    return sketch_manager.CreateCircleByRadius(section[0]/1000, 0., 0., section[3]/1000)


def verify_section_observation(observed, section, top_frame):
    require(observed["ok"] and observed["geometry_complete"] and not observed["editing"]
            and observed["unit"] == "millimeter" and observed["coordinate_system"] == "sketch-local"
            and len(observed["segments"]) == 1, "section observation failed")
    segment = observed["segments"][0]
    geom = segment["geometry"]
    transform = observed["model_to_sketch_transform"]
    expected_frame = list(top_frame)
    expected_frame[11] = -section[1]/1000
    require(len(transform) == len(expected_frame) and all(
        math.isclose(a, b, rel_tol=0, abs_tol=1e-12) for a, b in zip(transform, expected_frame)),
        "section transform differs")
    center = geom["center_mm"]
    expected = (center["x"], -1000*transform[11], -center["y"], geom["radius_mm"])
    require(segment["construction"] is False and geom["kind"] == "arc" and geom["complete_circle"] is True
            and abs(center["z"]) <= 1e-6 and all(abs(a-b) <= 1e-6 for a, b in zip(expected, section)),
            "section frame differs")
    return expected


def verify_crossings(sections, points):
    """Require one distinct native guide sample on each ordered section."""
    require(len(sections) == len(points) == 3, "three sections and crossings required")
    hits = [[i for i, section in enumerate(sections) if on_circle(point, section)] for point in points]
    require(hits == [[0], [1], [2]], "guide does not uniquely cross all ordered sections")


def verify_control(before, after):
    require(before["faces"] == after["faces"] and before["edges"] == after["edges"]
            and len(before["mass"]) == len(after["mass"])
            and all(math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)
                    for a, b in zip(before["mass"], after["mass"]))
            and len(before["cylinder"]) == len(after["cylinder"])
            and all(math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)
                    for a, b in zip(before["cylinder"], after["cylinder"])), "non-target solid changed")


def cylinder_role(cylinders):
    matches = [(role, c) for c in cylinders for role, x, radius in
               (("target", 0., 5.), ("control", 30., 2.))
               if len(c) == 7 and abs(c[0]*1000-x) < 1e-6
               and abs(c[-1]*1000-radius) < 1e-6 and abs(abs(c[4])-1) < 1e-8]
    require(len(matches) == 1, "ambiguous analytic cylinder role")
    return matches[0]


def run(app, output, record):
    """Create and save once. record accepts keyword events. No retry on failure."""
    from swcli.hosts.windows import _com_value as read, _dispatch
    from swcli.hosts.windows_parts import create_part_windows_with_handle
    from swcli.hosts.windows_sketches import create_circle_sketch_windows_with_handle, _standard_plane
    from swcli.hosts.windows_features import extrude_sketch_windows_with_handle
    from swcli.hosts.windows_documents import diagnose_active_windows_document
    from swcli.hosts.windows_sketch_inspection import inspect_sketch_windows
    from swcli.hosts.windows_native_files import save_as_native_windows
    from swcli.hosts.windows_feature_selections import _null_dispatch
    from swcli.hosts.windows_feature_inspection import _same
    from swcli.hosts.windows_reference_planes import inventory
    from swcli.hosts.windows_sweeps import _is_source
    from swcli.revolve_geometry import STANDARD_REVOLVE_FRAMES

    output = Path(output)
    require(output.is_absolute() and output.suffix.lower() == ".sldprt" and output.parent.is_dir()
            and not output.exists(), "new absolute SLDPRT output required")
    require(not (read(app, "GetDocuments") or ()), "exclusive empty host required")
    require(read(app, "RevisionNumber") == "33.5.0", "SOLIDWORKS 2025 SP5 required")
    created, doc = create_part_windows_with_handle(app=app)
    record(created=created)
    require(created["ok"] and doc is not None, "new part failed")

    def same(a, b):
        return _same(app, a, b) and _same(app, b, a)

    def frame():
        reply = diagnose_active_windows_document(app=app, document=doc, parametric=True)
        require(reply["ok"] and reply["diagnostics"]["healthy"] and reply["needs_rebuild"] == 0,
                "unhealthy native feature tree")
        return reply["parametric"]

    def bodies():
        result = {}
        for raw in doc.GetBodies2(0, False) or ():
            body = _dispatch(raw)
            cylinders = []
            for face in read(body, "GetFaces") or ():
                surface = read(_dispatch(face), "GetSurface")
                if read(surface, "IsCylinder") is True:
                    cylinders.append(tuple(read(surface, "CylinderParams")))
            # The loft can create a non-cylindrical face; identify the outer
            # cylinder by its analytic radius and axis, never enumeration order.
            role, cylinder = cylinder_role(cylinders)
            require(role not in result, "duplicate body role")
            result[role] = (body, dict(cylinder=cylinder, mass=list(body.GetMassProperties(1.)),
                                     faces=read(body, "GetFaceCount"),
                                     edges=len(read(body, "GetEdges") or ())))
        require(set(result) == {"target", "control"}, "expected exactly two identified solids")
        return result

    def stock(radius, x, depth):
        receipt, sketch = create_circle_sketch_windows_with_handle(
            app=app, document=doc, plane="top", radius_mm=radius, center_x_mm=x)
        record(stock_sketch=receipt)
        require(receipt["ok"] and sketch is not None, "stock sketch failed")
        receipt, feature = extrude_sketch_windows_with_handle(
            app=app, document=doc, sketch_feature=sketch, depth_mm=depth, merge=False)
        record(stock_extrude=receipt)
        require(receipt["ok"] and feature is not None, "stock extrusion failed")

    try:
        stock(5., 0., 30.)
        stock(2., 30., 15.)
        initial = bodies()
        record(initial={k: v[1] for k, v in initial.items()})
        require(abs(initial["target"][1]["mass"][3]*1e9 - 750*math.pi) < 1e-5
                and abs(initial["control"][1]["mass"][3]*1e9 - 60*math.pi) < 1e-5,
                "unexpected stock volume")
        manager, sketches = read(doc, "FeatureManager"), read(doc, "SketchManager")
        base = _standard_plane(doc, "top", primary_only=True)
        require(base is not None, "origin top plane unavailable")

        def offset(distance):
            prior = inventory(doc)
            doc.ClearSelection2(True)
            require(base.Select2(False, 0) is True, "base plane selection failed")
            plane = manager.InsertRefPlane(8, distance / 1000, 0, 0., 0, 0.)
            require(plane is not None, "offset plane failed")
            doc.ClearSelection2(True)
            added = [f for f in inventory(doc) if not any(same(f, old) for old in prior)]
            require(len(added) == 1, "offset plane identity ambiguous")
            return added[0]

        planes = (base, offset(15.), offset(30.))
        profiles = []
        for plane, section in zip(planes, SECTIONS):
            doc.ClearSelection2(True)
            require(plane.Select2(False, 0) is True, "section plane selection failed")
            sketches.InsertSketch(True)
            try:
                require(read(sketches, "ActiveSketch") is not None, "section sketch not active")
                old = read(sketches, "AddToDB")
                try:
                    sketches.AddToDB = True
                    require(create_section_circle(sketches, section) is not None,
                            "section circle failed")
                finally:
                    sketches.AddToDB = old
            finally:
                if read(sketches, "ActiveSketch") is not None:
                    sketches.InsertSketch(True)
            doc.ClearSelection2(True)
            feature = frame()["features"][-1]
            require(feature["kind"] == "ProfileFeature", "unexpected section feature")
            handle = doc.FeatureByName(feature["name"])
            observed = inspect_sketch_windows(app=app, document=doc, sketch_feature=handle, max_segments=1)
            expected = verify_section_observation(observed, section, STANDARD_REVOLVE_FRAMES["top"])
            profiles.append((feature["name"], handle))
            record(section=expected, name=feature["name"])

        sketches.Insert3DSketch(True)
        try:
            require(sketches.CreateEquationSpline2("2.7+0.8*t*(1-t)", "30*t", "0",
                    "0", "1", False, 0., 0., 0., False, False) is not None, "guide creation failed")
        finally:
            if read(sketches, "ActiveSketch") is not None:
                sketches.Insert3DSketch(True)
        doc.ClearSelection2(True)
        guide = frame()["features"][-1]
        require(guide["kind"] == "3DProfileFeature" and len(guide["equation_curves"]) == 1,
                "guide observation failed")
        curve = guide["equation_curves"][0]
        ends = curve["endpoints_m"]
        middle = curve["domain_quartiles_m"][1]
        points = [ends[0], middle, ends[1]]
        if not on_circle(points[0], SECTIONS[0]):
            points.reverse()
        verify_crossings(SECTIONS, points)
        record(guide=curve, crossings=points)

        for index, (_, profile) in enumerate(profiles):
            require(profile.Select2(index > 0, 1) is True, "section selection failed")
        guide_handle = doc.FeatureByName(guide["name"])
        require(guide_handle.Select2(True, 2) is True, "guide selection failed")
        selection = read(doc, "SelectionManager")
        require(selection.GetSelectedObjectCount2(-1) == 4
                and selection.GetSelectedObjectCount2(1) == 3
                and selection.GetSelectedObjectCount2(2) == 1
                and all(_is_source(app, selection.GetSelectedObject6(i, 1), profile)
                        for i, (_, profile) in enumerate(profiles, 1))
                and _is_source(app, selection.GetSelectedObject6(1, 2), guide_handle),
                "selected sections or guide differ")
        cut = manager.InsertCutBlend(False, True, False, 1., 0, 0, False, 0., 0., 0, True, True)
        record(cut_returned=cut is not None)
        require(cut is not None, "native loft cut failed")
        doc.ClearSelection2(True)
        require(doc.ForceRebuild3(False) is True, "native rebuild failed")
        final = bodies()
        verify_control(initial["control"][1], final["control"][1])
        require(final["target"][1]["mass"][3] < initial["target"][1]["mass"][3],
                "target volume did not decrease")
        # The native guide midpoint must lie on a trimmed face of the cut target.
        target = final["target"][0]
        distances = []
        for face in read(target, "GetFaces"):
            closest = _dispatch(face).GetClosestPointOn(*middle)
            require(closest is not None and len(closest) >= 3, "face projection unavailable")
            distances.append(math.dist(middle, closest[:3]) * 1000)
        require(distances and min(distances) <= 1e-5, "middle guide point absent from cut boundary")
        record(final={k: v[1] for k, v in final.items()}, midpoint_face_distance_mm=min(distances))

        data = read(cut, "GetDefinition")
        require(data is not None and data.AccessSelections(doc, _null_dispatch()) is True, "scope access failed")
        try:
            require(read(data, "GetProfileCount") == 3 and read(data, "GetGuideCurvesCount") == 1
                    and read(data, "FeatureScope") is True and read(data, "AutoSelect") is False
                    and read(data, "GetFeatureScopeBodiesCount") == 1, "unexpected loft definition")
            actual_profiles = read(data, "Profiles")
            actual_guides = read(data, "GuideCurves")
            require(isinstance(actual_profiles, (tuple, list)) and len(actual_profiles) == 3
                    and all(_is_source(app, actual, expected) for actual, (_, expected) in
                            zip(actual_profiles, profiles))
                    and isinstance(actual_guides, (tuple, list)) and len(actual_guides) == 1
                    and _is_source(app, actual_guides[0], guide_handle), "loft definition sources differ")
            scoped, = read(data, "FeatureScopeBodies")
            rollback = [_dispatch(b) for b in doc.GetBodies2(0, False)]
            # In rollback the target still has its original outer cylinder.
            # Identify it independently by its volume and compare both directions.
            candidates = [b for b in rollback if abs(b.GetMassProperties(1.)[3]*1e9
                          - initial["target"][1]["mass"][3]*1e9) < 1e-5]
            require(len(candidates) == 1 and same(_dispatch(scoped), candidates[0]),
                    "scope does not uniquely bind the rollback target")
            record(scope_verified=True, profile_count=3, guide_count=1)
        finally:
            read(data, "ReleaseSelectionAccess")
        restored = bodies()
        verify_control(final["control"][1], restored["control"][1])
        require(abs(final["target"][1]["mass"][3] - restored["target"][1]["mass"][3]) < 1e-15,
                "target changed after scope release")
        saved = save_as_native_windows(str(output), document=doc)
        record(saved=saved)
        require(saved["ok"] and saved["save_errors"] == saved["save_warnings"] == 0
                and not read(doc, "GetSaveFlag"),
                "fixture save failed")
        digest = hashlib.sha256(output.read_bytes()).hexdigest()
        record(output=str(output), sha256=digest)
    except BaseException as exc:
        record(first_error=dict(type=type(exc).__name__, message=str(exc)))
        raise
    finally:
        # Close only the exact new document, never whichever document is active.
        failed = sys.exc_info()[0] is not None
        try:
            title = read(doc, "GetTitle")
            matches = [d for d in (read(app, "GetDocuments") or ()) if read(d, "GetTitle") == title]
            require(len(matches) == 1 and same(matches[0], doc), "owned document close identity uncertain")
            app.CloseDoc(title)
            remaining = read(app, "GetDocuments") or ()
            record(closed_title=title, remaining_documents=len(remaining))
            require(not remaining, "host is no longer empty after owned document close")
        except Exception as exc:
            record(cleanup_error=dict(type=type(exc).__name__, message=str(exc)))
            if not failed:
                raise
    require(hashlib.sha256(output.read_bytes()).hexdigest() == digest, "saved fixture changed on close")
    return digest
