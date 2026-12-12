# Offline rectangle with circular holes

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
Future native verification must identify all closed loops, check solid volume
and through holes, then verify the saved model after a fresh read-only reopen.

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
