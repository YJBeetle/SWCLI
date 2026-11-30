"""Read-only persistent references for two top-level instances of one part."""

import json
import ntpath

from .entity_contracts import _object
from .multibody_reference_contracts import _array, _unique_object, _valid_reference
from .topology_references import MAX_TOKEN_CHARS, _b64, _unb64, document_path

SNAPSHOT = "assembly.reference-snapshot"
COMPARE = "assembly.reference-compare"
OPERATIONS = (SNAPSHOT, COMPARE)
MAX_MEMBERS = 32
KINDS = ("faces", "edges")
PREFIX = "swasm1."
TOKEN_SCHEMA = {"type": "string", "minLength": len(PREFIX) + 1, "maxLength": MAX_TOKEN_CHARS,
                "pattern": r"^swasm1\.[A-Za-z0-9_-]+$"}
_SCOPE_FIELDS = ("assembly_path", "assembly_configuration", "source_path", "source_configuration")
_TEXT = {"type": "string", "minLength": 1}
_STAMP = {"type": "integer", "minimum": 0}


def assembly_path(value):
    if (not isinstance(value, str) or not value.strip() or "\x00" in value
            or not ntpath.isabs(value) or not ntpath.splitdrive(value)[0]
            or ntpath.splitext(value)[1].casefold() != ".sldasm"):
        raise ValueError("assembly references require a saved absolute SLDASM path")
    return ntpath.normcase(ntpath.normpath(value))


def decode_snapshot(token):
    if (not isinstance(token, str) or not token.startswith(PREFIX)
            or not len(PREFIX) < len(token) <= MAX_TOKEN_CHARS):
        raise ValueError("unsupported or oversized assembly reference snapshot")
    try:
        payload = json.loads(_unb64(token[len(PREFIX):]).decode("ascii"), object_pairs_hook=_unique_object)
    except (UnicodeError, RecursionError, json.JSONDecodeError) as exc:
        raise ValueError("malformed assembly reference snapshot") from exc
    if not isinstance(payload, dict) or set(payload) != {"scope", "captured_update_stamp", "instances"}:
        raise ValueError("unexpected assembly reference snapshot fields")
    scope = payload["scope"]
    stamp = payload["captured_update_stamp"]
    if (not isinstance(scope, dict) or set(scope) != set(_SCOPE_FIELDS)
            or assembly_path(scope["assembly_path"]) != scope["assembly_path"]
            or document_path(scope["source_path"]) != scope["source_path"]
            or any(not isinstance(scope[key], str) or not scope[key].strip()
                   for key in ("assembly_configuration", "source_configuration"))
            or type(stamp) is not int or stamp < 0):
        raise ValueError("invalid assembly reference scope")
    instances = payload["instances"]
    if not isinstance(instances, list) or len(instances) != 2:
        raise ValueError("snapshot requires exactly two instances")
    refs = []
    for row in instances:
        if not isinstance(row, dict) or set(row) != {"component", *KINDS}:
            raise ValueError("invalid assembly reference instance")
        refs.append(_valid_reference(row["component"]))
        for kind in KINDS:
            if not isinstance(row[kind], list) or not 1 <= len(row[kind]) <= MAX_MEMBERS:
                raise ValueError("assembly reference member census is incomplete or out of bounds")
            refs.extend(_valid_reference(ref) for ref in row[kind])
    if (len(set(refs)) != len(refs)
            or any(len(instances[0][kind]) != len(instances[1][kind]) for kind in KINDS)):
        raise ValueError("duplicate native references or unequal same-source censuses")
    return payload


def encode_snapshot(payload):
    token = PREFIX + _b64(json.dumps(payload, ensure_ascii=True, sort_keys=True,
                                       separators=(",", ":")).encode("ascii"))
    decode_snapshot(token)
    return token


def result_fields():
    size = {"type": "integer", "minimum": 1, "maximum": MAX_MEMBERS}
    index = {"type": "integer", "minimum": 0, "maximum": MAX_MEMBERS - 1}
    instance = _object({
        "name": _TEXT, "face_count": size, "edge_count": size,
        "transform": _array({"type": "number"}, 16, 16),
    })
    mapping = _object({
        "instance": {"type": "integer", "minimum": 0, "maximum": 1},
        **{kind: _array(index, 1, MAX_MEMBERS) for kind in KINDS},
    })
    common = {
        "reference_scope": _object({field: _TEXT for field in _SCOPE_FIELDS}),
        "instances": _array(instance, 2, 2), "captured_update_stamp": _STAMP,
        "observation": _object({
            "assembly_update_stamp": _STAMP, "source_update_stamp": _STAMP,
            "actual_read_only": {"const": True}, "unchanged": {"const": True},
        }),
    }
    required = ("document", *common)
    return {
        SNAPSHOT: ({**common, "reference": TOKEN_SCHEMA}, (*required, "reference")),
        COMPARE: ({**common, "correspondence": _array(mapping, 2, 2)}, (*required, "correspondence")),
    }


def validate_result(name, result):
    if not result["ok"]:
        return
    scope, rows, document = (result[key] for key in ("reference_scope", "instances", "document"))
    current_stamp = result["observation"]["assembly_update_stamp"]
    if (document["type"] != 2 or document["modified"] is not False or document["active"] is not True
            or current_stamp != document["update_stamp"]
            or assembly_path(document["path"]) != scope["assembly_path"]
            or document_path(scope["source_path"]) != scope["source_path"]
            or not all(scope[key].strip() for key in ("assembly_configuration", "source_configuration"))
            or rows[0]["name"] == rows[1]["name"]):
        raise ValueError("inconsistent assembly reference scope or active document receipt")
    counts = {kind: rows[0][kind[:-1] + "_count"] for kind in KINDS}
    if any(rows[1][kind[:-1] + "_count"] != count for kind, count in counts.items()):
        raise ValueError("same-source census counts differ")
    if name == SNAPSHOT:
        payload = decode_snapshot(result["reference"])
        if (payload["scope"] != scope or payload["captured_update_stamp"] != current_stamp
                or result["captured_update_stamp"] != current_stamp
                or any(len(row[kind]) != count for row in payload["instances"] for kind, count in counts.items())):
            raise ValueError("stored assembly reference and observed scope differ")
        return
    first, second = result["correspondence"]
    if ({first["instance"], second["instance"]} != {0, 1}
            or any(first[kind] != second[kind] or sorted(first[kind]) != list(range(count))
                   for kind, count in counts.items())):
        raise ValueError("assembly reference correspondence is not a same-source bijection")
