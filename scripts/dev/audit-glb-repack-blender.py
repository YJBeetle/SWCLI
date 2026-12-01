"""Compare independently imported meshes and exact BIN bytes from one repack case."""

from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import struct
import sys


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


def verify_perforated_plate(points, triangles):
    """Check the centered through-hole and both broad faces in fixture coordinates."""
    bounds = [(min(axis), max(axis)) for axis in zip(*points)]
    spans = [high - low for low, high in bounds]
    depth, width, length = sorted(range(3), key=spans.__getitem__)
    low, high = bounds[depth]
    tolerance = max(spans) * 1e-6
    if tolerance <= 0 or min(spans) <= tolerance:
        raise ValueError("plate has degenerate bounds")

    # glTF may split vertices at normal or material seams.
    welded = [tuple(round((value - base) / tolerance) for value, (base, _) in zip(point, bounds))
              for point in points]
    center = [(a + b) / 2 for a, b in bounds]
    edges = Counter()
    face_areas = [0.0, 0.0]
    for i, j, k, _ in triangles:
        a, b, c = (welded[index] for index in (i, j, k))
        if len({a, b, c}) != 3:
            raise ValueError("plate has a collapsed triangle")
        edges.update(((a, b), (b, c), (c, a)))
        xyz = [points[index] for index in (i, j, k)]
        u, v, w = [(p[width] - center[width], p[length] - center[length]) for p in xyz]
        sides = [x1 * y2 - y1 * x2 for (x1, y1), (x2, y2) in ((u, v), (v, w), (w, u))]
        twice_area = sum(sides)
        if abs(twice_area) > tolerance ** 2:
            if all(side >= -tolerance ** 2 for side in sides) or all(side <= tolerance ** 2 for side in sides):
                raise ValueError("plate hole is obstructed along its centerline")
            for index, level in enumerate((low, high)):
                if all(abs(p[depth] - level) <= tolerance for p in xyz):
                    face_areas[index] += abs(twice_area) / 2
    if not edges or any(count != 1 or edges[b, a] != 1 for (a, b), count in edges.items()):
        raise ValueError("plate boundary is open or inconsistently oriented")
    fractions = [area / (spans[width] * spans[length]) for area in face_areas]
    # The fixture removes a radius-3 circle from a 40 by 30 rectangle.
    # Allow for the polygonal approximation of the circle.
    if any(not 0.973 <= fraction <= 0.982 for fraction in fractions):
        raise ValueError("plate top or bottom face area differs from the perforated fixture")
    return fractions


def imported(path, *, perforated_plate=False):
    import bpy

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
        plate_faces = {}
        if perforated_plate:
            plate_faces["plate_face_fractions"] = verify_perforated_plate(geometry["points"], geometry["triangles"])
        meshes.append({
            **plate_faces,
            "name": obj.name, "vertices": len(mesh.vertices), "triangles": len(mesh.loop_triangles),
            "materials": materials, "geometry_sha256": sha(json.dumps(geometry, allow_nan=False).encode()),
            "bounds": [[operation(point[axis] for point in geometry["points"]) for axis in range(3)]
                       for operation in (min, max)],
        })
    if not meshes or not sum(mesh["triangles"] for mesh in meshes):
        raise ValueError(f"{path.name} imported without triangles")
    return sorted(meshes, key=lambda mesh: mesh["name"])


def audit(case):
    import bpy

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
    plate = case.name == "perforated-plate"
    before = imported(original, perforated_plate=plate)
    after = imported(packed, perforated_plate=plate)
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
