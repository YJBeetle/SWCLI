"""Compare independently imported meshes and exact BIN bytes from one repack case."""

import hashlib
import json
from pathlib import Path
import re
import struct
import sys

import bpy


def sha(data):
    return hashlib.sha256(data).hexdigest()


def embedded(path):
    data = path.read_bytes()
    magic, version, size, json_size, kind = struct.unpack_from("<4sIII4s", data)
    if (magic, version, size, kind) != (b"glTF", 2, len(data), b"JSON"):
        raise ValueError("invalid GLB header")
    metadata = json.loads(data[20:20 + json_size])
    bin_size, bin_kind = struct.unpack_from("<I4s", data, 20 + json_size)
    binary = data[28 + json_size:]
    if bin_kind != b"BIN\0" or len(binary) != bin_size:
        raise ValueError("invalid GLB BIN chunk")
    return metadata, binary


def imported(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if bpy.ops.import_scene.gltf(filepath=str(path)) != {"FINISHED"}:
        raise RuntimeError(f"could not import {path.name}")
    meshes = []
    for obj in bpy.context.scene.objects:
        if obj.type != "MESH":
            continue
        mesh = obj.data
        mesh.calc_loop_triangles()
        materials = []
        for material in mesh.materials:
            bsdf = next((node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED"), None)
            materials.append({
                "name": material.name,
                "base_color": list(bsdf.inputs["Base Color"].default_value) if bsdf else None,
                "metallic": bsdf.inputs["Metallic"].default_value if bsdf else None,
                "roughness": bsdf.inputs["Roughness"].default_value if bsdf else None,
            })
        geometry = {
            "points": [list(obj.matrix_world @ vertex.co) for vertex in mesh.vertices],
            "triangles": [[*triangle.vertices, triangle.material_index] for triangle in mesh.loop_triangles],
            "normals": [list(normal.vector) for normal in mesh.corner_normals],
            "uvs": [[list(value.vector) for value in layer.uv] for layer in mesh.uv_layers],
            "materials": materials,
        }
        meshes.append({
            "name": obj.name, "vertices": len(mesh.vertices), "triangles": len(mesh.loop_triangles),
            "materials": materials, "geometry_sha256": sha(json.dumps(geometry, allow_nan=False).encode()),
            "bounds": [[operation(point[axis] for point in geometry["points"]) for axis in range(3)]
                       for operation in (min, max)],
        })
    if not meshes or not sum(mesh["triangles"] for mesh in meshes):
        raise ValueError(f"{path.name} imported without triangles")
    return sorted(meshes, key=lambda mesh: mesh["name"])


def audit(case):
    native_files = case / "native-files"
    original_dir = native_files if native_files.is_dir() else case
    if original_dir == native_files and (native_files / "mesh").is_dir():
        original_dir = native_files / "mesh"
    original = original_dir / "mesh.gltf"
    packed = case / "packed.glb"
    metadata = json.loads(original.read_bytes())
    declared = metadata["buffers"][0].pop("uri")
    if not re.fullmatch(r"[A-Za-z0-9_-]+\.bin", declared, re.ASCII):
        raise ValueError("unexpected sidecar URI in native evidence")
    sidecar = original_dir / declared
    packed_metadata, packed_bin = embedded(packed)
    binary = sidecar.read_bytes()
    if declared != sidecar.name or packed_metadata != metadata or packed_bin != binary + b"\0" * (-len(binary) % 4):
        raise ValueError("repack changed metadata or BIN payload")
    before, after = imported(original), imported(packed)
    if before != after:
        raise ValueError("independently imported geometry or materials changed")
    report = {
        "blender": bpy.app.version_string, "original_import": before, "packed_import": after,
        "sha256": {path.name: sha(path.read_bytes()) for path in (original, sidecar, packed)},
        "embedded_bin_bytes": len(packed_bin),
    }
    rejected = case / "native.invalid-native.glb"
    if rejected.is_file():
        model, payload = embedded(rejected)
        lengths = [buffer["byteLength"] for buffer in model.get("buffers", []) if "uri" not in buffer]
        if not lengths or lengths[0] <= len(payload):
            raise ValueError("rejected native file does not demonstrate missing/short embedded BIN")
        report["rejected_native"] = {
            "sha256": sha(rejected.read_bytes()), "declared_bin_bytes": lengths[0],
            "embedded_bin_bytes": len(payload),
        }
    with (case / "blender-audit.json").open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2)
    print(f"{case.name}: {sum(mesh['triangles'] for mesh in after)} triangles matched")


if __name__ == "__main__":
    for argument in sys.argv[sys.argv.index("--") + 1:]:
        audit(Path(argument).resolve())
