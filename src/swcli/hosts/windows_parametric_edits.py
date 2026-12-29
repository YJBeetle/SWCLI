"""Bounded edits on the leased, active part. Never save or replay a failed edit."""
from graphlib import CycleError, TopologicalSorter
import math
import operator
import re

from .. import guide_twelfth
from .. import parametric_edits as contract
from .windows import _com_value as read, _dispatch
from .windows_documents import diagnose_active_windows_document
from .windows_feature_selections import _null_dispatch
from .windows_parametric import _outputs, equation_curves, equations, spline_parameters, state
from .native_trace import native_call
from . import windows_equation_curve as xyz_edit
from .windows_equation_guides import bindings
from .windows_quartic_guide import ring_samples
from .windows_sketch_inspection import _feature_id


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _row(rows, name):
    candidates = [r for r in rows if r["global_variable"] and
                  r["expression"].partition("=")[0].strip() == '"' + name + '"']
    require(len(candidates) == 1, "global variable missing or ambiguous")
    return candidates[0]


def _checked(rows, change):
    row = _row(rows, change["name"])
    require(row["configuration_option"] == 2 and row["expression"] == change["expected"]
            and ("expected_coefficient" in change or
                 row["value"] == float(contract.LITERAL.fullmatch(change["expected"])[2])),
            "variable scope, expression or value changed")
    return row


def _verify(rows, change):
    row = _row(rows, change["name"])
    if "expected_coefficient" in change:
        expected = contract.coefficient_expression(change)
        require(row["configuration_option"] == 2 and
                row["expression"].partition("=")[2].strip() == expected.partition("=")[2].strip(),
                "equation coefficient readback mismatch")
        return
    match = contract.LITERAL.fullmatch(row["expression"])
    require(match and match[1] == change["name"] and row["configuration_option"] == 2
            and float(match[2]) == row["value"] == change["value"], "variable readback mismatch")


def _curve(frame, data, *, edited=False):
    features = [f for f in frame["features"] if f["name"] == data["sketch"]]
    require(len(features) == 1 and len(features[0].get("equation_curves", [])) == 1,
            "expected one 3D equation curve")
    curve = features[0]["equation_curves"][0]
    interval = data.get("parameter_range" if edited else "expected_range", [0., 1.])
    require(curve["segment_id"] == data["segment_id"] and curve["parameter_range"] == interval
            and not curve["angle_range"] and curve["rotation_and_offsets"] == [0., 0., 0.]
            and curve["locked"] == [False, False], "unsupported curve state")
    return curve


def _mark(result):
    result.update(attempted=True, may_have_changed=True)


def _enabled(manager):
    # SW 2025 SP5 returned Disabled(1)=True for a newly created, active
    # variable even when the model's disabled count was zero. Reject the
    # whole model if any equation is disabled, including unlisted rows.
    count = read(manager, "GetDisabledEquationCount")
    require(type(count) is int and count == 0, "disabled equations or unknown equation state")
    require(read(manager, "LinkToFile") is False, "linked equations are read-only")


def _affected_names(frame, changes):
    dependents = {}
    for row in frame["equations"]:
        lhs, _, rhs = row["expression"].partition("=")
        for name in re.findall(r'"([^"]+)"', rhs):
            dependents.setdefault(name.casefold(), set()).add(lhs.strip().strip('"').casefold())
    pending = [c["name"].casefold() for c in changes]
    affected = set()
    while pending:
        name = pending.pop()
        if name not in affected:
            affected.add(name)
            pending.extend(dependents.get(name, ()))
    return affected


def _ring_variable_plan(frame, data):
    """Admit only the single-variable quartic or degree-12 ring after full-tree inspection."""
    xyz = ['2.7+"bulge"*t*(1-t)' + contract.QUARTIC_FACTOR, '30*t', '0*t']
    curves = [(feature, curve) for feature in frame["features"]
              for curve in feature.get("equation_curves", [])]
    if (not any(curve["xyz"] in (xyz, list(guide_twelfth.AFTER)) for _, curve in curves)
            or "bulge" not in _affected_names(frame, data["changes"])):
        return None
    require(frame["scope"] == "tree_end" and "restore_before_feature" not in data
            and data["scope"] == "all-configurations" and len(data["changes"]) == 1
            and len(frame["equations"]) == len(curves) == 1, "expected only the ring bulge variable")
    change, = data["changes"]
    require(set(change) == {"name", "expected", "value"} and change["name"] == "bulge"
            and change["value"] == 1.5 and _checked(frame["equations"], change)["value"] == 2,
            "expected ring bulge 2 to 1.5")
    feature, curve = curves[0]
    if curve["xyz"] == list(guide_twelfth.AFTER):
        require(curve["segment_id"] == [1, 2] and change["expected"] == '"bulge"= 2'
                and data["configuration"] == frame["configuration"], "unexpected degree-12 source")
    return dict(sketch=feature["name"], segment_id=curve["segment_id"], xyz=curve["xyz"],
                configuration=data["configuration"])


def _variable_curve_preflight(doc, frame, changes, approved_curve=None):
    """Follow quoted equation dependencies in the observed active configuration."""
    features = [f for f in frame["features"] if f.get("equation_curves") or
                (f.get("kind") == "3DProfileFeature" and f.get("suppressed"))]
    if not features:
        return
    affected = _affected_names(frame, changes)
    for feature in features:
        sketch = None
        curves = feature.get("equation_curves")
        if feature.get("suppressed"):
            # All-configuration writes can affect a guide hidden in this
            # configuration. Never unsuppress it or switch configurations.
            native = doc.FeatureByName(feature["name"])
            require(native is not None and read(native, "IsSuppressed") is True and
                    read(native, "GetTypeName2") == "3DProfileFeature", "suppressed sketch changed")
            sketch = read(native, "GetSpecificFeature2")
            require(sketch is not None, "suppressed sketch unavailable")
            curves = equation_curves(sketch)
        for curve in curves:
            if any(name.casefold() in affected for expr in curve["xyz"]
                   for name in re.findall(r'"([^"]+)"', expr)):
                require(curve is approved_curve or curve["xyz"] != list(guide_twelfth.AFTER),
                        "degree-12 variable changes require the measured ring")
                require(curve is approved_curve or not any(expr.endswith(contract.QUARTIC_FACTOR)
                                and contract.BEND.fullmatch(expr[:-len(contract.QUARTIC_FACTOR)])
                                for expr in curve["xyz"]),
                        "quartic guide variable changes are unverified")
                require(curve["locked"] == [False, False], "locked dependent curve")
                if sketch is None:
                    sketch = read(doc.FeatureByName(feature["name"]), "GetSpecificFeature2")
                _free_endpoints(sketch, curve)


_ARITHMETIC = {"+": operator.add, "-": operator.sub, "*": operator.mul, "/": operator.truediv}
_formula = contract._formula


def _evaluate_formula(program, values, count):
    stack = []
    for kind, token in program:
        if kind == "ref":
            stack.append(values[token])
        elif kind == "number":
            require(math.isfinite(token), "invalid derived operand")
            stack.append([token] * count)
        else:
            right, left = stack.pop(), stack.pop()
            require(token != "/" or all(v != 0 for v in right), "invalid derived operand")
            vector = [_ARITHMETIC[token](a, b) for a, b in zip(left, right)]
            require(all(math.isfinite(v) for v in vector), "non-finite derived intermediate")
            stack.append(vector)
    result, = stack
    return result


def _derived_values(rows, changes):
    # Each vector holds the baseline followed by every prefix of the batch.
    # A valid final denominator does not make an intermediate zero safe.
    values = {}
    rewritten = {}
    count = len(changes) + 1
    for i, change in enumerate(changes, 1):
        old = _checked(rows, change)["value"]
        if "expected_coefficient" in change:
            require(count == 2, "expected one coefficient change")
            rewritten[change["name"].casefold()] = contract.coefficient_expression(change)
            continue
        # JSON integers must round at each arithmetic operation just like
        # VT_R8 equation values, including prefixes before the final write.
        values[change["name"].casefold()] = [float(old)] * i + [float(change["value"])] * (count - i)
    definitions, children, formulas = {}, {}, {}
    for row in rows:
        if not row["global_variable"]:
            continue
        key = row["expression"].partition("=")[0].strip().strip('"').casefold()
        definitions.setdefault(key, []).append(row)
        formula = _formula(row["expression"])
        if formula:
            formulas[key] = formula
            for parent in formula[1]:
                children.setdefault(parent, set()).add(key)

    pending = list(values) + list(rewritten)
    affected = set(rewritten)
    while pending:
        for child in children.get(pending.pop(), ()):
            if child not in affected:
                affected.add(child)
                pending.append(child)
    # Include unchanged arithmetic branches feeding the affected subgraph.
    graph = {}
    pending = list(affected)
    while pending:
        key = pending.pop()
        if key in formulas and key not in graph:
            graph[key] = formulas[key][1]
            pending.extend(graph[key])
    try:
        order = list(TopologicalSorter(graph).static_order())
    except CycleError as exc:
        raise ValueError("cyclic derived variable dependency") from exc

    derived = {}
    for key in order:
        candidates = definitions.get(key, [])
        require(len(candidates) == 1, "ambiguous derived variable")
        row = candidates[0]
        if key not in graph:
            if key not in values:
                literal = contract.LITERAL.fullmatch(row["expression"])
                require(literal and math.isfinite(row["value"]) and float(literal[2]) == row["value"],
                        "unsupported secondary variable")
                values[key] = [float(row["value"])] * count
                derived[literal[1]] = (row, row["value"])
            continue
        name, _, program = formulas[key]
        vector = _evaluate_formula(program, values, count)
        require(all(math.isfinite(v) for v in vector) and
                math.isclose(vector[0], row["value"], rel_tol=1e-12, abs_tol=1e-12),
                "derived variable baseline mismatch")
        if key in rewritten:
            replacement = _formula(rewritten[key])
            require(replacement and replacement[1] == formulas[key][1], "changed equation references")
            vector[-1] = _evaluate_formula(replacement[2], values, count)[-1]
            require(not math.isclose(vector[-1], row["value"], rel_tol=1e-12, abs_tol=1e-12),
                    "coefficient does not change the evaluated variable")
            row = dict(row, expression=rewritten[key])
        values[key] = vector
        derived[name] = (row, vector[-1])
    return derived


def _verify_derived(rows, derived):
    if not derived:
        return {}
    current = {}
    for row in rows:
        name = row["expression"].partition("=")[0].strip().strip('"')
        if name in derived and row["global_variable"]:
            require(name not in current, "ambiguous derived readback")
            current[name] = row
    require(current.keys() == derived.keys(), "missing derived variable")
    changed = {}
    for name, (before, expected) in derived.items():
        after = current[name]
        require(before["configuration_option"] == after["configuration_option"] and
                before["expression"].partition("=")[2].strip() == after["expression"].partition("=")[2].strip()
                and math.isclose(after["value"], expected, rel_tol=1e-12, abs_tol=1e-12),
                "derived variable readback mismatch")
        if before["value"] != expected:
            changed[name] = (before["value"], expected)
    return changed


def _set_variables(doc, changes, before, guard, result, *, approved_curve=None):
    manager = read(doc, "GetEquationMgr")
    _enabled(manager)
    derived = _derived_values(before["equations"], changes)
    _variable_curve_preflight(doc, before, changes, approved_curve)
    stamp = before["update_stamp"]
    for change in changes:
        _enabled(manager)
        current = equations(manager)
        if approved_curve is not None:
            require(current == before["equations"], "ring equation changed before write")
        row = _checked(current, change)
        if "expected_coefficient" in change:
            require(current == before["equations"], "equation dependencies changed")
            line = contract.coefficient_expression(change)
        else:
            line = '"{}" = {}'.format(change["name"], change["value"])
        guard(stamp)
        _mark(result)
        native_call("write", "Equation", lambda: manager._oleobj_.InvokeTypes(
            8, 0, 4, (24, 0), ((3, 1), (8, 1)), row["index"], line))
        stamp = state(doc)[1]
        _verify(equations(manager), change)
        result["completed"].append(change["name"])
    return derived, stamp


def _check_guide_samples(curve, axis, value, baseline, *, quartic=False):
    # Recover equation t from a second, linear coordinate. Native curve
    # parameter fractions alone do not establish the equation parameter.
    for index, expr in enumerate(curve["xyz"]):
        if not re.fullmatch(r"-?[0-9]+(?:[.][0-9]+)?\*t", expr):
            continue
        coefficient = float(expr[:-2])
        start, end = curve["endpoints_m"]
        if not coefficient:
            continue
        require(abs(end[index] - start[index]) > 1e-9 and
                all(abs(a[index] - b[index]) <= 1e-9 for a, b in zip(baseline, curve["endpoints_m"])),
                "guide reference axis changed")
        scale = (end[index] - start[index]) / coefficient
        require(math.isfinite(scale) and scale > 0 and abs(start[index]) <= 1e-9,
                "invalid guide reference axis")
        previous = 0.
        for point in curve["domain_quartiles_m"]:
            t = (point[index] - start[index]) / (end[index] - start[index])
            require(previous < t < 1., "invalid guide sample order")
            shape = t - 2*t**2 + 2*t**3 - t**4 if quartic else t * (1. - t)
            expected = start[axis] + scale * value * shape
            require(abs(point[axis] - expected) <= 1e-9, "dependent guide profile differs")
            previous = t
        return


def _verify_linear_endpoint(old, new, axis, prior, target, doc):
    """Check a zero-offset linear axis over the full equation interval [0, 1]."""
    start, end = (p[axis] for p in new["endpoints_m"])
    previous = old["endpoints_m"][1][axis]
    require(abs(start) <= 1e-9 and abs(end - previous) > 1e-12, "unexpected endpoint movement")
    if prior:
        expected = previous * target / prior
    else:
        require(all(abs(p[axis]) <= 1e-9 for p in old["endpoints_m"]), "nonzero baseline endpoint")
        # A zero slope carries no unit information. Recover metres per
        # equation unit from an independent linear axis before the edit.
        for i, expr in enumerate(old["xyz"]):
            if i == axis or not re.fullmatch(r"-?[0-9]+(?:[.][0-9]+)?\*t", expr):
                continue
            slope = float(expr[:-2])
            a, b = (p[i] for p in old["endpoints_m"])
            if slope and abs(a) <= 1e-9 and abs(b) > 1e-9:
                scale = b / slope
                require(math.isfinite(scale) and scale > 0, "invalid curve reference axis")
                expected = target * scale
                break
        else:
            # Nonlinear companion axes need no expression parsing.
            require(doc is not None, "missing curve length unit")
            units = read(_dispatch(doc.GetUserUnit(0)), "GetConversionFactor")
            require(type(units) in (int, float) and math.isfinite(units) and units > 0,
                    "invalid curve length unit")
            expected = target / units
        require((end > 0 and target > 0) or (end < 0 and target < 0), "wrong endpoint direction")
    require(math.isfinite(expected) and math.isclose(end, expected, abs_tol=1e-9), "linear endpoint differs")


def _verify_direct_links(before, after, changes, derived=None, *, doc=None):
    """Check direct linear motion and fixed-end quadratic guide motion."""
    values = {c["name"]: (_checked(before["equations"], c)["value"], c["value"]) for c in changes
              if "expected_coefficient" not in c}
    if derived:
        references = {name for f in before["features"] for curve in f.get("equation_curves", [])
                      for expr in curve["xyz"] for name in re.findall(r'"([^"]+)"', expr)}
        values.update({name: pair for name, pair in derived.items() if name in references})
    for name, (prior, target) in values.items():
        linear = '"' + name + '"*t'
        for feature in before["features"]:
            for curve in feature.get("equation_curves", []):
                bends = {i: float(match[2] or 1) for i, expr in enumerate(curve["xyz"])
                         if (match := contract.BEND.fullmatch(expr)) and match[3] == name}
                if ((linear not in curve["xyz"] and not bends) or (bends and curve["parameter_range"] != [0., 1.])
                        or curve["rotation_and_offsets"] != [0., 0., 0.] or curve["angle_range"]):
                    continue
                matches = [item for f in after["features"] if f["name"] == feature["name"]
                           for item in f.get("equation_curves", []) if item["segment_id"] == curve["segment_id"]]
                require(len(matches) == 1 and matches[0]["xyz"] == curve["xyz"],
                        "dependent curve missing or changed")
                updated = matches[0]
                require(all(updated[k] == curve[k] for k in
                            ("parameter_range", "rotation_and_offsets", "angle_range")),
                        "dependent curve parameters changed")
                if curve["parameter_range"] != [0., 1.]:
                    lo, hi = curve["parameter_range"]
                    if 0 <= lo < hi <= 1:
                        for axis, expr in enumerate(curve["xyz"]):
                            if expr == linear:
                                for index, t in enumerate((lo, hi)):
                                    require(abs(curve["endpoints_m"][index][axis] - prior*t/1000) <= 1e-9
                                            and abs(updated["endpoints_m"][index][axis] - target*t/1000) <= 1e-9,
                                            "dependent interval endpoint differs")
                    continue
                for axis in bends:
                    # The endpoints are invariant. The native domain is not
                    # necessarily equation t, so do not assume a fixed ratio.
                    require(all(abs(a[axis] - b[axis]) <= 1e-9 for a, b in
                                zip(curve["endpoints_m"], updated["endpoints_m"])),
                            "dependent guide endpoints changed")
                    old_samples = curve.get("domain_quartiles_m", [])
                    new_samples = updated.get("domain_quartiles_m", [])
                    require(len(old_samples) == len(new_samples) == 3 and
                            any(abs(a[axis] - b[axis]) > 1e-12 for a, b in zip(old_samples, new_samples)),
                            "dependent guide interior did not move")
                    _check_guide_samples(curve, axis, prior * bends[axis], curve["endpoints_m"])
                    _check_guide_samples(updated, axis, target * bends[axis], curve["endpoints_m"])
                for axis, expr in enumerate(curve["xyz"]):
                    if expr != linear:
                        continue
                    _verify_linear_endpoint(curve, updated, axis, prior, target, doc)


def _free_endpoints(sketch, curve):
    # Spline parameter locks do not reflect sketch point relations.
    points = read(sketch, "GetSketchPoints2")
    require(isinstance(points, (list, tuple)) and len(points) == 2,
            "expected two unambiguous equation curve endpoints")
    matched = set()
    for raw in points:
        point = _dispatch(raw)
        count = read(point, "GetRelationsCount")
        require(type(count) is int and count == 0, "constrained or unreadable curve endpoint")
        xyz = [read(point, component) for component in "XYZ"]
        require(all(type(v) in (float, int) and math.isfinite(v) for v in xyz),
                "invalid endpoint coordinates")
        hits = [i for i, p in enumerate(curve["endpoints_m"]) if math.dist(p, xyz) <= 1e-9]
        require(len(hits) == 1 and hits[0] not in matched, "ambiguous curve endpoint")
        matched.add(hits[0])


def _range_points(curve, rows, interval):
    """Evaluate supported millimetre coordinates at equation t, not spline u."""
    axes = []
    for expr in curve["xyz"]:
        variable = re.fullmatch(r'"([^"]+)"\*t', expr)
        linear = re.fullmatch(r"(-?[0-9]+(?:\.[0-9]+)?)\*t", expr)
        quadratic = re.fullmatch(r"(?:(-?[0-9]+(?:\.[0-9]+)?)\+)?t\^2", expr)
        if variable:
            slope = _row(rows, variable[1])["value"]
            axes.append([slope * t for t in interval])
        elif linear:
            axes.append([float(linear[1]) * t for t in interval])
        elif quadratic:
            axes.append([float(quadratic[1] or 0) + t*t for t in interval])
        else:
            raise ValueError("unsupported equation for interval edit")
    points = [[value / 1000 for value in point] for point in zip(*axes)]
    require(all(math.isfinite(v) for p in points for v in p) and math.dist(*points) > 1e-9,
            "unusable equation interval")
    return points


def _check_range(curve, rows, interval):
    expected = _range_points(curve, rows, interval)
    require(len(curve["endpoints_m"]) == 2 and all(math.dist(p, q) <= 1e-9 for p, q in
            zip(expected, curve["endpoints_m"])), "equation interval endpoints differ")


def _range_preflight(before, data, old):
    # A guide shortened away from its section can leave a nominally healthy loft.
    features = before["features"]
    index = next(i for i, f in enumerate(features) if f["name"] == data["sketch"])
    require(all(f["kind"] == "3DProfileFeature" for f in features[index:]),
            "interval edit requires a trailing 3D sketch without downstream features")
    _check_range(old, before["equations"], data["expected_range"])
    target = _range_points(old, before["equations"], data["parameter_range"])
    for i, (a, b) in enumerate(zip(data["expected_range"], data["parameter_range"])):
        if a != b:
            require(math.dist(old["endpoints_m"][i], target[i]) > 2e-9, "interval change too small")


def _set_curve(doc, data, before, guard, result, *, app):
    old = _curve(before, data)
    require(old["xyz"] == data["expected_xyz"], "curve expression changed")
    if "parameter_range" in data:
        _range_preflight(before, data, old)
    _write_curve(doc, data, before, old, guard, result, app=app)


def _write_curve(doc, data, before, old, guard, result, *, app, expected_feature=None):
    """Single native setter after caller-specific geometry preflight."""
    import pythoncom
    feature = doc.FeatureByName(data["sketch"])
    if "expected_locked" in data or expected_feature is not None:
        require(xyz_edit.same(app, feature, expected_feature), "curve feature changed")
    sketch = read(feature, "GetSpecificFeature2")
    manager = read(doc, "SketchManager")
    _free_endpoints(sketch, old)
    guard(before["update_stamp"])
    _mark(result)
    selected = editing = False
    try:
        selected = feature.Select2(False, 0) is True
        require(selected, "sketch selection failed")
        guard(before["update_stamp"], idle=False)
        require(read(manager, "ActiveSketch") is None, "sketch opened during selection")
        xyz_edit.selection(app, doc, feature, 9)
        editing = True
        read(doc, "EditSketch")
        active = read(manager, "ActiveSketch")
        require(active is not None and active._oleobj_ == sketch._oleobj_, "wrong active sketch")
        edit_stamp = state(doc)[1]
        obj, = read(active, "GetSketchSegments")
        segment = _dispatch(obj)
        require(read(segment, "GetType") == 3 and spline_parameters(segment) == old, "curve changed in edit")
        _free_endpoints(active, old)
        xyz_edit.selection(app, doc, feature, 9, empty_ok=True)
        doc.ClearSelection2(True)
        require(segment.Select4(False, _null_dispatch()) is True, "curve selection failed")
        spline = segment._oleobj_.QueryInterface(
            pythoncom.MakeIID("{83A33DCB-27C5-11CE-BFD4-00400513BB57}"), pythoncom.IID_IDispatch)
        args = (*data["xyz"], *data.get("parameter_range", [0., 1.]), False, 0., 0., 0., *data.get("locked", [False, False]))
        signature = tuple((t, 1) for t in (8, 8, 8, 5, 5, 11, 5, 5, 5, 11, 11))
        require(read(manager, "ActiveSketch")._oleobj_ == sketch._oleobj_
                and read(doc, "SelectionManager").GetSelectedObjectCount2(-1) == 1,
                "active sketch or selection changed")
        guard(edit_stamp, idle=False)
        xyz_edit.selection(app, doc, segment, 10)
        require(native_call("write", "SetEquationParameters2", lambda: spline.InvokeTypes(
            25, 0, 1, (11, 0), signature, *args)) is True, "curve setter failed")
        result["completed"].append("SetEquationParameters2")
    finally:
        try:
            current = read(manager, "ActiveSketch")
            if current is not None:
                require(editing and current._oleobj_ == sketch._oleobj_, "cannot exit unowned sketch")
                manager.Insert3DSketch(True)
            require(read(manager, "ActiveSketch") is None, "sketch remained open")
            if selected:
                xyz_edit.selection(app, doc, feature, 9, empty_ok=True)
                doc.ClearSelection2(True)
            require(read(doc, "SelectionManager").GetSelectedObjectCount2(-1) == 0,
                    "selection remained after curve edit")
        except Exception as exc:
            result["cleanup_errors"].append(str(exc))
    require(not result["cleanup_errors"], "sketch cleanup failed")


def _guide_proof(app, doc, frame, data, scale, *, edited=False):
    name, prior, target = scale
    curve = _curve(frame, data)
    require(curve["xyz"] == data["xyz" if edited else "expected_xyz"], "guide expression changed")
    row = _row(frame["equations"], name)
    match = contract.LITERAL.fullmatch(row["expression"])
    require(match and row["configuration_option"] == 2 and row["value"] == float(match[2])
            and math.isfinite(row["value"]) and abs((target-prior)*row["value"]) > 1e-5,
            "expected a nonzero literal guide variable and measurable change")
    factor = target if edited else prior
    offset = float(contract.BEND.fullmatch(curve["xyz"][0])[1])
    span = float(curve["xyz"][1][:-2])
    ends = [[offset/1000, y/1000, 0.] for y in (0., span)]
    require(len(curve["endpoints_m"]) == 2 and all(math.dist(a, b) <= 1e-9
            for a, b in zip(ends, curve["endpoints_m"])), "guide endpoints differ")
    samples = curve.get("domain_quartiles_m", [])
    require(len(samples) == 3 and all(abs(p[2]) <= 1e-9 for p in samples), "invalid guide samples")
    _check_guide_samples(curve, 0, factor * row["value"], ends)
    links = bindings(app, doc, frame, set(), data["sketch"], scale_variable=name)
    require(len(links) == 1, "expected one guided loft cut")
    return links


def _sample_twelfth(doc, frame, data, curve, edited, value):
    require(sum(len(f.get("equation_curves", [])) for f in frame["features"]) == 1,
            "expected one ring equation curve")
    guide_twelfth.verify_curve(curve, frame["equations"], data["segment_id"], edited=edited, bulge=value)
    sketch = read(doc.FeatureByName(data["sketch"]), "GetSpecificFeature2")
    _free_endpoints(sketch, curve)
    raw, = read(sketch, "GetSketchSegments")
    segment = _dispatch(raw)
    require(spline_parameters(segment) == curve, "ring guide changed during observation")
    native = read(segment, "GetCurve")
    ok, lo, hi, closed, periodic = _outputs(native._oleobj_, 44, (5, 5, 11, 11), "GetEndParams")
    require(ok is True and closed is False and periodic is False, "expected open ring guide")

    def evaluate(u, order):
        return native_call("guide", "ICurve.Evaluate2", lambda: native.Evaluate2(u, order))

    guide_twelfth.sample_native(evaluate, lo, hi, edited=edited, bulge=value)


def _ring_proof(app, doc, frame, data, name, *, edited=False, value=2):
    tail = frame["features"][-4:]
    require([f["kind"] for f in tail] == ["3DProfileFeature", "BlendCut", "3DProfileFeature", "CirPattern"]
            and all(not f["suppressed"] and not f["rolled_back"] for f in tail)
            and tail[0]["name"] == data["sketch"], "expected active ring guide, cut, axis and pattern")
    curve = _curve(frame, data, edited=edited)
    require(curve["xyz"] == data["xyz" if edited else "expected_xyz"]
            and curve["length_m"] > 0, "ring guide expression changed")
    _enabled(read(doc, "GetEquationMgr"))
    row = _row(frame["equations"], name)
    require(sum(r["expression"].partition("=")[0].strip().casefold() == f'"{name}"'.casefold()
                for r in frame["equations"]) == 1, "ambiguous guide variable")
    literal = contract.LITERAL.fullmatch(row["expression"])
    require(literal and literal[1] == name and row["configuration_option"] == 2
            and row["value"] == float(literal[2]) == value, f"expected all-configuration literal guide value {value}")
    ends = [[.0027, 0., 0.], [.0027, .03, 0.]]
    require(len(curve["endpoints_m"]) == 2 and all(math.dist(a, b) <= 1e-9
            for a, b in zip(ends, curve["endpoints_m"])), "ring guide endpoints differ")
    samples = curve["domain_quartiles_m"]
    require(len(samples) == 3 and all(abs(p[2]) <= 1e-9 for p in samples), "invalid ring samples")
    twelfth = data["xyz"] == list(guide_twelfth.AFTER)
    if twelfth:
        require(data["configuration"] == frame["configuration"], "ring configuration changed")
        _sample_twelfth(doc, frame, data, curve, edited, value)
    else:
        _check_guide_samples(curve, 0, value, ends, quartic=edited)
    links = bindings(app, doc, frame, set(), data["sketch"], scale_variable=name,
                     quartic=not edited if twelfth else edited, twelfth=twelfth and edited)
    ids = tuple(_feature_id(doc.FeatureByName(f["name"])) for f in tail)
    require(len(set(ids)) == 4 and set(links) == {(ids[1], ids[0])}, "expected one matching guided ring cut")
    sections, circles = links[ids[1], ids[0]]
    if twelfth:
        require(len(set(ids).union(sections)) == 6, "ambiguous ring feature IDs")
    require(all(math.dist(circles[key], (2.5, y, 0., .2)) <= 1e-6 for key, y in zip(sections, (0., 30.))),
            "unexpected ring profile geometry")
    return ids, links


def _verify_ring_variable(app, doc, before, after, plan, connections, baseline):
    require(_tree_layout(before) == _tree_layout(after) and before["update_stamp"] != after["update_stamp"]
            and len(after["equations"]) == 1 and after["equations"][0]["index"] == before["equations"][0]["index"]
            and sum(len(f.get("equation_curves", [])) for f in after["features"]) == 1,
            "unexpected ring variable tree or equation change")
    require(_ring_proof(app, doc, after, plan, "bulge", edited=True, value=1.5) == connections,
            "ring variable guide binding changed")
    old, new = _curve(before, plan), _curve(after, plan)
    require(new["length_m"] < old["length_m"] and all(math.dist(a, b) <= 1e-9 for a, b in
            zip(old["endpoints_m"], new["endpoints_m"])), "ring variable length or endpoints differ")
    sketch = read(doc.FeatureByName(plan["sketch"]), "GetSpecificFeature2")
    _free_endpoints(sketch, new)
    ring_samples(doc, baseline, variable=True, twelfth=plan["xyz"] == list(guide_twelfth.AFTER))
    require(state(doc)[2] is True, "expected modified ring")


def _verify_curve(before, after, data, *, doc=None):
    old, new = _curve(before, data), _curve(after, data, edited=True)
    require(new["xyz"] == data["xyz"] and new["length_m"] > 0, "curve readback mismatch")
    if "parameter_range" in data:
        require(before["equations"] == after["equations"], "interval edit changed equations")
        _check_range(new, after["equations"], data["parameter_range"])
        return
    if guide_twelfth.matches_plan(data):
        guide_twelfth.verify_transition(old, new, before["equations"], after["equations"], data["segment_id"])
        require(before["update_stamp"] != after["update_stamp"] and _tree_layout(before) == _tree_layout(after),
                "degree-12 edit changed tree layout or failed to advance stamp")
        return
    quartic = contract.guide_quartic(data)
    if quartic or contract.guide_scale(data):
        if quartic:
            require(new["length_m"] < old["length_m"] and before["update_stamp"] != after["update_stamp"]
                    and all(math.dist(a, b) <= 1e-9 for a, b in zip(old["endpoints_m"], new["endpoints_m"])),
                    "expected shorter quartic with unchanged endpoints and new stamp")
        require(before["equations"] == after["equations"] and _tree_layout(before) == _tree_layout(after),
                "guide edit changed equations or feature layout")
        require(any(abs(a[0]-b[0]) > 1e-9 for a, b in zip(old["domain_quartiles_m"], new["domain_quartiles_m"])),
                "guide interior did not move")
        return
    for i, (a, b) in enumerate(zip(old["xyz"], new["xyz"])):
        if a != b:
            _verify_linear_endpoint(old, new, i, float(a[:-2]), float(b[:-2]), doc)
        else:
            require(all(math.isclose(x[i], y[i], abs_tol=1e-9) for x, y in
                        zip(old["endpoints_m"], new["endpoints_m"])), "other coordinates changed")


def _tree_layout(frame):
    return [(f["index"], f["name"], f["kind"], f["rolled_back"], f["suppressed"])
            for f in frame["features"]]


def edit(context, data, *, before_first_write=None, before_variable_mutation=None):
    op = context.operation
    result = dict(ok=False, action=op, attempted=False, may_have_changed=False,
                  completed=[], cleanup_errors=[])
    if op == contract.loft_edit.OP:
        result["loft_edit"] = dict(plan_sha256=contract.loft_edit.digest(data), intent=data["intent"],
                                   setter_attempted=False, commit_attempted=False, committed=False)
    try:
        registry, entry = context.documents, context.entry
        doc = entry.document

        twelfth_variable = False

        def guard(stamp, idle=True, *, configuration=None):
            if twelfth_variable:
                count = read(context.app, "GetDocumentCount")
                require(type(count) is int and count == 1 and read(context.app, "Visible") is False,
                        "expected isolated degree-12 ring")
            require(registry.resolve(context.document_id, session_id=context.session_id) is entry
                    and registry.is_active(entry), "active part changed")
            require(registry.require_lease(entry, session_id=context.session_id,
                                           lease_id=context.lease_id) is not None, "lease expired")
            require(read(doc, "GetType") == 1 and read(doc, "IsOpenedViewOnly") is False, "expected part")
            if op != contract.LOFT_SCOPE and not (op == contract.loft_edit.OP and data["intent"] == "check"):
                require(read(doc, "IsOpenedReadOnly") is False, "expected writable part")
            if idle:
                require(read(read(doc, "SketchManager"), "ActiveSketch") is None and
                        read(doc, "SelectionManager").GetSelectedObjectCount2(-1) == 0, "active sketch or selection")
            if configuration is not None:
                require(op == contract.loft_edit.OP and configuration in data.get("all_configurations", ()),
                        "unplanned configuration")
            else:
                configuration = data["configuration"]
            require(type(stamp) is int and state(doc)[:2] == (configuration, stamp),
                    "configuration or stamp changed")

        def inspect():
            reply = diagnose_active_windows_document(app=context.app, document=doc, parametric=True)
            require(reply["ok"], str(reply.get("error")))
            require(not reply["diagnostics"]["truncated"], "partial tree")
            return reply

        guard(context.expected_update_stamp)
        if op == contract.loft_edit.OP and data["intent"] == "repair-auto":
            # Keep the wire intent for a correlated, zero-write refusal. Even
            # AccessSelections can advance the stamp, so stop before inspection.
            return dict(result, error=dict(
                type=contract.loft_edit.AUTO_UNVERIFIED,
                message="repair-auto unavailable: SOLIDWORKS 2025 SP5 returned explicit scope "
                        "(FeatureScope=true, AutoSelect=false, count=1) after rebuild in validation. "
                        "No selection access or write attempted. No repair-explicit fallback."))
        reply_before = inspect()
        before = reply_before["parametric"]
        require(before["update_stamp"] == context.expected_update_stamp, "stale plan")
        if op == contract.loft_edit.OP:
            from .windows_loft_edit import execute
            execute(context.app, doc, reply_before, data, guard, inspect, result)
            return result
        if op == contract.LOFT_SCOPE:
            from .windows_loft_scope import verify
            verify(context.app, doc, reply_before, data, guard, inspect, result)
            return result
        temporary_edit = op in (contract.VARIABLES, contract.CURVE) and "restore_before_feature" in data
        rollback = op == contract.ROLLBACK or temporary_edit
        original = before
        if rollback:
            index = before["first_rolled_back_index"]
            name = data["restore_before_feature"] if temporary_edit else data["before_feature"]
            require(index is not None and before["features"][index]["name"] == name
                    and sum(f["name"] == name for f in before["features"]) == 1, "wrong rollback boundary")
            if temporary_edit and op == contract.CURVE:
                targets = [f for f in original["features"] if f["name"] == data["sketch"]]
                require(len(targets) == 1 and targets[0]["kind"] == "3DProfileFeature",
                        "expected one 3D sketch in original tree")
                if not targets[0]["rolled_back"]:
                    require(_curve(original, data)["xyz"] == data["expected_xyz"], "curve expression changed")
            if temporary_edit and op == contract.VARIABLES:
                _ring_variable_plan(before, data)
                _enabled(read(doc, "GetEquationMgr"))
                _derived_values(before["equations"], data["changes"])
            manager = read(doc, "FeatureManager")
            result["restored"] = False
        else:
            require(before["scope"] == "tree_end", "restore rollback bar before editing")
        try:
            if rollback:
                guard(before["update_stamp"])
                _mark(result)
                require(manager.EditRollback(1, "") is True, "cannot move rollback bar to end")
                result["completed"].append("roll-to-end")
                if temporary_edit:
                    before = inspect()["parametric"]
                    guard(before["update_stamp"])
                    require(before["scope"] == "tree_end" and
                            [f[:3] for f in _tree_layout(before)] == [f[:3] for f in _tree_layout(original)],
                            "unexpected tree after roll to end")
            if op == contract.VARIABLES:
                affected = _affected_names(before, data["changes"])
                variable_plan = _ring_variable_plan(before, data)
                approved_curve = None
                twelfth_variable = variable_plan is not None and variable_plan["xyz"] == list(guide_twelfth.AFTER)

                def require_clean_ring():
                    if twelfth_variable:
                        require(before_first_write is None and state(doc)[2] is False,
                                "expected direct edit of a clean degree-12 ring")

                if variable_plan:
                    guard(before["update_stamp"])
                    require_clean_ring()
                    require(reply_before["diagnostics"]["healthy"] and reply_before["needs_rebuild"] == 0,
                            "unhealthy ring before edit")
                    connections = _ring_proof(context.app, doc, before, variable_plan, "bulge", edited=True)
                    baseline = ring_samples(doc, variable=True, twelfth=twelfth_variable)
                    guard(before["update_stamp"])
                    approved_curve = _curve(before, variable_plan)
                else:
                    connections = bindings(context.app, doc, before, affected)

                def write_guard(stamp):
                    require_clean_ring()
                    if before_first_write is not None and not result["attempted"]:
                        before_first_write()
                    if before_variable_mutation is not None:
                        before_variable_mutation()
                    guard(stamp)

                derived, last_stamp = _set_variables(
                    doc, data["changes"], before, write_guard, result, approved_curve=approved_curve)
            elif op == contract.CURVE and "expected_locked" in data:
                contract.validate(op, data)
                require(reply_before["diagnostics"]["healthy"] and reply_before["needs_rebuild"] == 0,
                        "unhealthy part before equation edit")
                _enabled(read(doc, "GetEquationMgr"))
                evidence = xyz_edit.inspect_curve(context.app, doc, before, data)
                _write_curve(doc, data, before, evidence.curve, guard, result,
                             app=context.app, expected_feature=evidence.feature)
            elif op == contract.CURVE:
                twelfth = guide_twelfth.matches_plan(data)
                ring_variable = "bulge" if twelfth else contract.guide_quartic(data)
                scale = None if ring_variable else contract.guide_scale(data)
                if ring_variable:
                    require(reply_before["diagnostics"]["healthy"] and reply_before["needs_rebuild"] == 0,
                            "unhealthy ring before edit")
                    connections = _ring_proof(context.app, doc, before, data, ring_variable)
                    baseline = ring_samples(doc, twelfth=twelfth)
                    guard(before["update_stamp"])
                elif scale:
                    connections = _guide_proof(context.app, doc, before, data, scale)
                elif "parameter_range" not in data:
                    bindings(context.app, doc, before, set(), data["sketch"])
                _set_curve(doc, data, before, guard, result, app=context.app)
            elif not rollback:
                raise ValueError("unsupported edit")
            if op == contract.VARIABLES and before_variable_mutation is not None:
                before_variable_mutation()
                guard(last_stamp)
            else:
                guard(state(doc)[1])
            try:
                require(native_call("write", "ForceRebuild3", lambda: doc.ForceRebuild3(False)) is True,
                        "forced rebuild failed")
            except Exception:
                # Broken splines may no longer expose equation parameters. Read
                # just the feature errors while the rollback bar is still at end.
                try:
                    failed_state = state(doc)
                    guard(failed_state[1])
                    failure = diagnose_active_windows_document(app=context.app, document=doc)
                    guard(failed_state[1])
                    if failure["ok"] and state(doc) == failed_state:
                        result.update(diagnostics=failure["diagnostics"], needs_rebuild=failure["needs_rebuild"])
                except Exception:
                    # A secondary observation must never replace the write error.
                    pass
                raise
            result["completed"].append("ForceRebuild3")
            reply = inspect()
            frame = reply["parametric"]
            result.update({k: reply[k] for k in ("diagnostics", "needs_rebuild", "parametric")})
            guard(frame["update_stamp"])
            require(frame["scope"] == "tree_end" and reply["diagnostics"]["healthy"]
                    and reply["needs_rebuild"] == 0, "unhealthy after rebuild")
            if op == contract.VARIABLES:
                for change in data["changes"]:
                    _verify(frame["equations"], change)
                _enabled(read(doc, "GetEquationMgr"))
                changed = _verify_derived(frame["equations"], derived)
                _verify_direct_links(before, frame, data["changes"], changed, doc=doc)
                if variable_plan:
                    _verify_ring_variable(context.app, doc, before, frame, variable_plan, connections, baseline)
                else:
                    require(bindings(context.app, doc, frame, affected) == connections,
                            "loft section or guide binding changed")
                guard(frame["update_stamp"])
            if op == contract.CURVE and "expected_locked" in data:
                _enabled(read(doc, "GetEquationMgr"))
                current = xyz_edit.inspect_curve(context.app, doc, frame, data, edited=True)
                xyz_edit.verify(context.app, before, frame, evidence, current)
                _free_endpoints(read(current.feature, "GetSpecificFeature2"), current.curve)
                guard(frame["update_stamp"])
                require(state(doc)[2] is True, "expected modified part after equation edit")
            elif op == contract.CURVE:
                _verify_curve(before, frame, data, doc=doc)
                if ring_variable:
                    require(_ring_proof(context.app, doc, frame, data, ring_variable, edited=True) == connections,
                            "ring guide binding changed")
                    ring_samples(doc, baseline, twelfth=twelfth)
                    guard(frame["update_stamp"])
                    require(state(doc)[2] is True, "expected modified ring")
                elif scale:
                    require(_guide_proof(context.app, doc, frame, data, scale, edited=True) == connections,
                            "loft cut, sections or guide changed")
                    guard(frame["update_stamp"])
        finally:
            if rollback and result["attempted"]:
                try:
                    require(registry.resolve(context.document_id, session_id=context.session_id) is entry
                            and registry.is_active(entry) and state(doc)[0] == data["configuration"],
                            "cannot restore after document identity or configuration switch")
                    lease = registry.active_lease(entry)
                    require(lease is None or (lease["lease_id"] == context.lease_id
                            and lease["session_id"] == context.session_id),
                            "cannot restore after lease ownership changed")
                    require(manager.EditRollback(3, name) is True, "rollback restoration failed")
                    restored = inspect()["parametric"]
                    require(restored["configuration"] == original["configuration"] and
                            restored["first_rolled_back_index"] == index, "restored boundary differs")
                    if temporary_edit:
                        require(_tree_layout(restored) == _tree_layout(original), "restored tree differs")
                    else:
                        require(restored["features"] == original["features"], "restored tree differs")
                    result["restored"] = True
                except Exception as exc:
                    result["cleanup_errors"].append(str(exc))
        require(not result["cleanup_errors"], "restoration not verified")
        if rollback:
            guard(restored["update_stamp"])
            if temporary_edit and op == contract.CURVE and not targets[0]["rolled_back"]:
                _verify_curve(original, restored, data, doc=doc)
            if temporary_edit and op == contract.VARIABLES:
                for change in data["changes"]:
                    _verify(restored["equations"], change)
                _verify_derived(restored["equations"], derived)
                _verify_direct_links(original, restored, data["changes"], changed, doc=doc)
        result["ok"] = True
    except Exception as exc:
        result["error"] = {"type": type(exc).__name__, "message": str(exc)}
    return result
