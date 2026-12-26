"""Request-bound reply checks shared by CLI, SDK and MCP transports."""

from . import document_metadata_replies, move_face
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
    drawing_dimension,
    drawing_sheet_edits,
    drawing_view,
    edge_page,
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
    parametric_chamfer_replies,
    profile_extrusion_replies,
    point_distance,
    projected_view,
    reference_planes,
    scan_preflight,
    segment_edit,
    sketch_constraints,
    sketch_loop_replies,
    surface_page,
)

# Keep the module so the current validator runs for both success and failure.
CONTRACTS = {}
for _contract in (assembly_mechanism, assembly_motion_contract, assembly_pose, boolean_subtract,
                  circle_count, closest_point_replies, concentric_reference, cut_end,
                  drawing_dimension, drawing_sheet_edits, drawing_view, edge_page, experiments,
                  feature_lifecycle, fillet_edges, fillet_radius_replies, full_circle, move_face, radial_pattern,
                  guided_loft, linked_diameter, loft_edit, loft_scope_replies, material_profile_replies,
                  parametric_chamfer_replies, profile_extrusion_replies, point_distance, projected_view,
                  reference_planes, scan_preflight, segment_edit, sketch_constraints, sketch_loop_replies, surface_page,
                  document_metadata_replies):
    for _operation in _contract.OPERATIONS:
        if _operation in CONTRACTS:
            raise ValueError(f"Duplicate reply contract for {_operation}")
        CONTRACTS[_operation] = _contract
