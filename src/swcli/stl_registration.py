"""Explicit rigid registration between an STL frame and a model frame."""

from __future__ import annotations

import math
from dataclasses import dataclass

from .stl_samples import Point, StlMesh, _dot, _normal, _query_point, _sub

Rotation = tuple[Point, Point, Point]
_ROTATION_TOLERANCE = 1e-10


@dataclass(frozen=True)
class StlRegistration:
    """Row-major right-handed rotation and a translation in millimetres.

    The forward convention is model_mm = rotation @ stl_mm + translation_mm.
    STL coordinates must already be converted to millimetres by read_stl.
    """

    rotation: Rotation
    translation_mm: Point

    def __post_init__(self):
        if not isinstance(self.rotation, (list, tuple)) or len(self.rotation) != 3:
            raise ValueError("rotation must have three rows")
        rotation = tuple(_query_point(row) for row in self.rotation)
        if any(
            not math.isclose(_dot(row, other), float(i == j), rel_tol=0, abs_tol=_ROTATION_TOLERANCE)
            for i, row in enumerate(rotation) for j, other in enumerate(rotation)
        ):
            raise ValueError("rotation must be orthogonal with unit-length rows")
        if not math.isclose(_dot(_normal(rotation[0], rotation[1]), rotation[2]), 1.0,
                            rel_tol=0, abs_tol=_ROTATION_TOLERANCE):
            raise ValueError("rotation must be right-handed")
        object.__setattr__(self, "rotation", rotation)
        object.__setattr__(self, "translation_mm", _query_point(self.translation_mm))

    def to_model_mm(self, point_mm: Point) -> Point:
        point = _query_point(point_mm)
        return _query_point(tuple(_dot(row, point) + shift for row, shift in zip(self.rotation, self.translation_mm)))

    def to_stl_mm(self, point_mm: Point) -> Point:
        shifted = _sub(_query_point(point_mm), self.translation_mm)
        return _query_point(tuple(_dot(column, shifted) for column in zip(*self.rotation)))

    def transform_mesh(self, mesh: StlMesh) -> StlMesh:
        """Return a fresh model-frame mesh, preserving the original facet indices."""
        triangles = []
        for index, triangle in enumerate(mesh.triangles_mm):
            a, b, c = (self.to_model_mm(point) for point in triangle)
            normal = _normal(_sub(b, a), _sub(c, a))
            if _dot(normal, normal) == 0.0:
                raise ValueError(f"STL triangle {index} became degenerate after registration")
            triangles.append((a, b, c))
        return StlMesh(tuple(triangles), mesh.input_unit)
