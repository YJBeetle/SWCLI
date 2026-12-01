"""Selected-document routing and rejection controls for a one-level nested assembly."""

from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest import mock

from swcli.assembly_reference_contracts import COMPARE, NESTED_PREFIX, PREFIX, SNAPSHOT, decode_snapshot, encode_snapshot
from swcli.cli import _typed_operation, build_parser
from swcli.hosts import windows_nested_assembly_references as nested
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client
from swcli.topology_references import _b64

import test_assembly_references as top_level


class NestedAssemblyReferenceTests(unittest.TestCase):
    def setUp(self):
        fixture = self.fixture = top_level.AssemblyReferenceTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.app, self.root = fixture.app, fixture.assembly
        self.subassembly = fixture.document(r"C:\models\subassembly.sldasm", 2)
        pose = [1, 0, 0, 0, 1, 0, 0, 0, 1, 0.02, 0, 0, 1, 0, 0, 0]
        self.parent = fixture.native("root-parent", GetSuppression2=lambda: 2,
                                     GetModelDoc2=mock.Mock(spec=lambda: None, return_value=self.subassembly),
                                     IsVirtual=lambda: False, IsSpeedPak=lambda: False,
                                     GetPathName=self.subassembly.GetPathName,
                                     ReferencedConfiguration="Default",
                                     Transform2=SimpleNamespace(ArrayData=pose),
                                     GetChildren=mock.Mock(spec=lambda: None, side_effect=lambda: fixture.components))
        self.root.GetComponents = mock.Mock(return_value=[self.parent])
        self.root.GetComponentCount = lambda top_only: 1
        for leaf in fixture.components:
            leaf.GetParent = mock.Mock(spec=lambda: None, return_value=self.parent)
            leaf.GetModelDoc2 = mock.Mock(spec=lambda: None, return_value=fixture.source)
        self.patch("_component_inputs", side_effect=fixture.component_inputs)
        self.patch("OfficialInterfaces", return_value=SimpleNamespace(
            bind=lambda obj, interface: obj, check_resolver=lambda: None))
        self.resolve = self.patch("_resolve", side_effect=fixture.resolve.side_effect)
    def patch(self, name, **options):
        handle = mock.patch.object(nested, name, **options)
        self.addCleanup(handle.stop)
        return handle.start()

    def capture(self):
        result = self.fixture.call(SNAPSHOT, {"nested": True})
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["reference"].startswith(NESTED_PREFIX))
        self.assertEqual(result["observation"]["subassembly_update_stamp"], 12)
        return decode_snapshot(result["reference"])

    def compare(self, snapshot):
        return self.fixture.call(COMPARE, {"reference": encode_snapshot(snapshot)})

    def reset_reads(self):
        self.resolve.reset_mock()
        self.fixture.resolve.reset_mock()
        self.parent.GetChildren.reset_mock()
        self.parent.GetModelDoc2.reset_mock()
        self.root.GetComponents.reset_mock()
        for leaf in self.fixture.components:
            leaf.GetModelDoc2.reset_mock()

    def assert_no_resolution(self):
        self.resolve.assert_not_called()
        self.fixture.resolve.assert_not_called()
        self.app.ActivateDoc3.assert_not_called()

    def test_ancestor_and_same_source_mapping_survive_reordered_enumeration(self):
        snapshot = self.capture()
        self.assertEqual(snapshot["parent_reference"], _b64(b"root-parent"))
        self.assertEqual(snapshot["scope"]["subassembly_configuration"], "Default")
        self.fixture.components.reverse()
        self.fixture.source_body.faces.reverse()
        result = self.compare(snapshot)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["correspondence"], [
            {"instance": 1, "faces": [1, 0], "edges": [0, 1]},
            {"instance": 0, "faces": [1, 0], "edges": [0, 1]},
        ])
        self.assertTrue(result["observation"]["actual_read_only"])
        self.app.ActivateDoc3.assert_not_called()
        self.assertEqual(self.fixture.registry._issued_entity_ids, set())

    def test_same_source_does_not_allow_swapped_component_face_or_edge(self):
        snapshot = self.capture()
        for kind in ("component", "faces", "edges"):
            with self.subTest(kind=kind):
                first, second = deepcopy(snapshot["instances"])
                if kind == "component":
                    first[kind], second[kind] = second[kind], first[kind]
                else:
                    first[kind][0], second[kind][0] = second[kind][0], first[kind][0]
                changed = {**snapshot, "instances": [first, second]}
                self.fixture.assert_rejected(self.compare(changed), "AssemblyReferenceOwnerMismatch")

    def test_ancestor_reference_and_leaf_parent_have_independent_guards(self):
        snapshot = self.capture()
        self.reset_reads()
        foreign = self.fixture.native("foreign-parent")
        forged = {**snapshot, "parent_reference": _b64(foreign.reference)}
        result = self.compare(forged)
        self.fixture.assert_rejected(result, "AssemblyReferenceOwnerMismatch")
        self.assertIn("different subassembly occurrence", result["error"]["message"])
        self.fixture.resolve.assert_not_called()
        self.reset_reads()
        self.fixture.components[0].GetParent.return_value = self.fixture.components[1]
        result = self.compare(snapshot)
        self.fixture.assert_rejected(result, "AssemblyReferenceOwnerMismatch")
        self.assertIn("different native subassembly parent", result["error"]["message"])
        self.assert_no_resolution()

    def test_each_path_and_configuration_refuses_before_persistent_access(self):
        snapshot = self.capture()
        self.reset_reads()
        for role in ("assembly", "subassembly", "source"):
            extension = "sldprt" if role == "source" else "sldasm"
            for field, value in ((role + "_path", rf"c:\models\other.{extension}"),
                                 (role + "_configuration", "Other")):
                with self.subTest(field=field):
                    changed = {**snapshot, "scope": {**snapshot["scope"], field: value}}
                    self.fixture.assert_rejected(self.compare(changed), "AssemblyReferenceScopeMismatch")
            if role == "assembly":
                self.root.GetComponents.assert_not_called()
            if role == "subassembly":
                self.parent.GetChildren.assert_not_called()
                self.parent.GetModelDoc2.assert_not_called()
        self.fixture.components[0].GetModelDoc2.assert_not_called()
        self.assert_no_resolution()

    def test_nonresolved_occurrences_refuse_before_dereferencing(self):
        snapshot = self.capture()
        self.reset_reads()
        for status in (0, 1, 4):
            self.parent.GetSuppression2 = lambda: status
            result = self.compare(snapshot)
            self.fixture.assert_rejected(result, "NonResolvedOccurrence")
            self.assertIn(f"subassembly occurrence has native non-resolved state {status}", result["error"]["message"])
        self.parent.GetChildren.assert_not_called()
        self.parent.GetModelDoc2.assert_not_called()
        self.parent.GetSuppression2 = lambda: 2
        self.fixture.components[0].GetSuppression2 = lambda: 1
        result = self.compare(snapshot)
        self.fixture.assert_rejected(result, "NonResolvedOccurrence")
        self.assertIn("leaf occurrence has native non-resolved state 1", result["error"]["message"])
        self.fixture.components[0].GetModelDoc2.assert_not_called()
        self.fixture.components[0].GetSuppression2 = lambda: 5
        self.fixture.assert_rejected(self.compare(snapshot), "AssemblyTargetObservationError")
        self.assert_no_resolution()

    def test_first_native_error_and_subassembly_state_change_publish_no_evidence(self):
        snapshot = self.capture()
        self.parent.GetChildren.side_effect = RuntimeError("original COM hierarchy failure")
        result = self.compare(snapshot)
        self.fixture.assert_rejected(result, "RuntimeError")
        self.assertEqual(result["error"]["message"], "original COM hierarchy failure")
        self.parent.GetChildren.side_effect = lambda: self.fixture.components
        self.subassembly.GetUpdateStamp = mock.Mock(spec=lambda: None, side_effect=[12, 13])
        result = self.compare(snapshot)
        self.fixture.assert_rejected(result, "AssemblyTargetObservationError")
        self.assertIn("context changed during", result["error"]["message"])

    def test_rejects_deeper_writable_or_multiconfiguration_dependencies(self):
        snapshot = self.capture()
        leaf = self.fixture.components[0]
        leaf.GetModelDoc2.return_value = self.subassembly
        self.fixture.assert_rejected(self.compare(snapshot), "AssemblyTargetObservationError")
        leaf.GetModelDoc2.return_value = self.fixture.source
        self.subassembly.IsOpenedReadOnly = lambda: False
        self.fixture.assert_rejected(self.compare(snapshot), "AssemblyTargetObservationError")
        self.subassembly.IsOpenedReadOnly = lambda: True
        self.subassembly.GetConfigurationCount = lambda: 2
        self.subassembly.GetConfigurationNames = lambda: ("Default", "Other")
        self.fixture.assert_rejected(self.compare(snapshot), "AssemblyTargetObservationError")

    def test_new_snapshot_is_explicit_and_tokens_cannot_be_reinterpreted(self):
        self.fixture.assert_rejected(self.fixture.call(SNAPSHOT), "AssemblyTargetObservationError")
        snapshot = self.capture()
        token = encode_snapshot(snapshot)
        with self.assertRaises(ValueError):
            decode_snapshot(PREFIX + token[len(NESTED_PREFIX):])
        with self.assertRaises(ValueError):
            encode_snapshot({**snapshot, "parent_reference": snapshot["instances"][0]["component"]})
        with self.assertRaises(ValueError):
            encode_snapshot({**snapshot, "scope": {**snapshot["scope"],
                                                   "subassembly_path": snapshot["scope"]["assembly_path"]}})
        result = self.compare(snapshot)
        del result["observation"]["subassembly_update_stamp"]
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(COMPARE, result)
        parser = build_parser()
        args = parser.parse_args(["assembly", "reference-snapshot", "--nested"])
        self.assertEqual(_typed_operation(args)[:2], (SNAPSHOT, {"nested": True}))
        args = parser.parse_args(["assembly", "reference-snapshot"])
        self.assertEqual(_typed_operation(args)[:2], (SNAPSHOT, {}))

    def test_sdk_routes_nested_option_and_preserves_default_parameters(self):
        client = Client(session_id="reader")
        with mock.patch.object(client, "_execute") as execute:
            client.assembly.reference_snapshot(nested=True, document_id="d-aaaaaa")
            self.assertEqual(execute.call_args.args, (SNAPSHOT, {"nested": True}))
            self.assertEqual(execute.call_args.kwargs["document_id"], "d-aaaaaa")
            client.assembly.reference_snapshot()
            self.assertEqual(execute.call_args.args, (SNAPSHOT, {}))


if __name__ == "__main__":
    unittest.main()
