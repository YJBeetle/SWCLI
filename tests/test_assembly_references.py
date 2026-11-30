"""Exact native instance ownership through the existing selected-document operation."""

import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from swcli.assembly_reference_contracts import COMPARE, SNAPSHOT, decode_snapshot, encode_snapshot
from swcli.cli import _typed_operation, build_parser
from swcli.daemon.documents import DocumentRegistry
from swcli.daemon.operations import DocumentUpdateConflict, execute_operation
from swcli.hosts.windows_assembly_target_observation import require_clean_readonly
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client


class AssemblyReferenceTests(unittest.TestCase):
    def setUp(self):
        self.objects = {}
        self.source = self.document(r"C:\models\source.sldprt", 1)
        self.assembly = self.document(r"C:\models\assembly.sldasm", 2)
        self.source_body = self.body("source", None)
        self.source_state = require_clean_readonly(self.source)
        self.components = [self.component(i) for i in (0, 1)]
        self.assembly.GetComponents = mock.Mock(side_effect=lambda top_only: self.components)
        self.assembly.GetComponentCount = lambda top_only: len(self.components)
        self.assembly.GetEditTarget = lambda: self.assembly
        self.assembly.GetEditTargetComponent = lambda: None
        self.assembly.Extension = SimpleNamespace(GetPersistReference3=lambda obj: obj.reference)
        self.app = SimpleNamespace(ActiveDoc=self.assembly, RevisionNumber=lambda: "33.5.0",
                                   GetDocuments=lambda: (self.source, self.assembly),
                                   IsSame=lambda left, right: int(left is right), ActivateDoc3=mock.Mock())
        self.registry = DocumentRegistry(self.app)
        self.entry = self.registry.register(self.assembly)
        self.patch("_component_inputs", side_effect=self.component_inputs)
        interfaces = SimpleNamespace(bind=lambda obj, interface: obj, check_resolver=mock.Mock())
        self.patch("OfficialInterfaces", return_value=interfaces)
        self.resolve = self.patch("_resolve", side_effect=lambda extension, reference, **_: self.objects[reference])

    def patch(self, attribute, **options):
        patch = mock.patch("swcli.hosts.windows_assembly_references." + attribute, **options)
        observer = patch.start()
        self.addCleanup(patch.stop)
        return observer

    @staticmethod
    def document(path, doc_type):
        config = SimpleNamespace(Name="Default")
        return SimpleNamespace(GetTitle=lambda: path.rsplit(chr(92), 1)[-1], GetPathName=lambda: path,
                               GetType=lambda: doc_type, GetSaveFlag=lambda: False, GetUpdateStamp=lambda: 12,
                               IsOpenedReadOnly=lambda: True, IsOpenedViewOnly=lambda: False,
                               GetConfigurationCount=lambda: 1, GetConfigurationNames=lambda: (config.Name,),
                               ConfigurationManager=SimpleNamespace(ActiveConfiguration=config),
                               SketchManager=SimpleNamespace(ActiveSketch=None))

    def native(self, key, **fields):
        value = SimpleNamespace(reference=key.encode("ascii"), **fields)
        self.objects[value.reference] = value
        return value

    def body(self, label, owner):
        body = SimpleNamespace()
        for kind in ("Face", "Edge"):
            objects = [self.native(f"{label}-{kind}-{i}", GetBody=lambda: body, GetComponent=lambda: owner)
                       for i in (0, 1)]
            setattr(body, kind.lower() + "s", objects)
            setattr(body, "Get" + kind + "s", lambda values=objects: values)
            setattr(body, "Get" + kind + "Count", lambda values=objects: len(values))
        return body

    def component(self, position):
        transform = [1, 0, 0, 0, 1, 0, 0, 0, 1, position * 0.04, 0, 0, 1, 0, 0, 0]
        obj = self.native(f"component-{position}", Name2=f"source-{position + 1}", IsVirtual=lambda: False, IsSpeedPak=lambda: False,
                          GetSuppression2=lambda: 2, GetModelDoc2=lambda: self.source,
                          GetPathName=self.source.GetPathName, ReferencedConfiguration="Default",
                          Transform2=SimpleNamespace(ArrayData=transform))
        obj.body = self.body(f"instance-{position}", obj)
        obj.get_corresponding = {id(source): member for kind in ("faces", "edges")
                                 for source, member in zip(getattr(self.source_body, kind), getattr(obj.body, kind))}
        obj.GetCorresponding = lambda source: obj.get_corresponding[id(source)]
        return obj

    def component_inputs(self, app, component, name, max_faces):
        self.assertIs(app, self.app)
        self.assertEqual(component.Name2, name)
        return {"native": component, "source": component.GetModelDoc2(), "state": self.source_state,
                "name": name, "suppression": 2, "source_body": self.source_body, "body": component.body,
                "transform": component.Transform2.ArrayData}

    def call(self, operation, values=None, **kwargs):
        result = execute_operation(self.app, operation, values or {}, documents=self.registry,
                                   session_id="reader", document_id=self.entry.document_id, **kwargs)
        validate_operation_result(operation, result)
        return result

    def snapshot(self):
        result = self.call(SNAPSHOT)
        self.assertTrue(result["ok"], result)
        return result

    def compare(self, payload, **kwargs):
        return self.call(COMPARE, {"reference": encode_snapshot(payload)}, **kwargs)

    def assert_rejected(self, result, error):
        self.assertFalse(result["ok"], result)
        self.assertEqual(result["error"]["type"], error)
        self.assertTrue({"reference", "instances", "correspondence", "observation"}.isdisjoint(result))
        self.app.ActivateDoc3.assert_not_called()

    def test_native_instance_and_source_member_mapping_survives_reordered_enumeration(self):
        captured = self.snapshot()
        self.components.reverse()
        self.source_body.faces.reverse()
        self.components[0].body.edges.reverse()
        self.assembly.GetUpdateStamp = lambda: 13
        result = self.compare(decode_snapshot(captured["reference"]), expected_update_stamp=13)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["correspondence"], [
            {"instance": 1, "faces": [1, 0], "edges": [0, 1]},
            {"instance": 0, "faces": [1, 0], "edges": [0, 1]},
        ])
        self.assertEqual(result["observation"]["source_update_stamp"], 12)
        self.assertEqual(result["captured_update_stamp"], 12)
        self.assertTrue(result["observation"]["actual_read_only"])
        self.assertEqual(self.registry._issued_entity_ids, set())

    def test_same_path_configuration_does_not_authorize_swapped_instances_faces_or_edges(self):
        captured = self.snapshot()
        for key in ("component", "faces", "edges"):
            with self.subTest(key=key):
                payload = decode_snapshot(captured["reference"])
                first, second = payload["instances"]
                if key == "component":
                    first[key], second[key] = second[key], first[key]
                else:
                    first[key][0], second[key][0] = second[key][0], first[key][0]
                self.assert_rejected(self.compare(payload), "AssemblyReferenceOwnerMismatch")

    def test_null_owner_and_aliased_component_resolution_fail_closed(self):
        captured = self.snapshot()
        payload = decode_snapshot(captured["reference"])
        self.components[0].body.faces[0].GetComponent = lambda: None
        self.assert_rejected(self.compare(payload), "AssemblyReferenceOwnerMismatch")
        self.components[0].body.faces[0].GetComponent = lambda: self.components[0]
        self.objects[b"component-1"] = self.components[0]
        self.assert_rejected(self.compare(payload), "AssemblyReferenceOwnerMismatch")

    def test_scope_and_foreground_refuse_before_native_persistent_resolution(self):
        captured = self.snapshot()
        self.resolve.reset_mock()
        self.assembly.GetComponents.reset_mock()
        wrong = decode_snapshot(captured["reference"])
        wrong["scope"]["assembly_path"] = r"c:\models\copy.sldasm"
        self.assert_rejected(self.compare(wrong), "AssemblyReferenceScopeMismatch")
        self.assembly.GetComponents.assert_not_called()
        wrong = decode_snapshot(captured["reference"])
        wrong["scope"]["source_configuration"] = "Other"
        self.assert_rejected(self.compare(wrong), "AssemblyReferenceScopeMismatch")
        self.app.ActiveDoc = self.source
        self.assert_rejected(self.call(SNAPSHOT), "AssemblyTargetObservationError")
        self.resolve.assert_not_called()

    def test_duplicate_instances_speedpak_and_distinct_same_path_sources_refuse(self):
        original = self.components.copy()
        self.components[1] = self.components[0]
        self.assert_rejected(self.call(SNAPSHOT), "AssemblyTargetObservationError")
        self.components[:] = original
        self.components[1].IsSpeedPak = lambda: True
        self.assert_rejected(self.call(SNAPSHOT), "AssemblyTargetObservationError")
        self.components[1].IsSpeedPak = lambda: False
        foreign = self.document(self.source.GetPathName(), 1)
        self.components[1].GetModelDoc2 = lambda: foreign
        self.assert_rejected(self.call(SNAPSHOT), "AssemblyTargetObservationError")
        self.resolve.assert_not_called()

    def test_stale_cas_and_final_scope_change_publish_no_partial_evidence(self):
        captured = self.snapshot()
        payload = decode_snapshot(captured["reference"])
        self.resolve.reset_mock()
        with self.assertRaises(DocumentUpdateConflict):
            self.compare(payload, expected_update_stamp=10)
        self.resolve.assert_not_called()
        self.components[1].ReferencedConfiguration = "Other"
        self.assert_rejected(self.compare(payload), "AssemblyTargetObservationError")

    def test_wire_guards_same_source_index_correlation_and_cli_sdk_route(self):
        captured = self.snapshot()
        payload = decode_snapshot(captured["reference"])
        payload["instances"][1]["faces"].reverse()
        result = self.compare(payload)
        self.assert_rejected(result, "AssemblyTargetObservationError")
        result = self.compare(decode_snapshot(captured["reference"]))
        self.assertTrue(result["ok"], result)
        result["correspondence"][1]["edges"].reverse()
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(COMPARE, result)
        payload["instances"][1]["edges"][0] = payload["instances"][0]["edges"][0]
        with self.assertRaises(ValueError):
            encode_snapshot(payload)
        parser = build_parser()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "reference.json"
            path.write_text(json.dumps(captured), encoding="utf-8")
            arguments = parser.parse_args(["assembly", "reference-compare", "--reference-file", str(path)])
            self.assertEqual(_typed_operation(arguments)[:2], (COMPARE, {"reference": captured["reference"]}))
        self.assertTrue(callable(Client(session_id="reader").assembly.reference_snapshot))
        self.assertFalse(OPERATION_CATALOG[COMPARE].temporary_activation)
        with self.assertRaises(ValueError):
            validate_operation_request(COMPARE, {"reference": captured["reference"]}, lease_id="l-123456789abc")


if __name__ == "__main__":
    unittest.main()
