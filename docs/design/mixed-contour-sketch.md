# One closed line and arc contour

With `profile="mixed"`, `sketch.contour` creates a closed line and arc loop
on a standard plane with optional round openings. See the
[front-plane batch example](batch-mixed.md) for the syntax, extrusion
binding and limits. The example below covers the default capsule form.

Without a profile, `sketch.contour` creates one fresh, horizontal capsule in
a writable part on the front plane. Start at the lower left tangent point and
supply the bottom line, right CCW semicircle, top line and left CCW semicircle,
in that order. The centers lie halfway up their respective ends. Position,
positive straight span and radius use sketch-local millimeters. Supply the
exact closing endpoint. Existing sketches are never edited by this operation.

## Offline preview

The development preview accepts a broader family of analytic loops. It
does not connect to SOLIDWORKS or grant permission to write those shapes.

From the checkout root, run this example to check a 20 mm straight span with
two 5 mm semicircular ends.

```sh
PYTHONPATH=src python3 scripts/dev/preview-sketch-contour.py <<'JSON'
{
  "start_mm": {"x": -10, "y": -5},
  "segments": [
    {"kind": "line", "end_mm": {"x": 10, "y": -5}},
    {"kind": "arc", "center_mm": {"x": 10, "y": 0},
     "end_mm": {"x": 10, "y": 5}, "direction": "ccw"},
    {"kind": "line", "end_mm": {"x": -10, "y": 5}},
    {"kind": "arc", "center_mm": {"x": -10, "y": 0},
     "end_mm": {"x": -10, "y": -5}, "direction": "ccw"}
  ]
}
JSON
```

Each segment starts at the preceding endpoint. The last endpoint must equal
`start_mm` exactly. Use 2–64 segments including at least one line and one
partial circular arc. All input points use sketch-local millimeters with
absolute coordinates up to 1,000,000 mm. Arc endpoints must agree on radius
within 1e-7 mm. Directions `ccw` and `cw` refer to sketch-local XY. Both major
and minor arcs are possible. The preview reports each start, end and optional
center as XY pairs in mm, signed sweep in radians, signed enclosed area in mm²
and perimeter in mm. This example gives 200 + 25π mm² and 40 + 10π mm.

The guard checks line and circle intersections analytically. It rejects gaps,
self-intersections, nonadjacent contacts, repeated vertices, short edges, tangent
reversals, redundant collinear corners and coincident arc supports, including
disjoint subarcs of one circle. It uses the polygon observation tolerance of
1e-6 mm and a two-tolerance vertex clearance. There is no snapping, automatic
closure, tessellation, hole, constraint or dimension creation.

## Public interfaces

Save the example JSON above as `capsule.json`. Use the same named session
for creation or selection, lease acquisition and writes. Set `DOC` to the
explicit document ID from `document create --type part` or `document list`,
`LEASE` to the token from `document lease acquire --document "$DOC"`, and
`STAMP` to the latest `document inspect --document "$DOC"` update stamp.

```sh
swcli --session modeler sketch contour --plane front \
  --start-mm "$(jq -c .start_mm capsule.json)" \
  --segments "$(jq -c .segments capsule.json)" \
  --document "$DOC" --lease "$LEASE" --if-update-stamp "$STAMP" --json
```

Alternatively call the SDK with the same context.

```python
import json, os
from pathlib import Path
from swcli.sdk import Client

params = dict(plane="front", **json.loads(Path("capsule.json").read_text()))
context = dict(document_id=os.environ["DOC"], lease_id=os.environ["LEASE"],
               expected_update_stamp=int(os.environ["STAMP"]))
profile = Client(session_id="modeler").sketch.contour(**params, **context).result
```

The MCP `execute` tool accepts `{"operation": "sketch.contour", "parameters":
params, "session_id": "modeler", **context}` in Python notation. Use one
interface per creation. From the successful result take `sketch.sketch_id`
and `document.update_stamp`. Pass that ID to `feature extrude ID --depth-mm 10`
for a boss or `feature cut-extrude ID --depth-mm 5` for a blind cut into an
existing intersecting solid. Keep the same document and lease and supply
the new stamp. Verify the result before saving. If a native write fails,
inspect the returned sketch handle and document state before retrying.
A partially created sketch may remain.

The [verified public gate](../verification/public-modeling-sheets-2026-12-12.md) in `scripts/ci/gate_support/public_contour.py`
checks the sample boss, a 5 mm blind cut in a 40 × 30 × 10 mm block and
a translated capsule centered at (3, 2) with span 16 mm and radius 3 mm.
It compares geometry, volume, area and centroid across a read-only reopen.
See [the private Windows run](../verification/next-native-2026-12-12.md)
for the original sample boss. That run did not exercise the public routes,
the translated profile or the cut.

## Private native probe

`scripts/ci/gate_support/contour_native.py` supplies a single fixed
`probe_capsule` case to an external owned-host supervisor. No launch route is
enabled. The caller must independently verify the candidate wheel, acquire an
exclusive fresh process, bind its identity and retain the native handle before
supplying the admitted PID, STA app, synchronous trace callback, empty case
record and `live={"document": None}`. It owns failure recording, closing the
generated unsaved document, bounded cleanup and actual numeric exit evidence.
Do not run against an attached session.

The case checks scoped AddToDB, post-solve closure and every native line and arc,
including [rotation relative to the sketch plane](https://help.solidworks.com/2021/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ISketchArc~GetRotationDir.html).
It checks the absorbed sketch's native identity and geometry again after a
10 mm blind boss. The expected volume is 2000 + 250π mm³ and surface area
800 + 150π mm². A successful geometry observation alone cannot establish
process health or save/reopen behavior.

Before expanding beyond this family, verify both windings on front, top and right planes, include
minor, major and concave fixtures, independently measure the resulting solids
and verify save plus fresh read-only reopen, source integrity and cleanup. Polygon and through-all eligibility is unchanged.
The [separate depth experiment](contour-depth-check.md) covers a single
10 to 15 mm transition on the centered boss.

### One supervised save and reopen smoke

The installed-wheel supervisor may invoke the following hook from its own
`python -I` worker after independently admitting an exclusive, empty CAD
process. Use the exact PID from that admission and a fresh existing evidence
directory. The hook has no host launcher and does not accept an existing model.

```python
import importlib.util

spec = importlib.util.spec_from_file_location("contour_smoke", contour_native_path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
report = module.run_smoke(app, output_dir, admitted_pid=admitted_pid)
```

Supply the path to `scripts/ci/gate_support/contour_native.py` as
`contour_native_path`. The optional third positional argument `swconst` is
unused. Keep stderr when setting `SWCLI_TRACE_NATIVE_CALLS=1` inside an
outer native request trace.

The hook exclusively creates `contour-smoke`, runs the front-plane CCW case,
saves `Contour.SLDPRT` once, closes it, checks an empty catalog and reopens it
read-only in the same process. It rediscovers the extrusion and its absorbed
profile, checks geometry, definition, document state and file SHA-256 and
closes the reader. The original OpenDoc6 warning mask is retained independently
of the actual read-only and view-only checks. Inspect `report.json` and
`trace.jsonl` for the first failure and cleanup. The hook raises on failure.
The outer supervisor remains responsible for timeouts, native process identity,
natural numeric exit, and residual process checks. The smoke does not establish
separate-process reopen or public write acceptance.
