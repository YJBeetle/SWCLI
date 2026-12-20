from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_twelfth_variable_sdk as case


def reply(**values):
    return SimpleNamespace(raw=values, require_result=lambda: values)


class Trial:
    def __init__(self, path, reading):
        self.path = path
        self.reading = reading
        self.opened = False
        self.bulge = 1.5 if reading else 2
        self.modified = False
        self.stamp = 20
        self.document = SimpleNamespace(
            list=Mock(side_effect=lambda: reply(count=int(self.opened))),
            open=Mock(side_effect=self.open),
            diagnose=Mock(side_effect=lambda **kwargs: reply(**self.diagnose())),
            lease=SimpleNamespace(acquire=Mock(return_value=reply(lease={"lease_id": "l-lease"}))),
            set_variables=Mock(side_effect=self.edit),
            save=Mock(side_effect=self.save),
            close=Mock(side_effect=self.close),
        )
        self.entity = SimpleNamespace(
            list=Mock(side_effect=lambda **kwargs: reply(document=self.state(), body_count=1, face_count=23,
                                                         entities=[{}]*23, observation={"unchanged": True})),
            closest_points=Mock(side_effect=self.closest),
        )

    def state(self):
        return dict(path=str(self.path), document_id="d-part", update_stamp=self.stamp,
                    active=True, modified=self.modified, type=1)

    def open(self, **kwargs):
        assert kwargs == dict(path=str(self.path), mode="resolved", read_only=self.reading)
        self.opened = True
        return reply(document=self.state(), open_mode=dict(actual="resolved", actual_read_only=self.reading,
                                                           view_only=False))

    def diagnose(self):
        features = [dict(index=i, name=f"Feature {i}", kind=kind, rolled_back=False, suppressed=False)
                    for i, kind in enumerate(case.TAIL)]
        value = self.bulge
        features[0]["equation_curves"] = [dict(
            xyz=list(case.guide_twelfth.AFTER), segment_id=[1, 2], parameter_range=[0, 1],
            locked=[False, False], angle_range=False, rotation_and_offsets=[0, 0, 0], length_m=.03 + value/1000,
            endpoints_m=[case.point_m(i, value) for i in (0, 1)],
            domain_quartiles_m=[case.point_m(i, value) for i in (.25, .5, .75)])]
        row = dict(index=0, expression=case.CHANGE["expected"] if value == 2 else '"bulge" = 1.5',
                   value=value, global_variable=True, configuration_option=2)
        return dict(document=self.state(), needs_rebuild=0, diagnostics=dict(healthy=True, truncated=False),
                    parametric=dict(scope="tree_end", first_rolled_back_index=None, configuration="Default",
                                    update_stamp=self.stamp, features=features, equations=[row]))

    def edit(self, **kwargs):
        self.bulge = 1.5
        self.stamp += 1
        self.modified = True
        return reply(**self.diagnose(), attempted=True, may_have_changed=True,
                     completed=["bulge", "ForceRebuild3"], cleanup_errors=[])

    def save(self, **kwargs):
        prior = self.state()
        self.modified = False
        self.path.write_bytes(b"saved copy")
        return reply(document=prior, document_after=self.state(), api_saved=True, save_errors=0, save_warnings=0)

    def close(self, **kwargs):
        self.opened = False
        return reply(closed=True)

    def closest(self, *, points_mm, **kwargs):
        target = case.ring_points(points_mm[0][1]/30, self.bulge)
        rows = [dict(input_mm=p, point_mm=q, distance_mm=case.math.dist(p, q), body_index=0,
                     face_index=i, tied_faces=1) for i, (p, q) in enumerate(zip(points_mm, target))]
        return reply(document=self.state(), coordinate_system="part-model", distance_kind="unsigned",
                     body_count=1, observation={"unchanged": True}, samples=rows)


class TwelfthVariableSdkTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.source = Path(self.temp.name) / "original.SLDPRT"
        self.source.write_bytes(b"frozen original")
        self.path = self.source.with_name("fresh copy.SLDPRT")
        self.sha = case.digest(self.source)
        self.record = Mock()

    def run_writer(self, writer):
        with patch.object(case, "SOURCE", self.sha):
            return case.run_stage(writer, self.path, self.sha, self.record, source=self.source)

    def test_writer_and_fresh_read_only_reader(self):
        writer = Trial(self.path, reading=False)
        saved = self.run_writer(writer)
        writer.document.set_variables.assert_called_once_with(
            configuration="Default", scope="all-configurations", changes=[case.CHANGE],
            document_id="d-part", expected_update_stamp=20, lease_id="l-lease")
        writer.document.save.assert_called_once_with(document_id="d-part", expected_update_stamp=21,
                                                     lease_id="l-lease")
        reader = Trial(self.path, reading=True)
        self.assertEqual(case.run_stage(reader, self.path, saved, self.record), saved)
        reader.document.set_variables.assert_not_called()
        reader.document.save.assert_not_called()
        reader.document.lease.acquire.assert_not_called()
        self.assertEqual(case.digest(self.source), self.sha)
        self.assertAlmostEqual(case.ring_points(.5, 1.5)[0][0], 3.06375)

    def test_refusal_is_recorded_and_never_saved_or_retried(self):
        writer = Trial(self.path, reading=False)
        failed = Mock(raw={"mutation": "unknown"})
        failed.require_result.side_effect = RuntimeError("native refusal")
        writer.document.set_variables.side_effect = None
        writer.document.set_variables.return_value = failed
        with self.assertRaisesRegex(RuntimeError, "native refusal"):
            self.run_writer(writer)
        writer.document.set_variables.assert_called_once()
        writer.document.save.assert_not_called()
        writer.document.close.assert_not_called()
        self.record.assert_called_with(sdk=failed.raw)
        self.assertEqual(case.digest(self.path), self.sha)

    def test_wrong_bulge_readback_and_existing_copy_fail_closed(self):
        writer = Trial(self.path, reading=False)
        edit = writer.edit

        def wrong_output(**kwargs):
            answer = edit(**kwargs)
            answer.raw["parametric"]["equations"][0]["expression"] = '"bulge"= 1.6'
            return answer

        writer.document.set_variables.side_effect = wrong_output
        with self.assertRaisesRegex(ValueError, "unexpected bulge literal"):
            self.run_writer(writer)
        writer.document.save.assert_not_called()
        second = Trial(self.path, reading=False)
        with self.assertRaises(FileExistsError):
            self.run_writer(second)
        second.document.open.assert_not_called()
        second.document.set_variables.assert_not_called()

    def test_reader_requires_new_digest_and_current_face_assignment(self):
        self.path.write_bytes(b"saved copy")
        reader = Trial(self.path, reading=True)
        with self.assertRaisesRegex(ValueError, "digest"):
            case.run_stage(reader, self.path, "wrong", self.record)
        reader.document.open.assert_not_called()
        read = reader.closest

        def duplicate(**kwargs):
            answer = read(**kwargs)
            answer.raw["samples"][1]["face_index"] = 0
            return answer

        reader.entity.closest_points.side_effect = duplicate
        with self.assertRaisesRegex(ValueError, "twenty-face assignment"):
            case.run_stage(reader, self.path, case.digest(self.path), self.record)
        reader.document.save.assert_not_called()
