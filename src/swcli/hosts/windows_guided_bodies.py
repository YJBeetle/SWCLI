"""Rebind a guided cut after a rebuild without relying on body order or volume."""
from ..guided_loft import require
from ..multibody_reference_contracts import MAX_MEMBERS
from .windows import _com_value as read, _dispatch
from .windows_entity_observation import _sequence
from .windows_loft_scope import objects, same
from .windows_multibody_references import BodyCensus, _members, _resolve, compare_census


def _matrix(app, prior, live, phase):
    order = []
    for i, body in enumerate(prior):
        matches = []
        for j, other in enumerate(live):
            pair = app.IsSame(body, other), app.IsSame(other, body)
            require(all(type(x) is int for x in pair) and pair in ((0, 0), (1, 1)),
                    f"{phase} body[{i},{j}] IsSame={pair!r}")
            if pair == (1, 1):
                matches.append(j)
        require(len(matches) <= 1, f"{phase} body[{i}] ambiguous matches={matches}")
        order.append(matches[0] if matches else -1)
    hits = [i for i in order if i != -1]
    require(len(hits) == len(set(hits)), f"{phase} duplicate solid order={order}")
    return order


def _control_topology(app, extension, stored, body):
    faces = _members(app, body, "Face", MAX_MEMBERS)
    edges = _members(app, body, "Edge", MAX_MEMBERS)
    # Check every pre-cut face and edge, even if counts and mass did not change.
    compare_census(app, extension, [stored], [BodyCensus(body, faces, edges)], bidirectional=True)
    return len(faces), len(edges)


def bind_after_cut(app, doc, feature, originals, index, snapshot, phase, result):
    """Only an explicitly unmatched old handle may follow its native persistent reference."""
    live = objects(doc.GetBodies2(0, False), phase + " solids", len(originals))
    direct = _matrix(app, originals, live, phase)
    order = direct
    controls = []
    if snapshot is not None:
        extension = read(doc, "Extension")
        try:
            fresh = [_resolve(extension, row["body"]) for row in snapshot["bodies"]]
            order = _matrix(app, fresh, live, phase + " resolved")
        except Exception as exc:
            raise ValueError(f"{phase} direct={direct}, persistent binding failed: {exc}") from exc
        require(all(a == -1 or a == b for a, b in zip(direct, order)),
                f"{phase} contradictory solid binding direct={direct}, resolved={order}")
    require(sorted(order) == list(range(len(originals))),
            f"{phase} incomplete solid binding direct={direct}, "
            f"resolved={order if snapshot is not None else 'not-attempted'}")
    bodies = [live[i] for i in order]
    if snapshot is not None:
        for i, body in enumerate(bodies):
            if i != index:
                try:
                    controls.append(_control_topology(app, extension, snapshot["bodies"][i], body))
                except Exception as exc:
                    raise ValueError(f"{phase} control[{i}] direct={direct}, resolved={order}: {exc}") from exc
    faces = _sequence(read(feature, "GetFaces"), "loft cut faces")
    require(faces, f"{phase} no loft cut faces")
    for i, face in enumerate(faces):
        owner = read(_dispatch(face), "GetBody")
        matches = [j for j, body in enumerate(bodies) if same(app, owner, body)]
        require(matches == [index], f"{phase} cut face[{i}] belongs to {matches}, expected [{index}]")
    if phase == "released":
        require(result["target_identity"][0]["cut_faces"] == len(faces), "cut face count changed on release")
    result.setdefault("target_identity", []).append(dict(
        phase=phase, direct=direct, order=order, cut_faces=len(faces),
        control_faces=[row[0] for row in controls], control_edges=[row[1] for row in controls]))
    return bodies
