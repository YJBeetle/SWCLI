"""Equal 2 mm setback on an outer rim of a disk or through-bored cylinder."""
import math

TARGET = "cylinder-outer-rim"
SECOND_TARGET = "cylinder-second-outer-rim"


def volumes(radius, bore, length, opposite=False):
    if not all(type(x) in (int, float) and math.isfinite(x) for x in (radius, bore, length)):
        raise ValueError("nonfinite cylinder dimensions")
    if bore < 0 or radius-bore <= 2+1e-6 or length <= (4 if opposite else 2)+1e-6:
        raise ValueError("insufficient radial or axial chamfer clearance")
    before = math.pi * (radius-bore) * (radius+bore) * length
    removed = 4 * math.pi * (radius - 2/3)
    if not math.isfinite(before) or math.ulp(before) > 1e-6:
        raise ValueError("cylinder volume exceeds measurement resolution")
    if opposite:
        before -= removed
    return before, before-removed
