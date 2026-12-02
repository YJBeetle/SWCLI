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
and file hash, then confirm reader exit. Use the internal probe from a pinned checkout with the candidate wheel and
pywin32 installed in an isolated Windows Python environment.

```powershell
python -I scripts/ci/verify-revolve-angle-edit-native.py --fixture $source --solidworks-exe $swExe --output-dir $evidence
```

The probe checks an invalid target, stale update stamp, repeat request and
read-only request before accepting its mutation and reload evidence. The
source fixture must be the accepted 120° part. The probe copies it and
preserves both the input copy and the newly saved 90° part for review.

## Public candidate

Discover the exact document-local handle with
`swcli feature list --revolves --document DOCUMENT --json`. The default
`feature list` still enumerates extrusion handles. Acquire a writer lease and
use the current document update stamp:

```text
swcli feature set-revolve-angle FEATURE --angle-deg 90 --document DOCUMENT --if-update-stamp STAMP --lease LEASE --json
```

The public native gate exercises this CLI against an owned daemon, saves a
new part, and checks the same part after the writer exits in a separate
SOLIDWORKS process. Invoke the outer supervisor with `--public` and the same
fixture, installation, and fresh output-directory arguments shown above.
The internal gate and the public gate carry separate acceptance evidence.
