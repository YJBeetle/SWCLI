"""Bounded, explicitly leased edits for existing parts."""
import hashlib
import math
import re

from . import equation_curve, guide_twelfth, loft_edit
from .multibody_reference_contracts import MAX_BODIES, TOKEN_SCHEMA, decode_snapshot

APPLY = "document.apply-variables"
PREVIEW_ID = {"type": "string", "pattern": "^pv-[0-9a-f]{32}$", "maxLength": 35}
PREVIEW = "document.preview-variables"
VARIABLES = "document.set-variables"
CURVE = "document.set-curve"
ROLLBACK = "document.check-rollback"
LOFT_SCOPE = "document.verify-loft-scope"
OPERATIONS = (VARIABLES, APPLY, CURVE, ROLLBACK, LOFT_SCOPE, loft_edit.OP)
TEXT = {"type": "string", "minLength": 1}
XYZ = {"type": "array", "items": TEXT, "minItems": 3, "maxItems": 3}
INTERVAL = {"type": "array", "items": {"type": "number", "minimum": -1000, "maximum": 1000},
            "minItems": 2, "maxItems": 2}
CHANGE = {"type": "object", "properties": {"name": TEXT, "expected": TEXT, "value": {"type": "number"},
                                    "expected_coefficient": {"type": "number"}},
          "required": ["name", "expected", "value"], "additionalProperties": False}
FIELDS = {
    VARIABLES: {"configuration": TEXT, "restore_before_feature": TEXT, "scope": {"type": "string", "enum": ["all-configurations"]},
                "changes": {"type": "array", "items": CHANGE,
                            "minItems": 1, "maxItems": 32}},
    CURVE: {"configuration": TEXT, "sketch": TEXT, "restore_before_feature": TEXT,
            "segment_id": {"type": "array", "items": {"type": "integer"}, "minItems": 2, "maxItems": 2},
            "expected_xyz": XYZ, "xyz": XYZ,
            "expected_range": INTERVAL, "parameter_range": INTERVAL,
            "expected_locked": equation_curve.LOCKS, "locked": equation_curve.LOCKS},
    LOFT_SCOPE: {"configuration": TEXT, "feature_name": TEXT, "feature_index": {"type": "integer", "minimum": 0},
                 "target_reference": TOKEN_SCHEMA,
                 "target_body_index": {"type": "integer", "minimum": 0, "maximum": MAX_BODIES - 1}},
    ROLLBACK: {"configuration": TEXT, "before_feature": TEXT},
}
FIELDS[loft_edit.OP] = {**FIELDS[LOFT_SCOPE], **loft_edit.FIELDS}
PREVIEW_FIELDS = {k: v for k, v in FIELDS[VARIABLES].items() if k != "restore_before_feature"}
FIELDS[APPLY] = {**PREVIEW_FIELDS, "preview_id": PREVIEW_ID}
LITERAL = re.compile(r'"([^"\r\n]+)"[ \t]*=[ \t]*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)')


# Only numeric constants, quoted globals and basic arithmetic have a known
# interpretation here. Leave functions and unit conversions to the host.
_OPERAND = re.compile(r'"([^"\r\n]+)"|[-+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?')
_PRECEDENCE = {"+": 1, "-": 1, "*": 2, "/": 2}


def _formula(expression):
    """Convert a supported global assignment to postfix without evaluating code."""
    lhs, _, rhs = expression.partition("=")
    match = re.fullmatch(r'"([^"\r\n]+)"', lhs.strip())
    if not match or '"' not in rhs:
        return None
    rhs = rhs.strip()
    output, operators, parents = [], [], []
    pos, operand = 0, True
    while pos < len(rhs):
        token = rhs[pos]
        if token.isspace():
            pos += 1
            continue
        if operand and token == "(":
            operators.append(token)
        elif operand:
            item = _OPERAND.match(rhs, pos)
            if not item:
                return None
            if item[1]:
                parents.append(item[1].casefold())
                output.append(("ref", parents[-1]))
            else:
                output.append(("number", float(item[0])))
            pos, operand = item.end(), False
            continue
        elif token == ")":
            while operators and operators[-1] != "(":
                output.append(("op", operators.pop()))
            if not operators:
                return None
            operators.pop()
        elif token in _PRECEDENCE:
            while operators and _PRECEDENCE.get(operators[-1], 0) >= _PRECEDENCE[token]:
                output.append(("op", operators.pop()))
            operators.append(token)
            operand = True
        else:
            return None
        pos += 1
    if operand or "(" in operators:
        return None
    output.extend(("op", op) for op in reversed(operators))
    return match[1], parents, output


def coefficient_expression(change):
    """Replace exactly the leading factor, keeping the original dependency text."""
    expression = change["expected"]
    match = LITERAL.match(expression)
    if (not match or match[1] != change["name"] or not expression[match.end():].lstrip().startswith("*")
            or not _formula(expression) or not math.isfinite(float(match[2]))
            or float(match[2]) != change["expected_coefficient"]):
        raise ValueError("expected an exact leading multiplier of an arithmetic global equation")
    return expression[:match.start(2)] + str(change["value"]) + expression[match.end(2):]


BEND = re.compile(r'(-?[0-9]+(?:\.[0-9]+)?)\+(?:([0-9]{1,3}(?:\.[0-9]{1,6})?)\*)?"([^"\r\n]+)"\*t\*\(1-t\)')


QUARTIC_FACTOR = "*(1-t*(1-t))"


def guide_quartic(values):
    """Recognize only the measured quadratic to quartic transition."""
    old, new = values["expected_xyz"], values["xyz"]
    match = BEND.fullmatch(old[0])
    if (not match or match[1] != "2.7" or match[2] or old[1:] != ["30*t", "0*t"]
            or new != [old[0] + QUARTIC_FACTOR, *old[1:]]):
        return None
    name = match[3]
    if (name != name.strip() or "=" in name or any(
            k in values for k in ("restore_before_feature", "expected_range", "parameter_range"))):
        raise ValueError("replace only the quadratic guide at tree end with unchanged domain")
    return name


def guide_scale(values):
    """Only scale X on a normalized guide spanning Y. Preserve variable and offset."""
    old, new = values["expected_xyz"], values["xyz"]
    if old[0] == new[0] or not BEND.fullmatch(old[0]):
        return None
    a, b = BEND.fullmatch(old[0]), BEND.fullmatch(new[0])
    if (not b or (a[1], a[3]) != (b[1], b[3]) or old[1:] != new[1:] or old[2] != "0*t"
            or not re.fullmatch(r"-?[0-9]{1,6}(?:\.[0-9]{1,9})?\*t", old[1]) or not float(old[1][:-2])
            or "restore_before_feature" in values):
        raise ValueError("change only the fixed-end loft guide multiplier at tree end")
    start, end = float(a[2] or 1), float(b[2] or 1)
    if start == end or not (0 < start <= 10 and 0 < end <= 10):
        raise ValueError("expected distinct guide multipliers in (0,10]")
    return a[3], start, end


def loft_target(values, expected_update_stamp):
    """The target index belongs to this exact snapshot, never GetBodies2 order."""
    if "target_reference" not in values and "target_body_index" not in values:
        return None
    if "target_reference" not in values or "target_body_index" not in values:
        raise ValueError("provide both target_reference and target_body_index")
    snapshot = decode_snapshot(values["target_reference"])
    index = values["target_body_index"]
    if type(index) is not int or not 0 <= index < len(snapshot["bodies"]):
        raise ValueError("target_body_index is outside the topology snapshot")
    if snapshot["configuration"] != values["configuration"]:
        raise ValueError("loft target snapshot configuration differs")
    if snapshot["captured_update_stamp"] != expected_update_stamp:
        raise ValueError("stale loft target snapshot")
    return snapshot


def loft_reference_digest(reference):
    # Bind the response to this exact snapshot and its ordering without
    # disclosing native reference bytes. Only live COM checks prove identity.
    return hashlib.sha256(reference.encode("ascii")).hexdigest()


def validate(operation, values, *, expected_update_stamp=None):
    if operation == loft_edit.OP:
        loft_edit.validate(values, loft_target(values, expected_update_stamp))
        return
    if operation == LOFT_SCOPE:
        loft_target(values, expected_update_stamp)
        return
    if operation in (VARIABLES, APPLY):
        seen = set()
        for change in values["changes"]:
            name = change["name"]
            if "expected_coefficient" in change:
                if len(values["changes"]) != 1:
                    raise ValueError("change one equation coefficient at a time")
                coefficient_expression(change)
                match = LITERAL.match(change["expected"])
            else:
                match = LITERAL.fullmatch(change["expected"])
            if (not match or name.strip() != name or "=" in name or match[1] != name
                    or name.casefold() in seen or not math.isfinite(float(match[2]))):
                raise ValueError("require unique literal global variables and exact previous equations")
            seen.add(name.casefold())
            if change["value"] == float(match[2]) or not abs(change["value"]) <= 1e9:
                raise ValueError("expected a changed finite variable within +/-1e9")
    elif operation == CURVE:
        if "expected_locked" in values or "locked" in values:
            equation_curve.validate(values)
            return
        if "expected_range" in values or "parameter_range" in values:
            old, new = values.get("expected_range"), values.get("parameter_range")
            if not (old and new and old != new and all(0 <= a < b <= 1 for a, b in (old, new))):
                raise ValueError("require two distinct increasing parameter ranges within [0,1]")
            if values["xyz"] != values["expected_xyz"] or "restore_before_feature" in values:
                raise ValueError("edit only the interval at tree end")
            return
        if values["xyz"] == values["expected_xyz"]:
            raise ValueError("unchanged curve")
        if guide_twelfth.matches_plan(values) or guide_quartic(values) or guide_scale(values):
            return
        for old, new in zip(values["expected_xyz"], values["xyz"]):
            if old == new:
                continue
            if not re.fullmatch(r"-?[0-9]{1,6}(?:\.[0-9]{1,9})?\*t", old) or not re.fullmatch(
                    r"-?[0-9]{1,6}(?:\.[0-9]{1,9})?\*t", new):
                raise ValueError("only a numeric coefficient of t can change")
            if float(old[:-2]) == float(new[:-2]):
                raise ValueError("unchanged numeric coefficient")
