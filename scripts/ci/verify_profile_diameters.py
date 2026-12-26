"""Public SDK acceptance for linked hole diameters within one material profile."""

import math
from pathlib import Path
from typing import NamedTuple

from swcli.linked_diameter import verify_graph

from verify_hub_sdk import digest, require
from verify_loops_sdk import FRONT
from verify_loops_transports import outline
from verify_profile_boss import _check_proof, _near


_TARGET = ((4, 5), (16, 8))
_NEIGHBOR = (52, 6)
_NEIGHBOR_DIAMETER = 4.5
_INITIAL, _LINKED, _FINAL = 3, 4, 5
_DEPTH = 6


class Layout(NamedTuple):
    bounds: tuple
    holes: tuple
    material: tuple


PAIR = Layout((0, 0, 24, 14), _TARGET, (10, 6))
BRACKET = Layout((-20, -14, 20, 14), ((-16, -9), (-3, -8), (12, -7),
                                         (-13, 7), (2, 9), (15, 6)), (0, 0))


def fixture(layout=PAIR):
    left, bottom, right, top = layout.bounds
    target = outline((left, bottom), (right, bottom), (right, top), (left, top))
    neighbor = outline((40, 0), (64, 0), (52, 20))
    for loop, centers, diameter in ((target, layout.holes, _INITIAL),
                                     (neighbor, (_NEIGHBOR,), _NEIGHBOR_DIAMETER)):
        loop["holes"] = [dict(center_mm=dict(x=x, y=y), radius_mm=diameter / 2) for x, y in centers]
    return [target, neighbor]


def _point(row):
    center = row["geometry"]["center_mm"]
    require(abs(center["z"]) < 1e-6, "hole center outside source plane")
    return center["x"], center["y"]


def check_sketch(info, diameter, *, configuration=None, driver_name=None, layout=PAIR):
    """Recognize circles by fixture centers and bind them to reported native profiles."""
    count = len(layout.holes)
    left, bottom, right, top = layout.bounds
    width, height = right - left, top - bottom
    rows = info["segments"]
    require(not info["editing"] and info["geometry_complete"] and info["coordinate_system"] == "sketch-local"
            and info["unit"] == "millimeter" and math.dist(info["model_to_sketch_transform"], FRONT) < 1e-9
            and info["profile_segment_count"] == info["segment_count"] == len(rows) == 8 + count,
            "incomplete front sketch")
    require(all(row["construction"] is False for row in rows), "unexpected construction member")
    circles = [row for row in rows if row["geometry"].get("complete_circle")]
    require(len(circles) == count + 1, "wrong source hole count")
    ordered = []
    for center, value in [*((c, diameter) for c in layout.holes), (_NEIGHBOR, _NEIGHBOR_DIAMETER)]:
        matches = [row for row in circles if math.dist(_point(row), center) < 1e-6]
        require(len(matches) == 1 and _near(2 * matches[0]["geometry"]["radius_mm"], value),
                "wrong hole location or diameter")
        ordered.append(matches[0]["references"])
    require(len({row["segment"] for row in ordered}) == len({row["contour"] for row in ordered}) == count + 1,
            "hole references collided")
    groups = info["material_profiles"]
    require(len(groups) == len({p["profile_id"] for p in groups}) == len({p["outer_contour_id"] for p in groups}) == 2,
            "expected two distinct material profiles")
    target = [p for p in groups if set(p["hole_contour_ids"]) == {row["contour"] for row in ordered[:-1]}]
    other = [p for p in groups if p["hole_contour_ids"] == [ordered[-1]["contour"]]]
    require(len(target) == len(other) == 1, "circles lack correct native region membership")
    target, other = target[0], other[0]
    for profile, expected_count, expected_area, perimeter in (
            (target, 4, width * height - count * math.pi * (diameter / 2)**2,
             2 * (width + height) + count * math.pi * diameter),
            (other, 3, 240 - math.pi * (_NEIGHBOR_DIAMETER / 2)**2,
             24 + 2 * math.hypot(12, 20) + math.pi * _NEIGHBOR_DIAMETER)):
        require(sum(row["references"]["contour"] == profile["outer_contour_id"] for row in rows) == expected_count
                and _near(profile["net_area_mm2"], expected_area)
                and _near(profile["perimeter_mm"], perimeter), "unexpected source region boundary")
    ids = [row["segment"] for row in ordered[:-1]]
    graph = info["circle_relations"]
    if driver_name is None:
        require(not graph, "baseline sketch already has circle relations")
    else:
        require(verify_graph(graph, ids, diameter, configuration) == driver_name,
                "diameter driver or equal-radius graph changed")
    return target, other, ids, ordered[-1]["segment"]


def check_body(metrics, observed, profile, layout=PAIR):
    """Check every face of the sole perforated rectangular solid."""
    area = profile["net_area_mm2"]
    left, bottom, right, top = layout.bounds
    side_x, side_y = (top - bottom) * _DEPTH, (right - left) * _DEPTH
    planes = {(-1, 0, 0): (left, side_x), (1, 0, 0): (right, side_x),
              (0, -1, 0): (bottom, side_y), (0, 1, 0): (top, side_y),
              (0, 0, -1): (0, area), (0, 0, 1): (_DEPTH, area)}
    circles = list(layout.holes)
    faces = observed["entities"]
    require(observed["body_count"] == 1 and observed["face_count"] == len(faces) == 6 + len(circles),
            "wrong complete solid face count")
    for face in faces:
        geometry, size = face["surface_geometry"], face["area_mm2"]
        require(geometry["available"] is True and geometry["coordinate_system"] == "part-model",
                "native body face geometry is unavailable")
        if face["surface_kind"] == "plane":
            plane = geometry["plane"]
            match = [n for n in planes if math.dist(n, plane["outward_normal"]) < 1e-8]
            require(len(match) == 1, "unexpected planar face")
            normal = match[0]
            position, expected_size = planes.pop(normal)
            axis = next(i for i, value in enumerate(normal) if value)
            require(_near(plane["point_mm"][axis], position) and _near(size, expected_size),
                    "wrong planar face position or area")
        else:
            require(face["surface_kind"] == "cylinder", "unexpected curved face")
            cylinder = geometry["cylinder"]
            axis = cylinder["axis_direction"]
            matches = [center for center in circles if math.dist(center, cylinder["axis_point_mm"][:2]) < 1e-6]
            require(len(matches) == 1 and min(math.dist(axis, (0, 0, 1)), math.dist(axis, (0, 0, -1))) < 1e-8
                    and _near(cylinder["radius_mm"], _FINAL / 2)
                    and _near(size, math.pi * _FINAL * _DEPTH), "wrong linked bore")
            circles.remove(matches[0])
    require(not planes and not circles, "missing selected solid boundary")
    require(metrics["solid_body_count"] == 1 and _near(metrics["volume_mm3"], area * _DEPTH)
            and _near(metrics["surface_area_mm2"], 2 * area + profile["perimeter_mm"] * _DEPTH),
            "wrong selected solid volume or surface area")
    return dict(face_count=len(faces), hole_count=len(layout.holes), volume_mm3=metrics["volume_mm3"], area_mm2=metrics["surface_area_mm2"])


def saved_driver(previous, path, title):
    """Save As changes only the document qualifier on the native dimension."""
    name = previous["driver_name"]
    old_title, sketch = previous["created_title"], previous["sketch_name"]
    require(old_title and sketch and "@" not in old_title and "@" not in sketch
            and title in (path.name, path.stem) and "@" not in path.stem
            and name == f"D1@{sketch}@{old_title}.Part", "unexpected original driver or saved title")
    return f"D1@{sketch}@{path.stem}.Part"


def run_stage(client, path, expected_sha=None, record=None, *, previous=None, batch_profile=False, batch_edit=False,
              batch_save=False, layout=PAIR, batch_reader=None, batch_reader_pid=None):
    """Write a fresh linked-hole fixture or inspect its saved copy on an empty host."""
    require(not batch_save or (batch_edit and previous is None), "save requires the edit writer")
    require(batch_reader is None or batch_save, "verification requires a terminal save")
    require(batch_reader_pid is None or batch_reader is not None, "missing reader")
    require(not (batch_edit and batch_profile), "select only one batch route")
    path = Path(path)
    require(path.is_absolute() and path.suffix.lower() == ".sldprt", "absolute SLDPRT path required")
    reader = previous is not None
    if reader:
        sha256 = previous["sha256"]
        require((expected_sha is None or expected_sha == sha256) and digest(path) == sha256, "wrong saved copy")
    else:
        require(expected_sha is None and path.parent.is_dir() and not path.exists() and not path.is_symlink(),
                "writer needs a new output path")
    doc = client.document

    def call(method, *, refusal=None, **params):
        response = method(**params)
        if record:
            record(sdk_input=params, expected_error=refusal, sdk=response.raw)
        require(not response.replayed, "unexpected replay")
        if refusal:
            detail = response.result
            require(not response.success and detail and detail["ok"] is False
                    and detail["error"]["type"] == refusal
                    and detail["attempted"] is detail["may_have_changed"] is detail["setter_attempted"] is False
                    and detail["added_pairs"] == 0 and not detail["cleanup_errors"]
                    and detail["document"] == desc, "refusal did not prove zero write and unchanged document")
            return None
        return response.require_result()

    require(call(doc.list)["count"] == 0, "expected empty host")
    if reader:
        opened = call(doc.open, path=str(path), mode="resolved", read_only=True, configuration="")
        mode = opened["open_mode"]
        desc = opened["document"]
        require(mode["actual_read_only"] is True and mode["actual"] == "resolved"
                and mode["view_only"] is False and desc["modified"] is False
                and Path(desc["path"]) == path, "unexpected actual open mode")
    else:
        desc = call(doc.create, type="part")["document"]
        require(desc["path"] == "" and desc["modified"] is False, "expected blank unsaved part")
    require(desc["active"] is True and desc["type"] == 1, "expected active part")
    ctx = dict(document_id=desc["document_id"], expected_update_stamp=desc["update_stamp"])

    def read(method, **params):
        result = call(method, **params, **ctx)
        require(result["document"] == desc and result["session_id"] == client.session_id, "read changed state")
        return result

    lease = {}

    def advance(result, *, changed):
        nonlocal desc
        desc = result["document"]
        require(desc["document_id"] == ctx["document_id"] and desc["active"] is True
                and desc["modified"] is True and desc["path"] == (str(path) if batch_save else "")
                and (not changed or desc["update_stamp"] != ctx["expected_update_stamp"]),
                "unexpected edited part state")
        ctx["expected_update_stamp"] = desc["update_stamp"]

    if reader:
        listed = read(client.sketch.list)
        require(listed["count"] == len(listed["sketches"]) == 1, "expected one saved source sketch")
        sketch, = listed["sketches"]
        require(sketch["absorbed"] is True and sketch["owner"]["name"] == previous["feature_name"]
                and sketch["name"] == previous["sketch_name"] and sketch["sketch_id"] != previous["sketch_id"],
                "wrong saved sketch")
        created_title = previous["created_title"]
        driver_name = saved_driver(previous, path, desc["title"])
        configuration = previous["configuration"]
    else:
        created_title = desc["title"]
        held = call(doc.lease.acquire, document_id=ctx["document_id"], ttl_seconds=240)["lease"]
        require(held["session_id"] == client.session_id and held["document_id"] == ctx["document_id"]
                and held["expires_in_seconds"] > 0, "wrong or expired lease")
        lease = dict(lease_id=held["lease_id"])
        if batch_save:
            initial_save = call(doc.save_as, output=str(path), **ctx, **lease)
            desc = initial_save["document"]
            require(initial_save["api_saved"] is True and initial_save["save_errors"] == initial_save["save_warnings"] == 0
                    and desc["document_id"] == ctx["document_id"] and desc["modified"] is False
                    and Path(desc["path"]) == path and desc["title"] in (path.name, path.stem), "initial save failed")
            ctx["expected_update_stamp"] = desc["update_stamp"]
            created_title = path.stem
            initial_sha = digest(path)
        loops = fixture(layout)
        created = call(client.sketch.loops, plane="front", loops=loops, **ctx, **lease)
        require(created["plane"] == "front" and not created["editing"]
                and created["dimensions"]["loops"] == loops and created["geometry_verification"]["passed"] is True
                and created["geometry_verification"]["native_closed"] is True, "fixture sketch creation failed")
        advance(created, changed=False)
        sketch = created["sketch"]
        require(sketch["dimensions_created"] is False, "fixture unexpectedly created dimensions")
        driver_name = configuration = None

    sketch_id = sketch["sketch_id"]

    def inspect(diameter):
        result = read(client.sketch.inspect, sketch_id=sketch_id, material_profiles=True,
                      circle_relations=True, max_segments=256)
        require(result["sketch"]["sketch_id"] == sketch_id and result["sketch"]["absorbed"] is reader,
                "wrong inspected source sketch")
        return check_sketch(result, diameter, configuration=configuration, driver_name=driver_name, layout=layout)

    if reader:
        profile, other, ids, neighbor_id = inspect(_FINAL)
        require({profile["profile_id"], other["profile_id"]}.isdisjoint(previous["profile_ids"])
                and set([*ids, neighbor_id]).isdisjoint(previous["segment_ids"]),
                "reopened sketch reused writer references")
        feature_name = previous["feature_name"]
    else:
        profile, other, ids, neighbor_id = initial = inspect(_INITIAL)
        link = client.sketch.link_diameter

        def edit(mode, selection, tokens, old, new, *, refusal=None):
            return call(link, sketch_id=sketch_id, profile_id=selection, segment_ids=tokens,
                        mode=mode, from_mm=old, diameter_mm=new, refusal=refusal, **ctx, **lease)

        def refusal(selection, tokens, diameter=_LINKED):
            edit("create", selection, tokens, _INITIAL, diameter, refusal="ValueError")
            require(inspect(_INITIAL) == initial, "rejected request changed source sketch")

        refusal(other["profile_id"], ids)
        refusal(profile["profile_id"], [ids[0], neighbor_id])
        refusal(profile["profile_id"], ids, 9)
        created_group = edit("create", profile["profile_id"], ids, _INITIAL, _LINKED)
        _check_link(created_group, sketch_id, profile, ids, "create", _INITIAL, _LINKED, layout)
        driver_name, configuration = created_group["native_name"], created_group["configuration"]
        advance(created_group, changed=True)
        old_id = profile["profile_id"]
        profile, other, ids, neighbor_id = linked = inspect(_LINKED)
        require(profile["profile_id"] != old_id, "edit reused the prior profile ID")
        edit("set", old_id, ids, _LINKED, _FINAL, refusal="ProfileReferenceStale")
        require(inspect(_LINKED) == linked, "stale profile refusal changed source sketch")
        if batch_edit:
            from swcli.sdk import parse_batch_plan

            def edit_at(x, y):
                def ref(step):
                    return {"$ref": dict(step=step, field="material_profiles", point_mm=dict(x=x, y=y))}

                check = dict(operation="sketch.inspect", parameters=dict(
                    sketch_id=sketch_id, material_profiles=True, circle_relations=True))
                plan = [check, dict(operation="sketch.link-diameter", parameters=dict(
                            sketch_id=sketch_id, mode="set", from_mm=_LINKED, diameter_mm=_FINAL,
                            profile_id=ref(1), segment_ids={"$ref": dict(step=1, field="profile.holes", count=len(layout.holes))})),
                        check, dict(operation="feature.extrude-profile", parameters=dict(
                            sketch_id=sketch_id, profile_id=ref(3), depth_mm=_DEPTH))]
                if batch_save:
                    plan.append(dict(operation="document.save", parameters={}))
                readers = {}
                if batch_reader is not None:
                    plan.append(dict(operation="batch.verify-reopen"))
                    readers["reader"] = batch_reader
                    readers["reader_pid"] = batch_reader_pid
                results = client.execute_batch(parse_batch_plan(plan), **ctx, **lease, **readers)
                if record:
                    record(profile_plan=plan, steps=[dict(status=r.status, error=str(r.error),
                           response=r.response.raw if r.response is not None else None,
                           verification=getattr(r, "verification", None)) for r in results])
                require(results[0].status == "succeeded" and results[0].response.require_result()["document"] == desc,
                        "first inspection changed document")
                return results

            # The initial material point would fall inside a larger hole.
            x, y = layout.holes[0]
            blocked = edit_at(x + 2.25, y)
            require(all(r.status == "not_executed" and r.response is None for r in blocked[1:])
                    and "cover the material point" in str(blocked[1].error), "unsafe point reached edit")
            require(inspect(_LINKED) == linked, "rejected plan changed sketch")
            if batch_save:
                require(digest(path) == initial_sha, "blocked plan saved the part")
            results = edit_at(*layout.material)
            require(all(r.status == "succeeded" for r in results), "profile edit plan failed")
            changed, refresh, extruded = [r.response.require_result() for r in results[1:4]]
        else:
            changed = edit("set", profile["profile_id"], ids, _LINKED, _FINAL)
        _check_link(changed, sketch_id, profile, ids, "set", _LINKED, _FINAL, layout)
        require(changed["native_name"] == driver_name and changed["configuration"] == configuration,
                "set changed the existing diameter driver")
        advance(changed, changed=True)
        if batch_edit:
            require(refresh["document"] == desc and refresh["sketch"]["sketch_id"] == sketch_id,
                    "stale inspection after editing")
            profile, other, ids, neighbor_id = check_sketch(
                refresh, _FINAL, configuration=configuration, driver_name=driver_name, layout=layout)
        else:
            profile, other, ids, neighbor_id = inspect(_FINAL)
        if batch_profile:
            from swcli.sdk import parse_batch_plan

            def batch_at(x, y):
                ref = dict(step=1, field="material_profiles", point_mm=dict(x=x, y=y))
                plan = [dict(operation="sketch.inspect", parameters=dict(
                            sketch_id=sketch_id, material_profiles=True)),
                        dict(operation="feature.extrude-profile", parameters=dict(
                            sketch_id=sketch_id, depth_mm=_DEPTH, profile_id={"$ref": ref}))]
                first, second = client.execute_batch(parse_batch_plan(plan), **ctx, **lease)
                if record:
                    record(profile_plan=plan, steps=[dict(status=r.status, error=str(r.error),
                           response=r.response.raw if r.response is not None else None) for r in (first, second)])
                require(first.status == "succeeded" and first.response.require_result()["document"] == desc,
                        "inspection did not preserve the current document")
                return second

            blocked = batch_at(*layout.holes[0])
            require(blocked.status == "not_executed" and blocked.response is None
                    and "strictly inside" in str(blocked.error), "hole center did not block the extrusion")
            require(inspect(_FINAL) == (profile, other, ids, neighbor_id), "blocked plan changed the sketch")
            selected = batch_at(*layout.material)
            require(selected.status == "succeeded", f"material selection failed: {selected.error}")
            extruded = selected.response.require_result()
        elif not batch_edit:
            extruded = call(client.feature.extrude_profile, sketch_id=sketch_id, profile_id=profile["profile_id"],
                            depth_mm=_DEPTH, reverse=False, **ctx, **lease)
        require(extruded["profile"] == profile and extruded["sketch_id"] == sketch_id
                and extruded["plane"] == "front" and extruded["reverse"] is False
                and extruded["depth_mm"] == _DEPTH and extruded["rebuilt"] is True
                and all(extruded["mutation"][key] is True for key in
                        ("attempted", "creation_returned", "may_have_changed")), "extrusion receipt differs")
        feature_name = extruded["feature"]["name"]
        require(feature_name, "missing extrusion feature name")
        advance(extruded, changed=True)
        if batch_save:
            saved = results[4].response.require_result()
            after = saved["document_after"]
            require(saved["document"] == desc and saved["api_saved"] is True
                    and saved["save_errors"] == saved["save_warnings"] == 0 and after["modified"] is False
                    and Path(after["path"]) == path and digest(path) != initial_sha, "batch save differs")
            if batch_reader is not None:
                verified = results[5].verification
                require(verified["stage"] == "complete" and verified["reader_closed"]
                        and verified["reader_pid"] != verified["writer_pid"]
                        and verified["sha256"] == digest(path)
                        and len(verified["geometry"]["holes"]) == len(layout.holes)
                        and all(_near(h["diameter_mm"], _FINAL) for h in verified["geometry"]["holes"]),
                        "independent verification differs")
            ctx["expected_update_stamp"] = after["update_stamp"]
            desc = dict(desc, modified=False, update_stamp=after["update_stamp"])

    geometry = check_body(read(doc.measure)["metrics"], read(client.entity.list, kind="face"), profile, layout)
    if reader:
        require(all(_near(geometry[key], previous["geometry"][key]) for key in geometry), "reopen geometry differs")
    else:
        _check_proof(extruded["geometry_verification"], geometry)
        if not batch_save:
            require(not path.exists() and not path.is_symlink(), "output appeared during writer stage")
            saved = call(doc.save_as, output=str(path), **ctx, **lease)
            after = saved["document"]
            require(saved["api_saved"] is True and saved["save_errors"] == saved["save_warnings"] == 0
                    and after["document_id"] == ctx["document_id"] and after["modified"] is False
                    and Path(after["path"]) == path, "save verification failed")
            ctx["expected_update_stamp"] = after["update_stamp"]
        sha256 = digest(path)

    closed = call(doc.close, **ctx, **lease)
    require(closed["closed"] is True and call(doc.list)["count"] == 0 and digest(path) == sha256,
            "closed document or saved bytes differ")
    receipt = dict(sha256=sha256, sketch_id=sketch_id, sketch_name=sketch["name"], feature_name=feature_name,
                   profile_ids=[profile["profile_id"], other["profile_id"]], segment_ids=[*ids, neighbor_id],
                   geometry=geometry, driver_name=driver_name, created_title=created_title, configuration=configuration)
    if record:
        record(**{"profile_diameters_read" if reader else "profile_diameters_saved": receipt})
    return receipt


def _check_link(result, sketch_id, profile, ids, mode, old, new, layout=PAIR):
    actual = result["segment_ids"]
    positions = dict(zip(ids, layout.holes))
    require(result["sketch_id"] == sketch_id and result["profile_id"] == profile["profile_id"]
            and len(actual) == len(ids) and set(actual) == set(ids) and actual[0] == ids[0]
            and result["mode"] == mode and result["from_mm"] == old and result["diameter_mm"] == new
            and result["attempted"] is result["may_have_changed"] is result["setter_attempted"] is True
            and result["rebuilt"] is True and not result["cleanup_errors"]
            and result["added_pairs"] == (len(ids) - 1 if mode == "create" else 0)
            and len(result["centers_mm"]) == len(result["diameters_mm"]) == len(layout.holes)
            and all(math.dist(center, positions[token]) < 1e-6 for center, token in zip(result["centers_mm"], actual))
            and all(_near(value, new) for value in result["diameters_mm"]), "wrong linked diameter receipt")
