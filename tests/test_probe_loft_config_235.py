"""Offline controls for the isolated dual-configuration experiment."""
import math
from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import Mock, patch

from scripts.ci import probe_loft_config_235 as probe


class LoftConfigurationTests(TestCase):
    def setUp(self):
        self.meta = dict(stage="seed", sha256=probe.SOURCE, primary="默认", peer=probe.PEER,
                         profiles=list("ABC"), guides=list("GHIJ"), cut="Cut",
                         retained=dict(primary=probe.ALL, peer=probe.ALL))

    def test_independent_and_shared_effects(self):
        probe.validate_manifest(self.meta, "seed", probe.SOURCE)
        for peer in (probe.ALL, probe.PAIR):
            self.meta.update(stage="write", retained=dict(primary=probe.PAIR, peer=peer))
            probe.validate_manifest(self.meta, "write", probe.SOURCE)

    def test_wrong_scope_or_reordered_detached_guides(self):
        for changes in (dict(primary=probe.PEER), dict(sha256="x"), dict(guides=list("GHIG")),
                        dict(guides=list("GHIA")), dict(retained=dict(primary=probe.ALL, peer=probe.PAIR))):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                probe.validate_manifest(dict(self.meta, **changes), "seed", probe.SOURCE)
        for peer in ([2, 0], [0, 1], [False, 2], [0, 1, 2]):
            with self.assertRaises(ValueError):
                probe.validate_manifest(dict(self.meta, stage="write", retained=dict(primary=probe.PAIR, peer=peer)),
                                        "write", probe.SOURCE)

    def test_target_and_control_cannot_trade_volume(self):
        target, control = (750*math.pi-37.8)*1e-9, 60*math.pi*1e-9
        for shift in (0, 1e-8):
            rows = [[0, 0, 0, target+shift], [.03, .0075, 0, control-shift, 68*math.pi*1e-6]]
            if shift:
                with self.assertRaisesRegex(ValueError, "geometry"):
                    probe._mass(rows)
            else:
                probe._mass(rows)

    def access(self, count, write, expected, *, fail_stage=False, fail_commit=False):
        self.release = Mock(spec=lambda: None)
        data = Obj(AccessSelections=Mock(return_value=True), ReleaseSelectionAccess=self.release,
                   GetGuideCurvesCount=count)
        self.modify = Mock(return_value=not fail_commit)
        cut = Obj(GetDefinition=data, ModifyDefinition=self.modify)
        doc = Obj(IsOpenedReadOnly=False, FeatureByName=lambda _: cut)
        self.row = {}
        with patch.object(probe, "_read_scope"), patch.object(probe, "state", return_value=("默认", 21, False)), \
                patch.object(probe, "same", return_value=True), patch.object(probe.loft, "_null_dispatch"), \
                patch.object(probe.loft, "_observe") as observed, patch.object(probe.loft, "_stage") as stage:
            self.stage = stage
            if fail_stage:
                stage.side_effect = ValueError("identity changed")
            indices = probe._access(None, doc, cut, [], {}, self.meta, Mock(), self.row, write, expected)
            self.assertEqual(observed.call_args.args[5], (list("ABC"), [self.meta["guides"][i] for i in indices],
                                                         "explicit"))
            return indices

    def test_peer_read_is_observation_only(self):
        for count in (2, 4):
            self.assertEqual(self.access(count, False, None), probe.PAIR if count == 2 else probe.ALL)
            self.stage.assert_not_called()
            self.modify.assert_not_called()
            self.release.assert_called_once()

    def test_primary_wrong_guide_count_never_stages(self):
        for count in (2, 3, 4.0):
            with self.assertRaises(ValueError):
                self.access(count, True, probe.ALL)
            self.stage.assert_not_called()
            self.modify.assert_not_called()
            self.release.assert_called_once()

    def test_single_commit_consumes_selection_access(self):
        self.access(4, True, probe.ALL)
        self.stage.assert_called_once()
        self.assertEqual(self.stage.call_args.args[3]["replacement"], list("GI"))
        self.modify.assert_called_once()
        self.release.assert_not_called()

    def test_failed_commit_does_not_retry_or_release_uncertain_access(self):
        with self.assertRaisesRegex(ValueError, "uncertain"):
            self.access(4, True, probe.ALL, fail_commit=True)
        self.modify.assert_called_once()
        self.release.assert_not_called()

    def test_stage_failure_releases_without_commit(self):
        with self.assertRaisesRegex(ValueError, "identity"):
            self.access(4, True, probe.ALL, fail_stage=True)
        self.modify.assert_not_called()
        self.release.assert_called_once()
