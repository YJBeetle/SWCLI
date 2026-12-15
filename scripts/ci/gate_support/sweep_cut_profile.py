"""Offline S14 outlet sampling. No continuous tolerance or topology claim."""
import math


def analyze_outlet(edge):
    """Separate center displacement from sampled radial errors on the X=30 port."""
    samples = edge["samples"]
    if len(samples) != 129 or type(edge["is_circle"]) is not bool:
        raise ValueError("expected the full outlet census")
    points = []
    for sample in samples:
        x, y, z = sample["xyz_mm"]
        if not all(type(v) in (int, float) and math.isfinite(v) for v in (x, y, z)):
            raise ValueError("invalid point")
        if abs(x - 30) > 1e-6 or not 1 < math.hypot(y - 50, z) < 5:
            raise ValueError("point outside the outlet neighborhood")
        points.append((y - 50, z))
    if math.dist(points[0], points.pop()) > 1e-6:
        raise ValueError("open sample loop")
    angles = [math.atan2(z, y) for y, z in points]
    turns = [math.remainder(b - a, math.tau)
             for a, b in zip(angles, angles[1:] + angles[:1])]
    if (not all(0 < abs(step) < math.pi / 8 for step in turns)
            or not math.isclose(abs(math.fsum(turns)), math.tau)
            or any(step * turns[0] <= 0 for step in turns)):
        raise ValueError("expected one complete ordered circuit")

    # Solve the centered least squares system for y²+z² = 2ay+2bz+c.
    def mean(values):
        return math.fsum(values) / len(values)

    def centered(values):
        avg = mean(values)
        return [v - avg for v in values]

    def dot(u, v):
        return math.fsum(i * j for i, j in zip(u, v))

    ys, zs = zip(*points)
    squares = [y*y + z*z for y, z in points]
    u, v, w = map(centered, (ys, zs, squares))
    uu, uv, vv, uw, vw = dot(u, u), dot(u, v), dot(v, v), dot(u, w), dot(v, w)
    det = uu * vv - uv * uv
    if det <= 1e-12 * uu * vv:
        raise ValueError("degenerate circle fit")
    a = (uw * vv - vw * uv) / (2 * det)
    b = (vw * uu - uw * uv) / (2 * det)
    radius = math.sqrt(mean(squares) - 2*a*mean(ys) - 2*b*mean(zs) + a*a + b*b)
    return dict(samples=len(points), native_circle=edge["is_circle"],
                center_offset_yz_mm=[a, b], fitted_radius_mm=radius,
                design_peak_mm=max(abs(math.sqrt(q) - 3) for q in squares),
                residual_peak_mm=max(abs(math.hypot(y-a, z-b) - radius) for y, z in points),
                native_acceptance=False)
