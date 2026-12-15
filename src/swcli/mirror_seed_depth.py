"""Bounded M15 candidate contract; portable checks are not native acceptance."""

import math

OPERATION = "feature.set-mirror-seed-depth"
DESCRIPTION = (
    "Candidate: change only the exact blind Cut seed of a full-feature Right mirror "
    "from 4 to 6 mm or 6 to 4 mm on the fixed 60 x 30 x 10 mm part. "
    "Requires exact seed/mirror IDs, document, update stamp and lease. "
    "Unknown native definitions refuse; Windows propagation acceptance is pending."
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def near(actual, expected):
    return type(actual) in (int, float) and math.isfinite(actual) and math.isclose(
        actual, expected, rel_tol=0, abs_tol=1e-5
    )


def verify_geometry(faces, metrics, depth):
    """Check all fixed planar boundaries, two walls/bottoms, mass and centroid.

    Plane points are not face centroids. Only their normal coordinate is used.
    The native adapter additionally checks the exact twelve outer box edges.
    """
    require(type(depth) in (int, float) and depth in (4, 6), "unsupported mirror depth")
    require(isinstance(faces, (list, tuple)) and len(faces) == 10, "expected ten complete faces")
    boundaries = []
    cylinders = []
    bottoms = 0
    for face in faces:
        kind = face["surface_kind"]
        if kind == "cylinder":
            data = face["surface_geometry"][kind]
            x, y, _ = data["axis_point_mm"]
            ax, ay, az = data["axis_direction"]
            require(near(y, 0) and near(ax, 0) and near(ay, 0) and near(abs(az), 1)
                    and near(data["radius_mm"], 2)
                    and near(face["area_mm2"], 4 * math.pi * depth),
                    "mirror cylinder radius/axis/wall depth differs")
            cylinders.append(x)
        elif kind == "plane":
            plane = face["surface_geometry"][kind]
            normal, point = plane["outward_normal"], plane["point_mm"]
            matches = [(axis, sign) for axis in range(3) for sign in (-1, 1)
                       if all(near(v, sign if i == axis else 0) for i, v in enumerate(normal))]
            require(len(normal) == len(point) == 3 and len(matches) == 1, "unrecognized planar boundary")
            axis, sign = matches[0]
            position = point[axis]
            if axis == 2 and sign == -1 and near(position, depth):
                require(near(face["area_mm2"], 4 * math.pi), "blind bottom area differs")
                bottoms += 1
            else:
                expected_position = sign * (30, 15, 0)[axis] if axis < 2 else (10 if sign == 1 else 0)
                expected_area = (300, 600, 1800)[axis] - (8 * math.pi if axis == 2 and sign == -1 else 0)
                require(near(position, expected_position) and near(face["area_mm2"], expected_area),
                        "outer boundary or entrance area differs")
                boundaries.append((axis, sign))
        else:
            raise ValueError("unknown surface in mirror fixture")
    require(sorted(boundaries) == [(a, s) for a in range(3) for s in (-1, 1)]
            and bottoms == 2 and len(cylinders) == 2
            and all(near(a, b) for a, b in zip(sorted(cylinders), (-10, 10))),
            "mirror holes, blind bottoms or complete boundaries differ")
    volume = 18000 - 8 * math.pi * depth
    require(type(metrics["solid_body_count"]) is int and metrics["solid_body_count"] == 1
            and near(metrics["volume_mm3"], volume)
            and near(metrics["surface_area_mm2"], 5400 + 8 * math.pi * depth)
            and all(near(metrics["centroid_mm"][a], v) for a, v in zip(
                "xyz", (0, 0, (90000 - 4 * math.pi * depth * depth) / volume))),
            "mirror volume, surface area or centroid differs")


def result_fields(record, boolean, state, metrics):
    """Small additive contract, leaving the generic depth operation unchanged."""
    lifecycle = record({key: boolean for key in (
        "attempted", "acquired", "release_attempted", "released", "state_restored")},
        ("attempted", "acquired", "release_attempted", "released", "state_restored"))
    definition = record({
        "plane_type": {"const": 1}, "plane_matches": {"const": True},
        "seed_matches": {"const": True}, "seed_count": {"const": 1},
        "face_count": {"const": 0}, "geometry_pattern": {"const": False},
    }, ("plane_type", "plane_matches", "seed_matches", "seed_count", "face_count", "geometry_pattern"))
    observation = record({
        "ok": boolean, "selection_access": lifecycle, "before": state, "after": state,
        "definition": definition, "depth_mm": {"type": "number", "enum": [4, 6]},
        "metrics": metrics, "tree_preserved": {"const": True},
        "cleanup_errors": {"type": "array", "items": record({
            "stage": {"type": "string"}, "error": {"type": "string"}}, ("stage", "error"))},
        "error": record({"type": {"type": "string"}, "message": {"type": "string"}}, ("type", "message")),
    }, ("ok", "selection_access", "cleanup_errors"))
    return {
        "mirror_id": {"type": "string", "pattern": "^f-[a-z0-9]{6}$"},
        "mirror_checks": record({"before": observation, "after": observation}, ("before",)),
        "observation_may_have_changed": boolean,
    }


def validate_result(result):
    """Require full dependency/restoration/geometry evidence, never just flags."""
    for row in result.get("mirror_checks", {}).values():
        life = row["selection_access"]
        require(not life["acquired"] or life["attempted"], "mirror access without attempt")
        require(not life["release_attempted"] or life["attempted"], "mirror release without attempt")
        require(not life["released"] or life["release_attempted"], "mirror release without call")
        require(not life["state_restored"] or life["released"], "mirror restoration without release")
        if row["ok"]:
            require(all(life.values()) and not row["cleanup_errors"] and "error" not in row,
                    "incomplete mirror restoration")
            require(all(key in row for key in ("definition", "depth_mm", "metrics", "tree_preserved", "before", "after")),
                    "missing mirror evidence")
            require(row["after"]["update_stamp"] - row["before"]["update_stamp"] in (0, 2),
                    "unknown mirror observation stamp delta")
            require(all(row["before"][key] == row["after"][key] for key in (
                "configuration", "modified", "editing", "foreground_present")), "mirror access changed state")
    require(result.get("observation_may_have_changed") is any(
        row["selection_access"]["attempted"] for row in result.get("mirror_checks", {}).values()),
        "mirror observation mutation flag contradicts access attempts")
    if not result["ok"]:
        return
    checks = result["mirror_checks"]
    require(result["feature_id"] != result["mirror_id"] and result["feature"]["kind"] == "cut-extrude"
            and result["depth_changed"] is True and checks["before"]["ok"] and checks["after"]["ok"],
            "mirror success requires two distinct features and successful observations")
    require((checks["before"]["depth_mm"], checks["after"]["depth_mm"]) in ((4, 6), (6, 4))
            and near(result["before_depth_mm"], checks["before"]["depth_mm"])
            and near(result["requested_depth_mm"], checks["after"]["depth_mm"]), "mirror transition differs")
    for phase, metric_key in (("before", "measurement_before"), ("after", "measurement_after")):
        row = checks[phase]
        depth = row["depth_mm"]
        volume = 18000 - 8 * math.pi * depth
        for measured in (row["metrics"], result[metric_key]):
            require(measured["solid_body_count"] == 1 and near(measured["volume_mm3"], volume)
                    and near(measured["surface_area_mm2"], 5400 + 8 * math.pi * depth)
                    and all(near(measured["centroid_mm"][a], v) for a, v in zip(
                        "xyz", (0, 0, (90000 - 4 * math.pi * depth * depth) / volume))),
                    "mirror mass evidence differs")
