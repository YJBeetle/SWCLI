"""Bounded arithmetic for an assembly equation using its own sketch dimensions."""
from contextvars import ContextVar
from dataclasses import dataclass
import math
import re


_MAX_EXPRESSION = 1024
_MAX_NAME = 128
_MAX_TOKENS = 128
_MAX_DEPTH = 16
_MAX_MAGNITUDE = 1e12
_ASSIGNMENT = re.compile(r'[ \t]*"([^"\\]+)"[ \t]*=[ \t]*(.*)')
_TOKEN = re.compile(
    r'(?P<space>[ \t]+)|(?P<number>(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?)'
    r'|(?P<reference>"[^"\\]*")|(?P<pi>Pi\b)|(?P<operator>[()+*/-])'
)
_PRECEDENCE = {"+": 1, "-": 1, "*": 2, "/": 2}
_ACTIVE = ContextVar("active_assembly_equations", default=())


def _identifier(value):
    return (0 < len(value) <= _MAX_NAME and value == value.strip()
            and any(character.isalnum() for character in value)
            and all(character.isalnum() or character in " _-" for character in value))


def _assignment(expression):
    if (not isinstance(expression, str) or not 0 < len(expression) <= _MAX_EXPRESSION
            or not all(c == "\t" or c.isprintable() for c in expression)):
        raise ValueError("invalid or oversized equation expression")
    matched = _ASSIGNMENT.fullmatch(expression)
    if matched is None:
        raise ValueError("expected a quoted equation name followed by an assignment")
    name, body = matched.groups()
    body = body.strip(" \t")
    if not _identifier(name) or not body or body.startswith("="):
        raise ValueError("invalid equation name or assignment")
    return name, body


def parse_name(expression):
    """Return the left-hand name exactly, independently of RHS support."""
    return _assignment(expression)[0]


def _tokens(expression):
    tokens = []
    offset = 0
    while offset < len(expression):
        matched = _TOKEN.match(expression, offset)
        if matched is None:
            raise ValueError("unsupported equation token")
        kind, value = matched.lastgroup, matched.group()
        offset = matched.end()
        if kind != "space":
            tokens.append((value, None) if kind == "operator" else (kind, value))
            if len(tokens) > _MAX_TOKENS:
                raise ValueError("equation exceeds token limit")
    return [*tokens, (None, None)]


class _Parser:
    def __init__(self, expression):
        self.tokens = _tokens(expression)
        self.index = 0

    def parse(self):
        node = self.expression(1, 0)
        if self.tokens[self.index][0] is not None:
            raise ValueError("unexpected trailing equation token")
        return node

    def expression(self, minimum, depth):
        if depth > _MAX_DEPTH:
            raise ValueError("equation exceeds nesting limit")
        kind, value = self.tokens[self.index]
        if kind == "reference":
            value = value[1:-1]
            pieces = value.split("@")
            if len(pieces) != 2 or not all(_identifier(piece) for piece in pieces):
                raise ValueError("expected a local sketch dimension in 'dimension@sketch' form")
        if kind in ("number", "reference", "pi"):
            self.index += 1
            node = (kind, value)
        elif kind in ("+", "-"):
            self.index += 1
            node = ("unary", kind, self.expression(3, depth+1))
        elif kind == "(":
            self.index += 1
            node = self.expression(1, depth+1)
            if self.tokens[self.index][0] != ")":
                raise ValueError("missing equation closing parenthesis")
            self.index += 1
        else:
            raise ValueError("expected an arithmetic operand")

        while _PRECEDENCE.get(self.tokens[self.index][0], 0) >= minimum:
            operator = self.tokens[self.index][0]
            self.index += 1
            right = self.expression(_PRECEDENCE[operator]+1, depth+1)
            node = (operator, node, right)
        return node


@dataclass(frozen=True)
class _Quantity:
    value: float
    length: int = 0
    angle: int = 0
    pi_power: int = 0

    @property
    def units(self):
        # Degrees only become a scale through an explicit Pi factor. Keep
        # their powers separate so dividing by Pi restores the degree unit.
        sign = 1 if self.angle >= 0 else -1
        paired = min(abs(self.angle), max(0, sign*self.pi_power))
        return self.length, self.angle-sign*paired


def _finite(value):
    if type(value) not in (int, float) or not -_MAX_MAGNITUDE <= value <= _MAX_MAGNITUDE:
        raise ValueError("equation value is nonfinite or exceeds the numeric limit")
    return float(value)


def _binary(operator, left, right):
    if operator in ("+", "-"):
        if left.units != right.units:
            raise ValueError("equation cannot add or subtract unlike units")
        value = left.value + right.value if operator == "+" else left.value - right.value
        formal = (left.length, left.angle, left.pi_power)
        if formal != (right.length, right.angle, right.pi_power):
            formal = (*left.units, 0)
        return _Quantity(_finite(value), *formal)

    if operator == "/":
        if right.value == 0:
            raise ValueError("equation division by zero")
        if right.units not in ((0, 0), left.units):
            raise ValueError("equation cannot divide these units")
        value, sign = left.value/right.value, -1
    else:
        value, sign = left.value*right.value, 1
    quantity = _Quantity(_finite(value), left.length+sign*right.length,
                         left.angle+sign*right.angle, left.pi_power+sign*right.pi_power)
    if quantity.units not in ((0, 0), (1, 0), (0, 1), (1, 1)):
        raise ValueError("equation produces unsupported combined units")
    return quantity


def _eval(node, dimensions, cache):
    kind = node[0]
    if kind == "number":
        value = _finite(float(node[1]))
        if value == 0 and any(c in "123456789" for c in node[1].lower().partition("e")[0]):
            raise ValueError("equation literal underflow")
        return _Quantity(value)
    if kind == "pi":
        return _Quantity(math.pi, pi_power=1)
    if kind == "reference":
        name = node[1]
        if name not in cache:
            try:
                resolved = dimensions(name)
            except LookupError as exc:
                raise ValueError("unresolved local sketch dimension: " + name) from exc
            if (not isinstance(resolved, tuple) or len(resolved) != 2 or type(resolved[1]) is not str
                    or resolved[1] not in ("length", "angle")):
                raise ValueError("expected a length or angle from the dimension resolver")
            value, unit = resolved
            cache[name] = _Quantity(_finite(value), int(unit == "length"), int(unit == "angle"))
        return cache[name]
    if kind == "unary":
        item = _eval(node[2], dimensions, cache)
        value = item.value if node[1] == "+" else -item.value
        return _Quantity(value, item.length, item.angle, item.pi_power)
    return _binary(kind, _eval(node[1], dimensions, cache), _eval(node[2], dimensions, cache))


def evaluate(name, expression, dimensions):
    """Evaluate to model millimetres, using resolver values in millimetres or degrees.

    The resolver must identify a dimension on a sketch owned by the assembly.
    It receives the exact quoted reference, without its quotes.
    """
    lhs, body = _assignment(expression)
    if type(name) is not str or name != lhs:
        raise ValueError("equation left-hand name differs from the requested name")
    key = lhs.casefold()
    active = _ACTIVE.get()
    if key in active or len(active) >= _MAX_DEPTH:
        raise ValueError("cyclic or deeply nested equation evaluation")
    node = _Parser(body).parse()
    token = _ACTIVE.set((*active, key))
    try:
        quantity = _eval(node, dimensions, {})
    finally:
        _ACTIVE.reset(token)
    if quantity.units != (1, 0):
        raise ValueError("equation must produce a length")
    return quantity.value
