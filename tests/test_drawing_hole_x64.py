"""Keep the hosted English hole-table comparison narrower than its release gates."""
from copy import deepcopy
from contextlib import ExitStack
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
CI = ROOT / "scripts" / "ci"
with patch.object(sys, "path", [str(CI), *sys.path]):
    from gate_support import drawing_hole_x64 as HOLE

SPEC = importlib.util.spec_from_file_location("native_profile_for_hole", CI / "validate-native-profile.py")
PROFILE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PROFILE)


def units():
    return {
        "values": {"system": {"value": "ips", "native_value": 3}, "linear.unit": {"value": "inch"},
                   "linear.precision": {"value": 2}},
        "native_units": {"length_unit": 3, "round_to_fraction": 0, "significant_digits": 2},
        "linkage": {"swUnitsDecimalRounding": 0},
    }


def table():
    rows = [["TAG", "X LOC", "Y LOC", "SIZE"],
            ["A1", "0.47", "0.47", "<MOD-DIAM>0.16 THRU"],
            ["B1", "1.18", "0.79", "<MOD-DIAM>0.24 THRU"]]
    return {"feature": "Hole Table1", "annotation_type": 1, "rows": rows, "raw_rows": deepcopy(rows),
            "location_use_document_precision": True, "location_precision": 2}


class EnglishHoleTableTests(unittest.TestCase):
    def test_english_display_matches_independently_measured_geometry(self):
        result = HOLE.english_rows(table(), HOLE.HOLES, units())
        for key, expected in (("A1", (12, 12, 4)), ("B1", (30, 20, 6))):
            for observed, value in zip(result[key], expected):
                self.assertAlmostEqual(observed, value)

    def test_refuses_locale_template_tags_precision_and_physical_mismatch(self):
        for location, value in (
            ((0, 0), "标签"), ((0, 1), "XLOC"), ((0, 2), "YLOC"), ((0, 2), "<FONT size=3.5>Y LOC"),
            ((1, 0), "B1"), ((1, 0), "A2"), ((1, 1), "0.471"), ((1, 3), "<MOD-DIAM>0.16 贯穿"),
            ((1, 3), "<MOD-DIAM>0.16 THRU GUESS"), ((1, 3), "<MOD-DIAM>0.15 THRU"),
            ((1, 3), "<MOD-DIAM>0.16 Through"), ((1, 3), "<MOD-DIAM>.16 THRU"),
        ):
            bad = table()
            row, column = location
            bad["rows"][row][column] = value
            bad["raw_rows"][row][column] = value
            with self.subTest(location=location, value=value), self.assertRaises(RuntimeError):
                HOLE.english_rows(bad, HOLE.HOLES, units())
        raw_differs = table()
        raw_differs["raw_rows"][1][3] = "0.16"
        with self.assertRaisesRegex(RuntimeError, "raw and displayed"):
            HOLE.english_rows(raw_differs, HOLE.HOLES, units())
        with self.assertRaises(RuntimeError):
            HOLE.english_rows(table(), (HOLE.HOLES[0], (*HOLE.HOLES[1][:3], .004)), units())
        wrong = units()
        wrong["values"]["system"] = {"value": "custom", "native_value": 4}
        with self.assertRaisesRegex(RuntimeError, "expected the calibrated IPS"):
            HOLE.english_rows(table(), HOLE.HOLES, wrong)
        bad = dict(table(), location_use_document_precision=False, location_precision=3)
        with self.assertRaisesRegex(RuntimeError, "two-place"):
            HOLE.english_rows(bad, HOLE.HOLES, units())

    def test_uses_only_the_installed_exact_english_letters_template(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            installed = root / "install"
            english = installed / "lang" / "english"
            english.mkdir(parents=True)
            (english / "standard hole table--numbers.sldholtbt").write_bytes(b"numbers")
            (root / HOLE.HOLE_TEMPLATE).write_bytes(b"outside")
            image = installed / "SLDWORKS.exe"
            with self.assertRaisesRegex(RuntimeError, "standard letters"):
                HOLE.template_identity(image)
            template = english / HOLE.HOLE_TEMPLATE
            template.write_bytes(b"letters")
            path, record = HOLE.template_identity(image)
            self.assertEqual(path, template)
            self.assertEqual(record, {"name": template.name, "size": 7, "sha256": HOLE.digest(template)})

    def test_runtime_language_failure_precedes_any_copy_or_mutation(self):
        note = Mock()
        with ExitStack() as context:
            native = context.enter_context(patch.object(HOLE, "_get", return_value="chinese-simplified"))
            template = context.enter_context(patch.object(HOLE, "template_identity"))
            with self.assertRaisesRegex(RuntimeError, "English SOLIDWORKS"):
                HOLE.check_runtime(object(), Path("installed.exe"), note)
            native.assert_called_once()
            template.assert_not_called()
            note.assert_called_once_with("hole-runtime-language", language="chinese-simplified")

    def test_standard_filename_alone_cannot_admit_a_different_template(self):
        receipt = {"name": HOLE.HOLE_TEMPLATE, "sha256": HOLE.HOLE_TEMPLATE_SHA256, "size": HOLE.HOLE_TEMPLATE_SIZE}
        with ExitStack() as context:
            context.enter_context(patch.object(HOLE, "_get", return_value="english"))
            identity = context.enter_context(patch.object(HOLE, "template_identity"))
            enums = context.enter_context(patch.object(HOLE, "_read_native_enum_constants"))
            for change in ({"sha256": "0" * 64}, {"size": HOLE.HOLE_TEMPLATE_SIZE - 1}):
                observed = {**receipt, **change}
                identity.return_value = (Path(HOLE.HOLE_TEMPLATE), observed)
                with self.subTest(change=change), self.assertRaisesRegex(RuntimeError, "observed template"):
                    note = Mock()
                    HOLE.check_runtime(object(), Path("installed.exe"), note)
                note.assert_called_with("hole-installed-template", template=observed)
            enums.assert_not_called()

    def test_subfeature_requires_native_type_and_the_same_round_trip_feature(self):
        annotation = SimpleNamespace(Type=1)
        feature = SimpleNamespace(Name="Hole Table1")
        annotation.HoleTable = SimpleNamespace(GetFeature=feature)
        feature.GetSpecificFeature2 = SimpleNamespace(GetFeature=feature, GetTableAnnotations=[annotation])
        with ExitStack() as context:
            context.enter_context(patch.object(HOLE, "member_hole_features", return_value=[feature]))
            context.enter_context(patch.object(HOLE, "_dispatch", side_effect=lambda value: value))
            context.enter_context(patch.object(HOLE, "_table_dispatch", side_effect=lambda value: value))
            context.enter_context(patch.object(HOLE, "_same", side_effect=lambda _, a, b: a is b))
            context.enter_context(patch.object(HOLE, "_snapshot", side_effect=lambda _, data: data.update(table())))
            result = HOLE.read_bound_table(object(), object(), "Drawing View1", "Hole Table1")
            self.assertEqual(result, table())
            annotation.Type = 2
            with self.assertRaisesRegex(RuntimeError, "annotation type"):
                HOLE.read_bound_table(object(), object(), "Drawing View1", "Hole Table1")
            annotation.Type = 1
            annotation.HoleTable.GetFeature = SimpleNamespace(Name=feature.Name)
            with self.assertRaisesRegex(RuntimeError, "feature identity"):
                HOLE.read_bound_table(object(), object(), "Drawing View1", "Hole Table1")

    def test_handoff_uses_only_fresh_synthetic_source_and_independent_actual_mode_requests(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as context:
            root = Path(tmp).resolve()
            fixtures, evidence = root / "synthetic", root / "receipts"
            fixtures.mkdir()
            evidence.mkdir()
            (fixtures / HOLE.PART).write_bytes(b"part")
            (fixtures / HOLE.DRAWING).write_bytes(b"drawing")
            HOLE.write_json(evidence / "fixture-sha256.json", HOLE.input_digests(fixtures, [HOLE.PART, HOLE.DRAWING]))
            runtime = (root / HOLE.HOLE_TEMPLATE, {"sha256": "pinned"})
            inspect = context.enter_context(patch.object(HOLE, "verify_saved"))
            state = {"table": table(), "geometry": [], "units": units()}

            def write(_, _drawing, _part, _target, _template, finish, _note):
                finish.write_bytes(b"synthetic-hole-table")
                return state

            app = SimpleNamespace(ActivateDoc3=lambda *args: object())
            write_calls = context.enter_context(patch.object(HOLE, "writer", side_effect=write))
            open_calls = context.enter_context(patch.object(HOLE, "open_document", return_value=object()))
            for name, value in (("check_runtime", runtime), ("template_identity", runtime),
                                ("front_target", {}), ("_get", "drawing"), ("_same", True)):
                context.enter_context(patch.object(HOLE, name, return_value=value))
            modules = {"pythoncom": SimpleNamespace(VT_BYREF=1, VT_I4=2),
                       "win32com.client": SimpleNamespace(VARIANT=lambda flag, value: value)}
            context.enter_context(patch.dict(sys.modules, modules))
            writer = SimpleNamespace(output=evidence / "hole-writer", fixtures=fixtures,
                                     case="hole-writer", expected_image=root / "SLDWORKS.exe")
            recorded = HOLE.observe_english_case(writer, app, Mock())
            checkpoint = HOLE.read_json(evidence / "hole-writer-contract.json")
            self.assertEqual(recorded[HOLE.SAVED], checkpoint["files"][HOLE.SAVED])
            self.assertEqual(checkpoint["state"], state)
            reader = SimpleNamespace(**{**vars(writer), "output": evidence / "hole-reader", "case": "hole-reader"})
            self.assertEqual(HOLE.observe_english_case(reader, object(), Mock()), checkpoint["files"])
            self.assertEqual([call.args[3] for call in open_calls.call_args_list], [True, False, True, True])
            self.assertEqual(write_calls.call_count, 1)
            self.assertEqual(inspect.call_count, 1)
            self.assertEqual((fixtures / HOLE.DRAWING).read_bytes(), b"drawing")
            (fixtures / "hole-writer" / HOLE.SAVED).write_bytes(b"modified")
            with self.assertRaisesRegex(RuntimeError, "source bytes differ"):
                HOLE.observe_english_case(reader, object(), Mock())
            self.assertEqual(inspect.call_count, 1)

    def test_exact_manual_route_and_only_synthetic_receipts(self):
        selector = {"native_topology_targeted": True}
        ref = PROFILE.DRAWING_HOLE_TABLE_REF
        self.assertEqual(PROFILE.resolve("workflow_dispatch", ref, selector), "native_drawing_hole_table_targeted")
        self.assertEqual(PROFILE.resolve("push", ref, {}), "portable")
        for event, other_ref in (("push", ref), ("workflow_dispatch", "refs/tags/v0.9.9"),
                                 ("workflow_dispatch", "refs/heads/main")):
            with self.subTest(ref=other_ref), self.assertRaises(ValueError):
                PROFILE.resolve(event, other_ref, selector)
        for key in (*PROFILE.FLAGS, *PROFILE.UNITS_FLAGS):
            if key not in selector:
                with self.subTest(flag=key), self.assertRaises(ValueError):
                    PROFILE.resolve("workflow_dispatch", ref, {**selector, key: True})
        try:
            import yaml
        except ImportError:
            self.skipTest("workflow semantic checks require PyYAML")
        config = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())
        job = config["jobs"]["solidworks-e2e"]
        self.assertIn(ref, job["if"])
        steps = {step.get("name"): step for step in job["steps"]}
        gate = steps["Compare English hole table writer and independent read-only reader"]
        self.assertIn(ref, gate["if"])
        self.assertIn("--english-hole-table", gate["run"])
        media = steps["Inspect official Simplified Chinese media package without installing"]
        self.assertTrue(media["continue-on-error"])
        self.assertIn("Get-AuthenticodeSignature", media["run"])
        self.assertNotIn("msiexec", media["run"])
        upload = steps["Upload English hole table lifecycle receipts"]["with"]["path"].splitlines()
        self.assertEqual(len(upload), 6)
        self.assertTrue(all(row.endswith(".json") for row in upload))
        for name in ("Upload private installer logs", "Upload SWCLI-generated smoke evidence"):
            self.assertIn("profile != 'native_drawing_hole_table_targeted'", steps[name]["if"])


if __name__ == "__main__":
    unittest.main()
