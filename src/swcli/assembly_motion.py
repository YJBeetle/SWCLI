"""Discrete overlap observations for virtual assembly motion."""
import math
import sys


def _positive(value):
    return type(value) in (int, float) and 0 < value <= sys.float_info.max


def scan(angles_deg, measure, *, volume_limit_mm3):
    """Measure each requested pose independently. Indices follow traversal order.

    Empty intersections imply zero reported volume at a sample, with no claim
    about clearance, contact or the intervals between samples.
    """
    if not _positive(volume_limit_mm3):
        raise ValueError("expected a positive finite overlap volume limit")
    if not isinstance(angles_deg, (list, tuple)) or not 1 <= len(angles_deg) <= 361:
        raise ValueError("expected 1 to 361 angles")
    angles = tuple(angles_deg)
    if any(type(a) not in (float, int) or not -3600 <= a <= 3600 for a in angles):
        raise ValueError("angle outside the supported range")
    ascending = angles[-1] > angles[0]
    if any(a == b or (a < b) != ascending for a, b in zip(angles, angles[1:])):
        raise ValueError("expected strictly monotonic angles")

    samples = []
    first = peak = None
    for index, angle in enumerate(angles):
        pieces = measure(angle)
        if not isinstance(pieces, list) or not all(_positive(v) for v in pieces):
            raise ValueError("invalid intersection volumes")
        try:
            total = math.fsum(pieces)
        except OverflowError as exc:
            raise ValueError("intersection volume overflow") from exc
        if total > volume_limit_mm3 and not math.isclose(total, volume_limit_mm3, rel_tol=1e-9):
            raise ValueError("overlap exceeds the smaller solid volume")
        if pieces:
            if first is None:
                first = index
            if peak is None or total > samples[peak]["overlap_mm3"]:
                peak = index
        samples.append(dict(angle_deg=angle, overlap_mm3=total, piece_count=len(pieces)))
    return dict(samples=samples, first_hit_index=first, peak_index=peak)
