"""Bounded drawing defaults for assembly center-mark insertion."""

from .document_detailing_part_slot import PART_SLOT_FIELD, PART_SLOT_GUARDS, validate_slot_snapshot

ASSEMBLY_CENTER_MARK_FIELDS = (
    "auto_center_marks.assembly_holes",
    "auto_center_marks.assembly_fillets",
    "auto_center_marks.assembly_slots",
)


def assembly_center_mark_guards(field):
    return {
        PART_SLOT_FIELD: False,
        **{key: value for key, value in PART_SLOT_GUARDS.items() if key != field},
    }


def validate_assembly_center_mark_edit(field, value, expected_options):
    if field not in ASSEMBLY_CENTER_MARK_FIELDS or type(value) is not bool:
        raise ValueError("only boolean assembly hole, fillet and slot drawing defaults are writable")
    validate_slot_snapshot(expected_options)
