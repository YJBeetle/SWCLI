"""Independent section integral for a perpendicular pair of extruded star polygons."""
import math


def profile(teeth, phase_deg=0.):
    if teeth not in (20, 30):
        raise ValueError("only the synthetic 20/30 pair")
    points = []
    for i in range(2*teeth):
        radius = teeth/2 + (1 if i % 2 == 0 else -1.25)
        angle = math.pi*i/teeth + math.radians(phase_deg)
        points.append((radius*math.cos(angle), radius*math.sin(angle)))
    return points


def _cuts(poly, limits):
    # Each scanline interval endpoint is affine between vertex/clip events.
    values = {y for _, y in poly}
    for (x, y), (u, v) in zip(poly, poly[1:] + poly[:1]):
        for limit in limits:
            if min(x, u) < limit < max(x, u):
                values.add(y + (v-y)*(limit-x)/(u-x))
    return values


def _width(poly, limits, y):
    hits = sorted(x + (u-x)*(y-v)/(w-v)
                  for (x, v), (u, w) in zip(poly, poly[1:] + poly[:1])
                  if min(v, w) <= y < max(v, w))
    if len(hits) % 2:
        raise ValueError("open section")
    return math.fsum(max(0., min(hi, limits[1])-max(lo, limits[0]))
                     for lo, hi in zip(hits[::2], hits[1::2]))


def overlap(driver_deg, follower_deg, x_limits=(9.2, 11.2), z_limits=(14.2, 16.2)):
    """Driver in XY, follower in ZY. Positive X rotation decreases the ZY angle."""
    driver, follower = profile(20, driver_deg), profile(30, -follower_deg)
    cuts = sorted(_cuts(driver, x_limits) | _cuts(follower, z_limits))
    # Two-point Gauss integrates each product of affine widths exactly.
    def section(y):
        return _width(driver, x_limits, y)*_width(follower, z_limits, y)
    pieces = []
    for lo, hi in zip(cuts, cuts[1:]):
        half, mid = (hi-lo)/2, (hi+lo)/2
        if half > 1e-12:
            shift = half/math.sqrt(3)
            pieces.append(half*(section(mid-shift)+section(mid+shift)))
    return math.fsum(pieces)
