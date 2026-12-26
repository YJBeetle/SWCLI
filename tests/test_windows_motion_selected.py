"""Selected motion targets must be exact even when the assembly has unrelated parts."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock

from swcli.hosts import windows_motion_peer as peer
from swcli.hosts.windows_assembly_target_observation import AssemblyTargetObservationError


class SelectedMotionTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.names = ["固定-1", "动件-1"]
        self.states = [{}]
        self.targets = []
        for index, name in enumerate(self.names):
            path = Path(folder.name) / f"part-{index}.SLDPRT"
            path.write_bytes(b"part")
            state = dict(path=str(path), configuration="Default", update_stamp=12 + index)
            self.states.append(state)
            self.targets.append(SimpleNamespace(
                Name2=name, IsFixed=index == 0, IsVirtual=False, IsSpeedPak=False, GetMates=(),
                GetPathName=str(path), GetModelDoc2=SimpleNamespace(GetType=1, state=state.copy()),
                ReferencedConfiguration="Default", GetSuppression2=2,
                Transform2=SimpleNamespace(ArrayData=(peer.pose._ANCHOR, peer.pose._START)[index])))
        self.sources = [item.GetModelDoc2 for item in self.targets]
        self.app = SimpleNamespace(IsSame=lambda a, b: int(a is b))
        self.items = [self.targets[1], SimpleNamespace(Name2="Aux-1"), self.targets[0]]
        self.doc = SimpleNamespace(GetComponents=lambda top: self.items if top else None,
                                   GetComponentCount=lambda top: len(self.items) if top else 0)
        mates = peer.pose.mates
        for attr, options in (
                ("_component", dict(wraps=mates._component)),
                ("_mate_features", dict(return_value=([], []))),
                ("require_clean_readonly", dict(side_effect=lambda doc: doc.state))):
            patch = mock.patch.object(mates, attr, **options)
            patch.start()
            self.addCleanup(patch.stop)

    def selected(self, names=None):
        return peer.selected(self.app, self.doc, *self.sources,
                             self.names if names is None else names, self.states)

    def test_selects_in_requested_order_without_loading_unrelated_parts(self):
        component = peer.pose.mates._component
        for count in (2, 3, 64):
            with self.subTest(count=count):
                self.items = [self.targets[1], *(SimpleNamespace(Name2=f"extra-{i}")
                                                 for i in range(count - 2)), self.targets[0]]
                component.reset_mock()
                pair = self.selected()
                self.assertIsInstance(pair, list)
                self.assertEqual(len(pair), 2)
                self.assertEqual(component.call_count, 2)
                for index, item in enumerate(pair):
                    self.assertIsInstance(item, peer.pose.mates.Component)
                    self.assertIs(item.native, self.targets[index])
                    self.assertIs(item.source, self.sources[index])
                    self.assertEqual(item.facts["name"], self.names[index])

    def test_rejects_incomplete_or_oversize_inventory(self):
        valid = self.items
        for items in ([], valid[:1], [*valid, None], valid + [SimpleNamespace(Name2=str(i)) for i in range(62)]):
            with self.subTest(count=len(items)), self.assertRaises(AssemblyTargetObservationError):
                self.items = items
                self.selected()
        self.items = valid
        self.doc.GetComponentCount = lambda top: 2
        with self.assertRaises(AssemblyTargetObservationError):
            self.selected()

    def test_rejects_ambiguous_catalog_even_for_excluded_names(self):
        for name in ("Aux-1", "aux-1", self.names[0], " ", None):
            with self.subTest(name=name), self.assertRaises(AssemblyTargetObservationError):
                self.items = self.items[:3] + [SimpleNamespace(Name2=name)]
                self.selected()

    def test_requires_two_distinct_existing_names_and_correct_roles(self):
        for names in ([], self.names[:1], self.names + ["Aux-1"], self.names[::-1],
                      [self.names[0], self.names[0]], [self.names[0], "missing"], [None, self.names[1]]):
            with self.subTest(names=names), self.assertRaises(AssemblyTargetObservationError):
                self.selected(names)

    def test_requires_exact_name_and_rechecks_it_during_binding(self):
        self.targets[0].Name2 = "Frame"
        with self.assertRaises(AssemblyTargetObservationError):
            self.selected(["frame", self.names[1]])
        self.targets[0].Name2 = mock.Mock(spec=[], side_effect=["Frame", "Changed"])
        with self.assertRaises(AssemblyTargetObservationError):
            self.selected(["Frame", self.names[1]])

    def test_checks_each_selected_binding_and_configuration(self):
        for item in self.targets:
            for attr, value in (("IsFixed", not item.IsFixed), ("IsVirtual", True), ("IsSpeedPak", True),
                                ("GetMates", (object(),)), ("GetSuppression2", 0),
                                ("ReferencedConfiguration", "other"), ("GetPathName", "missing.SLDPRT"),
                                ("GetModelDoc2", SimpleNamespace(GetType=1, state=item.GetModelDoc2.state))):
                with self.subTest(name=item.Name2, field=attr), mock.patch.object(item, attr, value):
                    with self.assertRaises(AssemblyTargetObservationError):
                        self.selected()
            with mock.patch.dict(item.GetModelDoc2.state, update_stamp=99):
                with self.assertRaises(AssemblyTargetObservationError):
                    self.selected()

    def test_rejects_global_mates(self):
        peer.pose.mates._mate_features.return_value = ([object()], [])
        with self.assertRaises(AssemblyTargetObservationError):
            self.selected()

    def test_rejects_alias_or_unreadable_native_identity(self):
        for other in (self.targets[1], self.items[1]):
            for forward, reverse in ((1, 1), (0, 1), (2, 2)):
                def compare(a, b):
                    if a is self.targets[0] and b is other:
                        return forward
                    if b is self.targets[0] and a is other:
                        return reverse
                    return int(a is b)

                with self.subTest(other=other.Name2, identity=(forward, reverse)):
                    self.app.IsSame = compare
                    with self.assertRaises(AssemblyTargetObservationError):
                        self.selected()
