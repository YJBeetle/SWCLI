"""Request-bound reply checks shared by CLI, SDK and MCP transports."""

from types import ModuleType
from typing import Mapping, Optional

from . import (
    assembly_mechanism,
    assembly_motion_contract,
    assembly_pose,
    boolean_subtract,
    feature_lifecycle,
    circle_count,
    closest_point_replies,
    concentric_reference,
    cut_end,
    document_metadata_replies,
    drawing_dimension,
    drawing_sheet_edits,
    drawing_view,
    edge_page,
    equation_edit,
    face_trace,
    fillet_edges,
    experiments,
    fillet_radius_replies,
    full_circle,
    radial_pattern,
    guided_loft,
    linked_diameter,
    loft_edit,
    loft_scope_replies,
    material_profile_replies,
    move_face,
    parametric_chamfer_replies,
    profile_extrusion_replies,
    point_distance,
    projected_view,
    reference_planes,
    sample_comparison,
    scan_preflight,
    segment_edit,
    sketch_constraints,
    sketch_loop_replies,
    surface_page,
)

# Keep the module so the current validator runs for both success and failure.
CONTRACTS = {}
for _contract in (assembly_mechanism, assembly_motion_contract, assembly_pose, boolean_subtract,
                  circle_count, closest_point_replies, concentric_reference, cut_end, document_metadata_replies,
                  drawing_dimension, drawing_sheet_edits, drawing_view, edge_page, equation_edit, experiments, face_trace,
                  feature_lifecycle, fillet_edges, fillet_radius_replies, full_circle, move_face, radial_pattern,
                  guided_loft, linked_diameter, loft_edit, loft_scope_replies, material_profile_replies,
                  parametric_chamfer_replies, profile_extrusion_replies, point_distance, projected_view,
                  reference_planes, sample_comparison, scan_preflight, segment_edit, sketch_constraints,
                  sketch_loop_replies, surface_page):
    for _operation in _contract.OPERATIONS:
        if _operation in CONTRACTS:
            raise ValueError(f"Duplicate reply contract for {_operation}")
        CONTRACTS[_operation] = _contract


def for_reply(operation: str, parameters: Mapping[str, object], response: object) -> Optional[ModuleType]:
    """Apply the extra diagnostics contract only to requests or results using it."""
    if operation == "entity.volume-diff":
        payload = response.get("result") if isinstance(response, dict) else None
        if "max_order_delta_mm3" in parameters or (
                isinstance(payload, dict) and ("max_order_delta_mm3" in payload or "reverse_intersections" in payload)):
            from . import volume_diff
            return volume_diff
    if operation == "feature.list":
        payload = response.get("result") if isinstance(response, dict) else None
        if parameters.get("loft_cuts") or (isinstance(payload, dict) and payload.get("scope") == "part-loft-cuts"):
            from . import loft_cut_listing
            return loft_cut_listing
    if operation in ("document.open", "document.diagnose"):
        from . import document_diagnostic_replies
        key, field = document_diagnostic_replies.OPTIONS[operation]
        payload = response.get("result") if isinstance(response, dict) else None
        if parameters.get(key) or (isinstance(payload, dict) and field in payload):
            return document_diagnostic_replies
    if operation in ("entity.reference-snapshot", "entity.reference-compare"):
        from . import multibody_reference_contracts
        payload = response.get("result") if isinstance(response, dict) else None
        if parameters.get("large_topology") or (isinstance(payload, dict) and "large_topology" in payload):
            return multibody_reference_contracts
    if operation in ("entity.reference-create", "entity.reference-resolve"):
        from . import topology_references
        payload = response.get("result") if isinstance(response, dict) else None
        for key in ("face_map", "edge_map"):
            if parameters.get("include_" + key) or (isinstance(payload, dict) and key in payload):
                return topology_references
    return CONTRACTS.get(operation)
