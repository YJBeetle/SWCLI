import hashlib
import unittest
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

spec = spec_from_file_location("d9_follow", Path(__file__).resolve().parents[1] /
                               "scripts/ci/gate_support/drawing_dimension_follow.py")
follow = module_from_spec(spec)
spec.loader.exec_module(follow)


def receipts():
    rows = {
        "fixture-report": dict(success=True, diagnostic_complete=True, native_acceptance=False,
                               original_identity_gate_rejected=True, cleanup_errors=[]),
        "drawing-selection": dict(count=1, kind=1, view=[1, 1], edge=[1, 1], reverse=[1, 1]),
        "edge-reference": dict(pre_same=[1, 1], base64="YQ==", sha256=hashlib.sha256(b"a").hexdigest()),
        "resolved-edge": dict(same=[0, 0], geometry=dict(
            kind="edge", curve_kind="line", parameter_data=dict(
                coordinate_system="part-model", start_point_mm=[-5, -3, 3], end_point_mm=[7, -3, 3]))),
        "view-after-reverse": dict(same=[1, 1]),
        "drawing-before-attachment-0": dict(view=[1, 1], model=[1, 1]),
        "drawing-before-value": dict(type="float", value_m=.01),
        "drawing-after-value": dict(ok=True, type="float", value=.012),
        "drawing-before-override": dict(ok=True, type="bool", value=False),
        "drawing-after-override": dict(ok=True, type="bool", value=False),
        "width-change-return": dict(status=0),
        "part-rebuild": dict(value=True),
        "drawing-rebuild": dict(value=True),
        "width-after-add": dict(bounds_mm=[-5, 5, -3, 3]),
        "width-after-change": dict(bounds_mm=[-5, 7, -3, 3], value_m=.012),
        "current-edge-identities": [],
    }
    for target in ("model", "view"):
        for direction in ("forward", "reverse"):
            rows[f"drawing-after-attachment-0-{target}-{direction}"] = dict(ok=True, type="int", value=1)
    for i in range(12):
        row = dict(index=i, same=[1, 1] if i == 8 else [0, 0])
        rows["current-edge-identities"].append(row)
        rows[f"current-edge-{i:03d}"] = row.copy()
    return rows


class Follow(unittest.TestCase):
    def test_rebound_index_is_observed(self):
        result = follow.replay_follow(receipts())
        self.assertEqual(result["current_edge_index"], 8)
        self.assertFalse(result["native_acceptance"])

    def test_value_alone_is_insufficient(self):
        for key, field, bad in [
            ("edge-reference", "sha256", ""),
            ("drawing-after-override", "value", True),
            ("drawing-after-value", "value", .010),
            ("drawing-after-attachment-0-model-forward", "value", True),
            ("drawing-after-attachment-0-view-reverse", "value", 0),
            ("drawing-before-attachment-0", "model", [1, 0]),
            ("current-edge-008", "same", [0, 0]),
            ("width-change-return", "status", False),
            ("drawing-rebuild", "value", False),
            ("width-after-change", "bounds_mm", [-5, 5, -3, 3]),
        ]:
            rows = receipts()
            rows[key][field] = bad
            with self.subTest(key=key), self.assertRaises(ValueError):
                follow.replay_follow(rows)

    def test_ambiguous_or_unsupported(self):
        for pair in ([1, 1], [2, 2], [False, False], [0, 1]):
            rows = receipts()
            rows["current-edge-identities"][2]["same"] = rows["current-edge-002"]["same"] = pair
            with self.assertRaises(ValueError):
                follow.replay_follow(rows)

    def test_prompt_restoration_requires_actual_boolean_readback(self):
        before = dict(original=True, current=True, current_type="bool")
        disabled = dict(value=False, type="bool")
        restored = dict(original=True, value=True, type="bool", verified=True, errors=[])
        follow.check_prompt(before, disabled, restored)
        for change in (dict(value=1), dict(value=False), dict(verified=False), dict(errors=["restore"])):
            with self.assertRaises(ValueError):
                follow.check_prompt(before, disabled, {**restored, **change})
