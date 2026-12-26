from swcli.sdk import Client
from swcli.sdk.models import DocumentListParameters

client = Client()
client.document.property_set(name="Y25", value="new", expected_type="double")  # E: arg-type
client.feature.set_shell_thickness(feature_id="f-ab12cd", thickness_mm=3)  # E: call-arg
client.feature.set_shell_thickness(feature_id="f-ab12cd", thickness_mm="3", document_id="d-ab12cd", expected_update_stamp=0, lease_id="l-ab12cd34ef56")  # E: arg-type
client.feature.inspect_shell(readback_reference=3, document_id="d-ab12cd", expected_update_stamp=0, lease_id="l-ab12cd34ef56")  # E: arg-type
client.feature.inspect_shell(readback_reference="shell-read-v1.reference")  # E: call-arg
client.drawing.projected_view.inspect(source_document_id="d-ab12ce", document_id="d-ab12cd", expected_update_stamp=7)  # E: call-arg
client.drawing.projected_view.create(source_document_id="d-ab12ce", sheet="S", parent_view="F", snapshot_id="pv-test", document_id="d-ab12cd", expected_update_stamp=7, lease_id="l-ab12cd34ef56", not_aligned=True)  # E: call-arg
client.drawing.projected_view.create(source_document_id="d-ab12ce", sheet="S", parent_view="F", snapshot_id=42, document_id="d-ab12cd", expected_update_stamp=7, lease_id="l-ab12cd34ef56")  # E: arg-type


client.drawing.dimension.preflight(source_document_id="d-654321", source_update_stamp=5, entity_id="e-123456", configuration="Default", sheet="Sheet1", view="Front", x_mm=137., y_mm=91., document_id="d-123456", expected_update_stamp=7)  # E: call-arg
client.drawing.dimension.create(source_document_id="d-654321", source_update_stamp=5, entity_id="e-123456", configuration="Default", sheet="Sheet1", view="Front", x_mm="137", y_mm=91., document_id="d-123456", expected_update_stamp=7, lease_id="l-ab12cd34ef56")  # E: arg-type

client.feature.sweep_cut(sketch_id="s-circle", path_sketch_id="s-tangen")  # E: call-arg
client.feature.sweep_cut(sketch_id="s-circle", path_sketch_id="s-tangen", document_id="d-ab12cd", expected_update_stamp=7, lease_id="l-ab12cd34ef56", force=True)  # E: call-arg
client.feature.sweep_cut(sketch_id="s-circle", path_sketch_id=7, document_id="d-ab12cd", expected_update_stamp=7, lease_id="l-ab12cd34ef56")  # E: arg-type
client.document.open(path=42)  # E: arg-type
client.document.open(path="part.SLDPRT", document_id="d-ab12cd")  # E: call-arg
client.document.units_set(length_unit="yard")  # E: arg-type
client.document.lease.renew()  # E: call-arg
wrong_type: str = client.document.inspect().require_result()["document"]["modified"]  # E: assignment
client.feature.extrude(sketch_id="s-ab12cd", depth_mm="ten")  # E: arg-type
client.sketch.polygon(plane="front", vertices_mm=[{"x": 0.0}])  # E: typeddict-item
bad_empty_parameters: DocumentListParameters = {"unexpected": True}  # E: typeddict-unknown-key
client.feature.revolve(sketch_id="s-ab12cd", expected_profile_mm=[0.0, -5.0, 10.0, 15.0], axis_mm=[0.0, -5.0, 0.0, 15.0], angle_deg=360.0)  # E: call-arg
client.feature.revolve(sketch_id="s-ab12cd", expected_profile_mm=[0.0, -5.0, 10.0, 15.0], axis_mm="y-axis", angle_deg=360.0, document_id="d-ab12cd", expected_update_stamp=12)  # E: arg-type

quality = client.document.image_quality().require_result()["quality"]
client.document.image_quality_set(field="optimize_edge_length", value=True, expected_quality=quality)  # E: call-overload
client.entity.reference_create(entity_id="e-ab12cd", kind="vertex")  # E: arg-type
client.entity.reference_resolve(reference=42)  # E: arg-type
client.entity.reference_resolve(reference="swref1.token", lease_id="l-ab12cd34ef56")  # E: call-arg

from swcli.sdk.models import (
    DocumentAnnotationFontResultFont, DocumentAnnotationFontSetParameters,
    DocumentDisplayOptionSetParameters, DocumentDraftingStandardSetParametersExpectedSnapshotVariant1,
)


def refuse_preferences(font: DocumentAnnotationFontResultFont, snapshot: DocumentDraftingStandardSetParametersExpectedSnapshotVariant1) -> None:
    client.document.annotation_font_set(field="bold", value="true", expected_font=font, expected_update_stamp=0, lease_id="l-ab12cd34ef56")  # E: call-overload
    client.document.annotation_font_set(field="typeface", value=14, expected_font=font, expected_update_stamp=0, lease_id="l-ab12cd34ef56")  # E: call-overload
    client.document.annotation_font_set(field="height_points", value=14.5, expected_font=font, expected_update_stamp=0, lease_id="l-ab12cd34ef56")  # E: call-overload
    client.document.annotation_font_set(field="backwards", value=True, expected_font=font, expected_update_stamp=0, lease_id="l-ab12cd34ef56")  # E: call-overload
    client.document.annotation_font_set(field="bold", value=True, expected_font=font, lease_id="l-ab12cd34ef56")  # E: call-overload
    client.document.display_option_set(field="grid.display", value=1, expected_value=True, expected_update_stamp=0, lease_id="l-ab12cd34ef56")  # E: call-overload
    client.document.display_option_set(field="grid.major_spacing_mm", value=1.0, expected_value="1", expected_update_stamp=0, lease_id="l-ab12cd34ef56")  # E: call-overload
    client.document.display_option_set(field="virtual_sharp.style", value="other", expected_value="plus", expected_update_stamp=0, lease_id="l-ab12cd34ef56")  # E: call-overload
    client.document.display_option_set(field="plane.transparency", value=12.5, expected_value=95, expected_update_stamp=0, lease_id="l-ab12cd34ef56")  # E: call-overload
    client.document.display_option_set(field="grid.display", value=True, expected_value=False, expected_update_stamp=0)  # E: call-overload
    client.document.drafting_standard_set(value="other", expected_snapshot=snapshot, expected_update_stamp=0, lease_id="l-ab12cd34ef56")  # E: arg-type
    client.document.drafting_standard_set(value="iso", expected_snapshot={}, expected_update_stamp=0, lease_id="l-ab12cd34ef56")  # E: arg-type
    invalid_font: DocumentAnnotationFontSetParameters = {"field": "bold", "value": "true", "expected_font": font}  # E: assignment
    invalid_display: DocumentDisplayOptionSetParameters = {"field": "grid.display", "value": "true", "expected_value": False}  # E: assignment
    invalid_display_result: str = client.document.display_options().require_result()["options"]["grid.display"]["value"]  # E: assignment
    invalid_normalization: str = client.document.annotation_font_set(field="bold", value=True, expected_font=font, expected_update_stamp=0, lease_id="l-ab12cd34ef56").require_result()["native_normalizations"][0]["after"]  # E: assignment
    invalid_coverage: int = snapshot["observed_defaults"]["coverage"]["display"][0]  # E: assignment

client.document.export(output="part.step", step_protocol="ap242")  # E: arg-type
client.document.export(output="part.step", step_geometry="solid")  # E: arg-type

client.document.export(output="periodic.step", step_split_periodic_faces=0)  # E: arg-type
client.document.export(output="periodic.step", step_protocol="ap242")  # E: arg-type
client.document.export(output="localized.step", step_normalize_ids="replace-all")  # E: arg-type
client.assembly.targets.list(components="anchor-1", document_id="d-ab12cd", expected_update_stamp=7)  # E: arg-type
client.assembly.targets.validate(snapshot_id="as-test", target_ids=["at-test"], document_id="d-ab12cd", expected_update_stamp=7)  # E: call-arg
client.assembly.targets.validate(snapshot_id="as-test", target_ids="at-test", document_id="d-ab12cd", expected_update_stamp=7, lease_id="l-ab12cd34ef56")  # E: arg-type
client.assembly.targets.list(components=["anchor-1", "moving-1"], document_id="d-ab12cd", expected_update_stamp=7, writable=True)  # E: call-arg
assembly_write_authorized: str = client.assembly.targets.list(components=["anchor-1", "moving-1"], document_id="d-ab12cd", expected_update_stamp=7).require_result()["read_gate"]["write_authorized"]  # E: assignment


client.document.detailing_line_option_set(field="auto_center_marks.part_holes", value=True, expected_options={}, document_id="d-ab12cd", expected_update_stamp=0, lease_id="l-ab12cd34ef56")  # E: arg-type
client.document.detailing_line_option_set(field="auto_center_lines.enabled", value="true", expected_options={}, document_id="d-ab12cd", expected_update_stamp=0, lease_id="l-ab12cd34ef56")  # E: arg-type
client.document.detailing_line_option_set(field="auto_center_lines.enabled", value=True, expected_options={}, expected_update_stamp=0, lease_id="l-ab12cd34ef56")  # E: call-arg
client.document.detailing_line_option_set(field="auto_center_lines.enabled", value=True, expected_options={}, document_id="d-ab12cd", lease_id="l-ab12cd34ef56")  # E: call-arg
client.document.detailing_line_option_set(field="auto_center_lines.enabled", value=True, expected_options={}, document_id="d-ab12cd", expected_update_stamp=0)  # E: call-arg
client.feature.simple_hole(entity_id="e-ab12cd", diameter_mm=6.0, center_mm=7.0, end_condition="through-all", document_id="d-ab12cd", expected_update_stamp=0, lease_id="l-ab12cd")  # E: arg-type
client.feature.verify_shell_opening(readback_reference=3, document_id="d-ab12cd", expected_update_stamp=0, lease_id="l-ab12cd34ef56")  # E: arg-type
client.feature.verify_shell_opening(readback_reference="shell-read-v1.reference")  # E: call-arg



client.feature.subtract(main_feature_id="f-aaaaaa", tool_feature_id="f-bbbbbb", document_id="d-ab12cd", expected_update_stamp=144, lease_id="l-ab12cd34ef56")  # E: call-arg
client.feature.subtract_prepare(main_feature_id="f-aaaaaa", tool_feature_id="f-bbbbbb", document_id="d-ab12cd", expected_update_stamp=144, lease_id="l-ab12cd34ef56", native_write_enabled=True)  # E: call-arg
client.document.apply_variables(configuration="P0B", scope="all-configurations", changes=[], document_id="d-ab12cd", expected_update_stamp=1, lease_id="l-ab12cd34ef56")  # E: call-arg
client.document.preview_variables(configuration="P0B", scope="all-configurations", changes=[], document_id="d-ab12cd", expected_update_stamp=1, lease_id="l-ab12cd34ef56", prepare_apply="yes")  # E: arg-type

client.closest_points_paged(document_id="d-ab12cd", expected_update_stamp=3, points_mm=[[1., 2., 3.]], surface_kind="sphere")  # E: arg-type
client.closest_points_paged(document_id="d-ab12cd", points_mm=[[1., 2., 3.]])  # E: call-arg
