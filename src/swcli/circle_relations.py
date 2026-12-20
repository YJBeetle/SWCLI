"""Cross-check circle relation observations against sketch-local segment IDs."""

from math import isclose


def validate_relations(rows, relations):
    radii = {row["references"]["segment"]: row["geometry"]["radius_mm"] for row in rows
             if row["geometry"].get("complete_circle") is True and row["type_code"] == 1}
    if not radii:
        raise ValueError("expected at least one complete circle")
    pairs, names = set(), set()
    configuration = None
    for item in relations:
        if item["kind"] == "equal_radius":
            a, b = item["first"], item["second"]
            pair = frozenset((a, b))
            if (a == b or pair in pairs or a not in radii or b not in radii
                    or not isclose(radii[a], radii[b], abs_tol=1e-6, rel_tol=0)):
                raise ValueError("duplicate, foreign or unequal circle pair")
            pairs.add(pair)
        elif item["kind"] == "diameter":
            key, name = item["segment"], item["native_name"]
            if configuration is None:
                configuration = item["configuration"]
            if (not configuration or configuration != item["configuration"] or not name.strip()
                    or name in names or key not in radii or item["driven_state"] not in (1, 2)
                    or not isclose(2*radii[key], item["diameter_mm"], abs_tol=1e-6, rel_tol=0)):
                raise ValueError("diameter does not match its circle or configuration")
            names.add(name)
        else:
            raise ValueError("unsupported circle relation")
