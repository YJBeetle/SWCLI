"""Eight drawing defaults observed for the bounded part-slot operation."""

from .document_detailing_lines import DETAILING_LINE_SNAPSHOT_FIELDS

PART_SLOT_FIELD = "auto_center_marks.part_slots"
PART_SLOT_SNAPSHOT_FIELDS = {
    **DETAILING_LINE_SNAPSHOT_FIELDS,
    PART_SLOT_FIELD: "swDetailingAutoInsertCenterMarksForSlots",
    "auto_center_marks.assembly_slots": "swDetailingAutoInsertCenterMarksForSlotsAsm",
    "auto_center_marks.assembly_holes": "swDetailingAutoInsertCenterMarksForHolesAsm",
    "auto_center_marks.assembly_fillets": "swDetailingAutoInsertCenterMarksForFilletsAsm",
}
PART_SLOT_GUARDS = {
    "auto_center_marks.part_holes": True,
    "auto_center_marks.part_fillets": False,
    "auto_center_lines.enabled": False,
    "auto_center_marks.hole_pattern_connection_lines": True,
    "auto_center_marks.assembly_slots": False,
    "auto_center_marks.assembly_holes": False,
    "auto_center_marks.assembly_fillets": False,
}


def part_slot_options_schema():
    return {"type": "object", "additionalProperties": False,
            "properties": {field: {"type": "boolean"} for field in PART_SLOT_SNAPSHOT_FIELDS},
            "required": list(PART_SLOT_SNAPSHOT_FIELDS)}


def validate_part_slot_edit(field, value, expected_options):
    if field != PART_SLOT_FIELD or type(value) is not bool:
        raise ValueError("only the boolean part-slot drawing default is writable")
    validate_slot_snapshot(expected_options)


def validate_slot_snapshot(expected_options):
    if (type(expected_options) is not dict or set(expected_options) != set(PART_SLOT_SNAPSHOT_FIELDS)
            or any(type(item) is not bool for item in expected_options.values())):
        raise ValueError("expected_options must contain all eight boolean drawing defaults")
