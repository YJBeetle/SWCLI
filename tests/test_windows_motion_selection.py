"""The snapshot reader must preserve the user's ordered selection without editing it."""
from types import SimpleNamespace
from unittest import TestCase, mock

from swcli.hosts.windows_assembly_target_observation import AssemblyTargetObservationError
from swcli.hosts.windows_motion_selection import SelectionGuard


class Manager:
    """Read-only stand-in with one-based indices and fresh wrappers for native objects."""

    def __init__(self, rows):
        self.rows = rows

    def GetSelectedObjectCount2(self, mark):
        if mark not in (-1, 0):
            raise AssertionError("unexpected count filter")
        return len(self.rows) if mark == -1 else sum(row[1] == 0 for row in self.rows)

    def _row(self, index, mark):
        if mark != -1 or not 1 <= index <= len(self.rows):
            raise AssertionError("invalid selection index or mark filter")
        return self.rows[index - 1]

    def GetSelectedObjectType3(self, index, mark):
        return self._row(index, mark)[0]

    def GetSelectedObjectMark(self, index):
        return self._row(index, -1)[1]

    def GetSelectedObject6(self, index, mark):
        token = self._row(index, mark)[2]
        return None if token is None else SimpleNamespace(token=token)

    def GetSelectedObjectsComponent4(self, index, mark):
        token = self._row(index, mark)[3]
        return None if token is None else SimpleNamespace(token=token)


class MotionSelectionTests(TestCase):
    def setUp(self):
        self.app = SimpleNamespace(IsSame=lambda a, b: int(a.token is b.token))
        self.owner, self.face, self.other = object(), object(), object()
        self.rows = [(2, 0, self.face, self.owner), (20, 0, self.other, self.other)]

    def test_empty_mixed_and_full_selection_survive_fresh_wrappers(self):
        for rows in ([], self.rows, [(2, 0, object(), self.owner) for _ in range(32)]):
            with self.subTest(count=len(rows)):
                guard = SelectionGuard(self.app)
                guard(Manager(rows), len(rows))
                guard(Manager(list(rows)), len(rows))

    def test_rejects_invalid_counts_and_checks_native_count_again(self):
        for count, length in ((True, 1), (False, 0), (-1, 0), (1.0, 1), (33, 33), (None, 0)):
            rows = [(2, 0, object(), self.owner) for _ in range(length)]
            with self.subTest(count=count), self.assertRaises(AssemblyTargetObservationError):
                SelectionGuard(self.app)(Manager(rows), count)
        for filter_mark in (-1, 0):
            for actual in (0, 2, True, 1.0):
                manager = Manager(self.rows[:1])
                manager.GetSelectedObjectCount2 = lambda mark: actual if mark == filter_mark else 1
                with self.subTest(mark=filter_mark, actual=actual), self.assertRaises(AssemblyTargetObservationError):
                    SelectionGuard(self.app)(manager, 1)

    def test_rejects_invalid_rows_on_first_read(self):
        rows = [(2, 0, None, self.owner), (2, 0, self.face, None),
                (20, 0, self.other, self.owner), (20, 0, None, None)]
        rows.extend((kind, 0, self.face, self.owner) for kind in (1, 3, 2.0, True, None))
        for mark in (-1, 4, False, 0.0, None):
            manager = Manager(self.rows[:1])
            manager.GetSelectedObjectMark = lambda index: mark
            with self.subTest(mark=mark), self.assertRaises(AssemblyTargetObservationError):
                SelectionGuard(self.app)(manager, 1)
        for row in rows:
            with self.subTest(row=row), self.assertRaises(AssemblyTargetObservationError):
                SelectionGuard(self.app)(Manager([row]), 1)

    def test_rejects_selection_drift_including_empty_transitions_and_reordering(self):
        for before, after in (([], self.rows), (self.rows, []), (self.rows, self.rows[:1]),
                              (self.rows, [(2, 0, object(), self.owner), self.rows[1]]),
                              (self.rows, [(2, 0, self.face, object()), self.rows[1]]),
                              (self.rows, [(2, 4, self.face, self.owner), self.rows[1]]),
                              (self.rows, [self.rows[0], (2, 0, self.other, self.other)])):
            with self.subTest(before=before, after=after):
                guard = SelectionGuard(self.app)
                guard(Manager(before), len(before))
                with self.assertRaises(AssemblyTargetObservationError):
                    guard(Manager(after), len(after))
        faces = [(2, 0, object(), self.owner) for _ in range(2)]
        guard = SelectionGuard(self.app)
        guard(Manager(faces), 2)
        with self.assertRaises(AssemblyTargetObservationError):
            guard(Manager(faces[::-1]), 2)

    def test_initial_capture_checks_a_second_independent_native_read(self):
        manager = Manager(self.rows[:1])
        manager.GetSelectedObject6 = mock.Mock(side_effect=[
            SimpleNamespace(token=self.face), SimpleNamespace(token=object())])
        with self.assertRaises(AssemblyTargetObservationError):
            SelectionGuard(self.app)(manager, 1)
        self.assertEqual(manager.GetSelectedObject6.call_count, 2)

    def test_initial_capture_and_later_checks_require_symmetric_native_identity(self):
        for initial in (True, False):
            for role in (self.face, self.owner, self.other):
                for bad in (0, 2, True, None):
                    with self.subTest(initial=initial, role=role, bad=bad):
                        guard = SelectionGuard(self.app)
                        if not initial:
                            guard(Manager(self.rows), 2)
                        calls = 0

                        def compare(a, b):
                            nonlocal calls
                            if a.token is b.token is role:
                                calls += 1
                                if calls == 2:
                                    return bad
                            return int(a.token is b.token)

                        with mock.patch.object(self.app, "IsSame", compare):
                            with self.assertRaises(AssemblyTargetObservationError):
                                guard(Manager(self.rows), 2)

    def test_read_failures_are_not_treated_as_empty_selection(self):
        manager = Manager(self.rows)
        for method in ("GetSelectedObjectCount2", "GetSelectedObjectType3", "GetSelectedObjectMark",
                       "GetSelectedObject6", "GetSelectedObjectsComponent4"):
            with self.subTest(method=method), mock.patch.object(manager, method, side_effect=RuntimeError("COM")):
                with self.assertRaises(RuntimeError):
                    SelectionGuard(self.app)(manager, 2)


class SelectionScopeTests(TestCase):
    def test_only_snapshots_accept_nonempty_selection_and_still_require_rebuilt(self):
        from swcli.hosts import windows_assembly_mates as mates
        app = SimpleNamespace(IsSame=lambda a, b: int(a is b))
        doc = SimpleNamespace(GetEditTargetComponent=None, Extension=SimpleNamespace(NeedsRebuild2=0),
                              SelectionManager=Manager([(2, 0, object(), object())]))
        doc.GetEditTarget = doc
        with self.assertRaisesRegex(AssemblyTargetObservationError, "empty selection"):
            mates._require_idle_edit(app, doc)
        guard = SelectionGuard(SimpleNamespace(IsSame=lambda a, b: int(a.token is b.token)))
        mates._require_idle_edit(app, doc, selection_guard=guard)
        doc.Extension.NeedsRebuild2 = 1
        with self.assertRaisesRegex(AssemblyTargetObservationError, "fully rebuilt"):
            mates._require_idle_edit(app, doc, selection_guard=guard)

    def test_failure_rechecks_selection_without_masking_first_error(self):
        from swcli.hosts import windows_assembly_motion as motion
        app = SimpleNamespace(IsSame=lambda a, b: int(a is b))
        doc = SimpleNamespace(GetEditTargetComponent=None, Extension=SimpleNamespace(NeedsRebuild2=0),
                              SelectionManager=Manager([]))
        doc.GetEditTarget = doc

        def fail(*args, selection_guard, **kwargs):
            selection_guard(doc.SelectionManager, 0)
            doc.SelectionManager.rows.append((2, 0, object(), object()))
            raise ValueError("placement failed")

        with mock.patch.object(motion.pose, "require_active_assembly"), mock.patch.object(
                motion, "_scan_checked", side_effect=fail):
            with self.assertRaisesRegex(RuntimeError, "placement failed.*selection count changed"):
                motion.scan_solids(app, doc, object(), [0], snapshot_pose=True, selected_pair_only=True)
