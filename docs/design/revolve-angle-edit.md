# Offset revolve angle edit candidate

Use a disposable copy of the accepted front-plane offset rectangle part with
one 120° solid revolve. The next native probe narrows the operation to 120° →
90° for this single configuration. The rectangle spans x = 2–12 mm and
y = −5–15 mm. The directed construction axis runs from (0, −5, 0) to
(0, 15, 0) mm.

Bind the exact existing Revolution feature and construction axis. Before
mutation, require an active writable part outside sketch edit, an empty
selection, the guarded document stamp, an unambiguous profile and axis,
and a healthy one-body model matching the 120° oracle. Refuse stale stamps,
read-only documents, wrong feature types and other starting angles before
changing the definition.

Calibrate the native angle setter and definition commit in an owned process.
Preserve the first native failure and its mutation state. After rebuild,
independently read the same feature, axis, profile and 90° setting, then
compare the body with `offset_rectangle_expectation(90)`. Save a new part.
Confirm writer exit before opening the result in a separate SOLIDWORKS
process with actual resolved read-only access. Recheck angle, bindings, body
and file hash, then confirm reader exit. The current commit supplies the
geometry oracle. The native mutation and standalone probe remain pending.
