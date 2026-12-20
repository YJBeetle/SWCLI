"""Qualify a selected material profile through the public SWCLI SDK."""

import math
from pathlib import Path

from verify_hub_sdk import digest, require
from verify_loops_sdk import HOLES
from verify_loops_transports import call_client
from verify_material_profiles import verify_groups


CHOICES = {"plate": (0, 5.5, False), "rectangle": (1, 3.25, True)}
_MUTATION = ("attempted", "creation_returned", "may_have_changed")


def _near(actual, expected):
    return math.isclose(actual, expected, rel_tol=0, abs_tol=1e-5)


def check_geometry(measurement, face_list, choice, profile):
    """Check the full solid against the selected sketch-local boundary."""
    _, depth, reverse = CHOICES[choice]
    end = -depth if reverse else depth
    area = profile["net_area_mm2"]
    perimeter = profile["perimeter_mm"]
    planes = [
        ((0, 0, 1 if reverse else -1), 0, area),
        ((0, 0, -1 if reverse else 1), end, area),
    ]
    if choice == "plate":
        planes += [((-1, 0, 0), 0, 20 * depth), ((0, -1, 0), 0, 30 * depth),
                   ((0, 1, 0), 20, 30 * depth)]
        cylinders = [(30, 10, 10, 10 * math.pi * depth)]
        cylinders += [(x, y, r, math.tau * r * depth) for x, y, r in HOLES]
    else:
        planes += [((-1, 0, 0), 55, 12 * depth), ((1, 0, 0), 73, 12 * depth),
                   ((0, -1, 0), 4, 18 * depth), ((0, 1, 0), 16, 18 * depth)]
        cylinders = []
    expected_count = len(planes) + len(cylinders)
    entities = face_list["entities"]
    require(face_list["body_count"] == 1 and face_list["face_count"] == len(entities) == expected_count,
            "wrong body or complete face count")
    for face in entities:
        geometry, face_area = face["surface_geometry"], face["area_mm2"]
        require(geometry["available"] is True and geometry["coordinate_system"] == "part-model",
                "missing model-coordinate face geometry")
        if face["surface_kind"] == "plane":
            plane = geometry["plane"]
            matches = [(normal, position, size) for normal, position, size in planes
                       if math.dist(normal, plane["outward_normal"]) < 1e-8
                       and _near(plane["point_mm"][next(i for i, n in enumerate(normal) if n)], position)
                       and _near(face_area, size)]
            require(len(matches) == 1, "unexpected or duplicate planar face")
            planes.remove(matches[0])
        else:
            require(face["surface_kind"] == "cylinder", "unexpected face kind")
            wall = geometry["cylinder"]
            axis = wall["axis_direction"]
            require(min(math.dist(axis, (0, 0, 1)), math.dist(axis, (0, 0, -1))) < 1e-8,
                    "cylindrical axis is tilted")
            matches = [(x, y, radius, size) for x, y, radius, size in cylinders
                       if math.dist(wall["axis_point_mm"][:2], (x, y)) < 1e-6
                       and _near(wall["radius_mm"], radius) and _near(face_area, size)]
            require(len(matches) == 1, "unexpected or duplicate curved side or bore")
            cylinders.remove(matches[0])
    require(not planes and not cylinders, "incomplete selected shape")
    require(measurement["solid_body_count"] == 1
            and _near(measurement["volume_mm3"], area * depth)
            and _near(measurement["surface_area_mm2"], 2 * area + perimeter * depth),
            "independently measured volume or area differs")
    return dict(face_count=expected_count, hole_count=len(profile["hole_contour_ids"]),
                volume_mm3=measurement["volume_mm3"], area_mm2=measurement["surface_area_mm2"])


def _check_proof(proof, geometry):
    require(proof["passed"] is True and proof["solid_body_count"] == 1
            and all(proof[key] == geometry[key] for key in ("face_count", "hole_count"))
            and all(_near(proof[key], geometry[key]) for key in ("volume_mm3", "area_mm2")),
            "operation proof disagrees with independent geometry")


def _extrude_arguments(params, context):
    argv = ["feature", "extrude-profile", params["sketch_id"], "--profile-id", params["profile_id"],
            "--depth-mm", str(params["depth_mm"]), "--document", context["document_id"],
            "--if-update-stamp", str(context["expected_update_stamp"]),
            "--lease", context["lease_id"], "--json"]
    if params["reverse"]:
        argv.append("--reverse")
    return argv


def run_stage(client, path, expected_sha, record, *, choice="plate", previous=None, writer_transport="sdk"):
    """Extrude one outline in a private copy, or reopen the writer's saved bytes.

    The writer transport only selects the genuine creation call. The fake
    profile probe and document lifecycle always use the public SDK.
    """
    path = Path(path)
    require(path.is_absolute() and path.suffix.lower() == ".sldprt" and choice in CHOICES,
            "expected an absolute SLDPRT path and a known profile choice")
    require(writer_transport in ("sdk", "cli", "mcp"), "unknown writer transport")
    reader = previous is not None
    require(digest(path) == expected_sha
            and (not reader or (previous["sha256"] == expected_sha and previous["choice"] == choice)),
            "input file or writer receipt differs")
    index, depth, reverse = CHOICES[choice]
    doc = client.document

    def receive(method, *, refuse=False, **params):
        response = method(**params)
        if record:
            record(sdk_input=params, sdk=response.raw)
        require(not response.replayed, "unexpected replay")
        if refuse:
            detail = response.result
            require(not response.success and response.error and response.error.code == "ProfileReferenceStale"
                    and detail and detail["ok"] is False and set(detail["mutation"]) == set(_MUTATION)
                    and all(detail["mutation"][key] is False for key in _MUTATION)
                    and detail["document"] == desc, "fake profile did not fail without mutation")
            return None
        return response.require_result()

    require(receive(doc.list)["count"] == 0, "expected empty host")
    opened = receive(doc.open, path=str(path), mode="resolved", read_only=reader, configuration="")
    desc, mode = opened["document"], opened["open_mode"]
    require(mode["actual_read_only"] is reader and mode["actual"] == "resolved" and mode["view_only"] is False
            and desc["active"] is True and desc["type"] == 1 and desc["modified"] is False
            and Path(desc["path"]) == path, "unexpected open mode")
    ctx = dict(document_id=desc["document_id"], expected_update_stamp=desc["update_stamp"])

    def read(method, **params):
        result = receive(method, **ctx, **params)
        require(result["document"] == desc, "read changed target document")
        return result

    found = read(client.sketch.list)
    require(found["count"] == len(found["sketches"]) == 1, "expected exactly one sketch")
    sketch, = found["sketches"]
    require(sketch["absorbed"] is reader and sketch["type"] == "ProfileFeature", "wrong sketch ownership")
    sketch_id = sketch["sketch_id"]
    info = read(client.sketch.inspect, sketch_id=sketch_id, material_profiles=True, max_segments=256)
    require(info["session_id"] == client.session_id, "wrong sketch inspection session")
    profiles = verify_groups(info, sketch)
    profile = profiles[index]
    profile_ids = [entry["profile_id"] for entry in profiles]
    profile_id = profile["profile_id"]
    lease = {}
    if reader:
        require(sketch["name"] == previous["sketch_name"] and sketch["owner"]
                and sketch["owner"]["name"] == previous["feature"]["name"]
                and sketch_id != previous["sketch_id"]
                and set(profile_ids).isdisjoint(previous["profile_ids"]), "wrong sketch or reused references")
    else:
        held = receive(doc.lease.acquire, document_id=ctx["document_id"], ttl_seconds=240)["lease"]
        require(held["session_id"] == client.session_id and held["document_id"] == ctx["document_id"]
                and held["expires_in_seconds"] > 0, "wrong or expired lease")
        lease["lease_id"] = held["lease_id"]
        extrude = client.feature.extrude_profile
        write_ctx = dict(**ctx, **lease)
        params = dict(sketch_id=sketch_id, depth_mm=depth, reverse=reverse)
        fake = "sp-" + profile["outer_contour_id"][3:]
        require(fake not in profile_ids, "fake profile aliases a real profile")
        receive(extrude, profile_id=fake, refuse=True, **params, **write_ctx)
        require(digest(path) == expected_sha, "refused profile changed saved bytes")
        params["profile_id"] = profile_id
        if writer_transport == "sdk":
            result = receive(extrude, **params, **write_ctx)
        else:
            result = call_client(client, writer_transport, "feature.extrude-profile", params, write_ctx,
                                 _extrude_arguments(params, write_ctx), record or (lambda **_: None))
        feature = result["feature"]
        require(result["ok"] is True and result["profile"] == profile and result["sketch_id"] == sketch_id
                and result["depth_mm"] == depth and result["reverse"] is reverse and result["rebuilt"] is True
                and all(isinstance(feature[key], str) and feature[key] for key in ("name", "feature_id", "type"))
                and all(result["mutation"][key] is True for key in _MUTATION), "extrusion receipt differs")
        desc = result["document"]
        require(desc["document_id"] == ctx["document_id"] and desc["active"] is True
                and desc["modified"] is True and Path(desc["path"]) == path
                and desc["update_stamp"] != ctx["expected_update_stamp"], "wrong extrusion document state")
        ctx["expected_update_stamp"] = desc["update_stamp"]

    measurement = read(client.document.measure)["metrics"]
    geometry = check_geometry(measurement, read(client.entity.list, kind="face"), choice, profile)
    if reader:
        require(all(geometry[key] == previous["geometry"][key] for key in ("face_count", "hole_count"))
                and all(_near(geometry[key], previous["geometry"][key]) for key in ("volume_mm3", "area_mm2")),
                "reopened geometry differs")
        saved_sha = expected_sha
    else:
        _check_proof(result["geometry_verification"], geometry)
        saved = receive(doc.save, **ctx, **lease)
        after = saved["document_after"]
        require(saved["api_saved"] is True and saved["save_errors"] == saved["save_warnings"] == 0
                and after["modified"] is False and Path(after["path"]) == path
                and type(after["update_stamp"]) is int, "save verification failed")
        ctx["expected_update_stamp"] = after["update_stamp"]
        saved_sha = digest(path)
        require(saved_sha != expected_sha, "saved extrusion has unchanged file digest")
    closed = receive(doc.close, **ctx, **lease)
    require(closed["closed"] and receive(doc.list)["count"] == 0 and digest(path) == saved_sha,
            "closed host or part bytes differ")
    receipt = dict(sha256=saved_sha, choice=choice, profile_id=profile_id, profile_ids=profile_ids,
                   sketch_id=sketch_id, sketch_name=sketch["name"],
                   feature=previous["feature"] if reader else feature, geometry=geometry)
    if record:
        event = "profile_boss_read" if reader else "profile_boss_saved"
        record(**{event: receipt})
    return receipt
