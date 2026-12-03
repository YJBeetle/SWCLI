"""Public operation names for native drawing table instances."""

HOLE_INSPECT = "drawing.hole-table.inspect"
HOLE_INSERT = "drawing.hole-table.insert"
REVISION_INSPECT = "drawing.revision-table.inspect"
REVISION_INSERT = "drawing.revision-table.insert"
REVISION_EDIT = "drawing.revision-table.edit"
REVISION_PRINT = "drawing.revision-table.print-pdf"

HOLE_OPERATIONS = (HOLE_INSPECT, HOLE_INSERT)
REVISION_OPERATIONS = (REVISION_INSPECT, REVISION_INSERT, REVISION_EDIT, REVISION_PRINT)
WRITE_OPERATIONS = (HOLE_INSERT, REVISION_INSERT, REVISION_EDIT)
OPERATIONS = (*HOLE_OPERATIONS, *REVISION_OPERATIONS)
