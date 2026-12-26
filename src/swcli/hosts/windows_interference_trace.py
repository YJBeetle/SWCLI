"""Attribute the part-space witness, never infer native equality with a temporary copy."""
import hashlib
import math

from ..interference_trace import MAX_PROJECTIONS, TOL_MM, area_matches
from ..scan_preflight import MAX_FACES
from .windows import _com_value as read, _dispatch
from .windows_closest_points import sample_witness
from .windows_entity_observation import _identical, _integer, _sequence
from .windows_entity_references import capture_and_resolve
from .windows_feature_inspection import _types


def _same(app, a, b):
    forward = _identical(app, a, b)
    if forward != _identical(app, b, a):
        raise ValueError("asymmetric native identity")
    return forward


def _reference(app, extension, entity):
    raw, resolved = capture_and_resolve(app, extension, entity)
    if not _same(app, resolved, entity):
        raise ValueError("source reference differs")
    return hashlib.sha256(raw).hexdigest()


def _feature(app, extension, face, feature):
    reference = _reference(app, extension, feature)
    count = _integer(read(feature, "GetFaceCount"), "feature face count")
    if not 1 <= count <= MAX_FACES:
        raise ValueError("feature face count outside supported range")
    owned = _sequence(read(feature, "GetFaces"), "feature faces")
    if len(owned) != count or sum(_same(app, face, f) for f in owned) != 1:
        raise ValueError("source feature does not own face exactly once")
    displayed, underlying = _types(feature)
    name = read(feature, "Name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("missing source feature name")
    return dict(feature_name=name, feature_type=displayed, underlying_type=underlying,
                feature_reference_sha256=reference)


class SourceTrace:
    """One scan, owning worker only. Never carry face interfaces across scans."""
    def __init__(self, app):
        self.app = app
        self.bindings = {}
        self.remaining = MAX_PROJECTIONS

    def observe(self, index, item, census, modified, observation):
        facts = item.facts
        state = facts["state"]
        row = dict(component=facts["name"], configuration=facts.get("instance_configuration", state["configuration"]),
                   component_reference_sha256=facts["reference_sha256"], source_configuration=state["configuration"],
                   source_update_stamp=state["update_stamp"], status="untraceable")
        if row["configuration"] != row["source_configuration"]:
            return dict(row, reason="inactive_configuration")
        if modified:
            return dict(row, reason="assembly_modified_body")
        body, = census
        if len(body.faces) > self.remaining:
            return dict(row, reason="projection_limit")
        self.remaining -= len(body.faces)
        stage = "projection"
        try:
            # Each trimmed source face is sampled. A missing candidate, edge
            # tie or near miss must never be replaced by a nearest face guess.
            hit, = sample_witness(census, [observation["part_point_mm"]], self.bindings, index)
            if hit["distance_mm"] > TOL_MM:
                return dict(row, reason="off_surface")
            if hit["tied_faces"] != 1:
                return dict(row, reason="ambiguous")
            stage = "source_face"
            face = _dispatch(body.faces[hit["face_index"]])
            if not _same(self.app, read(face, "GetBody"), body.body):
                raise ValueError("foreign source body")
            area = read(face, "GetArea")
            if type(area) is not float or not math.isfinite(area) or area <= 0:
                raise ValueError("source face area unavailable")
            if not area_matches(area*1e6, observation["area_mm2"]):
                return dict(row, reason="area_mismatch")
            extension = read(item.source, "Extension")
            reference = _reference(self.app, extension, face)
            stage = "source_feature"
            feature = read(face, "GetFeature")
            if feature is None:
                return dict(row, reason="no_owner")
            owner = _feature(self.app, extension, face, _dispatch(feature))
            return dict(row, status="source_witness", reason="unique_point_and_area",
                        source_point_mm=hit["point_mm"], distance_mm=hit["distance_mm"],
                        face_index=hit["face_index"], face_reference_sha256=reference,
                        source_area_mm2=area*1e6, **owner)
        except Exception as exc:
            # The host still rechecks all documents, source chains, placements,
            # selections and mass properties even when attribution is unavailable.
            self.bindings.clear()
            return dict(row, status="unknown", reason=stage, error=dict(type=type(exc).__name__, message=str(exc)))
