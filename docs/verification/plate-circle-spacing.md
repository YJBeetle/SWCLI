# Private two-hole sketch measurements

Run this offline with SWCLI installed from the reviewed checkout. The input
is an original ZIP from the existing generated-plate run. Obtain its SHA-256
independently from the artifact record or transfer receipt. The script only
reads the ZIP and writes its JSON result to stdout. It copies the daemon
trace and three replies to a temporary directory for the existing trace
checker. No executable code is loaded from the ZIP.

```sh
python -IB scripts/dev/audit_plate_circle_spacing.py "$ARCHIVE" --sha256 "$DIGEST" --root public-plate-sizes
```

Use `receipt/public-plate-sizes` for the corresponding supervised VM archive.
Use `public-plate` for the earlier fixed-size trial. The original host and
transport audits still apply separately. This reader checks the inner
report's CAD and daemon exits, cleanup, 21 paired edits, three native part
hashes, save, close, resolved read-only reopen and final close. It cannot
attest the outer scheduler, host architecture or installed wheel.

## Measurements

Each phase independently follows the single listed absorbed sketch and
its boss. The reader must have fresh document, sketch and feature IDs.
`sketch.inspect` records `GetSketchSegments`, `IsCircle`, `GetCenterPoint2`
and `GetRadius` in sketch-local millimetres. The calculation uses these
observations alone. The input dimensions and solid faces serve as checks.
For these front-plane fixtures the model cylinder axes project onto the
same XY coordinates. The script requires exactly two complete circles,
four frame edges and a unique corresponding wall for each circle.

The JSON preserves each observed XY center and diameter, sorted by
descending X then Y for display. The spacing is Euclidean. Matching across
the reopen uses centers and diameters within 0.000001 mm, independent of
segment order, with a separate spacing check. The tests reverse native
enumeration, including an equal-diameter pair, and reject extra or
coincident circles, ambiguous sketches, stale handles and geometry drift.
They leave the public creation request's required order intact.

| Parameterized fixture | Spacing (mm) | Diameters (mm) |
| --- | ---: | --- |
| CLI | 24 | 6, 6 |
| SDK | √697 | 9, 5 |
| MCP | 24 | 10, 8 |

These are expected values exercised with mock native objects. They do not
constitute a new SOLIDWORKS run or evidence of driving dimensions.

## Recovered fixed-size observations

The following original ZIPs matched the retained GitHub artifact digests.
All nine CLI, SDK and MCP cases measured (4, 2) and (−3, −1) mm, diameters
2 and 4 mm, and spacing √58 mm both before save and after reopen. This
result concerns only the plate portion of each archive.

| Run | Artifact | SHA-256 |
| --- | --- | --- |
| 48989239460 | 16624966499 | `c8bc92102edbb51f8edd41fe124566cdc7abb273ed5a076066f41befb83a02a2` |
| 48994414586 | 16626251582 | `9beece42b7f30f522e0caa13a014fdefef7e7b4a5c59b85166b000f0168549a4` |
| 48998737128 | 16628862186 | `e212800f6356fbd075ad397ab38a8b333f2d880f7431b4f53b55546a6fc3fadf` |
