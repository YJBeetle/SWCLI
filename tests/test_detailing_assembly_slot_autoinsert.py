"""Portable rejection checks for the private assembly-slot native profile."""

from copy import deepcopy
import unittest

from tests.test_detailing_slot_runner import load

worker = load("verify-detailing-assembly-slot-autoinsert.py")


class AssemblySlotGateTests(unittest.TestCase):
    def test_only_assembly_slot_can_differ(self):
        probe = worker.part_probe
        off, on = (probe.desired_options(value, switch=worker.SWITCH) for value in (False, True))
        self.assertEqual({key for key in off if off[key] is not on[key]}, {worker.SWITCH})
        self.assertFalse(on[probe.SWITCH])
        self.assertEqual(worker.REFERENCES[probe.PREFERENCES[worker.SWITCH]], 449)
        probe.check_snapshot(on, True, switch=worker.SWITCH)
        with self.assertRaises(RuntimeError):
            probe.check_snapshot({**on, probe.SWITCH: True}, True, switch=worker.SWITCH)

    def test_pose_requires_front_alignment_and_bounded_translation(self):
        worker.check_transform(worker.IDENTITY)
        translated = list(worker.IDENTITY)
        translated[11] = 0.005
        worker.check_transform(translated)
        for index, value in ((0, -1), (9, 0.11), (12, 0.5), (1, False), (4, float("nan"))):
            pose = list(worker.IDENTITY)
            pose[index] = value
            with self.subTest(index=index), self.assertRaises(RuntimeError):
                worker.check_transform(pose)

    def test_validated_component_points_use_native_context_not_part_match(self):
        fixture = {"component": dict(name="straight-slot-1", configuration="Default", mapped_rims=["left-top"])}
        attachment = dict(method="view-correspondence", component_instance="straight-slot-1",
                          component_configuration="Default", slot_rim_ids=["left-top"])
        self.assertTrue(worker.attachment_matches(attachment, fixture))
        for change in ({"method": "reverse-correspondence"}, {"component_instance": "straight-slot-2"},
                       {"component_configuration": "Another"}, {"slot_rim_ids": ["phantom"]}):
            with self.subTest(change=change):
                self.assertFalse(worker.attachment_matches({**attachment, **change}, fixture))

    def test_matched_source_requires_native_readonly_and_resolved_component(self):
        opened = dict(ok=True, api_errors=0, api_warnings=0, open_mode=dict(actual_read_only=True, view_only=False,
            actual="resolved", large_design_review_state=0, resolved_count=1, suppressed_count=0, lightweight_count=0))
        worker.actual_readonly(opened, component_count=1)
        for change in ({"actual_read_only": False}, {"actual": "lightweight"},
                       {"resolved_count": 2}, {"large_design_review_state": 1}, {"view_only": True}):
            altered = deepcopy(opened)
            altered["open_mode"].update(change)
            with self.subTest(change=change), self.assertRaises(RuntimeError):
                worker.actual_readonly(altered, component_count=1)


if __name__ == "__main__":
    unittest.main()
