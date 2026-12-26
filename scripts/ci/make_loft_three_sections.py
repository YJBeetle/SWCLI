"""Create one isolated three- to eight-section, two-solid SOLIDWORKS fixture.

Call run(app, output, record) from an exclusive, supervised native host with
no open documents. Pass dual_guides=True for two independent equation guides.
Defaults are three sections and one guide. For dual guides with extra planes,
scope_only=True checks wall position and width for a scope experiment without
claiming strict geometric accuracy. Only a newly created part is
modified. No source files are opened and no product acceptance is implied.
"""
import hashlib
import math
from pathlib import Path
import sys

# Section coordinates in model mm: center X, plane Y, center Z, radius.
SECTIONS = ((2., 0., 0., .7), (2.2, 15., 0., .7), (2., 30., 0., .7))

# At t=.3 both guides are on the added circle. This plane is independent
# of the pre-existing endpoints, midpoint and native quartile samples.
FOUR_SECTIONS = (SECTIONS[0], (2.168, 9., 0., .7), *SECTIONS[1:])
EXTRA_SECTIONS = ((2.168, 21., 0., .7), (2.072, 3., 0., .7),
                  (2.072, 27., 0., .7), (2.192, 12., 0., .7))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def section_layout(count):
    require(type(count) is int and 3 <= count <= 8, "section_count must be 3 through 8")
    if count == 3:
        return SECTIONS
    return tuple(sorted(FOUR_SECTIONS + EXTRA_SECTIONS[:count-4], key=lambda section: section[1]))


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
    require(3 <= len(sections) == len(points) <= 8, "section count differs")
    hits = [[i for i, section in enumerate(sections) if on_circle(point, section)] for point in points]
    require(hits == [[i] for i in range(len(sections))], "guide does not uniquely cross all ordered sections")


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


def dual_samples(curve, side, rows, *, sections=SECTIONS):
    """Check actual profile-plane hits, plus two distinct off-section samples.

    Evaluate the analytic X from the measured Y, not from an assumed
    correspondence between the native spline parameter and equation t.
    """
    require(side in (-1, 1) and len(rows) == len(sections), "expected one intersection per section")
    ordered = sorted(rows, key=lambda row: row["center_mm"][1])
    verify_crossings(sections, [[v / 1000 for v in r["point_mm"]] for r in ordered])
    for row, (x, y, z, radius) in zip(ordered, sections):
        require(math.dist(row["point_mm"], [x + side * radius, y, z]) <= 1e-6,
                "guide intersects wrong side of section")
    samples = sorted(curve["domain_quartiles_m"], key=lambda point: point[1])
    require(len(samples) == 3, "missing guide domain samples")
    midpoint = sections.index(SECTIONS[1])
    require(math.dist(samples[1], [v / 1000 for v in ordered[midpoint]["point_mm"]]) <= 1e-9,
            "middle sample differs from section intersection")
    for point, lo, hi in ((samples[0], 0., 15.), (samples[2], 15., 30.)):
        x, y, z = (v * 1000 for v in point)
        t = y / 30.
        require(lo + 1e-6 < y < hi - 1e-6 and abs(z) <= 1e-6
                and all(abs(y-section[1]) > 1e-6 for section in sections)
                and abs(x - (2. + side * .7 + .8*t*(1-t))) <= 1e-6,
                "off-section guide sample differs")
    return samples


def verify_ordered_sources(actual, expected, same):
    """Require the full identity matrix, including distinct off-diagonal pairs."""
    require(len(actual) == len(expected) and all(
        same(item, source) == (i == j)
        for i, item in enumerate(actual) for j, source in enumerate(expected)),
        "ambiguous or reordered loft sources")


def verify_target(scoped, rollback, final, same):
    require(len(rollback) == 2 and same(scoped, final["target"][0])
            and not same(scoped, final["control"][0])
            and sum(same(scoped, item) for item in rollback) == 1,
            "scope does not uniquely bind the target")


def closest_distances(faces, samples):
    require(faces, "missing cut faces")
    distances = []
    for sample in samples:
        candidates = []
        for face in faces:
            closest = face.GetClosestPointOn(*sample)
            require(closest is not None and len(closest) >= 3, "face projection unavailable")
            distance = math.dist(sample, closest[:3]) * 1000
            require(math.isfinite(distance), "invalid face projection")
            candidates.append(distance)
        distances.append(min(candidates))
    return distances


def boundary_distances(faces, samples):
    distances = closest_distances(faces, samples)
    require(distances and all(d <= 1e-5 for d in distances),
            f"guide point absent from cut boundary: distances_mm={distances}")
    return distances


def wall_offsets(samples, count, raw):
    """Check the two walls and the outer stock along each interior +X ray."""
    require(samples and type(count) is int and count == 4 * len(samples)
            and isinstance(raw, (tuple, list)) and len(raw) == 9 * count
            and all(math.isfinite(v) for v in raw), "incomplete ray intersections")
    offsets = []
    for i, (x, y, z) in enumerate(samples):
        hits = sorted((raw[j:j+9] for j in range(0, len(raw), 9) if raw[j+1] == i),
                      key=lambda hit: hit[3])
        require([hit[2] for hit in hits] == [17, 33, 17, 33]
                and all(hit[0] == 0 and abs(hit[4]-y) < 1e-9 and abs(hit[5]-z) < 1e-9
                        for hit in hits), "unexpected ray body, direction or crossing order")
        a, b, c, d = [hit[3] for hit in hits]
        require(abs(a+.005) < 1e-9 and abs(d-.005) < 1e-9 and abs(c-b-.0014) < 1e-9,
                "wrong stock or cut width")
        offsets.append([(b - (x-.0014))*1000, (c-x)*1000])
    return offsets


def scope_distances(doc, target, faces, guides, record):
    from swcli.hosts.windows import _com_value as read
    from swcli.hosts.windows_dimensions import _variant
    distances = [closest_distances(faces, points) for _, points in guides]
    # Both guides follow the same analytic centreline. Shoot once per Y from
    # outside the stock and check both sides independently of face projection.
    samples = guides[0][1]
    bases = tuple(c for _, y, z in samples for c in (-.010, y, z))
    count = read(doc, "Extension").RayIntersections(
        _variant("dispatch-array", (target,)), _variant("double-array", bases),
        _variant("double-array", (1., 0., 0.)*len(samples)), 5, 1e-8, 1e-7, True)
    raw = read(doc, "GetRayIntersectionsPoints")
    record(scope_only=True, samples_m=samples, distances_mm=distances, ray_count=count, raw=raw)
    offsets = wall_offsets(samples, count, raw)
    record(wall_offsets_mm=offsets)
    require(all(len(row) == len(samples) for row in distances)
            and all(abs(v) < .004 for row in distances + offsets for v in row),
            "outside scope fixture envelope")
    return distances


def run(app, output, record, *, dual_guides=False, section_count=3, scope_only=False):
    """Create and save once. record accepts keyword events. No retry on failure."""
    require(type(dual_guides) is bool, "dual_guides must be boolean")
    sections = section_layout(section_count)
    require(type(scope_only) is bool and (not scope_only or (dual_guides and section_count > 3)),
            "scope_only requires dual guides and extra sections")
    extended = dual_guides or section_count > 3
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

    def exact(a, b):
        forward, reverse = _same(app, a, b), _same(app, b, a)
        require(forward == reverse, "asymmetric native identity")
        return forward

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

        planes = [base] + [offset(section[1]) for section in sections[1:]]
        profiles = []
        for plane, section in zip(planes, sections):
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

        guides = []
        for side in ((1, -1) if dual_guides else (1,)):
            x_expr = "2.7+0.8*t*(1-t)" if side == 1 else "1.3+0.8*t*(1-t)"
            sketches.Insert3DSketch(True)
            try:
                require(sketches.CreateEquationSpline2(x_expr, "30*t", "0",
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
            # Endpoints and midpoint stay on the three original planes.
            # Extra planes are checked by native curve intersection below.
            verify_crossings(SECTIONS, points)
            record(guide=curve, crossings=points)
            handle = doc.FeatureByName(guide["name"])
            samples = [middle]
            if extended:
                from swcli.hosts.windows_loft_sections import crossings
                names = {i: name for i, (name, _) in enumerate(profiles)}
                rows = crossings(app, handle, curve, names, dict(enumerate(sections)))
                record(guide_name=guide["name"], side=side, intersections=rows)
                samples = dual_samples(curve, side, rows, sections=sections)
                for i, section in enumerate(sections):
                    if section in SECTIONS:
                        continue
                    hit, = [r for r in rows if r["profile"] == names[i]]
                    samples.append([v / 1000 for v in hit["point_mm"]])
            guides.append((handle, samples))

        for index, (_, profile) in enumerate(profiles):
            require(profile.Select2(index > 0, 1) is True, "section selection failed")
        for handle, _ in guides:
            require(handle.Select2(True, 2) is True, "guide selection failed")
        selection = read(doc, "SelectionManager")
        require(selection.GetSelectedObjectCount2(-1) == section_count + len(guides)
                and selection.GetSelectedObjectCount2(1) == section_count
                and selection.GetSelectedObjectCount2(2) == len(guides)
                and all(_is_source(app, selection.GetSelectedObject6(i, 1), profile)
                        for i, (_, profile) in enumerate(profiles, 1))
                and all(_is_source(app, selection.GetSelectedObject6(i, 2), handle)
                        for i, (handle, _) in enumerate(guides, 1)),
                "selected sections or guide differ")
        if dual_guides:
            require(not exact(guides[0][0], guides[1][0]), "guides must be distinct")
        cut = manager.InsertCutBlend(False, True, False, 1., 0, 0, False, 0., 0., 0, True, True)
        record(cut_returned=cut is not None)
        require(cut is not None, "native loft cut failed")
        doc.ClearSelection2(True)
        require(doc.ForceRebuild3(False) is True, "native rebuild failed")
        final = bodies()
        verify_control(initial["control"][1], final["control"][1])
        require(final["target"][1]["mass"][3] < initial["target"][1]["mass"][3],
                "target volume did not decrease")
        target = final["target"][0]
        if extended:
            require(read(cut, "GetTypeName2") == "BlendCut", "unexpected loft feature type")
            faces = [_dispatch(face) for face in read(cut, "GetFaces")]
            require(len(faces) == read(cut, "GetFaceCount")
                    and all(exact(read(face, "GetBody"), target) for face in faces),
                    "loft cut faces do not belong to target")
            if scope_only:
                distances = scope_distances(doc, target, faces, guides, record)
            else:
                distances = [boundary_distances(faces, samples) for _, samples in guides]
            record(final={k: v[1] for k, v in final.items()}, guide_face_distances_mm=distances)
        else:
            faces = [_dispatch(face) for face in read(target, "GetFaces")]
            distance, = boundary_distances(faces, guides[0][1])
            record(final={k: v[1] for k, v in final.items()}, midpoint_face_distance_mm=distance)

        data = read(cut, "GetDefinition")
        require(data is not None and data.AccessSelections(doc, _null_dispatch()) is True, "scope access failed")
        try:
            require(read(data, "GetProfileCount") == section_count and read(data, "GetGuideCurvesCount") == len(guides)
                    and read(data, "FeatureScope") is True and read(data, "AutoSelect") is False
                    and read(data, "GetFeatureScopeBodiesCount") == 1, "unexpected loft definition")
            actual_profiles = read(data, "Profiles")
            actual_guides = read(data, "GuideCurves")
            require(isinstance(actual_profiles, (tuple, list)) and len(actual_profiles) == section_count
                    and all(_is_source(app, actual, expected) for actual, (_, expected) in
                            zip(actual_profiles, profiles))
                    and isinstance(actual_guides, (tuple, list)) and len(actual_guides) == len(guides)
                    and all(_is_source(app, actual, handle) for actual, (handle, _) in
                            zip(actual_guides, guides)), "loft definition sources differ")
            if extended:
                verify_ordered_sources(list(map(_dispatch, actual_guides)), [h for h, _ in guides], exact)
                verify_ordered_sources(list(map(_dispatch, actual_profiles)), [p for _, p in profiles], exact)
            scoped, = read(data, "FeatureScopeBodies")
            rollback = [_dispatch(b) for b in doc.GetBodies2(0, False)]
            # In rollback the target still has its original outer cylinder.
            # Identify it independently by its volume and compare both directions.
            candidates = [b for b in rollback if abs(b.GetMassProperties(1.)[3]*1e9
                          - initial["target"][1]["mass"][3]*1e9) < 1e-5]
            require(len(candidates) == 1 and same(_dispatch(scoped), candidates[0]),
                    "scope does not uniquely bind the rollback target")
            if extended:
                verify_target(_dispatch(scoped), rollback, final, exact)
            record(scope_verified=True, profile_count=section_count, guide_count=len(guides))
        finally:
            failed = sys.exc_info()[0] is not None
            try:
                read(data, "ReleaseSelectionAccess")
            except Exception as exc:
                record(release_error=dict(type=type(exc).__name__, message=str(exc)))
                if not failed:
                    raise
        restored = bodies()
        verify_control(final["control"][1], restored["control"][1])
        require(abs(final["target"][1]["mass"][3] - restored["target"][1]["mass"][3]) < 1e-15,
                "target changed after scope release")
        if extended:
            require(exact(restored["target"][0], target)
                    and exact(restored["control"][0], final["control"][0]),
                    "solid identity changed after release")
            frame()
            record(released=True, restored=True)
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
