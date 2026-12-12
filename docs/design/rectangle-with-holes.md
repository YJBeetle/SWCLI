# Rectangle with circular holes

## Offline preflight

This internal preflight checks one axis-aligned rectangle and 1–64 circular
voids in sketch-local millimeters. It has no CLI, SDK, MCP or CAD operation.
Run the following example from the checkout root.

```sh
PYTHONPATH=src python3 - <<'PY'
from swcli.multi_loop_geometry import validate_rectangle_with_holes
profile = validate_rectangle_with_holes(
    {"x": -10, "y": -5}, {"x": 10, "y": 5},
    [{"center_mm": {"x": 4, "y": 2}, "radius_mm": 1},
     {"center_mm": {"x": -3, "y": -1}, "radius_mm": 2}],
)
print(profile.area_mm2, profile.perimeter_mm, profile.centroid_mm)
PY
```

Use ordered lower-left and upper-right corners. Each coordinate must be
finite and within ±1,000,000 mm. The existing polygon guard checks the
counterclockwise frame. Each radius must exceed 2 × 10⁻⁶ mm. Every disk must
clear all four sides and every other disk by more than 2 × 10⁻⁶ mm plus a
rounding allowance of four floating-point steps at the largest absolute
frame coordinate. Tests use the center-to-wall distance and pairwise
Euclidean center distances, so nested disks and tangencies fail. Input hole
order is preserved.

The example gives net area A = 200 − 5π mm², perimeter including all inner
boundaries 60 + 6π mm, and centroid (8π/A, 2π/A) mm for A in mm².


## Private Windows probe

On a dedicated idle Windows CI host with the matching wheel installed,
pywin32 and the existing SOLIDWORKS installation at
`C:\Program Files\SOLIDWORKS\SLDWORKS.exe`, run once from this checkout
with a new output directory and an existing parent.

```powershell
python -I scripts/ci/verify-multi-loop.py --write-generated-part --output-dir .\multi-loop-01
```

The probe first checks the example and four invalid profiles (wall contact,
circle contact, overlap and nesting). It reuses the circle-position retained
process handle and generated-part harness. On the front plane it draws four
lines and two full circles in one sketch, checks three closed contours, and
extrudes the whole sketch once to a blind depth of 10 mm. The single solid
must measure 2000 − 50π mm³ with surface area 1000 + 50π mm² and centroid
(8π/A, 2π/A, 5) mm. Both end faces must have three loops each, each side
face one, and the two cylindrical walls must match the hole axes, radii and
full-depth areas.

After saving `MultiLoop.SLDPRT` once, the probe closes the part, checks
an empty catalog, and independently rediscovers the boss and absorbed sketch
after a read-only reopen in the same process. It repeats the sketch, feature,
solid and topology checks, checks the configuration, clean state and stable
update stamp, and compares file hashes after both closes. Reopen warning
masks remain in `report.json`. Retain that file, the part, `preflight.json`,
`trace.jsonl`, `native-call.jsonl`, `identity.json`, `admission.json` and
`exit.json`. Require both the harness and held CAD process to exit with
numeric zero. The caller must bound the run and check for residual processes.
This private case cannot establish public operation or separate-process
reopen support.

### Private run on 2026-12-12

The private probe at `b75260c5ac7aa514f0758fa2f102a49965f9cb88` ran on
SOLIDWORKS 33.5.0 in Windows ARM64 with AMD64 Python and CAD processes.
It observed three closed contours, six planes, two cylindrical walls and
three loops on each end face. Before save and after same-process read-only
reopen, the volume was 1842.920367 mm³, surface area 1157.079633 mm² and
centroid approximately (0.136375, 0.034094, 5) mm. Both save and open had
zero errors and warnings. The held CAD process, worker, launcher and task
exited 0 with no forced cleanup. This run predates the public operation.

| Evidence | SHA-256 |
| --- | --- |
| v03-loops-b75260c5ac7a-01-original.zip | `fc8c0814332f730d2941d4e8d12385d68faeb46b267990c6657d6ff9f7a2a37b` |
| Installed wheel | `9d04a61f90cb893de9e60f14c80116fcf9b0ee8fe514885a8804b426004e8544` |
| MultiLoop.SLDPRT | `35d3a847ed254f2adf333fd3ff9228cdc9ab907fb317944f7b48c2a64b2e9257` |

## Public candidate

`feature.two-hole-plate` creates the example sketch and its blind boss in
one request. Only the exact ordered dimensions below are accepted. Start
with an active, blank, unsaved, writable single-configuration part on native
Windows SOLIDWORKS 2025 SP5. Clear selections and finish any active command
or sketch edit. In the same session, take `DOC` from `document create --type
part`, `LEASE` from `document lease acquire --document "$DOC"`, and `STAMP`
from the latest `document inspect --document "$DOC"`. Choose one interface.

```sh
swcli --session modeler feature two-hole-plate --plane front \
  --lower-left-mm '{"x":-10,"y":-5}' --upper-right-mm '{"x":10,"y":5}' \
  --holes '[{"center_mm":{"x":4,"y":2},"radius_mm":1},{"center_mm":{"x":-3,"y":-1},"radius_mm":2}]' \
  --depth-mm 10 --document "$DOC" --lease "$LEASE" --if-update-stamp "$STAMP" --json
```

```python
import os
from swcli.sdk import Client

params = dict(plane="front", lower_left_mm={"x": -10, "y": -5},
              upper_right_mm={"x": 10, "y": 5}, depth_mm=10,
              holes=[{"center_mm": {"x": 4, "y": 2}, "radius_mm": 1},
                     {"center_mm": {"x": -3, "y": -1}, "radius_mm": 2}])
context = dict(document_id=os.environ["DOC"], lease_id=os.environ["LEASE"],
               expected_update_stamp=int(os.environ["STAMP"]))
result = Client(session_id="modeler").feature.two_hole_plate(**params, **context).result
```

For MCP, pass `dict(operation="feature.two-hole-plate", parameters=params,
session_id="modeler", **context)` to `execute`. Use the returned
`sketch_id` and `feature_id` with `sketch inspect` and `feature inspect`.
Save separately using the returned update stamp. If the operation fails
with `modification_may_have_happened`, inspect the document and any returned
handles before another write. The sketch or boss may already exist.

### Public Windows verification

Run the following on an idle native x64 Windows CI host with the matching
wheel and MCP dependencies installed. The output directory must be new.

```powershell
python -I scripts/ci/verify-public-next.py --output "$env:RUNNER_TEMP\public-plate"
```

Each client creates a separate part. The verifier checks the stale CLI
request, binds native calls to each successful request, inspects the
absorbed sketch, boss, faces and solid metrics, saves once and rediscovers
the model after a read-only reopen. Check the supervisor's daemon and CAD
exit codes separately. Public Windows execution remains pending.
