"""Synthetic exchange files for the guarded STEP normalization profile."""

from hashlib import sha256
from pathlib import Path
import tempfile
import unittest

from swcli.hosts.step_id_normalization import normalize_ids
from swcli.hosts.step_normalization_artifacts import NormalizationArtifacts
from swcli.hosts.windows_step_export import StepExportError


def fixture(protocol="ap214", split=False):
    schema, context = (("CONFIG_CONTROL_DESIGN", "DESIGN_CONTEXT") if protocol == "ap203"
                       else ("AUTOMOTIVE_DESIGN", "PRODUCT_DEFINITION_CONTEXT"))
    extra_face = ",#26" if split else ""
    rows = f"""ISO-10303-21;
HEADER;
FILE_SCHEMA(('{schema}'));
ENDSEC;
DATA;
#1=SHAPE_DEFINITION_REPRESENTATION(#2,#7);
#2=PRODUCT_DEFINITION_SHAPE('NONE','NONE',#3);
#3=PRODUCT_DEFINITION('DEFINITION-ID','',#4,#6);
#4=PRODUCT_DEFINITION_FORMATION_WITH_SPECIFIED_SOURCE('FORMATION-ID','',#5,.NOT_KNOWN.);
#5=PRODUCT('保留''原文','保留''原文','',(#6));
#6={context}('design',#5,'design');
#7=ADVANCED_BREP_SHAPE_REPRESENTATION('',(#8,#18),#10);
#8=MANIFOLD_SOLID_BREP('',#9);
#9=CLOSED_SHELL('',(#23,#24,#25{extra_face}));
#10=(GEOMETRIC_REPRESENTATION_CONTEXT(3) GLOBAL_UNIT_ASSIGNED_CONTEXT((#11)) REPRESENTATION_CONTEXT('',''));
#11=(LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.));
#12=CARTESIAN_POINT('',(0.,0.,0.));
#13=CARTESIAN_POINT('',(0.,0.,30.));
#14=DIRECTION('',(0.,0.,1.));
#15=DIRECTION('',(1.,0.,0.));
#18=AXIS2_PLACEMENT_3D('',#12,#14,#15);
#19=AXIS2_PLACEMENT_3D('',#13,#14,#15);
#20=PLANE('',#18);
#21=PLANE('',#19);
#22=CYLINDRICAL_SURFACE('',#18,10.);
#23=ADVANCED_FACE('',(),#20,.T.);
#24=ADVANCED_FACE('',(),#21,.T.);
#25=ADVANCED_FACE('',(),#22,.T.);
"""
    if split:
        rows += "#26=ADVANCED_FACE('',(),#22,.T.);\n"
    return (rows + "ENDSEC;\nEND-ISO-10303-21;\n").encode().replace(
        b"'DEFINITION-ID'", b"'\xe6\x9c'").replace(b"'FORMATION-ID'", b"'\xe4\xbb'")


class StepIdTests(unittest.TestCase):
    def test_matrix_changes_exactly_two_spans_and_retains_unicode(self):
        for protocol in ("ap203", "ap214"):
            for split in (False, True):
                with self.subTest(protocol=protocol, split=split):
                    raw = fixture(protocol, split)
                    derived, receipt = normalize_ids(raw, protocol, split)
                    expected = raw.replace(b"'\xe4\xbb'", b"'ANY'").replace(b"'\xe6\x9c'", b"'UNKNOWN'")
                    self.assertEqual(derived, expected)
                    self.assertEqual(receipt["face_count"], 4 if split else 3)
                    self.assertEqual(receipt["original_sha256"], sha256(raw).hexdigest())
                    self.assertEqual(receipt["normalized_sha256"], sha256(expected).hexdigest())
                    self.assertFalse(receipt["original_ids_recovered"])

    def test_fail_closed_on_bad_context_extra_bytes_cylinder_or_syntax(self):
        raw = fixture()
        variants = (
            raw.replace(b"'\xe4\xbb'", b"'valid'"),
            raw.replace(b"'\xe4\xbb'", b"'\xe4\xbb\xff'"),
            raw.replace(b"NONE", b"\xff", 1),
            raw.replace(b"#3=PRODUCT_DEFINITION", b"#3=OTHER_DEFINITION"),
            raw.replace(b"#2,#7", b"#6,#7"),
            raw.replace(b"'\xe6\x9c',''", b"'\xe6\x9c','',''"),
            raw.replace(b"#12,#14,#15", b"#12 #14,#15"),
            raw.replace(b".MILLI.,.METRE.", b"$,.METRE."),
            raw.replace(b"30.", b"31."),
            raw.replace(b"10.", b"11."),
            raw.replace(b"(#8,#18)", b"(#8,#99)"),
            raw.replace(b"(#23,#24,#25)", b"(#23,#24,#24)"),
            raw.replace(b"#22=CYLINDRICAL_SURFACE", b"#25=CYLINDRICAL_SURFACE"),
            fixture(split=True),
            fixture("ap203"),
        )
        for variant in variants:
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                normalize_ids(variant, "ap214", False)

    def test_original_and_manifest_never_replaced_and_late_conflict_is_safe(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "locked.step"
            result = {}
            transaction = NormalizationArtifacts(target, result)
            raw = fixture()
            transaction.original.write_bytes(raw)
            transaction.prepare("ap214", False)
            manifest = transaction.manifest.read_bytes()
            with self.assertRaisesRegex(StepExportError, "already exists"):
                NormalizationArtifacts(target, {})
            target.write_bytes(b"race winner")
            with self.assertRaisesRegex(StepExportError, "created during STEP export"):
                transaction.publish()
            transaction.finish()
            self.assertEqual(target.read_bytes(), b"race winner")
            self.assertEqual(transaction.original.read_bytes(), raw)
            self.assertEqual(transaction.manifest.read_bytes(), manifest)
            self.assertFalse(transaction.pending.exists())
            self.assertIn("step_normalization", result)

    def test_changes_to_evidence_between_prepare_and_publish_prevent_publication(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "fresh.step"
            transaction = NormalizationArtifacts(target, {})
            transaction.original.write_bytes(fixture())
            transaction.prepare("ap214", False)
            transaction.manifest.write_bytes(b"changed by another process")
            with self.assertRaisesRegex(StepExportError, "evidence bytes changed"):
                transaction.publish()
            transaction.finish()
            self.assertFalse(target.exists())
            self.assertEqual(transaction.manifest.read_bytes(), b"changed by another process")
