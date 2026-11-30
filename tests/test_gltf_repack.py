import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest import mock

from swcli.cli import _typed_operation, build_parser
from swcli.hosts import gltf_repack
from swcli.operation_schemas import validate_operation_request


def triangle():
    binary = struct.pack("<9f3B", 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 1, 2)
    model = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "material": 0}]}],
        "materials": [{"pbrMetallicRoughness": {"baseColorFactor": [0.2, 0.6, 1, 1]}}],
        "buffers": [{"uri": "mesh.bin", "byteLength": len(binary)}],
        "bufferViews": [
            {"buffer": 0, "byteLength": 36, "target": 34962},
            {"buffer": 0, "byteOffset": 36, "byteLength": 3, "target": 34963},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3",
             "min": [0, 0, 0], "max": [1, 1, 0]},
            {"bufferView": 1, "componentType": 5121, "count": 3, "type": "SCALAR"},
        ],
    }
    return model, binary


class GltfRepackTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name)
        self.source = self.directory / "mesh.gltf"
        self.bin = self.directory / "mesh.bin"
        self.output = self.directory / "mesh.glb"
        self.model, self.binary = triangle()

    def write_pair(self):
        self.source.write_text(json.dumps(self.model, ensure_ascii=False), encoding="utf-8")
        self.bin.write_bytes(self.binary)

    def assert_rejected(self, message):
        self.write_pair()
        with self.assertRaisesRegex(ValueError, message):
            gltf_repack.repack_gltf(self.source, self.bin, self.output)
        self.assertFalse(self.output.exists())

    def test_embeds_exact_bytes_and_preserves_material_and_scene(self):
        self.model["nodes"][0]["name"] = "零件"
        self.write_pair()
        self.assertEqual(gltf_repack.repack_gltf(self.source, self.bin, self.output), 1)
        payload = self.output.read_bytes()
        self.assertEqual(struct.unpack_from("<4sII", payload), (b"glTF", 2, len(payload)))
        metadata_size, kind = struct.unpack_from("<I4s", payload, 12)
        self.assertEqual(kind, b"JSON")
        self.assertEqual(metadata_size % 4, 0)
        metadata = json.loads(payload[20:20 + metadata_size])
        self.model["buffers"][0].pop("uri")
        self.assertEqual(metadata, self.model)
        self.assertEqual(struct.unpack_from("<I4s", payload, 20 + metadata_size), (40, b"BIN\0"))
        self.assertEqual(payload[28 + metadata_size:], self.binary + b"\0")

    def test_refuses_any_uri_except_the_exact_explicit_bin_before_opening_the_bin(self):
        for uri in ("../mesh.bin", "sub/mesh.bin", "https://example.test/mesh.bin",
                    r"..\mesh.bin", "file:///mesh.bin", "%6desh.bin",
                    "mesh.bin?x", "data:application/octet-stream;base64,AAAA"):
            with self.subTest(uri=uri):
                self.model["buffers"][0]["uri"] = uri
                with mock.patch.object(gltf_repack, "_read_regular", wraps=gltf_repack._read_regular) as read:
                    self.assert_rejected("one explicit local BIN")
                    self.assertEqual([call.args[0] for call in read.call_args_list], [self.source])

    def test_refuses_symlinked_sidecar(self):
        self.write_pair()
        self.bin.unlink()
        sidecar = self.directory / "other.bin"
        sidecar.write_bytes(self.binary)
        try:
            self.bin.symlink_to(sidecar)
        except OSError:
            self.skipTest("symlink unavailable")
        with self.assertRaisesRegex(ValueError, "invalid staged"):
            gltf_repack.repack_gltf(self.source, self.bin, self.output)
        self.assertFalse(self.output.exists())

    def test_malformed_views_and_accessors(self):
        cases = (
            (lambda m: m["buffers"][0].update(byteLength=40), "length differs"),
            (lambda m: m["bufferViews"][0].update(byteLength=40), "outside BIN"),
            (lambda m: m["bufferViews"][0].update(buffer=1), "invalid glTF buffer index"),
            (lambda m: m["accessors"][0].update(byteOffset=1), "misaligned"),
            (lambda m: m["accessors"][0].update(max=[2, 1, 0]), "bounds disagree"),
            (lambda m: m["accessors"][1].update(count=2), "triangle indices invalid"),
            (lambda m: m["meshes"][0]["primitives"][0].update(material=1), "outside its table"),
            (lambda m: m["meshes"][0]["primitives"][0].update(mode=1), "triangle primitives"),
        )
        for mutate, message in cases:
            with self.subTest(message=message):
                self.model, self.binary = triangle()
                mutate(self.model)
                self.assert_rejected(message)

    def test_refuses_out_of_range_indices(self):
        self.binary = self.binary[:-1] + b"\x03"
        self.assert_rejected("triangle indices invalid")

    def test_unknown_resources_are_rejected_without_conversion(self):
        self.model["images"] = [{"uri": "texture.png"}]
        self.assert_rejected("unsupported glTF scene resources")
        del self.model["images"]
        self.model["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"] = {"index": 0}
        self.assert_rejected("textured or unknown glTF material")
        self.model["buffers"].append({"uri": "other.bin", "byteLength": 4})
        self.assert_rejected("one explicit local BIN")

    def test_default_scene_must_reach_a_mesh_and_indices_must_form_a_tree(self):
        cases = (
            (lambda m: m.update(scene=1), "outside its table"),
            (lambda m: m["scenes"][0].update(nodes=[1]), "outside its table"),
            (lambda m: m["nodes"][0].update(mesh=1), "outside its table"),
            (lambda m: m["nodes"][0].update(children=[1]), "outside its table"),
            (lambda m: m["nodes"][0].update(children=[0]), "cyclic"),
            (lambda m: m["nodes"].insert(0, {}), "contains no mesh"),
        )
        for mutate, message in cases:
            with self.subTest(message=message):
                self.model, self.binary = triangle()
                mutate(self.model)
                self.assert_rejected(message)
        self.model, self.binary = triangle()
        self.model["nodes"].insert(0, {"children": [1]})
        self.write_pair()
        self.assertEqual(gltf_repack.repack_gltf(self.source, self.bin, self.output), 1)

    def test_native_pair_layout_is_exclusive_and_has_no_extra_entries(self):
        stage = self.directory
        self.write_pair()
        self.assertEqual(gltf_repack.native_gltf_files(stage), (self.source, self.bin))
        nested = stage / "mesh"
        nested.mkdir()
        nested_gltf, nested_bin = nested / "mesh.gltf", nested / "source.bin"
        nested_gltf.write_bytes(self.source.read_bytes())
        nested_bin.write_bytes(self.binary)
        with self.assertRaisesRegex(ValueError, "unsupported glTF staging layout"):
            gltf_repack.native_gltf_files(stage)
        self.source.unlink()
        self.bin.unlink()
        self.assertEqual(gltf_repack.native_gltf_files(stage), (nested_gltf, nested_bin))
        stray = nested / "texture.png"
        stray.touch()
        with self.assertRaisesRegex(ValueError, "unsupported nested"):
            gltf_repack.native_gltf_files(stage)

    def test_native_pair_refuses_directory_symlink(self):
        external = self.directory / "other"
        external.mkdir()
        stage = self.directory / "stage"
        stage.mkdir()
        try:
            (stage / "mesh").symlink_to(external, target_is_directory=True)
        except OSError:
            self.skipTest("directory symlink unavailable")
        with self.assertRaisesRegex(ValueError, "invalid glTF export subdirectory"):
            gltf_repack.native_gltf_files(stage)

    def test_orthographic_camera_is_preserved_and_validated(self):
        camera = {"type": "orthographic", "orthographic": {"xmag": .02, "ymag": .01, "znear": .08, "zfar": .14}}
        self.model["cameras"] = [camera]
        self.model["nodes"].append({"camera": 0, "name": "current camera"})
        self.model["scenes"][0]["nodes"].append(1)
        self.write_pair()
        self.assertEqual(gltf_repack.repack_gltf(self.source, self.bin, self.output), 1)
        payload = self.output.read_bytes()
        metadata_size, = struct.unpack_from("<I", payload, 12)
        metadata = json.loads(payload[20:20 + metadata_size])
        self.assertEqual(metadata["cameras"], [camera])
        self.assertEqual(metadata["nodes"][1], self.model["nodes"][1])
        self.output.unlink()
        self.model["nodes"][1]["camera"] = 1
        self.assert_rejected("outside its table")
        self.model["nodes"][1]["camera"] = 0
        self.model["cameras"][0]["orthographic"]["zfar"] = .07
        self.assert_rejected("invalid glTF orthographic projection")

    def _mixed_native_pair(self):
        nested = self.directory / "mesh"
        nested.mkdir()
        self.source, self.bin = nested / "mesh.gltf", nested / "零件1.bin"
        self.model["asset"]["generator"] = "SOLIDWORKSGLTF"
        self.model["scenes"][0]["name"] = "默认"
        self.model["nodes"][0]["name"] = "零件1"
        self.model["buffers"][0]["uri"] = self.bin.name
        token = json.dumps(self.bin.name, ensure_ascii=False)
        raw = json.dumps(self.model, ensure_ascii=False, indent=4).encode("utf-8")
        assert raw.count(token.encode("utf-8")) == 1
        raw = raw.replace(token.encode("utf-8"), token.encode("cp936"))
        self.bin.write_bytes(self.binary)
        self.source.write_bytes(raw)
        return raw

    def test_native_mixed_encoding_only_replaces_the_root_buffer_uri(self):
        raw = self._mixed_native_pair()
        with self.assertRaises(UnicodeDecodeError):
            raw.decode("utf-8")
        self.assertEqual(gltf_repack.native_gltf_files(self.directory), (self.source, self.bin))
        self.assertEqual(gltf_repack.repack_gltf(self.source, self.bin, self.output), 1)
        encoded = self.output.read_bytes()
        size, = struct.unpack_from("<I", encoded, 12)
        actual = json.loads(encoded[20:20 + size])
        del self.model["buffers"][0]["uri"]
        self.assertEqual(actual, self.model)
        self.assertEqual(encoded[28 + size:], self.binary + b"\0")
        self.assertEqual(self.source.read_bytes(), raw)

    def test_native_mixed_encoding_rejects_bad_bytes_and_unbound_uri(self):
        raw = self._mixed_native_pair()
        literal = b'"' + self.bin.name.encode("cp936") + b'"'
        uri_line = next(line for line in raw.splitlines() if b'"uri":' in line)
        cases = (
            (raw.replace(literal, b'"../' + literal[1:]), "exactly one native CP936 buffer URI"),
            (raw.replace(literal, b'"C:/temp/' + literal[1:]), "exactly one native CP936 buffer URI"),
            (raw.replace(literal, '"零件2.bin"'.encode("cp936")), "exactly one native CP936 buffer URI"),
            (raw.replace(literal, b'"%C1%E3%BC%FE1.bin"'), "exactly one native CP936 buffer URI"),
            (raw.replace(uri_line, uri_line + b"\n" + uri_line), "exactly one native CP936 buffer URI"),
            (raw.replace('"默认"'.encode("utf-8"), '"默认"'.encode("cp936")), "utf-8"),
            (raw.replace(b"SOLIDWORKSGLTF", b"other"), "requires the SOLIDWORKS generator"),
            (raw.replace(literal, literal.decode("cp936").encode("utf-8"))
             .replace(b'            "mesh": 0,', uri_line + b'\n            "mesh": 0,'),
             "unsupported glTF resource"),
        )
        for data, message in cases:
            with self.subTest(message=message):
                self.source.write_bytes(data)
                with mock.patch.object(gltf_repack, "_read_regular", wraps=gltf_repack._read_regular) as read:
                    with self.assertRaisesRegex(ValueError, message):
                        gltf_repack.repack_gltf(self.source, self.bin, self.output)
                    self.assertEqual([call.args[0] for call in read.call_args_list], [self.source])
                    self.assertFalse(self.output.exists())

    def test_cli_and_protocol_opt_in(self):
        parser = build_parser()
        baseline = _typed_operation(parser.parse_args(["document", "export", "a.GLB"]))
        self.assertNotIn("glb_mode", baseline[1])
        enabled = _typed_operation(parser.parse_args([
            "document", "export", "a.GLB", "--glb-mode", "gltf-repack",
        ]))
        self.assertEqual(enabled[1]["glb_mode"], "gltf-repack")
        for output, mode in (("a.STL", "gltf-repack"), ("a.GLB", "automatic")):
            with self.assertRaises(ValueError):
                validate_operation_request("document.export", {"output": output, "glb_mode": mode})
