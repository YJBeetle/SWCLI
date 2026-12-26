"""Checked scalar expressions and independent native spline observations.

No evaluation of arbitrary code. Lengths in equations are mm, trigonometric
arguments are radians. Native spline u need not equal the equation parameter.
"""
import ast
import math
import re

LOCKS = {"type": "array", "items": {"type": "boolean"}, "minItems": 2, "maxItems": 2}
_TOKEN = re.compile(r'"([^"\x00-\x1f=@\\]{1,80})"|[0-9]+(?:\.[0-9]+)?|sin|cos|t|[()+*/^ -]')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def _parse(text):
    require(0 < len(text) <= 512, "curve expression length outside bounds")
    parts, refs = [], {}
    pos = 0
    while pos < len(text):
        token = _TOKEN.match(text, pos)
        require(token and len(parts) < 128, "unsupported curve token or expression too complex")
        value = token[0]
        if token[1]:
            require(token[1].strip() == token[1], "ambiguous curve variable")
            value = "v" + str(len(refs))
            refs[value] = token[1]
        parts.append("**" if value == "^" else value)
        pos = token.end()
    try:
        root = ast.parse(" ".join(parts).strip(), mode="eval").body
    except (SyntaxError, RecursionError) as error:
        raise ValueError("invalid curve expression") from error

    def degree(node):
        # Saturate polynomial degree at 2. Trig of a constant stays constant.
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            require(abs(node.value) <= 1e9, "excessive curve constant")
            return 0
        if isinstance(node, ast.Name) and node.id in refs:
            return 0
        if isinstance(node, ast.Name) and node.id == "t":
            return 1
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            return degree(node.operand)
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in ("sin", "cos") and len(node.args) == 1 and not node.keywords):
            return 2 if degree(node.args[0]) else 0
        if isinstance(node, ast.BinOp):
            a, b = degree(node.left), degree(node.right)
            if isinstance(node.op, (ast.Add, ast.Sub)):
                return max(a, b)
            if isinstance(node.op, ast.Mult):
                return min(2, a+b)
            if isinstance(node.op, ast.Div) and not b:
                return a
            if (isinstance(node.op, ast.Pow) and isinstance(node.right, ast.Constant)
                    and type(node.right.value) is int and 1 <= node.right.value <= 16):
                return min(2, a*node.right.value)
        raise ValueError("unsupported curve expression or variable denominator")

    order = degree(root)
    # A monotonic outer function of a nonconstant affine expression also
    # gives a unique inverse on a verified branch of its domain.
    if order == 1:
        return root, refs, "linear", root
    if isinstance(root, ast.Call) and degree(root.args[0]) == 1:
        return root, refs, root.func.id, root.args[0]
    if isinstance(root, ast.BinOp) and isinstance(root.op, ast.Pow) and degree(root.left) == 1:
        return root, refs, "even" if root.right.value % 2 == 0 else "odd", root.left
    return root, refs, None, None


def _evaluate(node, refs, values, t):
    if isinstance(node, ast.Constant):
        return float(node.value)
    if isinstance(node, ast.Name):
        return t if node.id == "t" else values[refs[node.id]]
    def operand(x):
        return _evaluate(x, refs, values, t)
    if isinstance(node, ast.UnaryOp):
        return (-1 if isinstance(node.op, ast.USub) else 1) * operand(node.operand)
    if isinstance(node, ast.Call):
        arg = operand(node.args[0])
        require(abs(arg) <= 1e6, "trigonometric argument outside bounds")
        return (math.sin if node.func.id == "sin" else math.cos)(arg)
    a, b = operand(node.left), operand(node.right)
    if isinstance(node.op, ast.Div):
        require(abs(b) >= 1e-12, "curve division by zero or near-zero value")
        value = a / b
    elif isinstance(node.op, ast.Pow):
        value = a ** b
    elif isinstance(node.op, ast.Mult):
        value = a*b
    elif isinstance(node.op, ast.Add):
        value = a+b
    else:
        value = a-b
    require(math.isfinite(value) and abs(value) <= 1e15, "curve arithmetic outside bounds")
    return value


def _expressions(xyz):
    parsed = [_parse(text) for text in xyz]
    require(any(kind for _, _, kind, _ in parsed), "need an invertible equation coordinate")
    return parsed


def validate(plan):
    require(all(k in plan for k in ("locked", "expected_locked", "expected_range", "parameter_range"))
            and "restore_before_feature" not in plan, "provide both domains and both lock pairs at tree end")
    old, new = plan["expected_range"], plan["parameter_range"]
    require(all(-1000 <= a < b <= 1000 for a, b in (old, new)), "invalid equation domain")
    changes = (plan["expected_xyz"] != plan["xyz"], old != new, plan["expected_locked"] != plan["locked"])
    require(sum(changes) == 1, "change expressions, domain or locks separately")
    require(all(not lock or a == b for a, b, lock in zip(old, new, plan["expected_locked"])),
            "cannot change a locked parameter")
    dependencies = [{name for _, refs, _, _ in _expressions(xyz) for name in refs.values()}
                    for xyz in (plan["expected_xyz"], plan["xyz"])]
    require(dependencies[0] == dependencies[1], "preserve global variable references")


class Equation:
    def __init__(self, xyz, interval, equations):
        self.parts = _expressions(xyz)
        self.interval = interval
        self.values = {}
        for name in {v for _, refs, _, _ in self.parts for v in refs.values()}:
            lhs = '"' + name + '"'
            rows = [r for r in equations if r["global_variable"]
                    and r["expression"].partition("=")[0].strip().casefold() == lhs.casefold()]
            require(len(rows) == 1 and rows[0]["expression"].partition("=")[0].strip() == lhs
                    and rows[0]["configuration_option"] == 2 and math.isfinite(rows[0]["value"]),
                    "require a unique enabled all-configuration global")
            self.values[name] = rows[0]["value"]
        self.ends = [self.point(t) for t in interval]
        self.axes = []
        for i, (_, refs, kind, inner) in enumerate(self.parts):
            if not kind or abs(self.ends[1][i]-self.ends[0][i]) <= 1e-7:
                continue
            lo, hi = sorted(_evaluate(inner, refs, self.values, t) for t in interval)
            if kind == "even" and lo < 0 < hi:
                continue
            if kind in ("sin", "cos"):
                # Derivative zeros separate the monotone branches.
                offset = math.pi/2 if kind == "sin" else 0.
                branch = math.floor((lo-offset)/math.pi)
                if hi > offset + (branch+1)*math.pi:
                    continue
            self.axes.append(i)
        require(self.axes, "curve lacks a resolvable monotone coordinate")
        self.stations = [self.point(interval[0] + i*(interval[1]-interval[0])/16) for i in range(17)]

    def point(self, t):
        try:
            coords = [_evaluate(root, refs, self.values, t)/1000 for root, refs, _, _ in self.parts]
        except ArithmeticError as error:
            raise ValueError("curve arithmetic error") from error
        require(all(math.isfinite(x) and abs(x) <= 1000 for x in coords), "curve outside model bounds")
        return coords

    def parameter(self, axis, value):
        require(axis in self.axes, "no proven monotone coordinate along the section normal")
        first, last = self.ends
        ratio = (value-first[axis]) / (last[axis]-first[axis])
        require(-1e-10 <= ratio <= 1+1e-10, "point outside curve interval")
        a, b = self.interval
        if self.parts[axis][2] == "linear":
            return a + ratio*(b-a)
        for _ in range(55):
            mid = (a+b)/2
            if (self.point(mid)[axis] < value) == (first[axis] < last[axis]):
                a = mid
            else:
                b = mid
        return (a+b)/2

    def check(self, curve):
        require(curve["length_m"] > 0 and len(curve["endpoints_m"]) == 2 and all(
            math.dist(p, q) <= 1e-9 for p, q in zip(curve["endpoints_m"], self.ends)),
            "equation endpoints disagree")
        axis = max([i for i in self.axes if self.parts[i][2] == "linear"] or self.axes,
                   key=lambda i: abs(self.ends[1][i]-self.ends[0][i]))
        samples = curve.get("domain_quartiles_m", [])
        require(len(samples) == 3, "missing native interior samples")
        prior = self.interval[0]
        for point in samples:
            t = self.parameter(axis, point[axis])
            require(prior < t < self.interval[1] and math.dist(self.point(t), point) <= 5e-7,
                    "native equation interior differs")
            prior = t


def observe(frame, plan, *, edited):
    rows = [f for f in frame["features"] if f["name"] == plan["sketch"]]
    require(frame["configuration"] == plan["configuration"] and frame["scope"] == "tree_end"
            and frame["first_rolled_back_index"] is None and len(rows) == 1
            and rows[0]["kind"] == "3DProfileFeature" and not rows[0]["rolled_back"]
            and not rows[0]["suppressed"] and len(rows[0].get("equation_curves", [])) == 1,
            "expected one active 3D equation curve")
    curve, = rows[0]["equation_curves"]
    require(curve["xyz"] == plan["xyz" if edited else "expected_xyz"]
            and curve["parameter_range"] == plan["parameter_range" if edited else "expected_range"]
            and curve["locked"] == plan["locked" if edited else "expected_locked"]
            and curve["segment_id"] == plan["segment_id"] and not curve["angle_range"]
            and curve["rotation_and_offsets"] == [0., 0., 0.], "curve state differs from plan")
    equation = Equation(curve["xyz"], curve["parameter_range"], frame["equations"])
    equation.check(curve)
    return curve, equation
