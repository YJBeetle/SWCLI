from pathlib import Path
from swcli.sdk import Client, FileReceipt, Response, TLSConfig
from swcli.sdk.models import DocumentInspectResult, DocumentDiagnoseResult


def inspect_design(client: Client) -> int:
    reply: Response[DocumentInspectResult] = client.document.inspect(
        document_id="d-ab12cd", expected_update_stamp=0, request_id="inspect-same-id")
    state = reply.require_result()["document"]
    stamp = state["update_stamp"]
    if stamp is None:
        raise ValueError("No update stamp")
    return stamp


def workflows(client: Client) -> FileReceipt:
    client.document.open(path=r"C:\Workspace\part.SLDPRT", read_only=True)
    client.document.units_set(length_unit="mm", decimal_places=3, document_id="d-ab12cd",
                              expected_update_stamp=0, lease_id="l-ab12cd34ef56")
    client.document.property_set(name="Y25", value="new", expected_value="old", expected_type="text")
    client.document.lease.renew(lease_id="l-ab12cd34ef56", ttl_seconds=60)
    client.sketch.polygon(plane="front", vertices_mm=[{"x": 0.0, "y": 0.0}, {"x": 1.0, "y": 0.0}, {"x": 0.0, "y": 1.0}])
    client.entity.closest_points(points_mm=[[1., 2., 3.]], document_id="d-ab12cd").require_result()["samples"]
    client.entity.closest_points(points_mm=[[1., 2., 3.]], document_id="d-ab12cd", expected_update_stamp=12,
                                 face_ids=["e-abc123"], normals=True).require_result()["samples"][0]["outward_normal"]
    client.sketch.circle_on_face(entity_id="e-abc123", center_mm=[2., 1., 10.], radius_mm=3.,
        document_id="d-ab12cd", expected_update_stamp=144, lease_id="l-123456789abc",
    ).require_result()["sketch_id"]
    client.assembly.scan_preflight(document_id="d-ab12cd", expected_update_stamp=12).require_result()["components"]
    client.assembly.scan_solids(document_id="d-ab12cd", expected_update_stamp=12,
        part_document_id="d-654321", part_update_stamp=13, angles_deg=[0., 90., 180.],
        rotation_axis=[0., 0., 1.], pivot_mm=[6.5, 0., 0.], fixed_component="anchor-1",
        follower_axis=[0., 0., 1.], follower_pivot_mm=[0., 0., 0.], follower_schedule_deg=[0., 45., 0.],
        interference_faces=True, interference_details=True, moving_translation_schedule_mm=[[0., 0., 0.], [-4., 2., 2.], [0., 0., 0.]], observe_distance=True,
        moving_component="driver-1", moving_part_document_id="d-987654", moving_part_update_stamp=16,
    ).require_result()["distance_observations"][0]["distance_mm"]
    client.assembly.scan_solids(document_id="d-ab12cd", expected_update_stamp=12,
        part_document_id="d-654321", part_update_stamp=13, angles_deg=[0., 180., 360.],
        adaptive_depth=4, follower_offset_mm=1.79,
        driver_gear={"teeth": 20, "axis": [0., 0., 1.], "pivot_mm": [-3., 0., 3.], "phase_deg": 0.},
        follower_gear={"teeth": 30, "axis": [1., 0., 0.], "pivot_mm": [0., 0., 4.], "phase_deg": 120.},
        fixed_component="anchor-1", moving_component="driver-1",
        moving_part_document_id="d-987654", moving_part_update_stamp=16,
    ).require_result()["driver_angles_deg"][0]
    client.assembly.scan_cylinders(document_id="d-ab12cd", expected_update_stamp=12,
        part_document_id="d-654321", part_update_stamp=13, angles_deg=[126., 127., 165.], transition_divisions=10,
        rotation_axis=[0., 1., 0.], pivot_mm=[-2., 0., 17.], phase_deg=15., measure_gap=True,
        fixed_component="anchor-1", moving_component="driver-1",
        moving_part_document_id="d-987654", moving_part_update_stamp=16,
        follower_axis=[0., 1., 0.], follower_pivot_mm=[6., 0., 17.], follower_ratio=-2/3, follower_phase_deg=0.
    ).require_result()["gaps"][0]["points_mm"]
    client.entity.volume_diff(document_id="d-ab12cd", expected_update_stamp=12,
        other_document_id="d-654321", other_update_stamp=13, translation_mm=[0., 0., 1.]
    ).require_result()["intersections"][0]["centroid_mm"]
    client.entity.compare_samples(document_id="d-ab12cd", expected_update_stamp=12,
        other_document_id="d-654321", other_update_stamp=13, face_ids=["e-abc123"], other_face_ids=["e-bbbbbb"],
        points_mm=[[1., 2., 3.]], other_points_mm=[[1., 2., 3.]], tolerance_mm=.01, match_limit_mm=.5
    ).require_result()["forward"]["samples"][0]["distance_mm"]
    client.entity.surface_page(document_id="d-ab12cd", expected_update_stamp=0,
                               page_size=16, surface_kind="cylinder").require_result()["visited_count"]
    client.entity.counts(document_id="d-ab12cd", expected_update_stamp=0).require_result()["count_checks"]["list_faces"]
    client.entity.surfaces(document_id="d-ab12cd", expected_update_stamp=0).require_result()["bodies"]
    mapped = client.entity.reference_create(entity_id="e-ab12cd", document_id="d-ab12cd",
        expected_update_stamp=12, include_face_map=True).require_result()
    restored = client.entity.reference_resolve(reference=mapped["reference"], document_id="d-ab12cd",
        expected_update_stamp=13, include_face_map=True).require_result()
    relocated: str = restored["face_map"]["face_ids"][mapped["face_map"]["target_index"]]
    captured = client.entity.reference_create(entity_id="e-ab12cd", kind="face", document_id="d-ab12cd").require_result()
    client.entity.reference_resolve(reference=captured["reference"], document_id="d-ab12cd", expected_update_stamp=0)
    client.document.export(output="part.STEP", step_protocol="ap214", step_geometry="solid-surface",
                           document_id="d-ab12cd", lease_id="l-ab12cd34ef56", expected_update_stamp=0)
    client.document.render(output="preview.bmp", include_content=True)
    client.feature.extrude(sketch_id="s-ab12cd", depth_mm=10.0)
    client.feature.revolve(sketch_id="s-ab12cd", expected_profile_mm=[0.0, -5.0, 10.0, 15.0],
                           axis_mm=[0.0, -5.0, 0.0, 15.0], angle_deg=360.0,
                           document_id="d-ab12cd", expected_update_stamp=12)
    cut = client.feature.sweep_cut(sketch_id="s-circle", path_sketch_id="s-tangen",
        document_id="d-ab12cd", expected_update_stamp=12, lease_id="l-ab12cd34ef56").require_result()
    attempted: bool = cut["mutation"]["attempted"]
    client.workspace.download_begin(path="models/part.SLDPRT")
    return client.files.download("models/part.SLDPRT", "received/part.SLDPRT")


def edit_candidate_shell(client: Client, feature_id: str) -> float:
    edited = client.feature.set_shell_thickness(feature_id=feature_id, thickness_mm=3.0,
        document_id="d-ab12cd", expected_update_stamp=12, lease_id="l-ab12cd34ef56").require_result()
    readback = client.feature.verify_shell_opening(readback_reference=edited["readback_reference"],
        document_id="d-cd34ef", expected_update_stamp=0, lease_id="l-cd34ef56ab12").require_result()
    return readback["geometry"]["volume_mm3"]


def configured() -> Client:
    return Client(tls=TLSConfig(token_file=Path("token.txt"), ca_file="ca.pem", server_name="cad.internal"),
                  client_workspace=Path("client-files"))


# Exact recipes remain typed data; every write still goes through Client.
from swcli.stl_calibrated_profiles import PROFILES
from swcli.sdk.models import DocumentExportResult


def export_qualified_stl(client: Client) -> Response[DocumentExportResult]:
    return client.document.export(output="curved.stl", stl_options=PROFILES["fine"], strict=True,
        document_id="d-ab12cd", expected_update_stamp=161, lease_id="l-ab12cd34ef56")
def observe_quality(client: Client) -> None:
    quality = client.document.image_quality(document_id="d-ab12cd").require_result()["quality"]
    client.document.image_quality_set(field="optimize_edge_length", value=False,
        expected_quality=quality, expected_update_stamp=0, lease_id="l-ab12cd34ef56")
from typing import Union
from swcli.sdk.models import (
    DocumentAnnotationFontResult, DocumentAnnotationFontResultFont,
    DocumentAnnotationFontSetParameters, DocumentAnnotationFontSetResult,
    DocumentDisplayOptionSetParameters, DocumentDisplayOptionSetResult,
    DocumentDisplayOptionsResult, DocumentDraftingStandardResult,
    DocumentDraftingStandardSetParametersExpectedSnapshotVariant1,
    DocumentDraftingStandardSetParametersExpectedSnapshotVariant2,
    DocumentDraftingStandardSetParametersExpectedSnapshotVariant3,
    DocumentDraftingStandardSetResult,
)


def document_preferences(client: Client, font: DocumentAnnotationFontResultFont,
                         snapshot: Union[DocumentDraftingStandardSetParametersExpectedSnapshotVariant1,
                                         DocumentDraftingStandardSetParametersExpectedSnapshotVariant2,
                                         DocumentDraftingStandardSetParametersExpectedSnapshotVariant3]) -> None:
    read_font: Response[DocumentAnnotationFontResult] = client.document.annotation_font(document_id="d-ab12cd")
    read_display: Response[DocumentDisplayOptionsResult] = client.document.display_options(expected_update_stamp=0)
    read_standard: Response[DocumentDraftingStandardResult] = client.document.drafting_standard()
    font_set: Response[DocumentAnnotationFontSetResult] = client.document.annotation_font_set(field="typeface", value="Arial", expected_font=font, expected_update_stamp=0, lease_id="l-ab12cd34ef56")
    client.document.annotation_font_set(field="height_mm", value=4.5, expected_font=font, expected_update_stamp=0, lease_id="l-ab12cd34ef56")
    client.document.annotation_font_set(field="height_points", value=14, expected_font=font, expected_update_stamp=0, lease_id="l-ab12cd34ef56")
    client.document.annotation_font_set(field="bold", value=False, expected_font=font, expected_update_stamp=0, lease_id="l-ab12cd34ef56")
    client.document.annotation_font_set(field="italic", value=True, expected_font=font, expected_update_stamp=0, lease_id="l-ab12cd34ef56")
    client.document.annotation_font_set(field="underline", value=True, expected_font=font, expected_update_stamp=0, lease_id="l-ab12cd34ef56")
    client.document.annotation_font_set(field="strikeout", value=False, expected_font=font, expected_update_stamp=0, lease_id="l-ab12cd34ef56")
    display_set: Response[DocumentDisplayOptionSetResult] = client.document.display_option_set(field="grid.display", value=False, expected_value=True, expected_update_stamp=0, lease_id="l-ab12cd34ef56")
    client.document.display_option_set(field="grid.major_spacing_mm", value=25.0, expected_value=100, expected_update_stamp=0, lease_id="l-ab12cd34ef56")
    client.document.display_option_set(field="grid.minor_lines_per_major", value=4, expected_value=1, expected_update_stamp=0, lease_id="l-ab12cd34ef56")
    client.document.display_option_set(field="virtual_sharp.style", value="plus", expected_value="witness", expected_update_stamp=0, lease_id="l-ab12cd34ef56")
    client.document.display_option_set(field="plane.front_face_color", value=33023, expected_value=0, expected_update_stamp=0, lease_id="l-ab12cd34ef56")
    standard_set: Response[DocumentDraftingStandardSetResult] = client.document.drafting_standard_set(value="iso", expected_snapshot=snapshot, expected_update_stamp=0, lease_id="l-ab12cd34ef56")
    point_size: int = read_font.require_result()["native_font"]["CharHeightInPts"]
    grid_enabled: bool = read_display.require_result()["options"]["grid.display"]["value"]
    font_request: DocumentAnnotationFontSetParameters = {"field": "height_points", "value": point_size, "expected_font": font}
    display_request: DocumentDisplayOptionSetParameters = {"field": "grid.display", "value": grid_enabled, "expected_value": False}
    mode: str = font_set.require_result()["font"]["height_mode"]
    initial_grid: bool = display_set.require_result()["before"]["grid.display"]["native_value"]
    profile: str = read_standard.require_result()["observed_defaults"]["profile"]
    standard_set.require_result()["before"]["observed_defaults"]["annotation_font"]["font"]["height_points"]

    client.document.export(output="periodic.step", step_protocol="ap214", step_geometry="solid-surface", step_split_periodic_faces=False, document_id="d-ab12cd", lease_id="l-ab12cd34ef56", expected_update_stamp=0)
    client.document.export(output="localized.step", step_protocol="ap214", step_geometry="solid-surface",
                           step_split_periodic_faces=False, step_normalize_ids="lossy-default-ids",
                           document_id="d-ab12cd", lease_id="l-ab12cd34ef56", expected_update_stamp=0)

def compare_assembly_readonly_targets(client: Client) -> bool:
    observed = client.assembly.targets.list(
        components=["anchor-1", "moving-1"], document_id="d-ab12cd",
        expected_update_stamp=7, lease_id="l-ab12cd34ef56").require_result()
    targets = [target["target_id"] for target in observed["targets"]]
    compared = client.assembly.targets.validate(snapshot_id=observed["snapshot_id"],
        target_ids=targets, document_id="d-ab12cd", expected_update_stamp=7,
        lease_id="l-ab12cd34ef56").require_result()
    return compared["read_gate"]["write_authorized"]


def projected_view_candidate(client: Client) -> bool:
    checked = client.drawing.projected_view.inspect(
        source_document_id="d-ab12ce", document_id="d-ab12cd", expected_update_stamp=7,
        lease_id="l-ab12cd34ef56").require_result()
    created = client.drawing.projected_view.create(
        source_document_id="d-ab12ce", sheet=checked["sheet"], parent_view=checked["parent_view"],
        snapshot_id=checked["snapshot_id"], document_id="d-ab12cd", expected_update_stamp=7,
        lease_id="l-ab12cd34ef56").require_result()
    return created["mutation"]["native_succeeded"]


def drawing_dimension_candidate(client: Client) -> bool:
    observed = client.drawing.dimension.preflight(
        source_document_id="d-654321", source_update_stamp=5, entity_id="e-123456", configuration="Default",
        sheet="Sheet1", view="Front", x_mm=137.0, y_mm=91.0, document_id="d-123456",
        expected_update_stamp=7, lease_id="l-ab12cd34ef56").require_result()
    return observed["ready"]


# Candidate drawing line defaults are typed separately from the accepted pair.
def drawing_line_defaults(client: Client) -> None:
    client.document.detailing_line_options(document_id="d-ab12cd", expected_update_stamp=0)
    client.document.detailing_line_option_set(
        field="auto_center_lines.enabled", value=False,
        expected_options={"auto_center_marks.part_holes": True, "auto_center_marks.part_fillets": False,
                          "auto_center_lines.enabled": True, "auto_center_marks.hole_pattern_connection_lines": False},
        document_id="d-ab12cd", expected_update_stamp=0, lease_id="l-ab12cd34ef56")


def create_simple_hole(client: Client) -> None:
    client.feature.simple_hole(entity_id="e-ab12cd", diameter_mm=6.0,
                               center_mm=[7.0, -4.0, 0.0], end_condition="through-all",
                               document_id="d-ab12cd", expected_update_stamp=0, lease_id="l-ab12cd")


def b10_ready(client: Client) -> bool:
    prepared = client.feature.subtract_prepare(main_feature_id="f-aaaaaa", tool_feature_id="f-bbbbbb",
                                               document_id="d-ab12cd", expected_update_stamp=144,
                                               lease_id="l-ab12cd34ef56").require_result()
    return prepared["native_write_enabled"]


def linear_pattern_float_input(client: Client, pitch: float) -> None:
    from swcli.sdk.models import FeatureLinearPatternParameters
    params: FeatureLinearPatternParameters = {
        "feature_id": "f-aaaaaa", "entity_id": "e-bbbbbb", "pitch_mm": pitch, "total_instances": 3,
    }
    client.feature.linear_pattern(**params, document_id="d-aaaaaa", expected_update_stamp=144, lease_id="l-abcdefghjkmn")


def edit_rolled_part(client: Client, document: str, lease: str, stamp: int) -> None:
    client.document.set_variables(
        configuration="P0B", scope="all-configurations", restore_before_feature="3D草图2",
        changes=[{"name": "span", "expected": '"span" = 20', "value": 24}],
        document_id=document, expected_update_stamp=stamp, lease_id=lease)


def edit_rolled_curve(client: Client, document: str, lease: str, stamp: int) -> None:
    client.document.set_curve(
        configuration="P0B", sketch="3D草图2", restore_before_feature="3D草图2",
        segment_id=[1, 2], expected_xyz=['"span"*t', '2+t^2', '8*t'], xyz=['"span"*t', '2+t^2', '9*t'],
        document_id=document, expected_update_stamp=stamp, lease_id=lease)


def edit_multiplier(client: Client, document: str, lease: str, stamp: int) -> None:
    client.document.set_variables(
        configuration="P0B", scope="all-configurations",
        changes=[{"name": "齿高", "expected": '"齿高" = 1.2 * "模数"', "expected_coefficient": 1.2, "value": 1.25}],
        document_id=document, expected_update_stamp=stamp, lease_id=lease)


def trim_equation(client: Client, document: str, lease: str, stamp: int) -> None:
    xyz = ['"span"*t', '1+t^2', '7*t']
    client.document.set_curve(
        configuration="P0B", sketch="3D草图1", segment_id=[1, 2], expected_xyz=xyz, xyz=xyz,
        expected_range=[0, 1], parameter_range=[.25, .75],
        document_id=document, expected_update_stamp=stamp, lease_id=lease)


def feature_errors(result: DocumentDiagnoseResult) -> list[str]:
    if "diagnostics" not in result:
        return []
    return [item.get("code_name", str(item["code"])) for item in result["diagnostics"]["issues"]]


def verify_loft_scope(client: Client, document: str, lease: str, stamp: int) -> None:
    client.document.verify_loft_scope(
        configuration="默认", feature_name="切除-放样1", feature_index=26,
        document_id=document, expected_update_stamp=stamp, lease_id=lease)


def mixed_profile(client: Client, doc: str, lease: str, stamp: int) -> None:
    client.sketch.dimension_pitch(sketch_id="s-ab12cd", anchor_id="se-" + "a"*32,
                                  pitch_x_mm=12., pitch_y_mm=8., document_id=doc, lease_id=lease,
                                  expected_update_stamp=stamp)
    client.sketch.set_grid(sketch_id="s-ab12cd", anchor_id="se-" + "a"*32, from_x_mm=11., from_y_mm=8.,
                           pitch_x_mm=9., pitch_y_mm=6., from_diameter_mm=3.5, diameter_mm=4.,
                           document_id=doc, lease_id=lease, expected_update_stamp=stamp)
    client.sketch.set_pitch(sketch_id="s-ab12cd", anchor_id="se-" + "a"*32, from_x_mm=10., from_y_mm=7.,
                            pitch_x_mm=11., pitch_y_mm=8., document_id=doc, lease_id=lease, expected_update_stamp=stamp)
    client.sketch.link_diameter(sketch_id="s-ab12cd", mode="create", from_mm=3., diameter_mm=4.,
                                segment_ids=["se-" + "a"*32, "se-" + "b"*32],
                                document_id=doc, lease_id=lease, expected_update_stamp=stamp)
    client.sketch.link_diameter(sketch_id="s-ab12cd", mode="set", from_mm=4., diameter_mm=5.,
                                segment_ids=["se-" + "c"*32, "se-" + "d"*32], profile_id="sp-" + "e"*32,
                                document_id=doc, lease_id=lease, expected_update_stamp=stamp)
    client.sketch.inspect(sketch_id="s-ab12cd", document_id=doc, references=True, circle_relations=True)
    client.sketch.inspect(sketch_id="s-ab12cd", document_id=doc, element_id="se-" + "a"*32)
    client.sketch.contour(plane="front", profile="mixed", start_mm={"x": -5., "y": 0.},
                          segments=[{"kind": "line", "end_mm": {"x": 5., "y": 0.}},
                                    {"kind": "arc", "end_mm": {"x": -5., "y": 0.},
                                     "center_mm": {"x": 0., "y": 0.}, "direction": "cw"}],
                          document_id=doc, lease_id=lease, expected_update_stamp=stamp)
    client.sketch.contour(holes=[{"center_mm": {"x": 10., "y": 7.}, "radius_mm": 0.5}],
                          plane="right", profile="mixed", start_mm={"x": 7., "y": 6.},
                          segments=[{"kind": "line", "end_mm": {"x": 13., "y": 6.}},
                                    {"kind": "arc3", "end_mm": {"x": 7., "y": 6.},
                                     "through_mm": {"x": 10., "y": 9.}}],
                          document_id=doc, lease_id=lease, expected_update_stamp=stamp)
    client.document.preview_variables(configuration="P0B", scope="all-configurations", prepare_apply=True,
        changes=[{"name": "depth", "expected": '"depth"= 10', "value": 8}],
        document_id=doc, lease_id=lease, expected_update_stamp=stamp)
    client.document.apply_variables(configuration="P0B", scope="all-configurations", preview_id="pv-" + "a"*32,
        changes=[{"name": "depth", "expected": '"depth"= 10', "value": 8}],
        document_id=doc, lease_id=lease, expected_update_stamp=stamp)


def nearest_cylinder(client: Client) -> float:
    result = client.closest_points_paged(document_id="d-ab12cd", expected_update_stamp=3,
                                         points_mm=[[1., 2., 3.]], surface_kind="cylinder")
    hit = result.samples[0]
    if hit is None:
        raise ValueError("no cylinder")
    return hit["distance_mm"]
