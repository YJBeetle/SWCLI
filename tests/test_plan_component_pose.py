"""Offline root-frame predictions and the archived generated assembly."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch

from swcli import assembly_pose

SCRIPT = runpy.run_path(str(Path(__file__).resolve().parents[1]/"scripts/dev/plan-component-pose.py"))
IDENTITY = [1,0,0, 0,1,0, 0,0,1, 0,0,0, 1,0,0,0]


def rotation(axis, angle, pivot=(0, 0, 0)):
    return dict(axis_root=axis, angle_deg=angle, pivot_root_mm=pivot)


def predict(current=IDENTITY, **kwargs):
    return SCRIPT["plan_pose"](json.dumps(dict(current_transform=current, **kwargs)).encode())


class ComponentPoseTests(unittest.TestCase):
    def command(self, data):
        with patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(data))), \
                patch("socket.socket", side_effect=AssertionError), \
                patch("swcli.cli.call_daemon", side_effect=AssertionError), \
                redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            code = SCRIPT["main"](["-"])
        return code, out.getvalue(), err.getvalue()

    def test_reopened_native_pair(self):
        # Run 49016811463, move.json, commit and reopen for cylinder-2.
        start = [1,0,0, 0,1,0, 0,0,1, 0,0,0.024999999999999998, 1,0,0,0]
        readback = [6.123233995736766e-17,1,0, -1,6.123233995736766e-17,0, 0,0,1,
                    .005,-.002,.026, 1,0,0,0]
        points = [[.005,-.002,.026], [.005000000000000001,.008,.026],
                  [-.005,-.0019999999999999996,.026], [.005,-.002,.036]]
        params = dict(current_transform=start, root_translation_mm=[5,-2,1], rotation=rotation([0,0,1],90,[0,0,25]))
        code, output, err = self.command(json.dumps(params).encode())
        self.assertEqual((code, err), (0, ""))
        result = json.loads(output)
        self.assertTrue(result["offline"])
        for key in ("executed", "measured", "write_authorized"):
            self.assertIs(result[key], False)
        self.assertNotIn("snapshot_id", result)
        self.assertFalse(result["public_boundary"]["accepts_custom_transform"])
        self.assertEqual(result["public_boundary"]["scope"], assembly_pose.SCOPE)
        self.assertEqual(len(result["expected_transform"]), 16)
        for x, y, z in zip(result["expected_transform"], readback, assembly_pose.FINAL):
            self.assertAlmostEqual(x, y, delta=1e-10)
            self.assertAlmostEqual(x, z, delta=1e-10)
        self.assertEqual(len(result["expected_root_points_mm"]), 4)
        for actual, observed in zip(result["expected_root_points_mm"], points):
            for mm, m in zip(actual, observed):
                self.assertAlmostEqual(mm/1000, m, delta=1e-10)

    def test_root_rotation_with_pre_rotated_component_and_offset_pivot(self):
        # Local X already points along root Y. A root X turn maps it to Z.
        start = [0,1,0, -1,0,0, 0,0,1, .01,.02,.03, 1,0,0,0]
        result = predict(start, root_translation_mm=[1,2,3], rotation=rotation([3,0,0],90,[0,10,30]),
                         local_points_mm=[[0,0,0],[7,0,0],[0,3,0]])
        self.assertEqual(result["current_root_points_mm"], [[10,20,30],[10,27,30],[7,20,30]])
        self.assertEqual(result["expected_root_points_mm"], [[11,12,43],[11,12,50],[8,12,43]])

    def test_oblique_axis_and_inverse(self):
        result = predict(rotation=rotation([1,1,1],120,[1,2,3]),local_points_mm=[[2,2,3]])
        for x, y in zip(result["expected_root_points_mm"][0], [1,3,3]):
            self.assertAlmostEqual(x,y)
        back = predict(result["expected_transform"],rotation=rotation([5,5,5],-120,[1,2,3]))
        for x, y in zip(back["expected_transform"], IDENTITY):
            self.assertAlmostEqual(x, y)

    def test_translation_only_and_full_turn(self):
        result = predict(root_translation_mm=[1000,0,-1])
        self.assertEqual(result["expected_transform"][9:12], [1,0,-.001])
        again = predict(result["expected_transform"], rotation=rotation([0,1,0],360,[1e22,0,0]))
        self.assertEqual(again["expected_transform"], result["expected_transform"])

    def test_non_rigid_and_non_numeric(self):
        for index, value in [(0,-1),(1,.001),(4,0),(8,2),(12,.999),(15,1),(13,False),
                             (9,"1"),(9,1e308),(9,float("nan")),(9,float("inf"))]:
            transform = IDENTITY.copy()
            transform[index] = value
            with self.subTest(index=index, value=value), self.assertRaises((ValueError,OverflowError)):
                predict(transform,root_translation_mm=[0,0,1])

    def test_bad_inputs(self):
        for changes in [{},dict(rotation=rotation([0,0,0],5)),dict(rotation=rotation([1,0],1)),
                        dict(rotation=rotation([1,0,0],True)),dict(rotation={"angle_deg":0}),
                        dict(root_translation_mm=[1,2]),dict(root_translation_mm=[1,2,3],local_points_mm=[]),
                        dict(root_translation_mm=[1,2,3],local_points_mm=[[1,2,"3"]]),
                        dict(root_translation_mm=[1,2,3],snapshot_id="ticket"),
                        dict(root_translation_mm=[1,2,3],document="user.SLDASM")]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                predict(**changes)
        with self.assertRaises(ValueError):
            predict(IDENTITY[:-1],root_translation_mm=[1,2,3])

    def test_command_rejects_no_output(self):
        prefix = b'{"current_transform":' + json.dumps(IDENTITY).encode() + b','
        for raw in (prefix+b'"root_translation_mm":[0,0,1e-900]}',
                    prefix+b'"root_translation_mm":[0,0,1e900]}',
                    prefix+b'"root_translation_mm":[1,2,3],"root_translation_mm":[4,5,6]}',
                    b'[]', b'\xff', b' '*(SCRIPT["MAX_BYTES"]+1)):
            code, output, error = self.command(raw)
            self.assertEqual((code,output), (2,""))
            self.assertIn("Cannot plan component pose", error)
