"""Bounded, explicitly leased edits for existing parts."""
import math
import re

VARIABLES = "document.set-variables"
CURVE = "document.set-curve"
ROLLBACK = "document.check-rollback"
OPERATIONS = (VARIABLES, CURVE, ROLLBACK)
TEXT = {"type": "string", "minLength": 1}
XYZ = {"type": "array", "items": TEXT, "minItems": 3, "maxItems": 3}
CHANGE = {"type": "object", "properties": {"name": TEXT, "expected": TEXT, "value": {"type": "number"}},
          "required": ["name", "expected", "value"], "additionalProperties": False}
FIELDS = {
    VARIABLES: {"configuration": TEXT, "restore_before_feature": TEXT, "scope": {"type": "string", "enum": ["all-configurations"]},
                "changes": {"type": "array", "items": CHANGE,
                            "minItems": 1, "maxItems": 32}},
    CURVE: {"configuration": TEXT, "sketch": TEXT, "restore_before_feature": TEXT,
            "segment_id": {"type": "array", "items": {"type": "integer"}, "minItems": 2, "maxItems": 2},
            "expected_xyz": XYZ, "xyz": XYZ},
    ROLLBACK: {"configuration": TEXT, "before_feature": TEXT},
}
LITERAL = re.compile(r'"([^"\r\n]+)"[ \t]*=[ \t]*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)')


def validate(operation, values):
    if operation == VARIABLES:
        seen = set()
        for change in values["changes"]:
            name = change["name"]
            match = LITERAL.fullmatch(change["expected"])
            if (not match or name.strip() != name or "=" in name or match[1] != name
                    or name.casefold() in seen or not math.isfinite(float(match[2]))):
                raise ValueError("require unique literal global variables and exact previous equations")
            seen.add(name.casefold())
            if change["value"] == float(match[2]) or abs(change["value"]) > 1e9:
                raise ValueError("expected a changed finite variable within +/-1e9")
    elif operation == CURVE:
        if values["xyz"] == values["expected_xyz"]:
            raise ValueError("unchanged curve")
        for old, new in zip(values["expected_xyz"], values["xyz"]):
            if old == new:
                continue
            if not re.fullmatch(r"-?[0-9]{1,6}(?:\.[0-9]{1,9})?\*t", old) or not re.fullmatch(
                    r"-?[0-9]{1,6}(?:\.[0-9]{1,9})?\*t", new):
                raise ValueError("only a numeric coefficient of t can change")
            if float(old[:-2]) == float(new[:-2]):
                raise ValueError("unchanged numeric coefficient")
