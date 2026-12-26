"""Public SDK only. Supply a fresh host for each phase and copy both writer files to read."""
from hashlib import sha256
import json
import math
from pathlib import Path
from uuid import uuid4

from swcli.sdk import Client


def require(ok, msg):
    if not ok:
        raise RuntimeError(msg)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


# Pick horizontal edges by both endpoints, then use only the live IDs.
CORNERS = ((-13, 0), (13, 0), (13, 12), (-13, 12))


def edge_id(rows, corner):
    ids = []
    for row in rows:
        if row["curve_kind"] != "line":
            continue
        ends = sorted(row["parameter_data"][key] for key in ("start_point_mm", "end_point_mm"))
        if all(math.dist(point, (x, *corner)) < 1e-5 for point, x in zip(ends, (-18, 18))):
            ids.append(row["entity_id"])
    require(len(ids) == 1, "missing or ambiguous horizontal stock edge")
    return ids[0]


def geometry(result, faces, corners, radius):
    require(len(result["after"]["edges"]) == len(corners), "wrong number of selected edges")
    volume = 36 * (26*12 - len(corners)*(1-math.pi/4)*radius**2)
    require(abs(result["after_volume_mm3"] - volume) < 1e-4, "wrong solid volume")
    expected = sorted((math.copysign(13-radius, y), radius if z == 0 else 12-radius) for y, z in corners)
    cylinders = [row["surface_geometry"]["cylinder"] for row in faces if row["surface_kind"] == "cylinder"]
    require(len(cylinders) == len(expected) and len(faces) == 6 + len(cylinders)
            and sum(row["surface_kind"] == "plane" for row in faces) == 6, "unexpected face layout")
    for cylinder in cylinders:
        require(abs(abs(cylinder["axis_direction"][0])-1) < 1e-9
                and abs(cylinder["radius_mm"]-radius) < 1e-6, "wrong cylinder axis or radius")
        point = cylinder["axis_point_mm"][1:]
        matches = [center for center in expected if math.dist(center, point) < 1e-5]
        require(len(matches) == 1, "unexpected fillet position")
        expected.remove(matches[0])


def chain_seed(rows):
    matches = []
    for row in rows:
        if row["curve_kind"] == "line":
            ends = sorted(row["parameter_data"][key] for key in ("start_point_mm", "end_point_mm"))
            if all(math.dist(p, (18, 13, z)) < 1e-5 for p, z in zip(ends, (1.15, 10.85))):
                matches.append(row["entity_id"])
    require(len(matches) == 1, "missing or ambiguous tangent chain seed")
    return matches[0]


def chain_geometry(result, faces):
    # At the +X end the inset is d = r - sqrt(r² - x²) over the last r mm.
    # The convex rounded rectangle loses P*d - pi*d² at that section.
    r, R = .65, 1.15
    perimeter = 2*(26+12) - (8-2*math.pi)*R
    loss = perimeter*r*r*(1-math.pi/4) - math.pi*r**3*(5/3-math.pi/2)
    stock = 36*(26*12 - (4-math.pi)*R**2)
    require(len(result["after"]["edges"]) == 1 and result["after"]["tangent_propagation"] is True
            and abs(result["after_volume_mm3"] - (stock-loss)) < 1e-4, "propagated volume or seed differs")
    expected = [(1, r), (1, 12-r), (2, -13+r), (2, 13-r)]
    for face in faces:
        if face["surface_kind"] != "cylinder":
            continue
        cylinder = face["surface_geometry"]["cylinder"]
        if abs(cylinder["radius_mm"]-r) > 1e-6:
            continue
        point = cylinder["axis_point_mm"]
        hits = [(axis, v) for axis, v in expected
                if abs(abs(cylinder["axis_direction"][axis])-1) < 1e-9
                and abs(point[0]-(18-r)) < 1e-5 and abs(point[3-axis]-v) < 1e-5]
        require(len(hits) == 1, "unexpected tangent chain cylinder")
        expected.remove(hits[0])
    require(not expected, "incomplete tangent propagation")


def run(mode, endpoint, base, record):
    require(mode in ("write", "read", "tangent-write", "tangent-read")
            and base.is_absolute() and base.is_dir(), "invalid phase or base")
    tangent = mode.startswith("tangent-")
    stem = "fillet-tangent-130" if tangent else "fillet-130"
    path = base / (stem + ".SLDPRT")
    proof = base / (stem + ".json")
    require(not path.is_symlink() and not proof.is_symlink(), "symlinks forbidden")
    if mode.endswith("read"):
        saved = json.loads(proof.read_text(encoding="utf-8"))
        require(digest(path) == saved["sha256"], "input SHA mismatch")
    else:
        require(not path.exists() and not proof.exists(), "refuse existing output")
    client = Client(endpoint=endpoint, session_id="fillet-130-"+str(uuid4()))

    def call(operation, **args):
        rid = str(uuid4())
        namespace, *parts = operation.replace("-", "_").split(".")
        method = getattr(client, namespace)
        for part in parts:
            method = getattr(method, part)
        record(phase=mode, request=dict(operation=operation, arguments=args, session_id=client.session_id, request_id=rid))
        try:
            reply = method(request_id=rid, **args)
        except Exception as exc:
            record(phase=mode, request_id=rid, response=getattr(exc, "raw", None), error=str(exc))
            raise
        record(phase=mode, response=dict(reply.raw))
        result = reply.require_result()
        require(reply.request_id == rid and result["ok"] is True, "SDK refusal or request mismatch")
        return result

    require(call("document.list")["count"] == 0, "host not empty")
    if mode.endswith("write"):
        doc = call("document.create", type="part")["document"]
    else:
        opened = call("document.open", path=str(path), mode="resolved", read_only=True)
        doc, actual = opened["document"], opened["open_mode"]
        require(actual["actual"] == "resolved" and actual["actual_read_only"] is True
                and actual["view_only"] is False and doc["modified"] is False and Path(doc["path"]) == path,
                "reader requires clean resolved read-only copy")
    require(doc["type"] == 1 and doc["active"] is True, "unexpected active part")
    ctx = dict(document_id=doc["document_id"], expected_update_stamp=doc["update_stamp"])
    lease = call("document.lease.acquire", document_id=ctx["document_id"], ttl_seconds=600)["lease"]["lease_id"]

    def change(op, **params):
        response = call(op, **params, lease_id=lease, **ctx)
        state = response["document"]
        require(state["document_id"] == ctx["document_id"] and state["active"] is True, "part changed")
        ctx["expected_update_stamp"] = state["update_stamp"]
        return response

    def entities(kind):
        return call("entity.list", kind=kind, **ctx)["entities"]

    if mode.endswith("write"):
        rectangle = change("sketch.rectangle", plane="front", width_mm=36, height_mm=26)
        change("feature.extrude", sketch_id=rectangle["sketch"]["sketch_id"], depth_mm=12)
        rows = entities("edge")
        corners = CORNERS if tangent else CORNERS[:3]
        created = change("feature.fillet-edges", mode="create", radius_mm=1.15, tangent_propagation=False,
                         add_entity_ids=[edge_id(rows, corner) for corner in corners])
        geometry(created, entities("face"), corners, 1.15)
        if tangent:
            seed = chain_seed(entities("edge"))
            edited = change("feature.fillet-edges", mode="create", add_entity_ids=[seed],
                            tangent_propagation=True, radius_mm=.65)
            chain_geometry(edited, entities("face"))
        else:
            added = edge_id(entities("edge"), CORNERS[3])
            edited = change("feature.fillet-edges", mode="edit", feature_id=created["feature_id"],
                            expected=created["after"], remove_references=[created["after"]["edges"][0]],
                            add_entity_ids=[added], tangent_propagation=True, radius_mm=.65)
            geometry(edited, entities("face"), CORNERS[1:], .65)
        require(not path.exists() and not path.is_symlink(), "output appeared")
        written = change("document.save-as", output=str(path))
        require(written["api_saved"] is True and written["save_errors"] == written["save_warnings"] == 0
                and written["document"]["modified"] is False and Path(written["document"]["path"]) == path,
                "save-as did not produce a clean file")
        saved = dict(sha256=digest(path), expected=edited["after"])
        if tangent:
            fillets = call("feature.list", fillets=True, **ctx)["features"]
            matches = [f for f in fillets if f["feature_id"] == edited["feature_id"]]
            require(len(fillets) == 2 and len(matches) == 1, "missing created tangent fillet")
            saved["feature_name"] = matches[0]["name"]
    else:
        features = call("feature.list", fillets=True, **ctx)["features"]
        if tangent:
            require(len(features) == 2, "expected two fillets")
            # Only use the name to find a candidate. The host must then verify
            # the original feature and edge references by native identity.
            features = [f for f in features if f["name"] == saved["feature_name"]]
        require(len(features) == 1, "expected exactly one matching fillet")
        inspected = change("feature.fillet-edges", mode="inspect", feature_id=features[0]["feature_id"],
                           expected=saved["expected"])
        require(inspected["document"]["modified"] is False and inspected["after"] == saved["expected"]
                and inspected["after"]["tangent_propagation"] is True, "reopened definition differs")
        if tangent:
            chain_geometry(inspected, entities("face"))
        else:
            geometry(inspected, entities("face"), CORNERS[1:], .65)
    closed = call("document.close", lease_id=lease, **ctx)
    require(closed["closed"] is True and closed["document"]["document_id"] == ctx["document_id"]
            and call("document.list")["count"] == 0 and digest(path) == saved["sha256"], "cleanup or SHA mismatch")
    if mode.endswith("write"):
        with proof.open("x", encoding="utf-8") as out:
            json.dump(saved, out, ensure_ascii=False)
    record(phase=mode, verified=saved)
    return saved
