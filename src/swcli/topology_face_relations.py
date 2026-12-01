"""Portable proof for bounded planar rectangle partitions."""

from dataclasses import dataclass
from typing import Optional, Tuple


@dataclass(frozen=True)
class FaceScope:
    document_path: str
    configuration: str
    body_identity: str
    # Each segment binds an occurrence to its referenced configuration.
    occurrence_path: Tuple[Tuple[str, str], ...] = ()


@dataclass(frozen=True)
class PlanarFace:
    identity: str
    scope: FaceScope
    # Axis, coordinate and outward normal sign on the same exact grid as bounds.
    plane: Tuple[str, int, int]
    bounds: Tuple[int, int, int, int]


class FaceRelationRejected(ValueError):
    """The supplied face correspondence cannot be proven."""


def _area(bounds):
    left, bottom, right, top = bounds
    return (right - left) * (top - bottom)


def _overlap(first, second):
    return (max(first[0], second[0]) < min(first[2], second[2])
            and max(first[1], second[1]) < min(first[3], second[3]))


def _contains(bounds, point):
    return bounds[0] < point[0] < bounds[2] and bounds[1] < point[1] < bounds[3]


def prove_face_rebind(
    source: PlanarFace,
    target_faces: Tuple[PlanarFace, ...],
    witness: Tuple[int, int],
    *,
    removed_bounds: Optional[Tuple[int, int, int, int]] = None,
) -> dict:
    """Prove a split within an already established topology scope."""
    if not 1 <= len(target_faces) <= 64:
        raise FaceRelationRejected("partition face census is empty or exceeds 64 faces")
    if len(witness) != 2 or any(type(value) is not int for value in witness):
        raise FaceRelationRejected("witness must be an exact grid point")
    for face in (source, *target_faces):
        axis, coordinate, normal = face.plane
        if (axis not in ("x", "y", "z") or type(coordinate) is not int
                or type(normal) is not int or normal not in (-1, 1)
                or face.scope != source.scope or face.plane != source.plane):
            raise FaceRelationRejected("face scope or oriented plane differs")
        if not face.identity:
            raise FaceRelationRejected("face identity is missing")
        _validate_bounds(face.bounds)
    if not _contains(source.bounds, witness):
        raise FaceRelationRejected("witness is outside the whole face interior")
    if len({face.identity for face in target_faces}) != len(target_faces):
        raise FaceRelationRejected("partition face census contains duplicate identities")

    partition = [face.bounds for face in target_faces]
    if removed_bounds is not None:
        _validate_bounds(removed_bounds)
        partition.append(removed_bounds)
    for index, bounds in enumerate(partition):
        if (bounds[0] < source.bounds[0] or bounds[1] < source.bounds[1]
                or bounds[2] > source.bounds[2] or bounds[3] > source.bounds[3]
                or any(_overlap(bounds, other) for other in partition[:index])):
            raise FaceRelationRejected("partition extends outside the source or overlaps")
    if len(target_faces) < 2 or sum(map(_area, partition)) != _area(source.bounds):
        raise FaceRelationRejected("partition does not cover the whole face")

    matches = [face.identity for face in target_faces if _contains(face.bounds, witness)]
    if len(matches) != 1:
        raise FaceRelationRejected("witness does not identify one partition face interior")

    return {
        "relation": "split",
        "scope": {
            "document_path": source.scope.document_path,
            "configuration": source.scope.configuration,
            "body_identity": source.scope.body_identity,
            "occurrence_path": [list(segment) for segment in source.scope.occurrence_path],
        },
        "plane": list(source.plane),
        "source": {"identity": source.identity, "bounds": list(source.bounds)},
        "targets": [{"identity": face.identity, "bounds": list(face.bounds)}
                    for face in target_faces],
        "removed_bounds": list(removed_bounds) if removed_bounds is not None else None,
        "witness": list(witness),
        "target_identity": matches[0],
    }


def _validate_bounds(bounds):
    if (len(bounds) != 4 or any(type(value) is not int for value in bounds)
            or bounds[0] >= bounds[2] or bounds[1] >= bounds[3]):
        raise FaceRelationRejected("face bounds must form an exact grid rectangle")


def prove_face_merge(
    source_faces: Tuple[PlanarFace, ...],
    target: PlanarFace,
    witness: Tuple[int, int],
    *,
    restored_bounds: Optional[Tuple[int, int, int, int]] = None,
) -> dict:
    """Prove the inverse partition and identify the old face at the witness."""
    partition = prove_face_rebind(target, source_faces, witness, removed_bounds=restored_bounds)
    return {
        "relation": "merge",
        "scope": partition["scope"],
        "plane": partition["plane"],
        "sources": partition["targets"],
        "target": partition["source"],
        "restored_bounds": partition["removed_bounds"],
        "witness": partition["witness"],
        "source_identity": partition["target_identity"],
        "target_identity": target.identity,
    }
