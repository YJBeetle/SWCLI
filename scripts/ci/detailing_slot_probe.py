"""Private observation for a caller-owned 33.5.0 drawing fixture.

The caller retains the owned process handle and owns all document lifecycle.
This module does not start a host or issue native writes.
"""

from swcli.document_detailing_lines import DETAILING_LINE_SNAPSHOT_FIELDS
from swcli.hosts import windows_document_detailing as detailing
from swcli.hosts.windows import _com_value
from swcli.hosts.windows_feature_inspection import _same

PART_SLOTS = "auto_center_marks.part_slots"
SNAPSHOT_FIELDS = {
    **DETAILING_LINE_SNAPSHOT_FIELDS,
    PART_SLOTS: "swDetailingAutoInsertCenterMarksForSlots",
    "auto_center_marks.assembly_slots": "swDetailingAutoInsertCenterMarksForSlotsAsm",
    "auto_center_marks.assembly_holes": "swDetailingAutoInsertCenterMarksForHolesAsm",
    "auto_center_marks.assembly_fillets": "swDetailingAutoInsertCenterMarksForFilletsAsm",
}

# Retained SW2025 SP5 enum dump. Compare the live type library against this
# diagnostic profile. Native getters use the resolved symbols, not these IDs.
REFERENCE_CONSTANTS = {
    "swDetailingAutoInsertCenterLines": 190,
    "swDetailingAutoInsertCenterMarksForHoles": 308,
    "swDetailingAutoInsertCenterMarksForFillets": 309,
    "swDetailingConnectionLinesHolePatternsCenterMarks": 599,
    "swDetailingAutoInsertCenterMarksForSlots": 402,
    "swDetailingAutoInsertCenterMarksForSlotsAsm": 449,
    "swDetailingAutoInsertCenterMarksForHolesAsm": 447,
    "swDetailingAutoInsertCenterMarksForFilletsAsm": 448,
    "swDetailingNoOptionSpecified": 0,
}


def _checked_snapshot(values):
    if (type(values) is not dict or set(values) != set(SNAPSHOT_FIELDS)
            or any(type(value) is not bool for value in values.values())):
        raise ValueError("expected exactly eight Boolean drawing detailing values")
    return dict(values)


def expected_slot_snapshot(before, *, field, value):
    """Predict a single transition for offline comparison, without authorizing it."""
    if field != PART_SLOTS or type(value) is not bool:
        raise ValueError("only the part slot Boolean is in the proposed write matrix")
    return {**_checked_snapshot(before), PART_SLOTS: value}


def observe_slots(*, app, document, owned_pid):
    """Return eight observed Booleans and constants without touching the drawing."""
    if type(owned_pid) is not int or owned_pid <= 0 or not detailing._native_windows():
        raise ValueError("the diagnostic requires an owned native Windows host")

    def verify_host():
        pid = _com_value(app, "GetProcessID")
        if type(pid) is not int or pid != owned_pid or _com_value(app, "RevisionNumber") != "33.5.0":
            raise ValueError("the diagnostic requires the retained SOLIDWORKS 33.5.0 process")

    verify_host()
    kind = _com_value(document, "GetType")
    if type(kind) is not int or kind != 3:
        raise ValueError("the diagnostic target must be a drawing")
    snapshot = detailing._snapshot(app, document)
    _, foreground, edit, _, _ = snapshot
    if (foreground is None or _same(app, foreground, document)
            or not detailing._writable_context(app, edit)
            or _com_value(document, "IsOpenedViewOnly") is not False):
        raise ValueError("the diagnostic requires a background ordinary drawing sheet")

    constants = detailing._constants(app, fields=SNAPSHOT_FIELDS)
    if constants != REFERENCE_CONSTANTS or any(type(value) is not int for value in constants.values()):
        raise RuntimeError("installed detailing enum map differs from the retained 33.5.0 reference")
    options = _checked_snapshot(detailing._read_options(document, constants, fields=SNAPSHOT_FIELDS))
    detailing._verify(app, document, snapshot)
    verify_host()
    return {"options": options, "official_constants": dict(constants)}
