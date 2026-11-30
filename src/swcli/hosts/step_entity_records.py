"""Strict parsing of the bounded simple/complex entity profile used for STEP ID repair."""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re

from .step_part21 import file_schema, read_exchange


@dataclass(frozen=True)
class Ref:
    value: int


@dataclass(frozen=True)
class Entity:
    name: str
    args: tuple


_TOKEN = re.compile(
    r"(?P<space>\s+)|(?P<text>'(?:''|[^'])*')|(?P<ref>#[1-9][0-9]{0,8})|"
    r"(?P<enum>\.[A-Z][A-Z0-9_]*\.)|(?P<name>[A-Z][A-Z0-9_]*)|"
    r"(?P<number>[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:E[+-]?[0-9]+)?)|(?P<sig>[(),$*])",
    re.ASCII,
)
_RECORD = re.compile(r"\s*#([1-9][0-9]{0,8})\s*=\s*(.*?)\s*", re.ASCII | re.S)


def _tokens(text):
    offset = 0
    result = []
    while offset < len(text):
        match = _TOKEN.match(text, offset)
        if match is None:
            raise ValueError("unsupported STEP data token")
        offset = match.end()
        if match.lastgroup != "space":
            result.append((match.lastgroup, match[0]))
    return result


class _Record:
    def __init__(self, text):
        self.tokens = _tokens(text)
        self.index = 0

    def peek(self):
        return self.tokens[self.index][1] if self.index < len(self.tokens) else ""

    def take(self, symbol=None):
        if self.index == len(self.tokens) or (symbol is not None and self.peek() != symbol):
            raise ValueError("malformed STEP entity record")
        token = self.tokens[self.index]
        self.index += 1
        return token

    def entity(self, depth):
        kind, name = self.take()
        if kind != "name":
            raise ValueError("expected STEP entity name")
        return Entity(name, self.aggregate(depth))

    def aggregate(self, depth):
        if depth > 32:
            raise ValueError("STEP aggregate depth exceeds the supported profile")
        self.take("(")
        result = []
        if self.peek() != ")":
            result.append(self.value(depth))
            while self.peek() == ",":
                self.take(",")
                result.append(self.value(depth))
        self.take(")")
        return tuple(result)

    def value(self, depth):
        kind, text = self.tokens[self.index] if self.index < len(self.tokens) else ("", "")
        if text == "(":
            return self.aggregate(depth + 1)
        if kind == "name":
            return self.entity(depth + 1)
        self.take()
        if kind == "text":
            return text[1:-1].replace("''", "'")
        if kind == "ref":
            return Ref(int(text[1:]))
        if kind == "number" and len(text) <= 64:
            try:
                return Decimal(text)
            except InvalidOperation as exc:
                raise ValueError("STEP number exceeds the supported profile") from exc
        if kind == "enum" or text in ("$", "*"):
            return text
        raise ValueError("unexpected STEP argument")

    def parse(self):
        if self.peek() == "(":
            self.take("(")
            result = [self.entity(0)]
            while self.peek() and self.peek() != ")":
                result.append(self.entity(0))
            self.take(")")
            value = tuple(result)
        else:
            value = self.entity(0)
        if self.index != len(self.tokens):
            raise ValueError("unexpected trailing STEP tokens")
        return value


def components(value):
    return (value,) if isinstance(value, Entity) else value


def references(value):
    if isinstance(value, Ref):
        yield value.value
    elif isinstance(value, Entity):
        yield from references(value.args)
    elif isinstance(value, tuple):
        for item in value:
            yield from references(item)


def parse_entities(raw):
    _, header, data = read_exchange(raw)
    _, schemas = file_schema(header)
    entities = {}
    for text, _ in data.statements():
        match = _RECORD.fullmatch(text)
        if match is None:
            raise ValueError("malformed STEP data statement")
        identity = int(match[1])
        if identity in entities or len(entities) >= 2000:
            raise ValueError("duplicate or excess STEP entity")
        entities[identity] = _Record(match[2]).parse()
    if set(references(tuple(entities.values()))) - entities.keys():
        raise ValueError("dangling STEP entity reference")
    return schemas, entities
