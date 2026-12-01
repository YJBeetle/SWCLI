"""Portable controls for the private nested occurrence diagnostic."""

from copy import deepcopy
from dataclasses import replace
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

from swcli.hosts.windows_assembly_references import AssemblyReferenceOwnerMismatch, AssemblyReferenceScopeMismatch
from swcli.hosts.windows_assembly_target_observation import AssemblyTargetObservationError

import test_assembly_references as top_level

GATES = Path(__file__).resolve().parents[1] / "scripts" / "ci"
sys.path.insert(0, str(GATES))
from gate_support import nested_assembly_references as nested

spec = importlib.util.spec_from_file_location("nested_context_gate_test", GATES / "verify-topology-nested-context.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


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
        self.paths = dict(root_path=r"c:\models\assembly.sldasm", subassembly_path=r"c:\models\subassembly.sldasm",
                          source_path=r"c:\models\source.sldprt")

    def patch(self, name, **options):
        handle = mock.patch.object(nested, name, **options)
        self.addCleanup(handle.stop)
        return handle.start()

    def capture(self):
        return nested.capture_nested(self.app, self.root, self.paths)

    def compare(self, snapshot):
        return nested.compare_nested(self.app, self.root, snapshot)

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

    def test_native_ancestor_and_shared_leaf_mapping_survive_reordered_enumeration(self):
        snapshot = self.capture()
        self.assertEqual(snapshot.parent_reference, b"root-parent")
        self.assertEqual(snapshot.scope["subassembly_configuration"], "Default")
        self.fixture.components.reverse()
        self.fixture.source_body.faces.reverse()
        self.assertEqual(self.compare(snapshot), [
            {"instance": 1, "faces": [1, 0], "edges": [0, 1]},
            {"instance": 0, "faces": [1, 0], "edges": [0, 1]},
        ])
        self.app.ActivateDoc3.assert_not_called()

    def test_same_source_does_not_allow_swapped_component_face_or_edge(self):
        snapshot = self.capture()
        for kind in ("component", "faces", "edges"):
            with self.subTest(kind=kind):
                first, second = deepcopy(snapshot.instances)
                if kind == "component":
                    first[kind], second[kind] = second[kind], first[kind]
                else:
                    first[kind][0], second[kind][0] = second[kind][0], first[kind][0]
                with self.assertRaises(AssemblyReferenceOwnerMismatch):
                    self.compare(replace(snapshot, instances=(first, second)))

    def test_parent_identity_and_leaf_ancestry_have_independent_guards(self):
        snapshot = self.capture()
        self.reset_reads()
        with self.assertRaisesRegex(AssemblyReferenceOwnerMismatch, "different subassembly occurrence"):
            self.compare(replace(snapshot, parent_reference=b"component-0"))
        self.fixture.resolve.assert_not_called()
        self.reset_reads()
        self.fixture.components[0].GetParent.return_value = self.fixture.components[1]
        with self.assertRaisesRegex(AssemblyReferenceOwnerMismatch, "different native subassembly parent"):
            self.compare(snapshot)
        self.assert_no_resolution()

    def test_each_path_or_config_mismatch_refuses_before_persistent_access(self):
        snapshot = self.capture()
        self.reset_reads()
        for field, value in (("root_path", r"c:\models\other.sldasm"),
                             ("root_configuration", "Other")):
            with self.assertRaises(AssemblyReferenceScopeMismatch):
                self.compare(replace(snapshot, scope={**snapshot.scope, field: value}))
        self.root.GetComponents.assert_not_called()
        for field, value in (("subassembly_path", r"c:\models\other.sldasm"),
                             ("subassembly_configuration", "Other")):
            with self.assertRaises(AssemblyReferenceScopeMismatch):
                self.compare(replace(snapshot, scope={**snapshot.scope, field: value}))
        self.parent.GetChildren.assert_not_called()
        self.parent.GetModelDoc2.assert_not_called()
        for field, value in (("source_path", r"c:\models\other.sldprt"), ("source_configuration", "Other")):
            with self.assertRaises(AssemblyReferenceScopeMismatch):
                self.compare(replace(snapshot, scope={**snapshot.scope, field: value}))
        self.fixture.components[0].GetModelDoc2.assert_not_called()
        self.assert_no_resolution()

    def test_actual_nonresolved_state_refuses_before_children_or_document_reads(self):
        snapshot = self.capture()
        self.reset_reads()
        for status in (0, 1, 4):
            self.parent.GetSuppression2 = lambda: status
            with self.assertRaises(nested.NonResolvedOccurrence) as failure:
                self.compare(snapshot)
            self.assertEqual((failure.exception.role, failure.exception.status), ("subassembly", status))
        self.parent.GetChildren.assert_not_called()
        self.parent.GetModelDoc2.assert_not_called()
        self.parent.GetSuppression2 = lambda: 2
        self.fixture.components[0].GetSuppression2 = lambda: 1
        with self.assertRaises(nested.NonResolvedOccurrence) as failure:
            self.compare(snapshot)
        self.assertEqual((failure.exception.role, failure.exception.status), ("leaf", 1))
        self.fixture.components[0].GetModelDoc2.assert_not_called()
        self.fixture.components[0].GetSuppression2 = lambda: 5
        with self.assertRaises(AssemblyTargetObservationError):
            self.compare(snapshot)
        self.assert_no_resolution()

    def test_first_native_error_is_propagated_and_final_stamp_changes_are_refused(self):
        snapshot = self.capture()
        original = RuntimeError("original COM hierarchy failure")
        self.parent.GetChildren.side_effect = original
        with self.assertRaises(RuntimeError) as failure:
            self.compare(snapshot)
        self.assertIs(failure.exception, original)
        self.parent.GetChildren.side_effect = lambda: self.fixture.components
        self.root.GetUpdateStamp = mock.Mock(spec=lambda: None, side_effect=[12, 13])
        with self.assertRaisesRegex(AssemblyTargetObservationError, "context changed during"):
            self.compare(snapshot)

    def test_gate_keeps_open_receipt_when_actual_read_only_is_unconfirmed(self):
        live = {"document": None}
        opens = []
        raw = {"ok": True, "api_errors": 0, "open_mode": {"actual": "resolved", "view_only": False}}
        with mock.patch.object(gate, "open_windows_document_with_handle", return_value=(raw, self.root)) as opened:
            with self.assertRaisesRegex(RuntimeError, "prove actual native read-only"):
                gate.open_document(self.app, self.root.GetPathName(), 2, live, opens)
        self.assertEqual(opens, [raw])
        self.assertIs(live["document"], self.root)
        opened.assert_called_once_with(self.root.GetPathName(), app=self.app, read_only=True, mode="resolved")


    def test_suppressed_root_receipt_must_observe_native_suppression_and_read_only(self):
        live = {"document": None}
        opens = []
        mode = {"actual": "unknown", "view_only": False, "actual_read_only": True, "suppressed_count": 1}
        raw = {"ok": True, "api_errors": 0, "open_mode": mode}
        with mock.patch.object(gate, "open_windows_document_with_handle", return_value=(raw, self.root)):
            self.assertIs(gate.open_document(self.app, self.root.GetPathName(), 2, live, opens, suppressed=True),
                          self.root)
            with self.assertRaisesRegex(RuntimeError, "planned resolved or suppressed"):
                gate.open_document(self.app, self.root.GetPathName(), 2, live, opens)
            mode["suppressed_count"] = 0
            with self.assertRaisesRegex(RuntimeError, "planned resolved or suppressed"):
                gate.open_document(self.app, self.root.GetPathName(), 2, live, opens, suppressed=True)
        self.assertEqual(len(opens), 3)


if __name__ == "__main__":
    unittest.main()
