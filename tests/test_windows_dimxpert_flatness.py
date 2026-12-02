from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from swcli.hosts import windows_dimxpert_flatness as flatness


def dispatch(**members):
    return SimpleNamespace(_oleobj_=SimpleNamespace(), **members)


class FlatnessTests(TestCase):
    def setUp(self):
        self.face = dispatch(GetSurface=dispatch(IsPlane=True))
        feature = dispatch(Name="Plane1", Type=1, GetFaceCount=1, GetFaces=[self.face])
        annotation = dispatch(Name="Flatness1@Plane1", Type=215, Feature=feature, Tolerance=0.5)
        self.part = dispatch(GetAnnotationCount=1, GetAnnotations=[annotation])
        self.box = dispatch(TolValue=0.5, Unit=9, GetTolTypes=None)
        frame = dispatch(GetGtolBoxCount=1, GetGtolDatumCount=0, GetGtolBoxAtIndex=lambda _: self.box)
        pmi = dispatch(GetFrameCount=1, GetFrameAtIndex=lambda _: frame)
        self.model = dispatch(IsDimXpert=True, GetDimXpertName=annotation.Name, GetNext3=None,
                              GetType=5, GetAttachedEntities3=[self.face], GetPMIData=pmi)
        self.part_document = dispatch(GetFirstAnnotation2=self.model,
                                      GetUserUnit=lambda _: dispatch(GetConversionFactor=1000.0))

    def read(self):
        with patch.object(flatness, "_existing_dimxpert_part", return_value=self.part), patch.object(
            flatness, "_same", side_effect=lambda _, left, right: left is right,
        ):
            return flatness._read_flatness(None, self.part_document, "Default")

    def test_matched_plane_and_millimeter_magnitude(self):
        self.assertEqual(self.read(), {"annotation_name": "Flatness1@Plane1", "annotation_type": 215,
                                       "feature_name": "Plane1", "feature_type": 1, "tolerance_mm": 0.5})

    def test_unverified_unit_is_rejected(self):
        self.box.Unit = 5
        with self.assertRaisesRegex(RuntimeError, "millimeter"):
            self.read()

    def test_unrelated_attachment_is_rejected(self):
        self.model.GetAttachedEntities3 = [dispatch()]
        with self.assertRaisesRegex(RuntimeError, "same native face"):
            self.read()

    def test_mixed_attachments_are_rejected(self):
        self.model.GetAttachedEntities3 = [self.face, dispatch()]
        with self.assertRaisesRegex(RuntimeError, "same native face"):
            self.read()

    def test_tiny_positive_pmi_cannot_match_a_nonpositive_native_value(self):
        self.box.TolValue = 1e-13
        for tolerance in (0.0, -1e-13):
            with self.subTest(tolerance=tolerance):
                self.part.GetAnnotations[0].Tolerance = tolerance
                with self.assertRaisesRegex(RuntimeError, "millimeter"):
                    self.read()
