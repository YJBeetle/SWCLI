"""Exercise selected non-Front profiles through CLI and MCP on empty SDK hosts."""

from collections import Counter
import math

from verify_loops_transports import call_client, check_inspection, sample
from verify_profile_boss import _check_proof, _extrude_arguments, _near, require


TRIALS = {
    "cli": dict(plane="top", depth_mm=4.0, reverse=False,
                members=4, holes=1, area=96 - 4 * math.pi, perimeter=40 + 4 * math.pi),
    "mcp": dict(plane="right", depth_mm=3.25, reverse=True,
                members=2, holes=0, area=18 * math.pi, perimeter=12 + 6 * math.pi),
}
_MUTATION = ("attempted", "creation_returned", "may_have_changed")


def _selected(info, trial):
    members = Counter(row["references"]["contour"] for row in info["segments"])
    profiles = info["material_profiles"]
    require(len(profiles) == 2 and len({p["profile_id"] for p in profiles}) == 2,
            "expected two distinct regions")
    selected = [p for p in profiles if members[p["outer_contour_id"]] == trial["members"]
                and len(p["hole_contour_ids"]) == trial["holes"]]
    require(len(selected) == 1, "could not identify the selected native outer contour")
    profile = selected[0]
    require(_near(profile["net_area_mm2"], trial["area"])
            and _near(profile["perimeter_mm"], trial["perimeter"]), "selected region has wrong dimensions")
    return profile


def check_geometry(trial, measurement, face_list):
    """Verify the chosen shape's complete native faces in part-model mm."""
    depth, area, perimeter = (trial[key] for key in ("depth_mm", "area", "perimeter"))
    if trial["plane"] == "top":
        # Top geometry maps local (u, v) onto world (u, 0, -v).
        planes = {(0, -1, 0): (0, area), (0, 1, 0): (depth, area),
                  (-1, 0, 0): (0, 8 * depth), (1, 0, 0): (12, 8 * depth),
                  (0, 0, 1): (0, 12 * depth), (0, 0, -1): (-8, 12 * depth)}
        cylinder_axis, transverse_axes = (0, 1, 0), (0, 2)
        cylinder_center, radius, wall_area = (4, -4), 2, 4 * math.pi * depth
        centroid = ((96 * 6 - 4 * math.pi * 4) / area, depth / 2, -4)
    else:
        # Right geometry maps (u, v) onto world (0, v, -u). The selected
        # semicircle lies at u >= 0, and reverse extrudes toward negative X.
        planes = {(1, 0, 0): (0, area), (-1, 0, 0): (-depth, area),
                  (0, 0, 1): (0, 12 * depth)}
        cylinder_axis, transverse_axes = (1, 0, 0), (1, 2)
        cylinder_center, radius, wall_area = (0, 0), 6, 6 * math.pi * depth
        centroid = (-depth / 2, 0, -8 / math.pi)

    expected_count = len(planes) + 1
    faces = face_list["entities"]
    require(face_list["body_count"] == 1 and face_list["face_count"] == len(faces) == expected_count,
            "wrong body or complete face count")
    cylinder_seen = False
    for face in faces:
        geometry = face["surface_geometry"]
        require(geometry["available"] is True and geometry["coordinate_system"] == "part-model",
                "face lacks analytic part-model geometry")
        if face["surface_kind"] == "plane":
            plane = geometry["plane"]
            normals = [normal for normal in planes if math.dist(plane["outward_normal"], normal) < 1e-8]
            require(len(normals) == 1, "unexpected, duplicate or misoriented plane")
            normal = normals[0]
            axis = next(i for i, value in enumerate(normal) if value)
            position, size = planes.pop(normal)
            require(_near(plane["point_mm"][axis], position) and _near(face["area_mm2"], size),
                    "plane offset or area differs")
        else:
            require(face["surface_kind"] == "cylinder" and not cylinder_seen, "unexpected curved face")
            wall = geometry["cylinder"]
            axis = wall["axis_direction"]
            center = tuple(wall["axis_point_mm"][i] for i in transverse_axes)
            require(min(math.dist(axis, cylinder_axis), math.dist(axis, [-n for n in cylinder_axis])) < 1e-8
                    and math.dist(center, cylinder_center) < 1e-6 and _near(wall["radius_mm"], radius)
                    and _near(face["area_mm2"], wall_area), "wrong curved face axis, center or size")
            cylinder_seen = True
    require(not planes and cylinder_seen, "incomplete selected body")
    require(measurement["solid_body_count"] == 1 and _near(measurement["volume_mm3"], area * depth)
            and _near(measurement["surface_area_mm2"], 2 * area + perimeter * depth)
            and math.dist([measurement["centroid_mm"][axis] for axis in "xyz"], centroid) < 1e-5,
            "independent mass properties differ")
    return dict(face_count=expected_count, hole_count=trial["holes"],
                volume_mm3=measurement["volume_mm3"], area_mm2=measurement["surface_area_mm2"])


def run_stage(client, transport, record):
    """Build the fixture once and discard the owned document after verification."""
    require(transport in TRIALS, "expected CLI or MCP")
    trial = TRIALS[transport]
    plane = trial["plane"]
    fixture, sizes, combined_area = sample(transport)
    doc = client.document

    def receive(method, **params):
        reply = method(**params)
        if record:
            record(sdk_input=params, sdk=reply.raw)
        require(not reply.replayed, "unexpected SDK replay")
        return reply.require_result()

    def bound(result, context, *, dirty):
        state = result["document"]
        require(state["document_id"] == context["document_id"] and state["type"] == 1
                and state["active"] is True and state["path"] == "" and state["modified"] is dirty,
                "unexpected target document or save state")
        return state

    require(receive(doc.list)["count"] == 0, "expected an exclusive empty host")
    created = receive(doc.create, type="part")
    context = dict(document_id=created["document"]["document_id"],
                   expected_update_stamp=created["document"]["update_stamp"])
    bound(created, context, dirty=False)
    held = receive(doc.lease.acquire, document_id=context["document_id"], ttl_seconds=240)["lease"]
    require(held["session_id"] == client.session_id and held["document_id"] == context["document_id"]
            and held["expires_in_seconds"] > 0, "wrong or expired lease")
    lease = dict(lease_id=held["lease_id"])

    loops = receive(client.sketch.loops, **fixture, **context, **lease)
    desc = bound(loops, context, dirty=True)
    proof = loops["geometry_verification"]
    require(loops["session_id"] == client.session_id and loops["plane"] == plane and not loops["editing"]
            and proof["passed"] is True and proof["native_closed"] is True
            and loops["dimensions"]["loops"] == fixture["loops"]
            and _near(loops["dimensions"]["area_mm2"], combined_area), "unverified fixture sketch")
    context["expected_update_stamp"] = desc["update_stamp"]
    sketch_id = loops["sketch"]["sketch_id"]

    def read(method, **params):
        result = receive(method, **params, **context)
        require(result["document"] == desc, "SDK read changed document state")
        return result

    info = read(client.sketch.inspect, sketch_id=sketch_id, material_profiles=True, max_segments=256)
    require(info["session_id"] == client.session_id and info["sketch"]["absorbed"] is False,
            "wrong sketch inspection session or ownership")
    check_inspection(info, sketch_id, context, plane, sizes)
    profile = _selected(info, trial)
    params = dict(sketch_id=sketch_id, profile_id=profile["profile_id"],
                  depth_mm=trial["depth_mm"], reverse=trial["reverse"])
    write_ctx = dict(**context, **lease)
    result = call_client(client, transport, "feature.extrude-profile", params, write_ctx,
                         _extrude_arguments(params, write_ctx), record or (lambda **_: None))
    feature = result["feature"]
    require(result["ok"] is True and result["action"] == "feature.extrude-profile"
            and result["plane"] == plane and result["profile"] == profile
            and result["sketch_id"] == sketch_id and result["depth_mm"] == params["depth_mm"]
            and result["reverse"] is params["reverse"] and result["rebuilt"] is True
            and all(isinstance(feature[key], str) and feature[key] for key in ("name", "feature_id", "type"))
            and all(result["mutation"][key] is True for key in _MUTATION), "wrong extrusion receipt")
    desc = bound(result, context, dirty=True)
    require(desc["update_stamp"] != context["expected_update_stamp"], "creation did not advance document stamp")
    context["expected_update_stamp"] = desc["update_stamp"]

    geometry = check_geometry(trial, read(doc.measure)["metrics"], read(client.entity.list, kind="face"))
    _check_proof(result["geometry_verification"], geometry)
    closed = receive(doc.close, discard=True, **context, **lease)
    require(closed["closed"] is True and closed["discard"] is True
            and closed["document"]["document_id"] == context["document_id"]
            and receive(doc.list)["count"] == 0, "owned unsaved part did not close")
    receipt = dict(transport=transport, plane=plane, profile_id=profile["profile_id"],
                   depth_mm=params["depth_mm"], reverse=params["reverse"], geometry=geometry)
    if record:
        record(profile_plane=receipt)
    return receipt
