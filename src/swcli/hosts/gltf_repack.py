"""Pack the bounded, untextured single-buffer glTF profile into GLB 2.0."""

import json
import math
import os
from pathlib import Path
import re
import stat
import struct

from .export_validation import MAX_ARTIFACT_BYTES, MAX_METADATA_BYTES, export_file_valid

_BIN_NAME = re.compile(r"[A-Za-z0-9_-]+\.bin", re.ASCII)
_NESTED_BIN_NAME = re.compile(r"[A-Za-z0-9_\-\u4e00-\u9fff]+\.bin")
_INDEX_TYPES = {5121: "B", 5123: "H", 5125: "I"}
_ASSET_FIELDS = {"version", "minVersion", "generator", "copyright"}
_VECTOR_TYPES = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
_TOP_LEVEL = {
    "asset", "scene", "scenes", "nodes", "cameras", "meshes", "accessors",
    "materials", "bufferViews", "buffers", "extensionsUsed", "extensionsRequired",
}


def _require(value, message):
    if not value:
        raise ValueError(message)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result, "duplicate glTF JSON key")
        result[key] = value
    return result


def _number(value):
    return type(value) in (float, int) and math.isfinite(value)


def _uint(value):
    return type(value) is int and value >= 0


def _index(rows, index):
    _require(_uint(index) and index < len(rows), "glTF reference outside its table")
    return rows[index]


def _not_reparse(info):
    return not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT


def native_gltf_files(stage: Path):
    """Select one exact SOLIDWORKS layout without resolving any JSON URI."""
    info = stage.lstat()
    _require(stat.S_ISDIR(info.st_mode) and _not_reparse(info), "invalid glTF staging directory")
    names = {entry.name for entry in stage.iterdir()}
    if names == {"mesh.gltf", "mesh.bin"}:
        directory, sidecar = stage, "mesh.bin"
    else:
        _require(names == {"mesh"}, "unsupported glTF staging layout")
        directory = stage / "mesh"
        info = directory.lstat()
        _require(stat.S_ISDIR(info.st_mode) and _not_reparse(info), "invalid glTF export subdirectory")
        names = {entry.name for entry in directory.iterdir()}
        _require(len(names) == 2 and "mesh.gltf" in names, "unsupported nested glTF staging layout")
        sidecar, = names - {"mesh.gltf"}
        _require(_NESTED_BIN_NAME.fullmatch(sidecar), "unsupported nested glTF BIN filename")
    gltf_path, bin_path = directory / "mesh.gltf", directory / sidecar
    for path in (gltf_path, bin_path):
        info = path.lstat()
        _require(stat.S_ISREG(info.st_mode) and _not_reparse(info) and info.st_nlink == 1,
                 "invalid staged glTF file")
    return gltf_path, bin_path


def _read_regular(path, limit):
    before = path.lstat()
    _require(stat.S_ISREG(before.st_mode) and _not_reparse(before)
             and before.st_nlink == 1 and 0 < before.st_size <= limit, "invalid staged glTF file")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)

    def version(value):
        return value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns

    with os.fdopen(os.open(path, flags), "rb") as stream:
        _require(version(os.fstat(stream.fileno())) == version(before), "staged file identity changed")
        data = stream.read(limit + 1)
        _require(len(data) == before.st_size and version(os.fstat(stream.fileno())) == version(before)
                 and version(path.lstat()) == version(before), "staged file changed during read")
    return data


def _resources(value):
    if isinstance(value, dict):
        for key, item in value.items():
            _require(key not in {"uri", "extensions", "sparse", "targets"}, "unsupported glTF resource or extension")
            _require(key != "name" or isinstance(item, str), "invalid glTF name")
            _resources(item)
    elif isinstance(value, list):
        for item in value:
            _resources(item)
    elif type(value) is float:
        _require(math.isfinite(value), "nonfinite glTF value")


def _vector(value, count):
    return type(value) is list and len(value) == count and all(_number(item) for item in value)


def _cameras(model):
    cameras = model.get("cameras", [])
    _require(type(cameras) is list, "invalid glTF camera table")
    for camera in cameras:
        _require(type(camera) is dict and set(camera) <= {"name", "type", "orthographic"}
                 and camera.get("type") == "orthographic", "unsupported glTF camera")
        projection = camera.get("orthographic")
        _require(type(projection) is dict and set(projection) == {"xmag", "ymag", "znear", "zfar"}
                 and all(_number(value) for value in projection.values())
                 and projection["xmag"] > 0 and projection["ymag"] > 0
                 and 0 <= projection["znear"] < projection["zfar"], "invalid glTF orthographic projection")
    return cameras


def _scene(model):
    nodes, scenes, meshes = model["nodes"], model["scenes"], model["meshes"]
    cameras = _cameras(model)
    _require(type(nodes) is list and type(scenes) is list, "invalid glTF scene tables")
    _require("scene" in model or len(scenes) == 1, "glTF with multiple scenes requires a default")
    active = model.get("scene", 0)
    _index(scenes, active)
    parents = set()
    for node in nodes:
        _require(type(node) is dict and set(node) <= {
            "name", "mesh", "camera", "children", "matrix", "translation", "rotation", "scale",
        }, "unsupported glTF node")
        if "mesh" in node:
            _index(meshes, node["mesh"])
        if "camera" in node:
            _index(cameras, node["camera"])
        trs = {"translation": 3, "rotation": 4, "scale": 3}
        if "matrix" in node:
            _require(not trs.keys() & node.keys() and _vector(node["matrix"], 16),
                     "invalid glTF node matrix")
        for key, count in trs.items():
            _require(key not in node or _vector(node[key], count), "invalid glTF node transform")
        if "rotation" in node:
            _require(math.isclose(math.hypot(*node["rotation"]), 1, abs_tol=1e-5),
                     "glTF rotation must be a unit quaternion")
        children = node.get("children", [])
        _require(type(children) is list, "invalid glTF node children")
        for child in children:
            _index(nodes, child)
            _require(child not in parents, "glTF node has multiple parents")
            parents.add(child)

    roots = [index for index in range(len(nodes)) if index not in parents]
    pending = roots.copy()
    visited = 0
    while pending:
        visited += 1
        pending.extend(nodes[pending.pop()].get("children", []))
    _require(visited == len(nodes), "cyclic glTF node hierarchy")

    for index, scene in enumerate(scenes):
        _require(type(scene) is dict and set(scene) <= {"name", "nodes"} and
                 type(scene.get("nodes")) is list, "invalid glTF scene")
        pending = scene["nodes"].copy()
        for root in pending:
            _index(nodes, root)
            _require(root not in parents, "non-root glTF scene node")
        _require(len(set(pending)) == len(pending), "duplicate glTF scene root")
        if index == active:
            while pending:
                node = nodes[pending.pop()]
                if "mesh" in node:
                    break
                pending.extend(node.get("children", []))
            else:
                raise ValueError("default glTF scene contains no mesh")


def _material(row):
    allowed = {"name", "pbrMetallicRoughness", "emissiveFactor", "alphaMode", "alphaCutoff", "doubleSided"}
    _require(isinstance(row, dict) and set(row) <= allowed, "unsupported glTF material")
    _require(row.get("alphaMode", "OPAQUE") in ("OPAQUE", "MASK", "BLEND")
             and type(row.get("doubleSided", False)) is bool, "invalid glTF material mode")

    def factor(value, count=None):
        if count is None:
            return _number(value) and 0 <= value <= 1
        return isinstance(value, list) and len(value) == count and all(factor(item) for item in value)

    _require(factor(row.get("emissiveFactor", [0, 0, 0]), 3)
             and factor(row.get("alphaCutoff", 0.5)), "invalid glTF material factor")
    pbr = row.get("pbrMetallicRoughness", {})
    _require(isinstance(pbr, dict) and set(pbr) <= {"baseColorFactor", "metallicFactor", "roughnessFactor"},
             "textured or unknown glTF material")
    _require(factor(pbr.get("baseColorFactor", [1, 1, 1, 1]), 4)
             and factor(pbr.get("metallicFactor", 1)) and factor(pbr.get("roughnessFactor", 1)),
             "invalid glTF PBR factor")


def _geometry(model, binary):
    views = model["bufferViews"]
    accessors = model["accessors"]
    _require(type(views) is list and type(accessors) is list and len(views) <= 4096 and len(accessors) <= 4096,
             "glTF view or accessor table exceeds supported bounds")
    for view in views:
        _require(type(view) is dict and set(view) <= {"name", "buffer", "byteLength", "byteOffset", "byteStride", "target"},
                 "unsupported glTF buffer view")
        _require(type(view.get("buffer")) is int and view["buffer"] == 0, "invalid glTF buffer index")
        target = view.get("target", 34962)
        _require(type(target) is int and target in (34962, 34963), "invalid glTF buffer target")
        offset, length = view.get("byteOffset", 0), view["byteLength"]
        _require(_uint(offset) and _uint(length) and length > 0 and offset + length <= len(binary),
                 "glTF buffer view outside BIN")
        if "byteStride" in view:
            stride = view["byteStride"]
            _require(_uint(stride) and 4 <= stride <= 252 and stride % 4 == 0, "invalid glTF byte stride")

    checked = []
    total = 0
    for accessor in accessors:
        _require(type(accessor) is dict and set(accessor) <= {
            "name", "bufferView", "componentType", "count", "type", "byteOffset", "min", "max", "normalized",
        }, "unsupported glTF accessor fields")
        view = _index(views, accessor["bufferView"])
        code, shape, count = accessor["componentType"], accessor["type"], accessor["count"]
        _require(type(code) is int and _uint(count) and count > 0 and accessor.get("normalized", False) is False,
                 "unsupported glTF accessor")
        if code in _INDEX_TYPES and shape == "SCALAR":
            fmt = _INDEX_TYPES[code]
            _require("byteStride" not in view, "strided glTF index accessor")
        else:
            _require(code == 5126 and shape in _VECTOR_TYPES, "unsupported glTF accessor type")
            fmt = "f" * _VECTOR_TYPES[shape]
        item = struct.Struct("<" + fmt)
        width = item.size
        relative = accessor.get("byteOffset", 0)
        stride = view.get("byteStride", width)
        _require(_uint(relative), "invalid glTF accessor offset")
        start = view.get("byteOffset", 0) + relative
        alignment = 4 if code == 5126 else width
        _require(relative % alignment == start % alignment == 0 and stride >= width
                 and relative + (count - 1) * stride + width <= view["byteLength"], "glTF accessor outside view or misaligned")
        total += count
        _require(total <= 4_000_000, "glTF accessor work exceeds supported bounds")
        maximum = 0
        if code == 5126:
            _require(view.get("target", 34962) == 34962, "vertex accessor targets an index buffer")
            _require(relative % 4 == 0 and stride % 4 == 0, "misaligned glTF vertex accessor")
            bounds = {}
            for key in ("min", "max"):
                if key in accessor:
                    _require(_vector(accessor[key], _VECTOR_TYPES[shape]), "invalid glTF accessor bounds")
                    bounds[key] = struct.unpack("<" + fmt, struct.pack("<" + fmt, *accessor[key]))
            minimums = [math.inf] * _VECTOR_TYPES[shape]
            maximums = [-math.inf] * _VECTOR_TYPES[shape]
            for offset in range(start, start + count * stride, stride):
                values = item.unpack_from(binary, offset)
                _require(all(math.isfinite(value) for value in values), "nonfinite geometry")
                if bounds:
                    for axis, value in enumerate(values):
                        minimums[axis] = min(minimums[axis], value)
                        maximums[axis] = max(maximums[axis], value)
            for key, actual in (("min", minimums), ("max", maximums)):
                _require(key not in bounds or tuple(actual) == bounds[key], "glTF accessor bounds disagree with BIN")
        else:
            _require(view.get("target", 34963) == 34963, "index accessor targets a vertex buffer")
            # glTF forbids the reserved primitive-restart index value.
            indices = (item.unpack_from(binary, offset)[0] for offset in range(start, start + count * stride, stride))
            minimum = maximum = next(indices)
            for index in indices:
                minimum = min(minimum, index)
                maximum = max(maximum, index)
            _require(maximum < (1 << (width * 8)) - 1, "reserved glTF index")
            for key, actual in (("min", minimum), ("max", maximum)):
                _require(key not in accessor or (type(accessor[key]) is list and len(accessor[key]) == 1
                         and _uint(accessor[key][0]) and accessor[key][0] == actual),
                         "glTF index bounds disagree with BIN")
        checked.append((code, shape, count, maximum))

    mats = model.get("materials", [])
    _require(type(mats) is list, "invalid glTF material table")
    for row in mats:
        _material(row)
    meshes = model["meshes"]
    _require(type(meshes) is list and meshes, "no glTF meshes")
    triangles = 0
    for mesh in meshes:
        _require(type(mesh) is dict and set(mesh) <= {"name", "primitives"}, "unsupported glTF mesh")
        primitives = mesh["primitives"]
        _require(type(primitives) is list and primitives, "empty glTF primitive list")
        for primitive in primitives:
            _require(type(primitive) is dict and set(primitive) <= {"attributes", "mode", "indices", "material"},
                     "unsupported glTF primitive")
            attrs = primitive["attributes"]
            expected = {"POSITION": "VEC3", "NORMAL": "VEC3", "TEXCOORD_0": "VEC2"}
            mode = primitive.get("mode", 4)
            _require(type(mode) is int and mode == 4 and type(attrs) is dict and "POSITION" in attrs
                     and set(attrs) <= expected.keys(), "only supported indexed triangle primitives can be packed")
            position = _index(accessors, attrs["POSITION"])
            _require("min" in position and "max" in position, "glTF POSITION requires bounds")
            vertices = _index(checked, attrs["POSITION"])[2]
            for semantic, index in attrs.items():
                _require(_index(checked, index)[:3] == (5126, expected[semantic], vertices),
                         "glTF vertex attributes disagree")
            code, shape, count, max_index = _index(checked, primitive["indices"])
            _require(code in _INDEX_TYPES and shape == "SCALAR" and count % 3 == 0 and max_index < vertices,
                     "glTF triangle indices invalid")
            if "material" in primitive:
                _index(mats, primitive["material"])
            triangles += count // 3
    return triangles


def _normalize_native_uri(data, sidecar_name):
    # SOLIDWORKS emitted UTF-8 JSON except for this one CP936 property value.
    # Build the only eligible token from the enumerated basename. No decoded
    # input can select a filesystem path.
    legacy_token = b'"' + sidecar_name.encode("cp936") + b'"'
    property_line = re.compile(
        rb'(?m)^[ \t]*"uri"[ \t]*:[ \t]*(?P<value>' + re.escape(legacy_token) + rb')[ \t]*,[ \t]*\r?$'
    )
    matches = property_line.finditer(data)
    match = next(matches, None)
    _require(match is not None and next(matches, None) is None, "expected exactly one native CP936 buffer URI")
    start, end = match.span("value")
    utf8_token = json.dumps(sidecar_name).encode("ascii")
    return data[:start] + utf8_token + data[end:]


def repack_gltf(gltf_path: Path, bin_path: Path, output: Path):
    """Write one verified staged GLB from two explicitly named sibling files."""
    legacy_uri = not bin_path.name.isascii()
    nested_legacy = (gltf_path.name == "mesh.gltf" and gltf_path.parent.name == "mesh"
                     and _NESTED_BIN_NAME.fullmatch(bin_path.name))
    _require(gltf_path.parent == bin_path.parent and gltf_path.suffix.casefold() == ".gltf"
             and (_BIN_NAME.fullmatch(bin_path.name) or nested_legacy), "unsupported sibling BIN name")
    try:
        data = _read_regular(gltf_path, MAX_METADATA_BYTES)
        if legacy_uri:
            data = _normalize_native_uri(data, bin_path.name)
        model = json.loads(data.decode("utf-8"), object_pairs_hook=_unique)
        _require(type(model) is dict and set(model) <= _TOP_LEVEL
                 and model.get("extensionsUsed", []) == [] and model.get("extensionsRequired", []) == [],
                 "unsupported glTF scene resources or extensions")
        asset = model["asset"]
        _require(type(asset) is dict and set(asset) <= _ASSET_FIELDS
                 and all(isinstance(value, str) for value in asset.values())
                 and asset["version"] == asset.get("minVersion", "2.0") == "2.0",
                 "unsupported glTF version or asset metadata")
        _require(not legacy_uri or asset.get("generator") == "SOLIDWORKSGLTF",
                 "legacy glTF buffer URI requires the SOLIDWORKS generator")
        buffers = model["buffers"]
        _require(type(buffers) is list and len(buffers) == 1 and type(buffers[0]) is dict
                 and set(buffers[0]) == {"uri", "byteLength"}
                 and buffers[0]["uri"] == bin_path.name and _uint(buffers[0]["byteLength"]),
                 "glTF must reference the one explicit local BIN by exact name")
        declared = buffers[0]["byteLength"]
        del buffers[0]["uri"]
        # The replaced property must have been buffers[0].uri. Any other URI
        # property is rejected, including an extra property after normalization.
        _resources(model)
        _require(0 < declared <= MAX_ARTIFACT_BYTES, "declared glTF BIN exceeds size bounds")
        binary = _read_regular(bin_path, declared)
        _require(len(binary) == declared, "glTF BIN length differs from declaration")
        triangles = _geometry(model, binary)
        _scene(model)
        metadata = json.dumps(model, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode("ascii")
    except (KeyError, TypeError, OverflowError, RecursionError) as exc:
        raise ValueError("unsupported or malformed glTF metadata") from exc

    metadata += b" " * (-len(metadata) % 4)
    padding = b"\0" * (-len(binary) % 4)
    size = 28 + len(metadata) + len(binary) + len(padding)
    _require(len(metadata) <= MAX_METADATA_BYTES and size <= MAX_ARTIFACT_BYTES, "packed GLB exceeds output bounds")
    with output.open("xb") as stream:
        stream.write(struct.pack("<4sIII4s", b"glTF", 2, size, len(metadata), b"JSON"))
        stream.write(metadata)
        stream.write(struct.pack("<I4s", len(binary) + len(padding), b"BIN\0"))
        stream.write(binary)
        stream.write(padding)
    _require(export_file_valid("GLB", output), "packed GLB failed content verification")
    return triangles
