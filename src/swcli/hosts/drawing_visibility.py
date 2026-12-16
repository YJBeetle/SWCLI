"""Reconcile a complete drawing-edge census for one verified assembly view.

The caller must bind the drawing, view, referenced model and configuration,
resolve each original drawing and assembly reference again, then supply fresh
bidirectional IsSame comparisons. No persisted enumeration index is reused.
"""
from typing import Any, Mapping, Sequence, Tuple

from .windows_entity_references import EntityReferenceUnavailable


class DrawingVisibilityChanged(EntityReferenceUnavailable):
    """Discard the previous mapping and enumerate again before using any edge."""


def _match(pairs: Sequence[Sequence[int]], count: int) -> int:
    if len(pairs) != count or any(
        len(pair) != 2 or any(type(v) is not int or v not in (0, 1) for v in pair)
        or pair[0] != pair[1] for pair in pairs
    ):
        raise EntityReferenceUnavailable("invalid or asymmetric IsSame")
    winners = [i for i, pair in enumerate(pairs) if pair[0]]
    if len(winners) != 1:
        raise DrawingVisibilityChanged("reference missing or ambiguous in current census")
    return winners[0]


def visible_edge_indices(
    expected: Sequence[Tuple[str, str]], rows: Sequence[Mapping[str, Any]], names: Sequence[str]
) -> Tuple[int, ...]:
    """Return a total bijection or fail without publishing a partial mapping."""
    if not expected or len(rows) != len(expected) or len(set(names)) != len(names):
        raise EntityReferenceUnavailable("incomplete reference or instance census")
    groups = rows[0]["groups"]
    components = rows[0]["components"]
    if len(groups) != len(expected):
        raise DrawingVisibilityChanged("visible edge count changed")
    if sorted(components) != sorted(names):
        raise EntityReferenceUnavailable("instance set changed")
    indices = []
    for (name, owner), row in zip(expected, rows):
        if ("error" in row or row["groups"] != groups or row["components"] != components
                or row["name"] != name or row["owner"] != owner or name.split("/")[-1] != owner):
            raise EntityReferenceUnavailable("unbound drawing instance")
        index = _match(row["visible"], len(groups))
        component = _match(row["component"], len(names))
        _match([row["reverse"]], 1)
        if groups[index] != name or components[component] != owner:
            raise EntityReferenceUnavailable("edge belongs to another instance")
        indices.append(index)
    if len(set(indices)) != len(indices):
        raise DrawingVisibilityChanged("duplicate visible edge")
    return tuple(indices)
