"""Part Diameter primary-precision bindings and calibrated public transitions."""

PRIMARY = 24
DIAMETER = 204
BINDINGS = {
    "diameter": (PRIMARY, DIAMETER),
    "general": (PRIMARY, 200),
    "linear": (PRIMARY, 206),
    "radius": (PRIMARY, 208),
    "hole_callout": (PRIMARY, 205),
    "diameter_alternate": (26, DIAMETER),
    "diameter_tolerance": (25, DIAMETER),
}
SAME_VALUES = (0, 3, 7, 8)
WRITE_TRANSITION = (3, 7)

READ_PROFILE = "document.diameter-precision-profile"
SET_PRECISION = "document.diameter-precision-set"


def permits_transition(before, after):
    return (type(before) is int and type(after) is int
            and ((before, after) == WRITE_TRANSITION or before == after and before in SAME_VALUES))
