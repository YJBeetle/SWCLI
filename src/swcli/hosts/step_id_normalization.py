"""Lossy replacement of the two observed SOLIDWORKS 33.5.0 simplified-Chinese IDs."""

from decimal import Decimal
from hashlib import sha256
import re

from .step_entity_records import Entity, Ref, components, parse_entities
from .step_part21 import read_exchange


MAX_BYTES = 64 * 1024
FORMATION = "PRODUCT_DEFINITION_FORMATION_WITH_SPECIFIED_SOURCE"
DEFINITION = "PRODUCT_DEFINITION"
_FIELDS = {
    FORMATION: (b"\xe4\xbb", "__SWCLI_INVALID_FORMATION_ID__", "ANY"),
    DEFINITION: (b"\xe6\x9c", "__SWCLI_INVALID_DEFINITION_ID__", "UNKNOWN"),
}
_SCHEMAS = {"ap203": "CONFIG_CONTROL_DESIGN", "ap214": "AUTOMOTIVE_DESIGN"}


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _shape(raw, protocol, split, ids):
    schemas, entities = parse_entities(raw)
    _require(schemas == {_SCHEMAS[protocol]}, "unexpected STEP schema")

    def one(kind):
        matches = [(identity, part) for identity, record in entities.items()
                   for part in components(record) if part.name == kind]
        _require(len(matches) == 1 and entities[matches[0][0]] is matches[0][1],
                 "expected one simple STEP " + kind)
        identity, part = matches[0]
        return identity, part.args

    def node(ref, kind, length):
        item = entities.get(ref.value) if isinstance(ref, Ref) else None
        _require(isinstance(item, Entity) and item.name == kind and len(item.args) == length,
                 "unexpected STEP " + kind)
        return item.args

    _, relation = one("SHAPE_DEFINITION_REPRESENTATION")
    shape_id, shape = one("PRODUCT_DEFINITION_SHAPE")
    definition_id, definition = one(DEFINITION)
    formation_id, formation = one(FORMATION)
    product_id, product = one("PRODUCT")
    brep_id, brep = one("ADVANCED_BREP_SHAPE_REPRESENTATION")
    solid_id, solid = one("MANIFOLD_SOLID_BREP")
    shell_id, shell = one("CLOSED_SHELL")
    _require(relation == (Ref(shape_id), Ref(brep_id)) and len(shape) == 3 and shape[2] == Ref(definition_id)
             and len(definition) == 4 and definition[:3] == (ids[DEFINITION], "", Ref(formation_id))
             and formation == (ids[FORMATION], "", Ref(product_id), ".NOT_KNOWN.")
             and len(product) == 4 and len(brep) == 3 and len(solid) == 2 and solid[1] == Ref(shell_id),
             "STEP top-level product or closed-solid chain differs")
    node(definition[3], "DESIGN_CONTEXT" if protocol == "ap203" else "PRODUCT_DEFINITION_CONTEXT", 3)
    _require(isinstance(brep[1], tuple) and len(brep[1]) == 2 and Ref(solid_id) in brep[1], "STEP BREP membership differs")
    other = next(ref for ref in brep[1] if ref != Ref(solid_id))
    node(other, "AXIS2_PLACEMENT_3D", 4)
    _require(isinstance(brep[2], Ref), "STEP representation context missing")
    context = entities[brep[2].value]
    units = [part for part in components(context) if part.name == "GLOBAL_UNIT_ASSIGNED_CONTEXT"]
    _require(len(units) == 1 and len(units[0].args) == 1 and isinstance(units[0].args[0], tuple)
             and all(isinstance(ref, Ref) for ref in units[0].args[0]), "STEP unit context differs")
    length_units = [components(entities[ref.value]) for ref in units[0].args[0]
                    if any(part.name == "LENGTH_UNIT" for part in components(entities[ref.value]))]
    _require(len(length_units) == 1 and [part.args for part in length_units[0] if part.name == "SI_UNIT"]
             == [(".MILLI.", ".METRE.")], "STEP cylinder requires millimetres")

    _require(len(shell) == 2 and isinstance(shell[1], tuple) and all(isinstance(ref, Ref) for ref in shell[1]),
             "STEP shell is malformed")
    faces = shell[1]
    global_faces = [identity for identity, record in entities.items()
                    for part in components(record) if part.name == "ADVANCED_FACE"]
    _require(len(global_faces) == len(faces) == len(set(faces))
             and set(global_faces) == {ref.value for ref in faces}, "STEP shell face membership differs")
    ends, cylinders = [], 0
    for ref in faces:
        face = node(ref, "ADVANCED_FACE", 4)
        _require(isinstance(face[2], Ref), "STEP face lacks its surface")
        surface = entities[face[2].value]
        _require(isinstance(surface, Entity), "STEP surface must be simple")
        if surface.name == "CYLINDRICAL_SURFACE":
            _, axis, radius = node(face[2], "CYLINDRICAL_SURFACE", 3)
            _require(radius == Decimal(10), "STEP cylinder radius differs")
            cylinders += 1
        else:
            _, axis = node(face[2], "PLANE", 2)
        _, point, direction, _ = node(axis, "AXIS2_PLACEMENT_3D", 4)
        _, vector = node(direction, "DIRECTION", 2)
        _, xyz = node(point, "CARTESIAN_POINT", 2)
        _require(isinstance(vector, tuple) and vector in ((0, 0, 1), (0, 0, -1))
                 and isinstance(xyz, tuple) and len(xyz) == 3 and all(isinstance(x, Decimal) for x in xyz)
                 and xyz[:2] == (0, 0), "STEP cylinder axis differs")
        if surface.name == "PLANE":
            ends.append(xyz[2])
    _require(sorted(ends) == [0, 30] and cylinders == (2 if split else 1), "STEP cylinder ends or split topology differ")
    return {FORMATION: formation_id, DEFINITION: definition_id}, len(faces)


def normalize_ids(raw, protocol, split):
    """Return a strictly checked derivative and reversible byte-edit evidence."""
    _require(0 < len(raw) <= MAX_BYTES and protocol in _SCHEMAS and type(split) is bool,
             "STEP input exceeds the normalization profile")
    try:
        read_exchange(raw)
    except ValueError as exc:
        _require(isinstance(exc.__cause__, UnicodeDecodeError), "original does not have the known UTF-8 defect")
        first = exc.__cause__.start
    else:
        raise ValueError("original already passes strict Part 21")

    matches = []
    for entity, (bad, marker, replacement) in _FIELDS.items():
        _require(marker.encode("ascii") not in raw, "normalization marker already present")
        pattern = (rb"^[ \t]*#([1-9][0-9]{0,8})[ \t]*=[ \t]*" + entity.encode("ascii")
                   + rb"[ \t]*\([ \t]*'(" + re.escape(bad) + rb")'[ \t]*,")
        found = list(re.finditer(pattern, raw, re.M))
        _require(len(found) == 1, "expected one exact malformed first ID in " + entity)
        match = found[0]
        matches.append((match.start(2), match.end(2), entity, int(match[1]), bad, marker, replacement))
    matches.sort()
    _require(matches[0][0] == first, "additional malformed UTF-8 precedes the ID fields")
    projection = bytearray(raw)
    for start, end, _, _, _, marker, _ in reversed(matches):
        projection[start:end] = marker.encode("ascii")
    ids, face_count = _shape(bytes(projection), protocol, split, {key: value[1] for key, value in _FIELDS.items()})
    chunks, edits, cursor, delta = [], [], 0, 0
    for start, end, entity, identity, bad, _, replacement in matches:
        _require(ids[entity] == identity, "malformed bytes are outside their parsed DATA entity")
        encoded = replacement.encode("ascii")
        chunks.extend((raw[cursor:start], encoded))
        edits.append(dict(entity=entity, entity_id=identity, argument=1, original_range=[start, end],
                          original_hex=bad.hex(), normalized_range=[start + delta, start + delta + len(encoded)],
                          replacement=replacement))
        cursor, delta = end, delta + len(encoded) - (end - start)
    chunks.append(raw[cursor:])
    derived = b"".join(chunks)
    reverse = bytearray(derived)
    for edit in reversed(edits):
        lo, hi = edit["normalized_range"]
        reverse[lo:hi] = bytes.fromhex(edit["original_hex"])
    _require(reverse == raw, "normalization changed a byte outside the two IDs")
    _require(_shape(derived, protocol, split, {key: value[2] for key, value in _FIELDS.items()}) == (ids, face_count),
             "normalized STEP topology differs")
    return derived, dict(lossy=True, original_ids_recovered=False, original_sha256=sha256(raw).hexdigest(),
                         normalized_sha256=sha256(derived).hexdigest(), face_count=face_count, edits=edits)
