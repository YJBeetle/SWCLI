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
