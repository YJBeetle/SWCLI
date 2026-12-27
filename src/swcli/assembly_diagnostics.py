"""Active configuration occurrence references, never a statement about interference."""

from pathlib import PurePosixPath, PureWindowsPath

from .entity_contracts import _object

MAX_OCCURRENCES = 1024
_STATES = {
    0: "suppressed", 1: "lightweight", 2: "resolved", 3: "resolved",
    4: "lightweight", 5: "id_mismatch",
}
_STATUSES = ("loaded", "suppressed", "lightweight", "unloaded", "id_mismatch", "virtual",
             "configuration_difference", "path_difference", "unknown")
_FILES = ("not_checked", "out_of_scope", "missing", "unreadable", "lfs_pointer",
          "empty", "present", "conflict_marker")
_TEXT = {"type": "string", "minLength": 1}
_OPTIONAL_TEXT = {"type": ["string", "null"], "minLength": 1}
_COUNT = {"type": "integer", "minimum": 0}
_BOOL = {"type": "boolean"}
_COVERAGE = {"type": "string", "enum": ["loaded", "incomplete", "unknown"]}
PAIR = {"type": "array", "items": _TEXT, "minItems": 2, "maxItems": 2, "uniqueItems": True}
PARAMETERS = {"assembly_references": _BOOL, "reference_pair": PAIR, "check_reference_files": _BOOL}
CONDITIONS = [
    {"if": {"anyOf": [{"required": [k]} for k in ("reference_pair", "check_reference_files")]},
     "then": {"required": ["assembly_references"], "properties": {"assembly_references": {"const": True}}}},
    {"not": {"required": ["assembly_references", "parametric"],
             "properties": {"assembly_references": {"const": True}, "parametric": {"const": True}}}},
]
_ROW = _object({
    "name": _TEXT, "suppression": {"type": ["integer", "null"]},
    "referenced_configuration": _OPTIONAL_TEXT, "reported_path": _OPTIONAL_TEXT,
    "loaded_path": _OPTIONAL_TEXT, "loaded_configuration": _OPTIONAL_TEXT,
    "virtual": {"type": ["boolean", "null"]},
    "model_observation": {"type": "string", "enum": ["not_requested", "unavailable", "null", "loaded"]},
    "source_stamp": {"type": ["integer", "null"], "minimum": 0},
    "source_modified": {"type": ["boolean", "null"]},
    "file_observation": {"type": "string", "enum": list(_FILES)},
    "sibling_candidate": {"anyOf": [{"type": "null"}, _object({
        "path": _TEXT, "observation": {"type": "string", "enum": list(_FILES[1:])},
    })]},
    "status": {"type": "string", "enum": list(_STATUSES)},
})
SCHEMA = _object({
    "configuration": _TEXT, "update_stamp": _COUNT, "modified": _BOOL, "needs_rebuild": _COUNT,
    "selection_count": _COUNT, "read_only": _BOOL,
    "has_unloaded_components": {"type": ["boolean", "null"]},
    "scope": {"const": "active_configuration_occurrences"},
    "files_requested": _BOOL, "interference_checked": {"const": False},
    "count": {**_COUNT, "maximum": MAX_OCCURRENCES},
    "components": {"type": "array", "items": _ROW, "maxItems": MAX_OCCURRENCES},
    "counts": _object({k: _COUNT for k in _STATUSES}),
    "coverage": _COVERAGE,
    "pair": {"anyOf": [{"type": "null"}, _object({
        "names": PAIR, "coverage": _COVERAGE,
        "not_found": {"type": "array", "items": _TEXT, "maxItems": 2},
    })]},
})


def check_pair(pair):
    if pair is not None and (not isinstance(pair, list) or len(pair) != 2
                             or any(type(name) is not str or not name.strip() for name in pair)
                             or pair[0].casefold() == pair[1].casefold()):
        raise ValueError("reference_pair requires two different nonblank component instance names")


def check_request(params):
    if params.get("assembly_references"):
        if params.get("parametric"):
            raise ValueError("assembly_references and parametric are mutually exclusive")
    elif "reference_pair" in params or "check_reference_files" in params:
        raise ValueError("reference_pair and check_reference_files require assembly_references")
    check_pair(params.get("reference_pair"))


def status(row):
    state = _STATES.get(row["suppression"], "unknown")
    if state != "resolved":
        return state
    if row["model_observation"] == "null":
        return "unloaded"
    if row["virtual"]:
        return "virtual"
    if (row["model_observation"] != "loaded" or row["virtual"] is None
            or any(row[key] is None for key in ("reported_path", "loaded_path", "referenced_configuration",
                                                 "loaded_configuration", "source_stamp", "source_modified"))):
        return "unknown"
    if row["reported_path"] != row["loaded_path"]:
        return "path_difference"
    if row["referenced_configuration"] != row["loaded_configuration"]:
        return "configuration_difference"
    return "loaded"


def sibling(assembly_path, row):
    """A relocated assembly may still report a previous directory for an unloaded occurrence."""
    path = row["reported_path"]
    if (not assembly_path or not path or row["file_observation"] != "out_of_scope"
            or row["virtual"] is not False or row["model_observation"] == "loaded"):
        return None
    kind = PurePosixPath if assembly_path.startswith("/") else PureWindowsPath
    parent, original = kind(assembly_path), kind(path)
    if (not parent.is_absolute() or not original.is_absolute() or parent.drive != original.drive
            or parent.drive.startswith("\\\\") or parent.parent == original.parent
            or any(".." in p.parts or ":" in str(p)[len(p.anchor):] or "\x00" in str(p)
                   for p in (parent, original))
            or parent.suffix.lower() != ".sldasm" or original.suffix.lower() not in (".sldprt", ".sldasm")
            or parent.name.casefold() == original.name.casefold()):
        return None
    return str(parent.with_name(original.name))


def _coverage(rows):
    if any(r["status"] not in ("loaded", "unknown") or r["file_observation"] not in (
            "not_checked", "out_of_scope", "present") for r in rows):
        return "incomplete"
    if not rows or any(r["status"] != "loaded" for r in rows):
        return "unknown"
    return "loaded"


def summary(rows, unloaded, names):
    indexed = {row["name"]: row for row in rows}
    if len({name.casefold() for name in indexed}) != len(rows):
        raise ValueError("ambiguous component instance names")
    counts = {s: 0 for s in _STATUSES}
    for row in rows:
        counts[row["status"]] += 1
    coverage = _coverage(rows)
    if unloaded is True:
        coverage = "incomplete"
    elif unloaded is None and coverage == "loaded":
        coverage = "unknown"
    pair = None
    if names is not None:
        check_pair(names)
        missing = [name for name in names if name not in indexed]
        pair = dict(names=list(names), not_found=missing, coverage=(
            "unknown" if missing else _coverage([indexed[name] for name in names])))
    return dict(count=len(rows), counts=counts, coverage=coverage, pair=pair)


def validate(result):
    info, doc = result["assembly_references"], result["document"]
    if (not result["ok"] or "parametric" in result or doc["type"] != 2 or doc.get("active") is False
            or any(doc[k] != info[k] for k in ("modified", "update_stamp"))
            or result["needs_rebuild"] != info["needs_rebuild"]):
        raise ValueError("assembly reference snapshot differs from the diagnosed assembly")
    rows = info["components"]
    for row in rows:
        observed = row["model_observation"]
        candidate = sibling(doc["path"], row) if info["files_requested"] else None
        if (candidate != (row["sibling_candidate"] or {}).get("path")
                or not row["name"].strip() or row["status"] != status(row)
                or (row["suppression"] is not None and type(row["suppression"]) is not int)
                or any(row[k] is not None and not row[k].strip() for k in (
                    "referenced_configuration", "reported_path", "loaded_path", "loaded_configuration"))
                or (observed == "not_requested") != (row["suppression"] not in (2, 3))
                or (observed != "loaded" and any(row[k] is not None for k in (
                    "loaded_path", "loaded_configuration", "source_stamp", "source_modified")))
                or (info["files_requested"] == (row["file_observation"] == "not_checked"))
                or (info["files_requested"] and (row["virtual"] is not False or not row["reported_path"])
                    and row["file_observation"] != "out_of_scope")):
            raise ValueError("inconsistent component reference evidence")
    names = info["pair"]["names"] if info["pair"] else None
    expected = summary(rows, info["has_unloaded_components"], names)
    if any(info[k] != v for k, v in expected.items()):
        raise ValueError("inconsistent assembly reference coverage")
